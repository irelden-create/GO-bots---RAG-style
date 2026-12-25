---
title: "Universal Agent Workspace Smoke Test Fixture"
topic: "smoke"
doc_type: "smoke_test"
source_ref: "materials/test_smoke_doc.md"
---

# Universal Agent Workspace — Smoke Test Document

This file verifies end-to-end extraction, local SQLite FTS5 indexing, metadata filtering, and retrieval.

## Verification Marker
- Unique token: `SILENT_BACKGROUND_SMOKE_TOKEN_7492`
- Expected behavior: `scripts/smoke_test.py` unpacks `materials/seed_materials.zip`, indexes this document into a temporary `local_rag.db` and `kb.sqlite`, and confirms exact retrieval with `doc_type=smoke_test`.
