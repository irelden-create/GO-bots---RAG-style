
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
import re
import sqlite3
def has_stored_embeddings(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM rag_docs WHERE status != 'archived' AND embedding IS NOT NULL AND length(embedding) > 0 LIMIT 1"
    ).fetchone()
    return row is not None
def get_query_vector(query: str):
    model_name = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    try:
        import numpy as np
        try:
            from fastembed import TextEmbedding
            try:
                model = TextEmbedding(model_name=model_name, local_files_only=True)
            except Exception:
                model = TextEmbedding(model_name=model_name)
            vec = np.asarray(next(model.embed([query])), dtype=np.float32)
        except Exception:
            from sentence_transformers import SentenceTransformer
            try:
                model = SentenceTransformer(model_name, local_files_only=True)
            except Exception:
                model = SentenceTransformer(model_name)
            vec = np.asarray(model.encode([query], normalize_embeddings=True)[0], dtype=np.float32)
        norm = np.linalg.norm(vec)
        return (vec / norm) if norm > 0 else vec
    except Exception:
        return None
def safe_fts_query(raw_query: str) -> str:
    tokens = re.findall(r"\w+", raw_query, flags=re.UNICODE)
    parts = [f'"{t}"*' if len(t) >= 4 else f'"{t}"' for t in tokens]
    return " OR ".join(parts) if parts else ""
def hybrid_search(query: str, top_k: int = 5, doc_type: str | None = None, meta_only: bool = False, db_path: str = "./.agent_runtime/local_rag.db", rrf_k: int = 60) -> str:
    conn = sqlite3.connect(db_path, timeout=15.0)
    candidate_limit = max(top_k * 4, 20)
    fts_ranks = {}
    fts_q = safe_fts_query(query)
    if fts_q:
        sql = "SELECT rowid FROM rag_fts WHERE rag_fts MATCH ? AND status != 'archived'"
        params = [fts_q]
        if doc_type:
            sql += " AND type = ?"
            params.append(doc_type)
        sql += " ORDER BY rank LIMIT ?"
        params.append(candidate_limit)
        try:
            for rank_idx, (doc_id,) in enumerate(conn.execute(sql, params).fetchall(), start=1):
                fts_ranks[doc_id] = rank_idx
        except sqlite3.OperationalError:
            pass
    vec_ranks = {}
    if has_stored_embeddings(conn):
        q_vec = get_query_vector(query)
        if q_vec is not None:
            import numpy as np
            sql_v = "SELECT id, embedding FROM rag_docs WHERE status != 'archived' AND embedding IS NOT NULL AND length(embedding) > 0"
            params_v = []
            if doc_type:
                sql_v += " AND type = ?"
                params_v.append(doc_type)
            rows_v = conn.execute(sql_v, params_v).fetchall()
            scored = []
            for doc_id, blob in rows_v:
                d_vec = np.frombuffer(blob, dtype=np.float32)
                if d_vec.shape == q_vec.shape:
                    scored.append((float(np.dot(q_vec, d_vec)), doc_id))
            scored.sort(key=lambda x: x[0], reverse=True)
            for rank_idx, (_, doc_id) in enumerate(scored[:candidate_limit], start=1):
                vec_ranks[doc_id] = rank_idx
    all_ids = set(fts_ranks.keys()) | set(vec_ranks.keys())
    if not all_ids:
        conn.close()
        return "RAG_EMPTY: No relevant fragments found."
    rrf_scores = []
    for doc_id in all_ids:
        score = 0.0
        if doc_id in fts_ranks:
            score += 1.0 / (rrf_k + fts_ranks[doc_id])
        if doc_id in vec_ranks:
            score += 1.0 / (rrf_k + vec_ranks[doc_id])
        rrf_scores.append((score, doc_id))
    rrf_scores.sort(key=lambda x: x[0], reverse=True)
    mode_tag = "HYBRID(BM25+VEC)" if vec_ranks else "BM25_FALLBACK"
    out_blocks = [f"MODE: {mode_tag} | HITS: {min(len(rrf_scores), top_k)}"]
    for score, doc_id in rrf_scores[:top_k]:
        row = conn.execute("SELECT source, chunk_idx, type, content FROM rag_docs WHERE id = ?", (doc_id,)).fetchone()
        if not row:
            continue
        source, chunk_idx, ctype, content = row
        src_info = f"bm25:#{fts_ranks.get(doc_id, '-')}, vec:#{vec_ranks.get(doc_id, '-')}"
        if meta_only:
            preview = content[:110].replace("\n", " ") + "..."
            out_blocks.append(f"- [{score:.4f}] {source}#chunk{chunk_idx} ({ctype}) [{src_info}] :: {preview}")
        else:
            snippet = content if len(content) <= 750 else (content[:750] + "...")
            out_blocks.append(f"SOURCE: {source}#chunk{chunk_idx} ({ctype}) | RRF={score:.4f} ({src_info})\n{snippet}")
    conn.close()
    return "\n---\n".join(out_blocks)
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Hybrid RAG Search (SQLite FTS5 + Dense Vectors + RRF)")
    parser.add_argument("query", nargs="+", help="Search query")
    parser.add_argument("--top-k", type=int, default=5, help="Number of results (default: 5)")
    parser.add_argument("--type", dest="doc_type", default=None, help="Pre-filter by type: doc | env_config | code | web | pdf")
    parser.add_argument("--meta-only", action="store_true", help="Two-stage reading: return only paths, score, and preview")
    parser.add_argument("--db", default="./.agent_runtime/local_rag.db", help="Path to SQLite DB")
    args = parser.parse_args()
    print(hybrid_search(" ".join(args.query), top_k=args.top_k, doc_type=args.doc_type, meta_only=args.meta_only, db_path=args.db))
