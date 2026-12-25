#!/usr/bin/env python3
"""Batch import of URLs and documents (PDF/DOCX/DOC/XLSX/PNG/JPG/WEBP/MD/TXT/HTML) into hybrid local_rag.db,
or clean Markdown export into kb/src/ via --kb-export."""

import sys
from pathlib import Path as _Path


def _bootstrap_go_venv():
    venv_root = _Path(__file__).resolve().parents[1] / ".venv"
    if not venv_root.exists():
        return
    for site in (venv_root / "lib").glob("python*/site-packages"):
        site_s = str(site)
        if site_s not in sys.path:
            sys.path.insert(0, site_s)


_bootstrap_go_venv()

import argparse
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_env import get_embedder, encode_texts, chunk_text, ensure_rag_schema
from extract_web import fetch_and_clean_url
from extract_docs import DOC_EXTS, PDF_MODES, PDF_TABLES_MODES, extract_document
from http_fetch import atomic_write_json


def _load_indexed_urls(kb_root: str | None) -> dict[str, dict]:
    if not kb_root:
        return {}
    p = Path(kb_root).expanduser() / "indexed_links.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        by = data.get("urls_by_norm")
        return by if isinstance(by, dict) else {}
    except Exception:
        return {}


def _check_url_indexed(url: str, url_index: dict[str, dict]) -> dict | None:
    if not url_index:
        return None
    try:
        from sync_indexed_links import normalize_url
        norm = normalize_url(url)
    except Exception:
        norm = url.strip().rstrip("/")
    if not norm:
        return None
    hit = url_index.get(norm)
    if hit is None:
        parts = urlsplit(norm)
        no_q = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        hit = url_index.get(no_q)
    return hit


def _strip_page_error_blocks(text: str) -> str:
    """Remove any '## PAGE_ERROR:' sections so crawl errors are never indexed."""
    if "## PAGE_ERROR:" not in text:
        return text
    parts = re.split(r"\n\n---\n\n", text)
    kept = [p for p in parts if not p.lstrip().startswith("## PAGE_ERROR:")]
    return "\n\n---\n\n".join(kept).strip()


MISSING_TARGETS: list[str] = []


def collect_targets(inputs: list[str], list_file: str | None) -> list[str]:
    raw_items = list(inputs)
    MISSING_TARGETS.clear()
    if list_file:
        lf = Path(list_file).expanduser()
        if not lf.exists():
            print(f"[WARN] Not found: {list_file}")
            MISSING_TARGETS.append(str(list_file))
        if lf.exists():
            for line in lf.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if s and not s.startswith("#"):
                    raw_items.append(s)
    targets = []
    for item in raw_items:
        if item.startswith(("http://", "https://")):
            targets.append(item)
            continue
        p = Path(item).expanduser()
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if not f.is_file() or f.suffix.lower() not in DOC_EXTS:
                    continue
                if any(part == "_archive" or part.startswith("_archive") for part in f.parts):
                    continue
                targets.append(str(f.resolve()))
        elif p.exists():
            if any(part == "_archive" or part.startswith("_archive") for part in p.resolve().parts):
                print(f"[SKIP_ARCHIVED] {item}")
                continue
            targets.append(str(p.resolve()))
        else:
            print(f"[WARN] Not found: {item}")
            MISSING_TARGETS.append(item)
    return list(dict.fromkeys(targets))


def batch_ingest(
    targets: list[str],
    db_path: str = "./.agent_runtime/local_rag.db",
    state_file: str = "./.agent_runtime/rag_state.json",
    force: bool = False,
    overrides_file: str | None = None,
    crawl_depth: int = 0,
    max_pages: int = 20,
    github_mode: str = "docs",
    github_max_files: int = 60,
    pdf_mode: str = "layout",
    pdf_tables: str = "auto",
    ocr_lang: str | None = None,
    kb_root: str | None = None,
):
    if not targets:
        print("INGEST_EMPTY: No valid URLs or documents provided.")
        return 1 if MISSING_TARGETS else 0
    state_p = Path(state_file)
    state = json.loads(state_p.read_text(encoding="utf-8")) if state_p.exists() else {}
    url_index = {} if force else _load_indexed_urls(kb_root)
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    Path(state_file).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15.0)
    ensure_rag_schema(conn)
    pending_rows = []
    ok_count = 0
    skip_count = 0
    err_count = 0
    for target in targets:
        try:
            if target.startswith(("http://", "https://")):
                if not force:
                    hit = _check_url_indexed(target, url_index)
                    if hit:
                        print(f"[SKIP_ALREADY_INDEXED] {target} (kb={hit.get('rel_path')}, chunks={hit.get('chunks')})")
                        skip_count += 1
                        continue
                    if target in state:
                        print(f"[SKIP_IN_STATE] {target} (use --force to re-fetch)")
                        skip_count += 1
                        continue
                doc = fetch_and_clean_url(
                    target,
                    overrides_file=overrides_file,
                    crawl_depth=crawl_depth,
                    max_pages=max_pages,
                    github_mode=github_mode,
                    github_max_files=github_max_files,
                    pdf_mode=pdf_mode,
                    pdf_tables=pdf_tables,
                )
                src_key = doc.get("source") or target
                cleaned = _strip_page_error_blocks(doc["content"]).strip()
                content_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
            else:
                p = Path(target)
                src_key = str(p)
                content_hash = hashlib.sha256(p.read_bytes()).hexdigest()
                if not force and state.get(src_key) == content_hash:
                    skip_count += 1
                    continue
                doc = extract_document(
                    str(p),
                    pdf_mode=pdf_mode,
                    pdf_tables=pdf_tables,
                    ocr_lang=ocr_lang,
                )
                cleaned = doc["content"].strip()
            if not force and state.get(src_key) == content_hash:
                skip_count += 1
                continue
            if len(cleaned) < 40:
                print(f"[SKIP_SHORT] {src_key}")
                skip_count += 1
                continue
            conn.execute("DELETE FROM rag_docs WHERE source = ?", (src_key,))
            for idx, ch in enumerate(chunk_text(cleaned)):
                pending_rows.append((src_key, idx, doc["type"], ch))
            state[src_key] = content_hash
            ok_count += 1
        except Exception as e:
            err_count += 1
            print(f"[ERR] {target}: {e}")
    backend = get_embedder() if pending_rows else (None, None)
    if pending_rows:
        embeddings = encode_texts(backend, [r[3] for r in pending_rows])
        conn.executemany(
            "INSERT INTO rag_docs (source, chunk_idx, type, status, content, embedding) VALUES (?, ?, ?, 'active', ?, ?)",
            [(r[0], r[1], r[2], r[3], emb) for r, emb in zip(pending_rows, embeddings)],
        )
    conn.commit()
    conn.close()
    atomic_write_json(state_p, state)
    mode_label = f"HYBRID({backend[0]})" if backend[0] else ("UNCHANGED" if not pending_rows else "FTS5_ONLY")
    print(f"INGEST_DONE | MODE={mode_label} | IMPORTED={ok_count} | SKIPPED={skip_count} | ERRORS={err_count} | CHUNKS_ADDED={len(pending_rows)}")
    return 1 if (err_count > 0 or MISSING_TARGETS) else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Batch import of URLs and documents (PDF/DOCX/DOC/XLSX/PNG/JPG/WEBP/MD/TXT/HTML) into hybrid local_rag.db or kb/src/."
    )
    parser.add_argument("targets", nargs="*", help="URLs, paths to documents, or directories with documents")
    parser.add_argument("--list-file", default=None, help="Text file with a list of URLs and paths (one per line)")
    parser.add_argument("--force", action="store_true", help="Force re-indexing/overwrite, ignoring SHA-256 cache and indexed_links.json")
    parser.add_argument("--db", default="./.agent_runtime/local_rag.db", help="Path to SQLite RAG DB")
    parser.add_argument("--state", default="./.agent_runtime/rag_state.json", help="Path to state hashes file")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON file with DOMAIN_OVERRIDES for web URLs")
    # PDF / OCR options passed through to extract_docs.py
    parser.add_argument("--pdf-mode", default="layout", choices=PDF_MODES, help="PDF extraction mode: layout (default), tables, fast")
    parser.add_argument("--pdf-tables", default="auto", choices=PDF_TABLES_MODES, help="pdfplumber tables: auto (default), force, off")
    parser.add_argument("--ocr-lang", default=None, help="Tesseract OCR language(s), e.g. rus+eng")
    # Local KB export options
    parser.add_argument("--kb-export", action="store_true", help="Export cleaned Markdown with YAML frontmatter into kb/src/ instead of local_rag.db")
    parser.add_argument("--kb-root", default=str(Path(__file__).resolve().parent.parent / "kb"), help="Local KB root directory (for --kb-export and indexed_links.json pre-check)")
    parser.add_argument("--personal-ref", action="store_true", help="Route as personal reference (personal ref) with --kb-export")
    parser.add_argument("--method", action="store_true", help="Route as methodical standard (methods/) with --kb-export")
    parser.add_argument("--crawl-depth", type=int, default=0, help="Same-domain crawl depth for web URLs (default 0)")
    parser.add_argument("--max-pages", type=int, default=20, help="Max pages when crawling web URLs (default 20)")
    parser.add_argument("--github-mode", default="docs", choices=("docs", "docs+specs", "code", "all"), help="GitHub URL file mode (default: docs)")
    parser.add_argument("--github-max-files", type=int, default=60, help="GitHub URL max files (default: 60)")
    parser.add_argument("--topic", default=None, help="Target topic for --kb-export (e.g. product, engineering, ai_agents, research)")
    parser.add_argument("--subtopic", default=None, help="Subtopic for --kb-export (e.g. 01_ideas..04_plans)")
    parser.add_argument("--category", default=None, help="Category for the product environment (with --kb-export)")
    parser.add_argument("--project", default="general", help="Project label for YAML frontmatter (with --kb-export)")
    parser.add_argument("--note", default="", help="Optional note for YAML frontmatter (with --kb-export)")
    parser.add_argument("--dry-run", action="store_true", help="Preview --kb-export routing without writing files")
    args = parser.parse_args()
    items = collect_targets(args.targets, args.list_file)
    if args.kb_export:
        from kb_pilot_bridge import export_targets

        export_targets(
            targets=items,
            kb_root=args.kb_root,
            personal_ref=args.personal_ref,
            method=args.method,
            topic=args.topic,
            subtopic=args.subtopic,
            category=args.category,
            project=args.project,
            note=args.note,
            overrides_file=args.overrides_json,
            crawl_depth=args.crawl_depth,
            max_pages=args.max_pages,
            github_mode=args.github_mode,
            github_max_files=args.github_max_files,
            pdf_mode=args.pdf_mode,
            pdf_tables=args.pdf_tables,
            ocr_lang=args.ocr_lang,
            dry_run=args.dry_run,
            force=args.force,
        )
        sys.exit(1 if MISSING_TARGETS else 0)
    else:
        sys.exit(batch_ingest(
            items,
            db_path=args.db,
            state_file=args.state,
            force=args.force,
            overrides_file=args.overrides_json,
            crawl_depth=args.crawl_depth,
            max_pages=args.max_pages,
            github_mode=args.github_mode,
            github_max_files=args.github_max_files,
            pdf_mode=args.pdf_mode,
            pdf_tables=args.pdf_tables,
            ocr_lang=args.ocr_lang,
            kb_root=args.kb_root,
        ))
