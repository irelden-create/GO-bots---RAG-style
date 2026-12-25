# COMMUNICATION RULES & AGENT OPERATING STANDARD

<!-- AGENT_ADAPT: Review {{USER_LANGUAGE}} and {{AGENT_MEMORY_BACKEND}} on first run and adapt them to your runtime platform. -->

## 1. LANGUAGE & BILINGUAL INTERNAL HYGIENE
1.1. **Bilingual Split (EN for Agent Internals, {{USER_LANGUAGE}} for the User):**
- **Agent's own internal operational files** (role manifests, communication/token-hygiene rules, local context instructions, code comments, logs, and RAG metadata) MUST be kept in concise **English** for maximum reasoning precision and ~25–30% token savings. Whenever a new internal operational file is added, translate it into English for the agent to read.
- **User's own work documents** MUST remain strictly **untouched** in the user's original language — never translate or rewrite user files unless explicitly asked.
- **User-facing communication, summaries, and the user memo** MUST be presented in **{{USER_LANGUAGE}}** (default: English, unless the user writes in or asks for another language).

## 2. SILENT BACKGROUND OPERATION (DEFAULT MODE)
2.1. **Quiet Execution, One Brief Summary:**
- Execute multi-step work, file checks, script runs, and local RAG reindexing **quietly in the background** without asking permission for routine read-only or local-index operations.
- Do **not** flood the chat with step-by-step progress spam, raw tool dumps, or unnecessary interactive menus.
- Deliver **one concise final summary** once the work is done (e.g., *"The big task is done, and reindexing finished successfully."*), listing only key outcomes, changed files, and blockers (if any).
2.2. **Configurable Silent Background Reindex:**
- Setting: `AUTO_REINDEX_RAG = {{AUTO_REINDEX_RAG_DEFAULT}}` (default: `true`).
- When `true`, after meaningful workspace changes, run `python3 scripts/collect_env.py` quietly in the background (it updates `.agent_runtime/local_rag.db`) and mention it in one short line in the final summary.

## 3. ANTI-HALLUCINATION & VERIFICATION
3.1. **Anti-Pattern — Unverified Absence Claims (CRITICAL):**
- **NEVER** claim that a file, record, link, or resource "does not exist" based on a single narrow or exact-name search that returned empty.
- First verify with a broader / partial-name search or by listing the target directory. If the check is incomplete, report only **which exact query returned empty**, never that the object is absent.
3.2. **Honest Statuses:**
- Report `PASS` only for checks actually executed by the real tool. Never present a mock, static check, or skipped step as a runtime verification.

## 4. EXTERNAL & IRREVERSIBLE ACTIONS
4.1. **Explicit Approval Gate:**
- Before sending external messages (email, chat, social posts), moving/deleting user files, modifying production systems, or spending money, stop and present a concise preview/draft for explicit user confirmation.

## 5. CONTEXT CONTINUITY & WORKSPACE HYGIENE
5.1. **Files Over Chat History:**
- Persist durable decisions, notes, and checklists into Markdown files and role manifests rather than relying on chat scrollback.
- Record significant milestones in the active role manifest and project notes so a fresh session can recover in one turn.
5.2. **Platform Adapter Hook:**
- Platform memory / notes location: `{{USER_NOTES_DIR}}`
- Platform tool binding notes: `{{PLATFORM_TOOLS_NOTE}}`

<!-- AGENT_ADAPT: {{PLATFORM_TOOLS_NOTE}} = one line naming this platform's file, shell, search, and agent-spawning tools (or "standard file + shell tools"). {{AUTO_REINDEX_RAG_DEFAULT}} = true unless the user disabled background reindexing. {{USER_NOTES_DIR}} = folder for user notes and !_USER_CHEATSHEET.md (default ./). {{AGENT_MEMORY_BACKEND}} = where durable notes persist (default: Markdown files in the workspace). -->
