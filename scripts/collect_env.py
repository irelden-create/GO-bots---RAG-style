import argparse
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path


def _bootstrap_local_venv():
    venv_root = Path(__file__).resolve().parents[1] / ".venv"
    if not venv_root.exists():
        return
    for site in (venv_root / "lib").glob("python*/site-packages"):
        site_s = str(site)
        if site_s not in sys.path:
            sys.path.insert(0, site_s)


_bootstrap_local_venv()

EXCLUDE_DIRS = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__",
    "_archive", ".agent_runtime", "kb",
    "chroma_db", "faiss_index", "qdrant_storage",
    "logs", "tmp", "temp", "data", "dist", "build", ".next", ".cache",
}
EXCLUDE_FILES = {
    "rag_state.json", "init_go_space.log", "stale_files_audit.md",
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Cargo.lock",
}
CODE_EXTS = {".py", ".sh", ".sql", ".js", ".ts", ".jsx", ".tsx", ".go", ".rs"}
CONFIG_EXTS = {".yaml", ".yml", ".json", ".toml"}
DOC_EXTS = {".md", ".txt", ".prompt", ".rst"}
TARGET_EXTS = CODE_EXTS | CONFIG_EXTS | DOC_EXTS
MAX_INDEX_FILE_BYTES = 1_000_000
MIN_CLEANED_CHARS = 40
DEFAULT_RUNTIME_DIR = Path(__file__).resolve().parent.parent / ".agent_runtime"


def get_embedder():
    model_name = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    try:
        from fastembed import TextEmbedding
        try:
            return ("fastembed", TextEmbedding(model_name=model_name, local_files_only=True))
        except Exception:
            return ("fastembed", TextEmbedding(model_name=model_name))
    except Exception:
        pass
    try:
        from sentence_transformers import SentenceTransformer
        try:
            return ("st", SentenceTransformer(model_name, local_files_only=True))
        except Exception:
            return ("st", SentenceTransformer(model_name))
    except Exception:
        return (None, None)


def encode_texts(backend_tuple, texts: list[str], batch_size: int = 64) -> list[bytes]:
    kind, model = backend_tuple
    if not kind or model is None:
        return [b"" for _ in texts]
    import numpy as np
    out: list[bytes] = []
    if not texts:
        return out
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i + batch_size]
        if kind == "fastembed":
            vecs = list(model.embed(batch))
        elif kind == "st":
            vecs = model.encode(batch, normalize_embeddings=True)
        else:
            out.extend(b"" for _ in batch)
            continue
        for v in vecs:
            arr = np.asarray(v, dtype=np.float32)
            norm = np.linalg.norm(arr)
            if norm > 0:
                arr = arr / norm
            out.append(arr.tobytes())
        if (i // batch_size) % 20 == 0:
            print(f"[EMBED] {min(i + batch_size, len(texts))}/{len(texts)}")
    return out


def chunk_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    lines = text.splitlines(keepends=True)
    chunks = []
    current = []
    current_len = 0
    for line in lines:
        if len(line) > max_chars:
            if current:
                chunks.append("".join(current).strip())
                current, current_len = [], 0
            for i in range(0, len(line), max_chars - overlap):
                chunks.append(line[i:i + max_chars].strip())
            continue
        if current_len + len(line) > max_chars and current:
            chunks.append("".join(current).strip())
            overlap_buf = []
            overlap_len = 0
            for prev_line in reversed(current):
                if overlap_len + len(prev_line) > overlap:
                    break
                overlap_buf.insert(0, prev_line)
                overlap_len += len(prev_line)
            current = overlap_buf
            current_len = overlap_len
        current.append(line)
        current_len += len(line)
    if current:
        tail = "".join(current).strip()
        if tail:
            chunks.append(tail)
    return chunks


def ensure_rag_schema(conn: sqlite3.Connection):
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS rag_docs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            chunk_idx INTEGER NOT NULL,
            type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            content TEXT NOT NULL,
            embedding BLOB
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_docs_source ON rag_docs(source)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_docs_status_type ON rag_docs(status, type)")
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS rag_fts USING fts5(
            source, type, status, content,
            content='rag_docs', content_rowid='id', tokenize='unicode61'
        )
    """)
    conn.executescript("""
        CREATE TRIGGER IF NOT EXISTS rag_docs_ai AFTER INSERT ON rag_docs BEGIN
            INSERT INTO rag_fts(rowid, source, type, status, content) VALUES (new.id, new.source, new.type, new.status, new.content);
        END;
        CREATE TRIGGER IF NOT EXISTS rag_docs_ad AFTER DELETE ON rag_docs BEGIN
            INSERT INTO rag_fts(rag_fts, rowid, source, type, status, content) VALUES ('delete', old.id, old.source, old.type, old.status, old.content);
        END;
        CREATE TRIGGER IF NOT EXISTS rag_docs_au AFTER UPDATE ON rag_docs BEGIN
            INSERT INTO rag_fts(rag_fts, rowid, source, type, status, content) VALUES ('delete', old.id, old.source, old.type, old.status, old.content);
            INSERT INTO rag_fts(rowid, source, type, status, content) VALUES (new.id, new.source, new.type, new.status, new.content);
        END;
    """)


def get_file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def clean_text(text: str, is_code: bool = False) -> str:
    if is_code:
        lines = [line.rstrip() for line in text.splitlines()]
        return "\n".join([l for l in lines if l.strip()])
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join([l for l in lines if l])


def detect_doc_type(suffix: str) -> str:
    s = suffix.lower()
    if s in CODE_EXTS:
        return "code"
    if s in CONFIG_EXTS:
        return "env_config"
    return "doc"


def read_text_smart(path: Path) -> str:
    """Decode a local file as UTF-8 (BOM tolerant), then cp1251, else UTF-8 with replacement."""
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1251")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


def is_excluded_source(src_key: str, root: Path) -> bool:
    """True if any directory component of the source is excluded from indexing (including _archive/)."""
    p = Path(src_key)
    full_p = p if p.is_absolute() else (root / p)
    try:
        parts = full_p.resolve().relative_to(root).parts
    except (ValueError, OSError):
        parts = full_p.parts
    for d in parts[:-1]:
        if d in EXCLUDE_DIRS or d.startswith("_archive") or d.endswith(".db"):
            return True
    return False


def prune_deleted_sources(conn: sqlite3.Connection, state: dict, root: Path) -> int:
    """Drop sources that were deleted, moved into _archive/, or live under an EXCLUDE_DIRS directory."""
    removed = 0
    keys = set(state.keys())
    keys.update(r[0] for r in conn.execute("SELECT DISTINCT source FROM rag_docs"))
    for src_key in sorted(keys):
        if src_key.startswith(("http://", "https://")):
            continue
        p = Path(src_key)
        full_p = p if p.is_absolute() else (root / p)
        if not full_p.exists() or is_excluded_source(src_key, root):
            conn.execute("DELETE FROM rag_docs WHERE source = ?", (src_key,))
            state.pop(src_key, None)
            removed += 1
    return removed


def write_state_atomic(state_p: Path, state: dict) -> None:
    tmp = state_p.with_name(f".{state_p.name}.tmp-{os.getpid()}")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, state_p)


def scan_and_index(root_dir: str = ".", db_path: str | None = None, state_file: str | None = None):
    db_path = db_path or str(DEFAULT_RUNTIME_DIR / "local_rag.db")
    state_file = state_file or str(DEFAULT_RUNTIME_DIR / "rag_state.json")
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    Path(state_file).parent.mkdir(parents=True, exist_ok=True)
    root = Path(root_dir).expanduser().resolve()
    state_p = Path(state_file)
    state = json.loads(state_p.read_text(encoding="utf-8")) if state_p.exists() else {}
    conn = sqlite3.connect(db_path, timeout=15.0)
    ensure_rag_schema(conn)
    pruned_count = prune_deleted_sources(conn, state, root)
    pruned_short = 0
    indexed_files = 0
    skipped_large = 0
    existing_dbs = []
    pending_rows = []
    for dirpath, dirnames, filenames in os.walk(root):
        current_path = Path(dirpath)
        for d in list(dirnames):
            if d in EXCLUDE_DIRS or d.startswith("_archive") or d.endswith(".db"):
                if d in {"chroma_db", "faiss_index", "qdrant_storage"} or d.endswith(".db"):
                    existing_dbs.append(str(current_path / d))
                dirnames.remove(d)
        for fname in filenames:
            fpath = current_path / fname
            if fpath.suffix.lower() in {".sqlite", ".sqlite3", ".db", ".faiss"}:
                if str(fpath) != str(Path(db_path).resolve()):
                    existing_dbs.append(str(fpath))
                continue
            if fpath.suffix.lower() not in TARGET_EXTS or fname in EXCLUDE_FILES or fname.endswith(".log"):
                continue
            try:
                fsize = fpath.stat().st_size
            except OSError:
                continue
            if fsize > MAX_INDEX_FILE_BYTES:
                skipped_large += 1
                print(f"[SKIP_LARGE >1MB] {fpath.name} ({fsize // 1024} KB)")
                continue
            fhash = get_file_hash(fpath)
            rel_source = str(fpath.relative_to(root)) if fpath.is_relative_to(root) else str(fpath)
            if state.get(rel_source) == fhash:
                continue
            try:
                is_code = fpath.suffix.lower() in CODE_EXTS
                raw_text = read_text_smart(fpath)
                cleaned = clean_text(raw_text, is_code=is_code)
                if len(cleaned) < MIN_CLEANED_CHARS:
                    cur = conn.execute("DELETE FROM rag_docs WHERE source = ?", (rel_source,))
                    if cur.rowcount and cur.rowcount > 0:
                        pruned_short += 1
                    state[rel_source] = fhash
                    continue
                ctype = detect_doc_type(fpath.suffix)
                conn.execute("DELETE FROM rag_docs WHERE source = ?", (rel_source,))
                for idx, ch in enumerate(chunk_text(cleaned)):
                    pending_rows.append((rel_source, idx, ctype, ch))
                state[rel_source] = fhash
                indexed_files += 1
            except Exception as e:
                print(f"[SKIP] {rel_source}: {e}")

    backend = get_embedder()
    if pending_rows:
        embeddings = encode_texts(backend, [r[3] for r in pending_rows])
        conn.executemany(
            "INSERT INTO rag_docs (source, chunk_idx, type, status, content, embedding) VALUES (?, ?, ?, 'active', ?, ?)",
            [(r[0], r[1], r[2], r[3], emb) for r, emb in zip(pending_rows, embeddings)],
        )
    conn.commit()
    conn.close()
    write_state_atomic(state_p, state)
    mode_label = f"HYBRID({backend[0]})" if backend and backend[0] else "FTS5_ONLY"
    print(
        f"RAG_MODE={mode_label} | INDEXED_FILES={indexed_files} | "
        f"PRUNED_GHOSTS={pruned_count} | PRUNED_SHORT={pruned_short} | "
        f"SKIPPED_LARGE={skipped_large} | CHUNKS_ADDED={len(pending_rows)} | "
        f"EXISTING_DBS={json.dumps(existing_dbs, ensure_ascii=False)}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Incremental local RAG indexer (FTS5/BM25 zero-dep + optional embeddings)")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent), help="Workspace root directory to index (default: package root, the parent of scripts/)")
    parser.add_argument("--db", default=None, help="Path to SQLite RAG DB")
    parser.add_argument("--state", default=None, help="Path to state hashes JSON")
    args = parser.parse_args()
    scan_and_index(root_dir=args.root, db_path=args.db, state_file=args.state)
