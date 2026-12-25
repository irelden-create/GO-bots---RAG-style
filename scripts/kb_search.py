#!/usr/bin/env python3
"""Universal metadata-filtered KB search CLI (BM25/FTS5 with optional Snowball stemming)."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kb_build_index import DEFAULT_KB_ROOT, stem_text


def search_kb(
    query: str,
    kb_root: Path = DEFAULT_KB_ROOT,
    top_k: int = 5,
    topic: str | None = None,
    doc_type: str | None = None,
    meta_only: bool = False,
) -> list[dict]:
    db_path = kb_root / "index" / "kb.sqlite"
    if not db_path.exists():
        raise FileNotFoundError(f"KB index not found: {db_path}. Run scripts/kb_build_index.py first.")

    stemmed_q = stem_text(query).strip()
    if not stemmed_q:
        return []
    fts_expr = " OR ".join(f'"{tok}"' for tok in stemmed_q.split() if tok)

    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    where = ["fts MATCH ?"]
    params: list[object] = [fts_expr]
    if topic:
        where.append("LOWER(c.topic) = LOWER(?)")
        params.append(topic)
    if doc_type:
        where.append("LOWER(c.doc_type) = LOWER(?)")
        params.append(doc_type)
    params.append(top_k)

    sql = f"""
        SELECT c.id, c.rel_path, c.title, c.section, c.topic, c.doc_type, c.source_url, c.text,
               bm25(fts) AS rank_score
        FROM fts
        JOIN chunks c ON c.id = fts.rowid
        WHERE {' AND '.join(where)}
        ORDER BY rank_score ASC
        LIMIT ?
    """
    rows = conn.execute(sql, params).fetchall()
    conn.close()

    out: list[dict] = []
    for r in rows:
        item = {
            "id": r["id"],
            "rel_path": r["rel_path"],
            "title": r["title"],
            "section": r["section"],
            "topic": r["topic"],
            "doc_type": r["doc_type"],
            "source_url": r["source_url"],
            "score": round(-float(r["rank_score"]), 4),
            "preview": r["text"][:220].replace("\n", " "),
        }
        if not meta_only:
            item["text"] = r["text"]
        out.append(item)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Search universal metadata-filtered Markdown KB.")
    ap.add_argument("query", nargs="+", help="Search query")
    ap.add_argument("--kb-root", default=str(DEFAULT_KB_ROOT), help="KB root directory")
    ap.add_argument("-k", "--top-k", type=int, default=5, help="Max results")
    ap.add_argument("--topic", default=None, help="Filter by topic")
    ap.add_argument("--doc-type", default=None, help="Filter by doc_type")
    ap.add_argument("--meta-only", action="store_true", help="Compact metadata + preview only")
    ap.add_argument("--json", action="store_true", help="Output JSON")
    args = ap.parse_args()

    hits = search_kb(
        " ".join(args.query),
        kb_root=Path(args.kb_root).expanduser().resolve(),
        top_k=args.top_k,
        topic=args.topic,
        doc_type=args.doc_type,
        meta_only=args.meta_only,
    )
    if args.json:
        print(json.dumps(hits, ensure_ascii=False, indent=2))
        return 0
    if not hits:
        print("No hits found.")
        return 0
    for i, h in enumerate(hits, 1):
        print(f"[{i}] {h['title']} :: {h['section']} (topic={h['topic']}, type={h['doc_type']}, score={h['score']})")
        print(f"    file: src/{h['rel_path']}" + (f" | url: {h['source_url']}" if h["source_url"] else ""))
        print(f"    {h['preview'] if args.meta_only else h['text'][:600]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
