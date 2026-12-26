# Universal AI Agent Workspace Package: Your Own Knowledge Base and Token Savings

> **Language:** English | [Русский](README.ru.md)

Modern AI agents burn through token limits for every user by design: on every turn, the model re-reads the entire chat history, pulls documents wholesale, and drowns in noisy output. Once an agent gets file and terminal access, the problem only gets worse — giant files, verbose logs, and outdated copies flood the context window.

This package removes that overspend with zero installation or manual setup. Drop it next to your agent and give it a quick start — the agent sets up local RAG search, turns on token-saving rules, suggests a separate non-indexed space for older file versions (so they stay out of the index and don't spend context by default), and provides seamless session restarts once the chat grows.

In practice, this saves **25–30%** from internal rules and bilingual mode alone. On heavy tasks with large files and long conversations, savings can reach **70–90%** *(exact savings depend on your tasks and platform)*.

The package works with Grok Bot, Claude Code, Codex CLI, Cursor, Cline, OpenHands, Manus, Devin, ChatGPT Work, and ordinary web chats.

> **! Important:** the full package relies on terminal access. If your agent reports that it has no terminal, that is the only limitation — it automatically switches to the lightweight rules-only branch.

---

## How It Saves Limits

### Build your own database on any topic
You can build your own database inside your agent on any topic. Ready-to-use universal scripts for this are already included in the package.

Instead of relying on generic answers from memory, your agent works from your curated expertise without wasting tokens. Examples of domains you can pull into a local base:

- **Project and product management** grounded in MBA and PMBOK best practices.
- **Advanced vibe-coding** backed by BABOK standards, real market expertise, and market analysis.
- **Nutrition. Astrology. Tarot.** — yes, unexpected and custom knowledge systems index just as cleanly.
- **Law** and compliance, **accounting**, **finance**, and investment strategies.
- Plus **marketing & brand growth**, **data analytics & BI**, **design & UX**, **HR & recruiting**, **online course design**, **medical expertise**, **logistics & supply chains** — or any niche craft of your own.

How it works in 3 steps:
1. **Provide a source:** web links (docs, articles, GitHub repositories) or your own files (PDFs, Word and Excel documents, notes).
2. **The agent fetches and indexes everything locally** using Python 3.10+ standard library (no `pip install`) — before a batch download it checks links against the registry of already indexed ones and skips duplicates, then extracts text from the web, GitHub, PDF, and Office files and builds the local index.
3. **Work inside your own indexed base:** on real tasks, the agent no longer re-reads huge files wholesale or repeats web lookups — it checks short metadata first and pulls only the exact chunks it needs. That is where the biggest token savings come from.

> **Tip:** you can get a ready-made list of open links suitable for automated downloading and local indexing for free from **Gemini right in Google Search** (the free Google results / AI mode). Paste this prompt: "Give me a list of open, script-friendly links on [topic] — direct pages with text, docs, PDFs, or repositories without paywalls, logins, or captchas, suitable for automated fetching and RAG indexing." If Gemini ends by offering to add more materials or continue, say **yes** and keep going until the dialogue reaches a natural finish. Save the whole dialogue and hand it to your agent: ask it to pull out the link list for your knowledge base and to use Gemini's useful suggestions to improve how the base or your workflow is organized.

The local index lives in SQLite and uses full-text search: FTS5 with BM25 ranking. Embeddings, extended PDF/Office parsing, and image OCR are optional add-ons.

### Concept map: where navigation through the knowledge base begins
Putting files into an index is not enough. When there are many materials, both people and agents need an entry point: what the topic contains at all and where to start.

For this, a **concept map (mindmap) of the subject area** is built on top of the base. It is a verifiable map of concepts and their links, plus a materials catalog of "what lives where". The map is assembled without reading the whole library end to end: from the folder structure, index metadata, and a small sample of introductions, tables of contents, and key sections. Materials in it are grouped by type: methods and standards, subject area, examples, templates.

This gives the knowledge base several navigation paths:

1. **The concept map** shows the topic as a whole: the main concepts, their links, and sections.
2. **The materials catalog** leads from a map section to a specific file or source and honestly marks what has been read and what is known only from metadata.
3. **Local search** pulls the needed fragment once the direction is chosen.

You see the map of your topic before diving into individual pieces. The agent orients itself by the map first and then opens only the lines it needs. This is a practice for working with expertise that the package scripts and rules let you set up on top of your own index: the package has no separate map generator; the agent builds the map from your materials.

### Business analysis, systems analysis, and product management
The ingestion scripts and local index suit a base for analytics and product work: business analysis per BABOK, requirements, research, product documents. On such a base, the agent can support the whole chain:

- research and interviews, customer journey (CJM), market and competitors, value proposition;
- business requirements (BRD) and product requirements (PRD);
- functional and non-functional requirements (FR/NFR) and the development specification (SPEC);
- unit economics, financial model, strategy, and backlog;
- conceptual and system architecture.

These methodologies are not included in the package. You bring them with your own sources, and the package provides the tools to load them, index them, and retrieve them when needed.

### Data and BI
The Base Agent handles tables carefully. First it looks at the schema and row count, then computes in Python or SQL and saves the result to a file. The chat gets a short summary with sample size, period, share of missing values, and the formula — not a raw dump.

### Keeps internals in English while talking to you in your language
The agent keeps its own internal files (manifests, rules, working notes) in concise English — cutting instruction overhead by **25–30%** on every turn. Your own documents stay untouched in their language, and replies stay in yours.

### Built-in seamless session restarts
The longer a chat grows, the more every next message costs. After several substantial results, the agent saves outcomes, updates the local index, and offers to continue in a fresh session using the method that fits your platform:

- **Grok Bot & agent-spawning workspaces:** opens a fresh session bound to the same manifest, passes a short starter context, and hands you a direct link.
- **CLI & IDE agents (Claude Code, Codex CLI, Cursor, Cline, OpenHands):** rules reload automatically after `/clear`, `/new`, `/newtask`, or New Chat.
- **Cloud sandboxes & no-shell chats (ChatGPT Work, Manus, Devin, Web chats):** gives you a compact 5-line summary to move into a new task without losing the thread.

If a session resets, hits a limit, or you open a new chat yourself, nothing is lost. One line brings everything back:

> *"Continue in the <role> role. Read your manifest and pull the latest notes on <task name> from the local index."*

### Suggests moving outdated versions into a separate non-indexed branch
The chat stays your desk; files become long-term memory. The agent saves important decisions and drafts into project files, and keeps one current file per topic.

Files like `report (1).md`, `spec_v1.md`, `plan_2026-12-01.md`, or `notes_old.md` are often older copies that confuse the agent and waste context. The package detects such file families, protects current unversioned documents, previews the plan with `--dry-run`, and — only after your confirmation — moves files that appear to be outdated or no longer relevant into a separate non-indexed branch (`_archive/`). You can ask your agent to look into that archive branch at any time — it simply does not participate in the index.

### Runs quietly and leaves a plain-language cheat sheet
Scripts, checks, and reindexing run quietly in the background without step-by-step noise — detailed logs go to a file, and you get one short summary. Once set up, the agent leaves a simple cheat sheet — and may adapt or extend it for its own environment and the user tasks it already knows about. You can ask your agent about it at any time.

The agent pauses to ask only when it matters: sending external messages or emails, moving or deleting files, or missing critical inputs.

---

## How to Set Tasks

- State the goal and desired result instead of step-by-step instructions. For example: *"Summarize key project risks from the docs folder into a separate file."*
- Mention constraints up front: format, language, deadlines, and what must stay untouched.
- One request, one clear block of work.

---

## For Developers and Technical Users

*If you don't write code, feel free to skip this block.*

**Savings on reading code.** Local search first, then reading. Source files up to 32 KB can be read in full. For files larger than 32 KB, the agent first locates the needed symbol via search or `grep -n` and reads only the required line range. Documents, configs, and logs are read in full only up to 4 KB. Search runs in two stages: metadata first (`--meta-only`: path, score, short preview), then the exact lines from 1–3 matching files.

**Development pipeline and patch lifecycle.** The package's seed materials include templates for a development pipeline guide and autotest practices, which the agent adapts to your stack. A BASELINE is recorded before changes. Changes are isolated by area (CORE, PRODUCT, CONFIG). Unverified patches are not stacked on top of each other. For a release archive, SHA-256 is computed and a clean extraction into a temporary folder is verified.

**Autotests and smoke test.** Task checks are combined into a single run that prints short PASS/FAIL lines. When fixing a bug, the changed module and its direct contracts are tested first. For headless E2E, the template has a dedicated slot for your stack's tool, e.g., Playwright. If a live database or browser is unavailable, the agent writes `NOT TESTED — ENVIRONMENT LIMITATION` instead of passing off a simulation as a check. The package itself is verified by a built-in smoke test: extraction, SQLite FTS5 indexing, and exact search.

**Quiet CLI.** Verbose build, install, and download output goes to a log file, and independent checks are combined into one call. Large files are edited locally; long diffs and stack traces are not printed to the chat.

**Advanced vibe-coding with standards.** The same scripts can index engineering and market sources: OWASP Web/API Top 10 and OWASP cheat sheets, CI/CD and zero-downtime migration practices, System Design, requirements, Playwright best practices. The agent then writes and checks code grounded in standards and market analysis, not only in the model's general knowledge.

---

## Quick Start

1. **Without Git (simplest path):** download the archive in one click: [GO-bots-RAG-package.zip](https://github.com/or-many/GO-bots---RAG-style/releases/latest/download/GO-bots-RAG-package.zip) (or click `Code → Download ZIP` on the repository page), drop or upload the archive to your agent, and send one short instruction (for example: *"Unpack this archive into the workspace root and set up the package following the instructions inside"*). The agent unpacks everything into the root and configures itself — no manual unpacking needed.
2. **With Git (advanced path for repo users):** you don't need to download a ZIP or copy-paste a prompt manually — clone (or fork) the repository directly into your workspace root:
   ```bash
   git clone https://github.com/or-many/GO-bots---RAG-style.git agent-workspace && cd agent-workspace
   ```
   CLI and IDE agents auto-load the root `AGENTS.md` / `CLAUDE.md`, and for initial setup you simply point your agent to `prompt/BOOTSTRAP_PROMPT.md`.

You do not need to pick a terminal or no-terminal variant manually: once started, the agent detects whether it has terminal access, automatically follows the right branch, runs self-checks, builds the local index, checks for duplicate versions, leaves a cheat sheet, and reports when it is ready.

---

## Platform Compatibility

| Platform | Environment | Auto-Loaded Rules | Fresh Start (Restart) | Fit |
|---|---|---|---|---|
| **Grok Bot** | Persistent shared machine | `AGENTS.md` + manifests | Fresh session + link + summary | Native |
| **Claude Code** | Local git repo / CLI | `CLAUDE.md` → `AGENTS.md` | `/clear` or `/compact` | High |
| **Codex CLI** | Local git repo / CLI | `AGENTS.md` (32 KiB cap) | `/new` or `/clear` | High |
| **Cursor (local)** | Local git repo / IDE | `AGENTS.md` / project rules | New Chat + `@Chats` | High |
| **Cline / OpenHands** | Local folder | `AGENTS.md` | `/newtask` (`/smol`) or new chat | High |
| **Manus** | Cloud sandbox (Project) | Project instructions + files | New task in Project | Medium–high |
| **Devin** | Session machine / Local | `AGENTS.md` / `CLAUDE.md` | New session | Medium–high |
| **ChatGPT Work / Codex Cloud / Cursor Cloud** | Ephemeral sandbox | Repo / task files | Save to Git/Library + new task | Medium |
| **Any no-shell chat** | No shell | Uploaded files | New chat + 5-line summary | Rules only |

---

## Technical Reference

- **Two universal roles:** Orchestrator (`manifests/ORCHESTRATOR_TEMPLATE.md`) for coordinating large tasks, breaking them into steps, and keeping the knowledge base and file versions tidy, and Base Agent (`manifests/BASE_AGENT_TEMPLATE.md`) for everyday work, code, research, docs, and tables/BI.
- **Zero mandatory dependencies:** Python 3.10+ stdlib only (macOS, Linux, Windows/WSL); local SQLite FTS5/BM25 index at `.agent_runtime/local_rag.db`. Optional embeddings, PDF/Office parsers, and OCR live in `scripts/requirements.txt`.
- **Clean template:** zero personal data, zero external URLs, zero platform lock-in (`AGENTS.md` is ~2.8 KiB).

```text
.
├── AGENTS.md / CLAUDE.md          # Thin root auto-load files (< 3 KiB)
├── README.md / README.ru.md       # Documentation (EN / RU)
├── LICENSE / .gitignore           # MIT; ignores .agent_runtime/, local_rag.db, .venv/
├── prompt/                        # Setup prompt (terminal & rules-only)
├── manifests/                     # Rules, token hygiene, 2 roles, user cheat-sheet template
├── materials/                     # Seed templates and smoke doc
├── links/                         # Clean source-list template (0 external URLs)
└── scripts/                       # Source ingestion, local index, version audit, smoke test
```

**License:** MIT (`LICENSE`).

---

## Keywords

AI agents, ИИ-агенты, AI-агенты, token savings, limit savings, local RAG, knowledge base, база знаний, SQLite FTS5, BM25, BABOK, PMBOK, MBA, business analysis, systems analysis, project management, product management, CJM, PRD, FR/NFR, SPEC, unit economics, financial model, BI, Claude Code, Codex CLI, Cursor, Grok Bot, Cline, OpenHands, Manus, Devin, ChatGPT Work, context window, session restart, vibe coding, вайб-кодинг, mindmap, concept map, autotests, Playwright E2E, OWASP, CI/CD.
