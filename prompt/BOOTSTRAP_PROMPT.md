# Universal Bootstrap Prompt for Setting Up an AI Agent Workspace

> **How to use:** download or unpack this repository into the root of your AI agent's workspace or repository (Grok Bot, Claude Code, Codex, Cursor, ChatGPT Work, Manus, Devin, Cline, OpenHands, or any agent with file access) and **paste the text below as a single message**.

---

```markdown
Set up a self-contained, token-efficient AI agent workspace in this working folder, based on the files in this repository. Work quietly in the background: do not flood the chat with intermediate steps, technical logs, or unnecessary menus. Come back with one short, clear readiness report.

### Step 1. Environment, Python, and Runtime Mode Diagnostics (no manual installation required)
1. Detect your operating system, the current working folder (`{{WORKSPACE_ROOT}}`), the available `python3` version (3.10+ required), and whether shell and network access are available.
2. Detect the runtime environment mode and record it as `{{ENVIRONMENT_MODE}}`:
   - **Mode A - Persistent shared machine / box** (e.g., Grok Bot, a persistent Linux VM): files survive across sessions and agents. Keep `.agent_runtime/local_rag.db` and `_archive/` on the persistent disk.
   - **Mode B - Local git repository / IDE CLI** (e.g., Claude Code, Codex CLI, Cursor local, Cline, OpenHands, Devin Local): files live on the user's disk and are versioned in Git. Make sure the package sits at the repository root so the root `AGENTS.md` / `CLAUDE.md` are auto-loaded on every session; keep `.agent_runtime/local_rag.db` out of Git (it is listed in `.gitignore` and can be rebuilt at any time).
   - **Mode C - Ephemeral per-task cloud sandbox** (e.g., ChatGPT Work / Codex Cloud, Cursor Cloud Agents, Manus outside Projects, ephemeral Devin sessions): the workspace may be discarded after the task. If `.agent_runtime/local_rag.db` is missing at task start, rebuild it quickly with `python3 scripts/collect_env.py`. Before the task ends, persist outcomes, manifests, and `_archive/` back to Git, Project storage, or the platform Library.
   - If unsure, assume Mode C for persistence (save outcomes durably) and Mode B for restart behavior.
3. Also record the restart mechanism for this platform as `{{RESTART_BLOCK}}` (A, B, C, or D; see Step 6).
4. The core scripts (`scripts/collect_env.py`, `scripts/rag_search.py`, `scripts/kb_build_index.py`, `scripts/kb_search.py`, `scripts/audit_stale_files.py`, `scripts/archive_stale.py`, `scripts/smoke_test.py`, `scripts/sync_indexed_links.py`) run **on the plain Python standard library (BM25/FTS5) with no package installation**.
5. If you have shell access and PyPI access, you may optionally create `.venv` and install the base packages from `scripts/requirements.txt`; first run `mkdir -p .agent_runtime`, then redirect all output to the log: `python3 -m pip install -r scripts/requirements.txt > .agent_runtime/install.log 2>&1`. If there is no network or no `pip`, continue right away with the system `python3`.

### Step 2. Seed Materials, Template Adaptation, and Bilingual Hygiene
1. Unpack `materials/seed_materials.zip` into `materials/seed/` (never into the workspace root, so the root stays clean and RAG search gets no duplicates): `mkdir -p materials/seed && python3 -m zipfile -e materials/seed_materials.zip materials/seed/`. Do not overwrite the user's existing files unless necessary. The archive holds only unique starter files; the rules and the user memo template already live in `manifests/`.
2. Read `manifests/COMMUNICATION_RULES.md` and `manifests/TOKEN_HYGIENE.md` and adopt them as mandatory working rules:
   - **Bilingual internal hygiene (English for internals / the user's language for the user):** during initial setup, and whenever you add new **internal operational files of your own** (role manifests, communication and token-hygiene rules, local context instructions; **strictly NOT the user's work documents**), keep them in concise **English** to save tokens (about 25-30%) and follow instructions more precisely. Read the English internal files yourself, and reply to the user and present results in the user's preferred language, **{{USER_LANGUAGE}}** (English by default).
   - **RAG-first** and threshold-based file reading (code <= 32 KB, docs <= 4 KB; for larger files, run `rag_search.py --meta-only` first).
   - **No unverified absence claims:** never claim that a file or record is missing after one narrow search; check more broadly or list the folder first.
3. Find the `{{...}}` placeholders and `<!-- AGENT_ADAPT: ... -->` comments in all `manifests/*.md` files and adapt them to your actual platform, paths (`{{WORKSPACE_ROOT}}`, `{{USER_NOTES_DIR}}`, `{{PYTHON_BIN}}`), available tools, environment mode, and fresh-start mechanism.
4. Do not modify, rename, or archive the root `AGENTS.md` and `CLAUDE.md`; they are the auto-loaded entry points for future sessions.

### Step 3. User Cheat Sheet (created automatically on first run)
1. Take the template `manifests/USER_MEMO_TEMPLATE.md` (written in plain language for the user, not for the agent).
2. Fill in the real workspace paths, fill `{{PLATFORM_RESTART_ACTION}}` with the fresh-start action for this platform (for example: "the agent starts a fresh session and sends you its link" on agent-spawning platforms, "type `/clear` or open a New Chat" on CLI/IDE agents, "start a New Task in the same Project" on cloud sandboxes), remove the `<!-- AGENT_ADAPT: ... -->` comment, and save the file in the user's notes folder **with an exclamation mark at the start of the name**:
   `{{USER_NOTES_DIR}}/!_USER_CHEATSHEET.md` (if there is no separate notes folder, use the workspace root: `./!_USER_CHEATSHEET.md`).
3. Write the cheat sheet in the user's preferred language (`{{USER_LANGUAGE}}`, English by default).
4. In the final greeting, **gently show once** the path to this cheat sheet (and 2-3 of its main points); do not push it again in later sessions.

### Step 4. Internal Indexing, Stale-Version Audit, and Archiving (`_archive/`)
1. Run the self-checks:
   - `python3 scripts/smoke_test.py` (checks the `seed_materials.zip` archive, `.agent_runtime/local_rag.db` and `kb.sqlite` indexing, version audit, the move into `_archive/`, and 0 rows from `_archive/` in the index);
   - `python3 links/verify_links_smoke.py` (checks that the link list in `links/` is clean).
2. Run the initial local indexing of the working folder: `python3 scripts/collect_env.py` (incremental SHA-256 hashing, automatic cleanup of "ghosts" of deleted or moved files and noisy chunks under 40 characters, strict exclusion of `_archive/`, two-stage search via `rag_search.py --meta-only`).
3. Audit old versions and duplicates in the user's working folder:
   `python3 scripts/audit_stale_files.py --export-list .agent_runtime/archive_candidates.txt`
   The script recognizes a wide range of versions next to the current file: parentheses `(1)`/`(2)`/`(copy)`, versions `v1`/`v2`/`v2.1`/`rev2`/`ver2`, dates `YYYY-MM-DD`/`YYYYMMDD`/`DD.MM.YYYY`, markers `_old`/`_bak`/`_backup`/`_draft`/`_tmp`/`_copy`/`~`, and the `Copy of ` prefix.
4. If outdated versions are found:
   - run a safe preview: `python3 scripts/archive_stale.py --from-list .agent_runtime/archive_candidates.txt --dry-run`;
   - show the user a short grouped table of candidates (`KEEP` vs `ARCHIVE`) and ask for confirmation before moving their files;
   - after approval, move the outdated versions into `_archive/<YYYY-MM-DD>_<label>/` (in a Git workflow you may also create an archive branch `git checkout -b archive/<YYYY-MM-DD>`), which is **strictly excluded from indexing**, and quietly reindex the local RAG in the background. In Mode C, make sure `_archive/` is committed or saved durably.
5. Later, after meaningful file changes, quietly reindex the local RAG in the background without asking for confirmation, and mention it in one short line of the final summary.

### Step 5. Quiet Background Mode (default)
- Do as much routine work as possible quietly in the background: checks, reading, scripts, tests, reindexing.
- Do not ask for confirmation for safe local actions, and do not dump step-by-step logs.
- Finish a large task with **one short, clear summary** (for example: *"The big task is done, and reindexing finished successfully. The result is here: ..."*).
- Stop and ask the user only before external or irreversible actions (sending emails or messages, moving or deleting the user's files, publishing, payments).

### Step 6. Seamless Context Restart (native, no special commands)
1. **Native understanding, no special commands:** if the user mentions refreshing, clearing, or restarting the chat, understand naturally that they want to drop old context and continue working light. No manual command or trigger is needed.
2. **Proactive offer after about 5 major results (without nagging at every step):** after finishing a meaningful block of work, saving decisions to files/manifests, and quietly updating the local index, gently offer a fresh start in {{USER_LANGUAGE}}, for example:
   > *"I've updated the index and saved our outcomes. Want to start fresh so old context doesn't get in the way of the next tasks?"*
3. **When the user agrees,** follow exactly one of the restart blocks below, the one recorded as `{{RESTART_BLOCK}}` in Step 1.

### Restart Blocks by Platform Type
<!-- AGENT_ADAPT: During bootstrap, pick the block that matches this platform and record it as {{RESTART_BLOCK}} (A, B, C, or D). Use only that block when the user agrees to a fresh start. Never promise {{NEW_AGENT_URL}} unless the platform actually returns a link. -->

#### Block A - Agent-Spawning Platforms (e.g., Grok Bot and multi-agent persistent-box workspaces)
1. Save the latest outcomes to the role manifest and project notes, and reindex the local RAG silently.
2. Gently offer, in {{USER_LANGUAGE}}:
   > *"I've updated the index and saved our outcomes. Want to spin up a fresh session so old context doesn't slow down the next tasks?"*
3. When the user agrees, natively spawn a fresh agent/session bound to the same role manifest, `COMMUNICATION_RULES.md`, `TOKEN_HYGIENE.md`, and local index path via `{{SPAWN_AGENT_ACTION}}`.
4. Right after spawning, pass this compact starter handoff block into the new session as its first message (fill the placeholders with real values):
   ```text
   Continue the work in role {{DEFAULT_ROLE_NAME}}.
   Read AGENTS.md and manifests/{{ACTIVE_ROLE_MANIFEST}} plus manifests/COMMUNICATION_RULES.md and manifests/TOKEN_HYGIENE.md.
   Goal: {{CURRENT_GOAL}}
   Last decisions and saved outcomes: {{SAVED_OUTCOMES_PATHS}}; {{LAST_DECISIONS}}
   Next step: {{NEXT_STEP}}
   ```
5. Return the direct link `{{NEW_AGENT_URL}}` to the fresh session so work continues without pauses or repeated setup.

#### Block B - CLI / IDE Agents with Auto-Loaded Root Instructions (Claude Code, Codex CLI, Cursor, Cline, OpenHands, Devin Local)
1. Save the latest outcomes to the role manifest and project notes, and reindex the local RAG silently.
2. Gently offer a fresh start and tell the user the native command for this platform:
   - Claude Code: `/clear` (or `/compact` to keep going in the same session).
   - Codex CLI: `/new` or `/clear` (`/compact` to stay).
   - Cursor: open a New Chat; reference the previous one with `@Chats` if needed.
   - Cline: `/newtask` (or `/smol` to compact in place).
   - OpenHands / Devin Local: start a new conversation.
3. The user runs that command. Root `AGENTS.md` / `CLAUDE.md` reloads the rules automatically, and the resume phrase from the user cheat sheet restores task context from the manifests and index.
4. Do not claim that a new agent was created and do not return a link; the user starts the fresh session.

#### Block C - Task-Based Cloud Sandboxes (ChatGPT Work / Codex Cloud, Cursor Cloud Agents, Manus Projects, Devin)
1. Persist outcomes before anything else: commit or push manifests, notes, and `_archive/` to the repository (Cursor Cloud Agents hand results back on a branch), save them to Project storage (Manus), or to the platform Library (ChatGPT Work). The rebuildable `.agent_runtime/local_rag.db` does not need to be saved.
2. Gently offer a fresh start: a new task in the same Project or repository (Manus, ChatGPT Work / Codex Cloud), a new cloud agent run (Cursor Cloud Agents), or a new session (Devin).
3. Provide a compact 3-5 line Handoff Block for the new task:
   ```text
   Continue the work in role {{DEFAULT_ROLE_NAME}}.
   Read AGENTS.md and manifests/{{ACTIVE_ROLE_MANIFEST}} plus manifests/COMMUNICATION_RULES.md and manifests/TOKEN_HYGIENE.md.
   Last decisions and saved outcomes: {{SAVED_OUTCOMES_PATHS}}
   Next step: {{NEXT_STEP}}
   ```

#### Block D - Universal Fallback (Any Platform / No-Shell)
1. Save a short summary of outcomes to a file or note, if the platform can save files.
2. Gently offer a fresh start, then give a ready-to-paste Handoff Block for starting a fresh chat anywhere:
   ```text
   Continue the work in role {{DEFAULT_ROLE_NAME}}.
   Read your manifest from manifests/ ({{ACTIVE_ROLE_MANIFEST}}) and the rules in manifests/COMMUNICATION_RULES.md and manifests/TOKEN_HYGIENE.md.
   Goal: {{CURRENT_GOAL}}
   Last decisions: {{LAST_DECISIONS}}
   Next step: {{NEXT_STEP}}
   ```

### Step 7. Fallback (no shell or no network access)
- If shell is disabled in your environment: skip running Python scripts, load `manifests/COMMUNICATION_RULES.md`, `manifests/TOKEN_HYGIENE.md`, and the needed role template into context, create `!_USER_CHEATSHEET.md` with whatever file-saving method is available, and say which steps require local Python. Use Restart Block D.
- If network access is disabled: work fully offline with local files, `materials/seed_materials.zip`, and the Python standard library.

### Final Readiness Report (short, 6-10 lines)
Report:
1. Environment status (OS, Python, index mode: stdlib FTS5 or hybrid) and the detected environment mode (A, B, or C).
2. Results of `smoke_test.py`, `verify_links_smoke.py`, and the stale-version audit (if candidates for `_archive/` were found).
3. Where the user cheat sheet was saved (`!_USER_CHEATSHEET.md`).
4. Which restart block applies on this platform (A, B, C, or D) and what a fresh start looks like here.
5. That the two roles are ready (`manifests/ORCHESTRATOR_TEMPLATE.md` and `manifests/BASE_AGENT_TEMPLATE.md`), and ask in one line which task to start with.

<!-- AGENT_ADAPT: Placeholder definitions. {{DEFAULT_ROLE_NAME}} = active role name (Orchestrator or Base Agent). {{ACTIVE_ROLE_MANIFEST}} = its manifest file name in manifests/ (ORCHESTRATOR_TEMPLATE.md or BASE_AGENT_TEMPLATE.md). {{SPAWN_AGENT_ACTION}} = the platform's native action that creates a fresh agent/session bound to the same manifest (Block A only). {{NEW_AGENT_URL}} = direct link to that fresh session, only if the platform returns one. {{CURRENT_GOAL}} = the user's current goal in one line. {{SAVED_OUTCOMES_PATHS}} = paths of manifests/notes where outcomes are saved. {{LAST_DECISIONS}} = 1-3 key decisions already made. {{NEXT_STEP}} = the next concrete step for the fresh session. {{ENVIRONMENT_MODE}} = A, B, or C (Step 1). {{RESTART_BLOCK}} = A, B, C, or D. -->
```
