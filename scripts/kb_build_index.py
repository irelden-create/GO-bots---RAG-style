#!/usr/bin/env python3
"""Universal metadata-filtered Markdown KB indexer (SQLite FTS5 + optional Snowball/vector).

Builds <kb_root>/index/kb.sqlite atomically (writes to kb.sqlite.new, runs PRAGMA integrity_check,
then swaps). Reads YAML frontmatter from Markdown files under <kb_root>/src/.
Runs with Python 3.10+ standard library only (BM25/FTS5); uses snowballstemmer if installed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KB_ROOT = REPO_ROOT / "kb"

try:
    import snowballstemmer  # type: ignore
    _RU_STEM = snowballstemmer.stemmer("russian")
    _EN_STEM = snowballstemmer.stemmer("english")
except Exception:
    _RU_STEM = None
    _EN_STEM = None

_TOK_RE = re.compile(r"[A-Za-z\u0410-\u042f\u0430-\u044f\u0401\u04510-9]+")


def stem_text(text: str) -> str:
    tokens = _TOK_RE.findall(text.lower())
    if not _RU_STEM or not _EN_STEM:
        return " ".join(tokens)
    out: list[str] = []
    for w in tokens:
        if any("\u0400" <= ch <= "\u04ff" for ch in w):
            out.append(_RU_STEM.stemWord(w))
        else:
            out.append(_EN_STEM.stemWord(w))
    return " ".join(out)


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?", text, re.S)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, text[m.end():]


def chunk_markdown(body: str, max_chars: int = 1600, overlap: int = 200) -> list[tuple[str, str]]:
    """Split Markdown by headings while keeping each chunk bounded."""
    sections: list[tuple[str, list[str]]] = []
    heading = "Document"
    buf: list[str] = []
    for line in body.splitlines():
        if re.match(r"^#{1,4}\s+", line):
            if buf:
                sections.append((heading, buf))
            heading = re.sub(r"^#{1,4}\s+", "", line).strip()
            buf = [line]
        else:
            buf.append(line)
    if buf:
        sections.append((heading, buf))

    chunks: list[tuple[str, str]] = []
    for sec_title, lines in sections:
        sec_text = "\n".join(lines).strip()
        if not sec_text:
            continue
        if len(sec_text) <= max_chars:
            chunks.append((sec_title, sec_text))
            continue
        start = 0
        while start < len(sec_text):
            end = min(len(sec_text), start + max_chars)
            part = sec_text[start:end].strip()
            if part:
                chunks.append((sec_title, part))
            if end >= len(sec_text):
                break
            start = max(end - overlap, start + 1)
    return chunks


def build_kb_index(kb_root: Path, max_chars: int = 1600) -> dict[str, int]:
    src_dir = kb_root / "src"
    idx_dir = kb_root / "index"
    idx_dir.mkdir(parents=True, exist_ok=True)
    db_path = idx_dir / "kb.sqlite"
    tmp_path = idx_dir / "kb.sqlite.new"
    if tmp_path.exists():
        tmp_path.unlink()

    conn = sqlite3.connect(str(tmp_path), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.executescript(
        """
        CREATE TABLE chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rel_path TEXT NOT NULL,
            title TEXT NOT NULL,
            section TEXT NOT NULL,
            topic TEXT NOT NULL,
            doc_type TEXT NOT NULL,
            source_url TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            text TEXT NOT NULL
        );
        CREATE INDEX idx_chunks_topic ON chunks(topic);
        CREATE INDEX idx_chunks_doc_type ON chunks(doc_type);
        CREATE INDEX idx_chunks_rel_path ON chunks(rel_path);
        CREATE VIRTUAL TABLE fts USING fts5(
            stemmed_text,
            content='',
            tokenize='unicode61'
        );
        """
    )

    md_files = sorted(src_dir.rglob("*.md")) if src_dir.exists() else []
    file_count = 0
    chunk_count = 0

    for md in md_files:
        raw = md.read_text(encoding="utf-8", errors="replace")
        meta, body = parse_frontmatter(raw)
        rel_path = str(md.relative_to(src_dir))
        title = meta.get("title") or md.stem
        topic = meta.get("topic") or (md.parent.name if md.parent != src_dir else "general")
        doc_type = meta.get("doc_type") or meta.get("type") or "guide"
        source_url = meta.get("source_url") or meta.get("url") or ""
        sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()

        pieces = chunk_markdown(body, max_chars=max_chars)
        if not pieces:
            continue
        file_count += 1
        for sec, chunk_txt in pieces:
            cur = conn.execute(
                """
                INSERT INTO chunks (rel_path, title, section, topic, doc_type, source_url, sha256, text)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (rel_path, title, sec, topic, doc_type, source_url, sha, chunk_txt),
            )
            row_id = cur.lastrowid
            stemmed = stem_text(f"{title} {sec} {chunk_txt}")
            conn.execute("INSERT INTO fts(rowid, stemmed_text) VALUES (?, ?)", (row_id, stemmed))
            chunk_count += 1

    conn.commit()
    ok = conn.execute("PRAGMA integrity_check;").fetchone()
    conn.close()
    if not ok or ok[0] != "ok":
        raise RuntimeError(f"KB SQLite integrity check failed: {ok}")

    os.replace(tmp_path, db_path)
    return {"files": file_count, "chunks": chunk_count}


def main() -> int:
    ap = argparse.ArgumentParser(description="Build universal metadata-filtered Markdown KB index.")
    ap.add_argument("--kb-root", default=str(DEFAULT_KB_ROOT), help="KB root containing src/ and index/")
    ap.add_argument("--max-chars", type=int, default=1600, help="Max characters per chunk")
    args = ap.parse_args()
    stats = build_kb_index(Path(args.kb_root).expanduser().resolve(), max_chars=args.max_chars)
    print(json.dumps({"status": "ok", "kb_root": str(args.kb_root), **stats}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
