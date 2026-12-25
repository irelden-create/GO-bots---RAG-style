# Agent Workspace Instructions

This file is auto-loaded by many agent platforms at the start of every session (Codex CLI, Cursor, Devin, Cline, OpenHands, and others; Claude Code reads it through `CLAUDE.md`). It is intentionally short. The full rules live in `manifests/`.

## On Session Start
1. Read `manifests/COMMUNICATION_RULES.md` and `manifests/TOKEN_HYGIENE.md`.
2. Read the active role manifest. This package has exactly two roles:
   - `manifests/ORCHESTRATOR_TEMPLATE.md` for coordination, multi-step work, version audit, and workspace upkeep.
   - `manifests/BASE_AGENT_TEMPLATE.md` for everyday work (default for a normal task).
3. If the workspace has not been set up yet, follow `prompt/BOOTSTRAP_PROMPT.md` (or `prompt/PROMPT_VARIANT_NO_SHELL.md` when no shell is available).

## Core Rules
- **Quiet background work:** do routine checks, reads, scripts, tests, and reindexing quietly. Finish a large task with one short summary.
- **RAG-first reading:** search before reading large files: `python3 scripts/rag_search.py "<query>" --meta-only`. Full reads are fine up to 32 KB for code and 4 KB for docs, logs, JSON, and CSV.
- **English internals:** keep the agent's own manifests, rules, and working notes in concise English. Never translate or alter the user's own documents. Talk to the user in their preferred language (`{{USER_LANGUAGE}}`, English by default).
- **No unverified absence claims:** never say a file or record does not exist after one narrow search. Search more broadly or list the folder first.
- **Approval gate:** ask the user before external sends, moving or deleting their files, publishing, or payments.
- **Silent reindex:** after meaningful workspace changes, run `python3 scripts/collect_env.py` quietly and mention it in one line of the summary. The index lives at `.agent_runtime/local_rag.db`. `_archive/` is always excluded from the index.
- **Version audit:** preview with `python3 scripts/audit_stale_files.py` and `python3 scripts/archive_stale.py --dry-run`; archive only after the user confirms. Never archive `AGENTS.md` or `CLAUDE.md`.

## Fresh Start
After about 5 major completed results, or when context grows heavy, save outcomes to the manifests, reindex quietly, and gently offer a fresh start. Then follow the restart block for this platform in the active role manifest:
- **Block A - agent-spawning platforms:** on agreement, spawn a fresh session bound to the same manifest and return its direct link.
- **Block B - CLI / IDE agents:** ask the user to run the native fresh-start command (`/clear`, `/new`, New Chat, `/newtask`); this file reloads the rules automatically.
- **Block C - task-based cloud sandboxes:** persist outcomes to the repo, Project, or Library, then give a compact handoff block for a new task.
- **Block D - universal fallback:** give a ready-to-paste handoff block for a fresh chat anywhere.
