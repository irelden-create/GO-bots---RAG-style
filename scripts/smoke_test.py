#!/usr/bin/env python3
"""Zero-dependency end-to-end smoke test for the Universal AI Agent Workspace Package."""
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from archive_stale import archive_files, parse_list_file
from audit_stale_files import audit_stale_files, audit_workspace
from collect_env import scan_and_index
from kb_build_index import build_kb_index
from kb_search import search_kb
from rag_search import hybrid_search


def run_smoke_test() -> int:
    seed_zip = REPO_ROOT / "materials" / "seed_materials.zip"
    standalone_doc = REPO_ROOT / "materials" / "test_smoke_doc.md"
    assert seed_zip.exists(), f"Missing {seed_zip}"
    assert standalone_doc.exists(), f"Missing {standalone_doc}"

    with tempfile.TemporaryDirectory(prefix="universal_pkg_smoke_") as tmp:
        tmp_path = Path(tmp)
        work_dir = tmp_path / "workspace"
        work_dir.mkdir()

        # 1. Verify zip integrity & extract
        with zipfile.ZipFile(seed_zip, "r") as zf:
            bad = zf.testzip()
            assert bad is None, f"Corrupt entry in seed_materials.zip: {bad}"
            zf.extractall(work_dir)

        extracted_smoke = work_dir / "test_smoke_doc.md"
        assert extracted_smoke.exists(), "test_smoke_doc.md missing inside seed_materials.zip"
        seed_names = {p.name for p in work_dir.rglob("*") if p.is_file()}
        expected_seed = {
            "AUTOTEST_PRACTICES_TEMPLATE.md", "DEV_PIPELINE_GUIDE_TEMPLATE.md",
            "SAMPLE_METHODOLOGY_GUIDE.md", "test_smoke_doc.md",
        }
        assert seed_names == expected_seed, f"Unexpected seed_materials.zip contents: {sorted(seed_names)}"
        dupes = seed_names & {"COMMUNICATION_RULES.md", "TOKEN_HYGIENE.md", "USER_MEMO_TEMPLATE.md"}
        assert not dupes, f"seed_materials.zip duplicates manifests/ files: {sorted(dupes)}"
        print("[PASS] 1/5 seed_materials.zip integrity & extraction verified")

        # 2. Local RAG indexing & search
        db_path = tmp_path / "local_rag.db"
        state_path = tmp_path / "rag_state.json"
        scan_and_index(root_dir=str(work_dir), db_path=str(db_path), state_file=str(state_path))
        rag_out = hybrid_search(
            "SILENT_BACKGROUND_SMOKE_TOKEN_7492",
            top_k=3,
            meta_only=False,
            db_path=str(db_path),
        )
        assert "test_smoke_doc.md" in rag_out, f"RAG search missed test_smoke_doc.md: {rag_out}"
        print("[PASS] 2/5 local_rag.db indexing & rag_search.py verified")

        # 3. Metadata-filtered KB indexing & search
        kb_root = tmp_path / "kb"
        kb_src = kb_root / "src" / "smoke"
        kb_src.mkdir(parents=True)
        shutil.copy2(standalone_doc, kb_src / "test_smoke_doc.md")

        stats = build_kb_index(kb_root)
        assert stats["files"] == 1 and stats["chunks"] >= 1, f"Unexpected KB stats: {stats}"
        hits = search_kb("SILENT_BACKGROUND_SMOKE_TOKEN_7492", kb_root=kb_root, doc_type="smoke_test")
        assert len(hits) >= 1 and hits[0]["rel_path"].endswith("test_smoke_doc.md"), f"KB search failed: {hits}"
        print(f"[PASS] 3/5 kb_build_index.py & kb_search.py verified ({stats['chunks']} chunks)")

        # 4. Negative filter check
        miss = search_kb("SILENT_BACKGROUND_SMOKE_TOKEN_7492", kb_root=kb_root, doc_type="nonexistent_type")
        assert len(miss) == 0, f"Metadata filter leaked unexpected hit: {miss}"
        print("[PASS] 4/5 metadata filter isolation verified")

        # 5. Multi-pattern version audit, dry-run + real archiving to _archive/, and strict RAG exclusion
        audit_dir = tmp_path / "version_audit_ws"
        audit_dir.mkdir()
        synthetic_files = {
            "report.md": "Canonical quarterly report document containing TOKEN_KEEP_REPORT_9001 for indexing verification.",
            "report (1).md": "Duplicate parenthesized copy document containing TOKEN_ARCHIVE_DUP_9002 that must be archived.",
            "spec_v1.md": "Superseded older specification v1 containing TOKEN_ARCHIVE_SPEC_V1_9003 that must be archived.",
            "spec_v2.md": "Canonical latest specification v2 containing TOKEN_KEEP_SPEC_V2_9004 for indexing verification.",
            "plan_2026-12-01.md": "Older dated roadmap plan containing TOKEN_ARCHIVE_PLAN_OLD_9005 that must be archived.",
            "plan_2026-12-25.md": "Canonical newest dated roadmap plan containing TOKEN_KEEP_PLAN_NEW_9006 for indexing verification.",
            "notes_old.md": "Standalone obsolete draft notes containing TOKEN_ARCHIVE_NOTES_OLD_9007 that must be archived.",
        }
        for fname, body in synthetic_files.items():
            (audit_dir / fname).write_text(body, encoding="utf-8")

        # Unversioned live file next to versioned copies: plan.md is newest -> canonical.
        import os
        import time
        docs_dir = audit_dir / "docs"
        docs_dir.mkdir()
        for fname in ("plan_v1.md", "plan_v2.md", "plan.md"):
            (docs_dir / fname).write_text(
                f"Roadmap plan document {fname} with enough text to be indexed and audited correctly.",
                encoding="utf-8",
            )
        base_t = time.time() - 3600
        os.utime(docs_dir / "plan_v1.md", (base_t, base_t))
        os.utime(docs_dir / "plan_v2.md", (base_t + 600, base_t + 600))
        os.utime(docs_dir / "plan.md", (base_t + 1200, base_t + 1200))
        # Unversioned file older than a versioned copy -> MANUAL REVIEW, never exported.
        review_dir = audit_dir / "review"
        review_dir.mkdir()
        for fname in ("memo.md", "memo_v1.md", "memo_v2.md"):
            (review_dir / fname).write_text(
                f"Memo document {fname} with enough text to be indexed and audited correctly.",
                encoding="utf-8",
            )
        os.utime(review_dir / "memo_v1.md", (base_t, base_t))
        os.utime(review_dir / "memo.md", (base_t + 600, base_t + 600))
        os.utime(review_dir / "memo_v2.md", (base_t + 1200, base_t + 1200))

        audit_res = audit_workspace(root_dir=str(audit_dir), days_unused=30)
        expected_archive = {
            "report (1).md", "spec_v1.md", "plan_2026-12-01.md", "notes_old.md",
            "docs/plan_v1.md", "docs/plan_v2.md", "review/memo_v1.md",
        }
        actual_archive = set(audit_res["archive_candidates"])
        assert actual_archive == expected_archive, (
            f"Version audit mismatch: expected {sorted(expected_archive)}, got {sorted(actual_archive)}"
        )

        export_list_path = tmp_path / "archive_candidates.txt"
        audit_stale_files(
            root_dir=str(audit_dir),
            days_unused=30,
            out_file=str(tmp_path / "stale_files_audit.md"),
            export_list=str(export_list_path),
        )
        listed_targets = parse_list_file(export_list_path)
        assert set(listed_targets) == expected_archive, f"Exported list mismatch: {listed_targets}"
        assert "docs/plan.md" not in listed_targets, "Live unversioned docs/plan.md must never be auto-archived"
        assert "review/memo.md" not in listed_targets, "MANUAL REVIEW file must never be exported for auto-archiving"
        assert audit_res.get("manual_review") == ["review/memo.md"], f"Manual review mismatch: {audit_res.get('manual_review')}"
        fam_keep = {f["family"] + "@" + f["keep"] for f in audit_res["families"]}
        assert "plan.md@docs/plan.md" in fam_keep, f"docs/plan.md should be canonical: {fam_keep}"

        audit_db = tmp_path / "audit_rag.db"
        audit_state = tmp_path / "audit_state.json"

        # Dry-run must NOT move any files
        dry_res = archive_files(
            listed_targets,
            root_dir=str(audit_dir),
            db_path=str(audit_db),
            state_file=str(audit_state),
            label="smoke",
            dry_run=True,
        )
        assert dry_res["moved"] == len(expected_archive), f"Unexpected dry-run count: {dry_res}"
        for fname in expected_archive:
            assert (audit_dir / fname).exists(), f"Dry-run unexpectedly moved {fname}"

        # Real move into _archive/<YYYY-MM-DD>_smoke/
        real_res = archive_files(
            listed_targets,
            root_dir=str(audit_dir),
            db_path=str(audit_db),
            state_file=str(audit_state),
            label="smoke",
            dry_run=False,
        )
        assert real_res["moved"] == len(expected_archive), f"Unexpected real move count: {real_res}"
        archive_dest = Path(real_res["dest"])
        for fname in expected_archive:
            assert not (audit_dir / fname).exists(), f"{fname} still in root after archiving"
            assert (archive_dest / fname).exists(), f"{fname} missing in {archive_dest}"

        # Reindex workspace and assert 0 rows from _archive/ while canonical files are searchable
        scan_and_index(root_dir=str(audit_dir), db_path=str(audit_db), state_file=str(audit_state))
        conn = sqlite3.connect(str(audit_db))
        archive_rows = conn.execute(
            "SELECT COUNT(*) FROM rag_docs WHERE source LIKE '%_archive%'"
        ).fetchone()[0]
        total_rows = conn.execute("SELECT COUNT(*) FROM rag_docs").fetchone()[0]
        conn.close()
        assert archive_rows == 0, f"Found {archive_rows} rows from _archive/ inside local_rag.db!"
        assert total_rows >= 3, f"Expected canonical files indexed, got {total_rows} rows"
        assert (docs_dir / "plan.md").exists() and (review_dir / "memo.md").exists(), "Unversioned live file was archived"

        for keep_tok, keep_file in (
            ("TOKEN_KEEP_REPORT_9001", "report.md"),
            ("TOKEN_KEEP_SPEC_V2_9004", "spec_v2.md"),
            ("TOKEN_KEEP_PLAN_NEW_9006", "plan_2026-12-25.md"),
        ):
            out = hybrid_search(keep_tok, top_k=3, meta_only=False, db_path=str(audit_db))
            assert keep_file in out, f"Canonical file {keep_file} not found via RAG: {out}"

        for arch_tok in ("TOKEN_ARCHIVE_DUP_9002", "TOKEN_ARCHIVE_SPEC_V1_9003", "TOKEN_ARCHIVE_NOTES_OLD_9007"):
            out = hybrid_search(arch_tok, top_k=3, meta_only=False, db_path=str(audit_db))
            assert arch_tok not in out and "_archive" not in out, f"Archived token leaked into RAG: {out}"

        print("[PASS] 5/5 multi-pattern version audit, _archive/ move & strict RAG exclusion verified")

    print("SMOKE_TEST_ALL_PASSED")
    return 0


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Zero-dependency end-to-end smoke test for the Universal AI Agent Workspace Package (5 stages)."
    )
    parser.parse_args()
    sys.exit(run_smoke_test())
