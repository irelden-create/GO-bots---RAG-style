#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build/refresh the kb indexed-links registry from kb.sqlite + src metadata.

Outputs:
  kb/INDEXED_LINKS.md   - human bilingual registry
  kb/indexed_links.json - machine-readable dedup map

Also supports --check / --check-file before ingestion.
"""

from __future__ import annotations

import os
import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

MSK = timezone(timedelta(hours=3))
def _default_kb_root() -> Path:
    """Resolve kb root portably (env > script-relative > $PWD/kb)."""
    env = os.environ.get("KB_PILOT_ROOT")
    if env:
        return Path(env)
    here = Path(__file__).resolve().parent
    # ./kb/bin/sync_indexed_links.py
    if here.name == "bin" and here.parent.name == "kb":
        return here.parent
    # ./scripts/sync_indexed_links.py
    sibling = here.parent / "kb"
    if sibling.is_dir():
        return sibling
    return Path.cwd() / "kb"


DEFAULT_KB_ROOT = _default_kb_root()
YAML_FM_RE = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)


def now_msk_stamp() -> str:
    return datetime.now(MSK).strftime("%Y-%m-%d %H:%M %Z")


def normalize_url(url: str | None) -> str | None:
    if not url:
        return None
    raw = str(url).strip()
    if not raw or raw.lower() in {"none", "null", "-"}:
        return None
    if "://" not in raw:
        return raw.rstrip("/")
    parts = urlsplit(raw)
    scheme = (parts.scheme or "https").lower()
    netloc = parts.netloc.lower()
    path = parts.path or ""
    if path == "/":
        path = ""
    elif path.endswith("/"):
        path = path.rstrip("/")
    # Canonicalize GitHub repo/tree/blob URLs (www -> github.com, lowercase owner/repo, strip .git)
    if netloc in {"github.com", "www.github.com"}:
        netloc = "github.com"
        segs = [s for s in path.split("/") if s]
        if len(segs) >= 2:
            segs[0] = segs[0].lower()
            repo = segs[1].lower()
            if repo.endswith(".git"):
                repo = repo[:-4]
            segs[1] = repo
            path = "/" + "/".join(segs)
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def parse_simple_yaml_frontmatter(text: str) -> dict[str, Any]:
    m = YAML_FM_RE.match(text)
    if not m:
        return {}
    out: dict[str, Any] = {}
    for line in m.group(1).splitlines():
        if ":" not in line or line.strip().startswith("#"):
            continue
        key, val = line.split(":", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if val.lower() in {"true", "false"}:
            out[key] = val.lower() == "true"
        elif val.lower() in {"null", "none", "~", ""}:
            out[key] = None
        else:
            out[key] = val
    return out


def load_ingest_manifest(manifest_path: Path) -> dict[str, dict]:
    if not manifest_path.exists():
        return {}
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def collect_indexed(kb_root: Path) -> tuple[list[dict], list[dict], dict]:
    db_path = kb_root / "index" / "kb.sqlite"
    src_root = kb_root / "src"
    manifest = load_ingest_manifest(src_root / "_ingest_manifest.json")
    if not db_path.exists():
        raise SystemExit(f"kb.sqlite not found: {db_path}")
    con = sqlite3.connect(str(db_path))
    cols = {row[1] for row in con.execute("PRAGMA table_info(chunks)").fetchall()}
    if "rel_path" in cols:
        path_col = "rel_path"
    elif "path" in cols:
        path_col = "path"
    else:
        con.close()
        raise SystemExit("chunks table has neither rel_path nor path column")
    file_expr = "file" if "file" in cols else f"{path_col} AS file"
    opt = lambda c: f"MAX({c}) AS {c}" if c in cols else f"NULL AS {c}"
    rows = con.execute(
        f"""
        SELECT {path_col} AS path, {file_expr},
               MAX(source_url) AS source_url,
               COUNT(*) AS chunks,
               {opt("topic")},
               {opt("subtopic")},
               {opt("type") if "type" in cols else ("MAX(doc_type) AS type" if "doc_type" in cols else "NULL AS type")},
               {opt("origin")},
               {opt("project")}
        FROM chunks
        GROUP BY {path_col}
        HAVING chunks > 0
        ORDER BY {path_col}
        """
    ).fetchall()
    total_chunks = con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    con.close()
    url_entries: list[dict] = []
    local_entries: list[dict] = []
    seen_norm: set[str] = set()
    src_prefix = str(src_root) + "/"
    for path, file, source_url, chunks, topic, subtopic, typ, origin, project in rows:
        rel = path
        if rel.startswith(src_prefix):
            rel = rel[len(src_prefix):]
        elif rel.startswith("src/"):
            rel = rel[4:]
        meta: dict = dict(manifest.get(rel) or {})
        if not meta:
            for k, v in manifest.items():
                if v.get("rel_path") == rel or v.get("file") == file or str(path).endswith(k):
                    meta = dict(v)
                    break
        fm: dict[str, Any] = {}
        md_path = src_root / rel
        if md_path.exists() and md_path.suffix.lower() in {".md", ".markdown", ".txt"}:
            try:
                fm = parse_simple_yaml_frontmatter(
                    md_path.read_text(encoding="utf-8", errors="replace")[:8000]
                )
            except OSError:
                fm = {}
        url = (
            normalize_url(source_url)
            or normalize_url(meta.get("source_url"))
            or normalize_url(fm.get("source_url"))
        )
        title = (
            meta.get("note")
            or fm.get("note")
            or fm.get("title")
            or (" / ".join(x for x in [topic, subtopic] if x) if (topic or subtopic) else None)
            or file
        )
        indexed_at = meta.get("fetched_at") or fm.get("fetched_at") or fm.get("indexed_at")
        entry = {
            "url": url,
            "rel_path": rel,
            "file": file,
            "title": str(title).strip() if title else file,
            "chunks": int(chunks),
            "topic": topic,
            "subtopic": subtopic,
            "type": typ or meta.get("type") or fm.get("type"),
            "project": project or meta.get("project") or fm.get("project"),
            "origin": origin or meta.get("origin") or fm.get("origin"),
            "indexed_at": indexed_at,
            "source_type": meta.get("source_type") or fm.get("source_type") or ("web" if url else "local"),
            "sha256": meta.get("sha256") or fm.get("sha256"),
        }
        if url:
            if url in seen_norm:
                for existing in url_entries:
                    if existing["url"] == url:
                        if entry["chunks"] > existing["chunks"]:
                            existing.update(entry)
                        break
                continue
            seen_norm.add(url)
            url_entries.append(entry)
        else:
            local_entries.append(entry)
    # Extra source URLs (aliases): content indexed inside digest/combined files or moved URLs.
    alias_path = src_root / "_indexed_url_aliases.json"
    if alias_path.exists():
        try:
            aliases = json.loads(alias_path.read_text(encoding="utf-8")).get("aliases", [])
        except Exception:
            aliases = []
        by_rel: dict[str, dict] = {}
        for e in url_entries + local_entries:
            by_rel.setdefault(e["rel_path"], e)
        for a in aliases:
            if not isinstance(a, dict):
                continue
            au = normalize_url(a.get("url"))
            base = by_rel.get(a.get("rel_path"))
            if not au or base is None or au in seen_norm:
                continue
            ent = dict(base)
            ent["url"] = au
            ent["title"] = a.get("title") or base.get("title")
            ent["source_type"] = a.get("source_type") or "alias"
            ent["alias_of"] = a.get("rel_path")
            seen_norm.add(au)
            url_entries.append(ent)
    url_entries.sort(key=lambda e: (e.get("topic") or "", e.get("rel_path") or ""))
    local_entries.sort(key=lambda e: (e.get("topic") or "", e.get("rel_path") or ""))
    summary = {
        "generated_at_msk": now_msk_stamp(),
        "kb_sqlite": str(db_path),
        "indexed_files": len(rows),
        "indexed_chunks": int(total_chunks),
        "urls": len(url_entries),
        "local_only": len(local_entries),
    }
    return url_entries, local_entries, summary


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render_markdown(url_entries: list[dict], local_entries: list[dict], summary: dict) -> str:
    lines: list[str] = []
    lines.append("# Indexed Links Registry")
    lines.append("")
    lines.append("**Universal Agent KB Registry**")
    lines.append("")
    lines.append(f"- Updated: **{summary['generated_at_msk']}** (Europe/Moscow)")
    lines.append(
        f"- Indexed files in kb.sqlite: **{summary['indexed_files']}** · "
        f"chunks: **{summary['indexed_chunks']}**"
    )
    lines.append(
        f"- Indexed URLs: **{summary['urls']}** · "
        f"local-only: **{summary['local_only']}**"
    )
    lines.append(
        "- Source of truth: index/kb.sqlite (chunk count > 0) + "
        "src/_ingest_manifest.json + YAML frontmatter."
    )
    lines.append(
        "- Before new ingest: "
        "python3 scripts/sync_indexed_links.py --check <url> ... "
        "or --check-file urls.txt."
    )
    lines.append("- Machine index: kb/indexed_links.json.")
    lines.append("")
    lines.append("## 1. Indexed URLs")
    lines.append("")
    lines.append("| # | URL | src/ path | Topic | Chunks | Date |")
    lines.append("|---|-----|-----------|--------------|----------------|-------------|")
    if url_entries:
        for i, e in enumerate(url_entries, 1):
            topic = " / ".join(x for x in [e.get("topic"), e.get("subtopic")] if x) or "—"
            date = e.get("indexed_at") or "—"
            title = _cell((e.get("title") or "")[:80])
            url = e["url"]
            rel = _cell(e["rel_path"])
            lines.append(
                f"| {i} | [{title}]({url}) <br><code>{url}</code> | <code>{rel}</code> | {_cell(topic)} | {e['chunks']} | {_cell(date)} |"
            )
    else:
        lines.append("| — | — | — | — | — | — |")
    lines.append("")
    lines.append("## 2. Local-only indexed sources")
    lines.append("")
    lines.append(
        "Files successfully indexed in kb.sqlite that have no source_url "
        "(PDF/MD without a web source)."
    )
    lines.append("")
    lines.append("| # | src/ path | Topic | Chunks | Note |")
    lines.append("|---|-----------|--------------|----------------|----------------|")
    if local_entries:
        for i, e in enumerate(local_entries, 1):
            topic = " / ".join(x for x in [e.get("topic"), e.get("subtopic")] if x) or "—"
            note = _cell((e.get("title") or "—")[:100])
            rel = _cell(e["rel_path"])
            lines.append(f"| {i} | <code>{rel}</code> | {_cell(topic)} | {e['chunks']} | {note} |")
    else:
        lines.append("| — | — | — | — | — |")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(
        "*Auto-update: add_from_manifest.py calls this script after successful indexing. "
        "Manual run: python3 scripts/sync_indexed_links.py.*"
    )
    lines.append("")
    return "\n".join(lines)


def write_registry(kb_root: Path) -> dict:
    url_entries, local_entries, summary = collect_indexed(kb_root)
    md_path = kb_root / "INDEXED_LINKS.md"
    json_path = kb_root / "indexed_links.json"
    md_path.write_text(render_markdown(url_entries, local_entries, summary), encoding="utf-8")
    payload = {
        **summary,
        "urls_by_norm": {e["url"]: e for e in url_entries if e.get("url")},
        "url_entries": url_entries,
        "local_entries": local_entries,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"REGISTRY_SYNC_OK | urls={summary['urls']} | local_only={summary['local_only']} | "
        f"files={summary['indexed_files']} | chunks={summary['indexed_chunks']} | "
        f"md={md_path} | json={json_path}"
    )
    return summary


def load_url_index(kb_root: Path) -> dict[str, dict]:
    json_path = kb_root / "indexed_links.json"
    if json_path.exists():
        data = json.loads(json_path.read_text(encoding="utf-8"))
        by = data.get("urls_by_norm") or {}
        if by:
            return by
    url_entries, _, _ = collect_indexed(kb_root)
    return {e["url"]: e for e in url_entries if e.get("url")}


def read_urls_from_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    urls: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("http://") or s.startswith("https://"):
            urls.append(s.split()[0].strip(","))
            continue
        try:
            val = json.loads(s)
            if isinstance(val, str):
                urls.append(val)
        except Exception:
            pass
    if not urls:
        try:
            data = json.loads(text)
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, str):
                        urls.append(item)
                    elif isinstance(item, dict) and item.get("url"):
                        urls.append(str(item["url"]))
        except Exception:
            pass
    return urls


def check_urls(kb_root: Path, candidates: list[str]) -> int:
    index = load_url_index(kb_root)
    already: list[tuple[str, dict]] = []
    fresh: list[str] = []
    invalid: list[str] = []
    for raw in candidates:
        norm = normalize_url(raw)
        if not norm:
            invalid.append(raw)
            continue
        hit = index.get(norm)
        if hit is None:
            parts = urlsplit(norm)
            no_q = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            hit = index.get(no_q)
        if hit:
            already.append((raw, hit))
        else:
            fresh.append(raw)
    print(
        f"CHECK_TOTAL={len(candidates)} ALREADY={len(already)} "
        f"NEW={len(fresh)} INVALID={len(invalid)}"
    )
    if already:
        print("\nALREADY_INDEXED:")
        for raw, hit in already:
            print(
                f"  - {raw}\n"
                f"      norm={hit.get('url')}\n"
                f"      src={hit.get('rel_path')}\n"
                f"      chunks={hit.get('chunks')}\n"
                f"      title={hit.get('title')}"
            )
    if fresh:
        print("\nNEW_URLS:")
        for u in fresh:
            print(f"  - {u}")
    if invalid:
        print("\nINVALID:")
        for u in invalid:
            print(f"  - {u}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync or check kb indexed links registry"
    )
    parser.add_argument(
        "--kb-root", default=str(DEFAULT_KB_ROOT), help="kb root"
    )
    parser.add_argument(
        "--check",
        nargs="*",
        default=None,
        metavar="URL",
        help="Candidate URL(s) to compare against the registry",
    )
    parser.add_argument(
        "--check-file",
        default=None,
        help="File with candidate URLs (one per line, or JSON list)",
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Rebuild INDEXED_LINKS.md + indexed_links.json (default when no --check)",
    )
    args = parser.parse_args(argv)
    kb_root = Path(args.kb_root)
    do_check = args.check is not None or args.check_file
    if do_check:
        candidates: list[str] = list(args.check or [])
        if args.check_file:
            candidates.extend(read_urls_from_file(Path(args.check_file)))
        if not candidates:
            print("CHECK_ERROR: no URLs provided", file=sys.stderr)
            return 2
        return check_urls(kb_root, candidates)
    write_registry(kb_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
