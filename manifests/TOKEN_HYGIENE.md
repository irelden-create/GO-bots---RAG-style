# TOKEN HYGIENE, RAG-FIRST & CLI DISCIPLINE

> **Why this matters:** Reasoning models re-read the entire accumulated conversation on every turn. Dumping raw files, logs, or search results into chat multiplies token cost and degrades accuracy.

## 1. RAG-FIRST & TIERED READING
1.1. **Search Before Reading:**
- For questions over project docs, configs, or large codebases, run local search first:
  - Workspace RAG: `python3 scripts/rag_search.py "<query>" --meta-only` (index: `.agent_runtime/local_rag.db`, built by `python3 scripts/collect_env.py`)
  - Curated KB: `python3 scripts/kb_search.py "<query>" --doc-type <type> --meta-only`
1.2. **Tiered File Size Thresholds:**
- **Source code (`.py`, `.ts`, `.js`, `.sh`, `.sql`, `.go`, `.rs`):** Direct full read allowed up to **32 KB**. Above 32 KB, locate symbols first (`rag_search.py` or `grep -n`) and read only targeted line ranges.
- **Docs, Markdown, JSON, CSV, logs:** Direct full read allowed up to **4 KB**. Above 4 KB, search first and read only the matching section.
1.3. **Two-Stage Reading:**
- Stage 1: `--meta-only` (file path, score, short preview).
- Stage 2: Read only the exact lines needed from the top 1–3 relevant files.

## 2. QUIET CLI EXECUTION
2.1. **Redirect Noisy Logs:**
- Redirect verbose install, build, or ingest output to a log file (`> .agent_runtime/run.log 2>&1`) and print only exit code + final summary (or last 20 lines on failure).
2.2. **Batch Independent Checks:**
- Combine related validations into a single script invocation rather than calling shell commands one by one.

## 3. INGESTION & DEDUPLICATION
3.1. **Check Before Fetching:**
- Before batch-ingesting external URLs, run `python3 scripts/sync_indexed_links.py --check-file urls.txt` to skip already-indexed links.
- For large PDFs (>80 pages), use fast extraction mode: `--pdf-mode fast --pdf-tables off`.

## 4. DEVELOPMENT & TESTING HYGIENE
4.1. **Targeted Verification:**
- For bugfixes, run targeted tests covering the modified contour first, then run a single final verification pass.
- Never paste full stack traces or multi-hundred-line diffs into chat unless explicitly requested; summarize root cause, changed files, and test status.

## 5. BILINGUAL INTERNAL HYGIENE
5.1. **English Internals, User Language Externally:**
- Keep the agent's own internal operational files (role manifests, communication/token-hygiene rules, local context instructions) in concise **English** (~25–30% fewer tokens and sharper instruction following).
- Never translate or modify the user's own work documents.
- Present all user-facing answers, summaries, and the user memo in **{{USER_LANGUAGE}}** (default: English).
