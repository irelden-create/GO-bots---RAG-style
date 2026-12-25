# Seed Materials (`materials/`)

This folder contains the initial non-personal seed files unpacked by your AI agent on first run, plus the standalone smoke-test fixture.

## Contents
- `seed_materials.zip` — Clean universal starter archive (4 unique files). Unpack it into `materials/seed/`, never into the workspace root:
  ```bash
  mkdir -p materials/seed && python3 -m zipfile -e materials/seed_materials.zip materials/seed/
  ```
  The communication rules, token-hygiene rules, and the user memo template are not duplicated here; they live in `manifests/` (`COMMUNICATION_RULES.md`, `TOKEN_HYGIENE.md`, `USER_MEMO_TEMPLATE.md`; the memo is saved on first run as `!_USER_CHEATSHEET.md`).
  - `DEV_PIPELINE_GUIDE_TEMPLATE.md` — Universal software delivery & baseline template.
  - `AUTOTEST_PRACTICES_TEMPLATE.md` — Universal honest automated testing guide.
  - `SAMPLE_METHODOLOGY_GUIDE.md` — Clean starter KB note with YAML frontmatter.
  - `test_smoke_doc.md` — Deterministic verification fixture (`SILENT_BACKGROUND_SMOKE_TOKEN_7492`).
- `test_smoke_doc.md` — Standalone copy of the smoke-test fixture for direct inspection or manual KB tests.

## How Verification Works
Run from the repository root:
```bash
python3 scripts/smoke_test.py
```
It verifies archive integrity, extracts `seed_materials.zip` into a temporary folder, indexes `test_smoke_doc.md` into both a temporary `local_rag.db` and `kb.sqlite`, checks retrieval hits + metadata filter isolation, and verifies multi-pattern version audit, `_archive/` archiving, and strict RAG exclusion of `_archive/`.
