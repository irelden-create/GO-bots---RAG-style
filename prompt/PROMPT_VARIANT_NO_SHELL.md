# Lightweight Bootstrap Prompt (for agents without shell or network access)

> **When to use:** if your AI agent runs in a web chat or sandbox without a terminal but can read uploaded files and/or save notes.

---

```markdown
Adopt the working rules from the uploaded files of this package:
1. Read `manifests/COMMUNICATION_RULES.md` and `manifests/TOKEN_HYGIENE.md`. Talk to me in my preferred language (English unless I write in another language), work concisely and without unnecessary spam, and finish each task with one short summary.
2. Remember the rule: never claim that a file or fact is missing after one narrow search.
3. The `manifests/` folder has two roles: orchestrator (`ORCHESTRATOR_TEMPLATE.md`) and base agent (`BASE_AGENT_TEMPLATE.md`). Use the base agent for a normal task.
4. On first run, adapt `manifests/USER_MEMO_TEMPLATE.md` and save the cheat sheet `!_USER_CHEATSHEET.md` for me (if you can save files), or show it once in a condensed form. In it, set "On this platform, a fresh start = ..." to "start a new chat and paste the handoff block".
5. After major milestones, save a short summary to a file or note and offer to restart the chat so old context doesn't get in the way of new tasks. If I agree, use Restart Block D (universal fallback) from `manifests/BASE_AGENT_TEMPLATE.md`: give me a ready-to-paste handoff block (goal, saved manifest paths, last decisions, next step) for a fresh chat.

Confirm readiness in 3-4 lines and ask which task to start with.
```
