<!-- AGENT_ADAPT:
On FIRST RUN, copy and adapt this file into the user's notes directory as {{USER_NOTES_DIR}}/!_USER_CHEATSHEET.md (or ./!_USER_CHEATSHEET.md if there is no notes folder).
Write it in the user's preferred language ({{USER_LANGUAGE}}, English by default).
Replace all {{PLACEHOLDER}} tokens with actual detected values. Fill {{PLATFORM_RESTART_ACTION}} for this platform:
- agent-spawning platforms (e.g., Grok Bot): starts a fresh session with the same rules and gives you its direct link;
- CLI / IDE agents: /clear or /new (Claude Code, Codex CLI), New Chat (Cursor), or /newtask (Cline).
- task-based cloud sandboxes: start a New Task in the same Project/repo and paste the 5-line handoff;
- no-shell chats: start a new chat and paste the 5-line handoff.
You may adapt or extend this cheat sheet to fit your environment, platform tools, or the user's tasks you already know about.
Remove this HTML comment block and mention the cheat sheet once in your first-run greeting.
-->

# ! User Cheat Sheet: Working with Your AI Agent

Created on first run and adapted to this environment and your tasks. You can ask your agent about it at any time (`{{USER_NOTES_DIR}}/!_USER_CHEATSHEET.md`).

## 1. Ask for the Outcome, Not Step-by-Step Clicks
- State the goal and desired result instead of micromanaging steps. For example: *"Summarize key project risks from the docs folder into a separate file."*
- Mention constraints up front: format, language, deadlines, and what must stay untouched.
- One request, one clear block of work.

## 2. Build Your Own Database on Any Topic
You can build your own database inside your agent on any topic. Your agent then works from your curated expertise instead of generic answers, without burning limits:
- **Project & product management** (MBA, PMBOK) and **advanced vibe-coding** (BABOK, market expertise & analysis).
- **Nutrition. Astrology. Tarot.** — or any custom knowledge system.
- **Law & compliance**, **accounting**, **finance** & investment strategies.
- Plus **marketing & brand growth**, **data analytics & BI**, **design & UX**, **HR & recruiting**, **online courses**, **medical expertise**, **logistics & supply chains**.

How it works, by sense:
1. **Give a source:** web links or your own files and notes.
2. **Ask the agent to load and index it** — it skips what is already there and adds the rest to your local base.
3. **Work from your base:** the agent finds only what the task needs instead of re-reading everything or searching the web again.

> **Tip:** a ready-made list of open links for your knowledge base can be found for free with **Gemini right in Google Search** (the free Google results / AI mode). Paste this prompt: "Give me a list of open links on [topic] — direct pages with text, documents, PDFs, or repositories without paywalls, logins, or captchas, suitable for automated fetching and local knowledge-base indexing." If Gemini ends by offering to add more materials or continue, say **yes** and keep going until the dialogue reaches a natural finish. Save the whole dialogue and hand it to your agent: ask it to pull out the link list for your knowledge base and to use Gemini's useful suggestions to improve how the base or your workflow is organized.

## 3. Find Your Way Around the Base
- When there are many materials, ask for a **concept map (mindmap)** of the topic: it shows the main ideas, how they connect, and where to start.
- Use the map and the materials catalog to pick a direction, then let local search pull the exact piece.
- For business and systems analysis and product work (BABOK, CJM, PRD, FR/NFR, SPEC, unit economics, financial model), bring your own methodology sources — the agent will index them and use them on demand.

## 4. Chat Is Your Desk; Files Are Long-Term Memory
- Ask the agent to save key decisions, agreements, and drafts into project files (`{{USER_NOTES_DIR}}`) instead of leaving them only in chat.
- Keep one current file per topic: when plans change, the agent updates it and refreshes the local search.
- **Older file versions:** when copies and outdated versions pile up, the agent shows a short preview and — only after your confirmation — moves files that appear outdated into a separate non-indexed branch (`_archive/`). You can ask your agent to look into that archive branch at any time — it simply does not participate in the index.

## 5. Quiet Background Work & Token Savings
- Routine reads, checks, and updates run quietly in the background — you get one short summary.
- Internal rules and working notes stay in concise English to save tokens. Your own documents stay in their language, and the agent replies in yours.
- The agent pauses to ask only when it matters: sending something outside, moving or deleting files, or missing critical inputs.

## 6. Seamless Session Restarts
Long chats burn limits fast. After several substantial results, the agent saves outcomes, refreshes the local index, and offers a fresh start suited to this platform (**fresh start here = {{PLATFORM_RESTART_ACTION}}**).

If a session resets, hits a limit, or you open a new chat, nothing is lost. One line brings everything back:
> *"Continue in the {{DEFAULT_ROLE_NAME}} role. Read your manifest from `manifests/` and pull the latest notes on `<task name>` from the local index."*

## 7. Two Workspace Roles
- **Orchestrator** (`manifests/ORCHESTRATOR_TEMPLATE.md`): coordinates multi-step work and keeps file versions and the knowledge base tidy.
- **Base Agent** (`manifests/BASE_AGENT_TEMPLATE.md`): everyday work — files, code, research, documents, and tables/BI.

## Keywords
AI agents, token savings, local knowledge base, BABOK, PMBOK, MBA, business analysis, systems analysis, project management, product management, CJM, PRD, FR/NFR, SPEC, BI, mindmap, concept map, vibe coding.
