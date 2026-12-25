import argparse
import datetime
import json
import os
import re
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_env import ensure_rag_schema, scan_and_index
from http_fetch import atomic_write_json

CHECKED_PATTERN = re.compile(r"^\s*-\s*\[x\]\s*\x60([^\x60]+)\x60", re.IGNORECASE)
ALL_ITEM_PATTERN = re.compile(r"^\s*-\s*\[[x ]\]\s*\x60([^\x60]+)\x60", re.IGNORECASE)

PROTECTED_DIRS = {
    ".git", ".agent_runtime", "manifests", "scripts", "prompt",
    "links", "materials", "kb",
}
PROTECTED_NAMES = {
    "COMMUNICATION_RULES.md", "TOKEN_HYGIENE.md",
    "AGENTS.md", "CLAUDE.md", "SYSTEM.md",
    "README.md", "README.ru.md", "LICENSE",
}


def sanitize_label(label: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", (label or "cleanup").strip()).strip("_").lower()
    return slug or "cleanup"


def parse_audit_file(audit_path: Path, include_unchecked: bool = False) -> list[str]:
    if not audit_path.exists():
        return []
    pattern = ALL_ITEM_PATTERN if include_unchecked else CHECKED_PATTERN
    paths = []
    for line in audit_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = pattern.match(line)
        if m:
            paths.append(m.group(1).strip())
    return paths


def parse_list_file(list_path: Path) -> list[str]:
    """Read newline-delimited paths (from audit_stale_files.py --export-list) or markdown checklist lines."""
    if not list_path.exists():
        return []
    paths = []
    for raw in list_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = ALL_ITEM_PATTERN.match(line)
        if m:
            paths.append(m.group(1).strip())
        else:
            paths.append(line.strip(chr(96)))
    return paths


def _unique_dest_path(dest: Path) -> Path:
    """Avoid overwriting an existing archived file by appending a timestamp/numeric suffix."""
    if not dest.exists():
        return dest
    ts = datetime.datetime.now().strftime("%H%M%S")
    stem = dest.stem
    suffix = dest.suffix
    cand = dest.with_name(f"{stem}_{ts}{suffix}")
    idx = 2
    while cand.exists():
        cand = dest.with_name(f"{stem}_{ts}_{idx}{suffix}")
        idx += 1
    return cand


def archive_files(
    targets: list[str],
    root_dir: str = ".",
    db_path: str = "./.agent_runtime/local_rag.db",
    state_file: str = "./.agent_runtime/rag_state.json",
    label: str = "cleanup",
    keep_in_rag: bool = False,
    dry_run: bool = False,
    reindex: bool = False,
) -> dict:
    root = Path(root_dir).expanduser().resolve()
    date_tag = datetime.date.today().isoformat()
    safe_label = sanitize_label(label)
    archive_base = root / "_archive" / f"{date_tag}_{safe_label}"

    if not targets:
        print("ARCHIVE_EMPTY: No files selected for archiving.")
        return {"moved": 0, "skipped": {}, "dest": str(archive_base), "dry_run": dry_run}

    if not dry_run:
        archive_base.mkdir(parents=True, exist_ok=True)
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        Path(state_file).parent.mkdir(parents=True, exist_ok=True)

    state_p = Path(state_file)
    state = json.loads(state_p.read_text(encoding="utf-8")) if state_p.exists() else {}
    conn = None
    if not dry_run:
        conn = sqlite3.connect(db_path, timeout=15.0)
        ensure_rag_schema(conn)

    moved_count = 0
    skipped = {"missing": 0, "archived": 0, "symlink": 0, "outside": 0, "protected": 0}

    for raw_target in list(dict.fromkeys(targets)):
        if not raw_target or raw_target in {".", "./", "/"}:
            print(f"[SKIP_PROTECTED_ROOT] {raw_target}")
            skipped["protected"] += 1
            continue
        src_ws = (root / raw_target) if not Path(raw_target).is_absolute() else Path(raw_target)
        if src_ws.is_symlink():
            print(f"[SKIP_SYMLINK] {raw_target} -> {os.readlink(src_ws)}")
            skipped["symlink"] += 1
            continue
        if not src_ws.exists() or not src_ws.is_file():
            print(f"[SKIP_MISSING] {raw_target}")
            skipped["missing"] += 1
            continue
        try:
            src_res = src_ws.resolve()
        except OSError:
            print(f"[SKIP_OUTSIDE_ROOT] {raw_target}")
            skipped["outside"] += 1
            continue
        if src_res == root:
            print(f"[SKIP_PROTECTED_ROOT] {raw_target}")
            skipped["protected"] += 1
            continue
        if any(p == "_archive" or p.startswith("_archive") for p in src_ws.parts) or any(
            p == "_archive" or p.startswith("_archive") for p in src_res.parts
        ):
            print(f"[SKIP_ALREADY_ARCHIVED] {raw_target}")
            skipped["archived"] += 1
            continue
        try:
            rel_path = src_res.relative_to(root)
        except (ValueError, OSError):
            print(f"[SKIP_OUTSIDE_ROOT] {raw_target} -> {src_res}")
            skipped["outside"] += 1
            continue

        rel_parts = set(rel_path.parts[:-1])
        if (
            (PROTECTED_DIRS & rel_parts)
            or src_ws.name in PROTECTED_NAMES
            or src_ws.name.endswith(("_MANIFEST.md", "_TOKEN_HYGIENE.md", "_TEMPLATE.md"))
        ):
            print(f"[SKIP_PROTECTED_CONFIG] {raw_target}")
            skipped["protected"] += 1
            continue

        rel_str = str(rel_path)
        dest = _unique_dest_path(archive_base / rel_str)
        if dry_run:
            print(f"[DRY_RUN_MOVE] {rel_str} -> {dest.relative_to(root)}")
            moved_count += 1
            continue

        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src_ws), str(dest))
        state.pop(rel_str, None)
        state.pop(str(src_ws), None)
        state.pop(str(src_res), None)
        if keep_in_rag:
            conn.execute(
                "UPDATE rag_docs SET status = 'archived' WHERE source IN (?, ?, ?)",
                (rel_str, str(src_ws), str(src_res)),
            )
        else:
            conn.execute(
                "DELETE FROM rag_docs WHERE source IN (?, ?, ?)",
                (rel_str, str(src_ws), str(src_res)),
            )
        moved_count += 1

    if not dry_run and conn is not None:
        conn.commit()
        conn.close()
        atomic_write_json(state_p, state)
        if reindex:
            scan_and_index(root_dir=str(root), db_path=db_path, state_file=state_file)

    action_label = "DRY_RUN" if dry_run else ("STATUS_ARCHIVED" if keep_in_rag else "REMOVED_FROM_ACTIVE_RAG")
    print(
        f"ARCHIVE_DONE | DRY_RUN={dry_run} | MOVED={moved_count} | "
        f"SKIPPED={skipped} | DEST={archive_base} | RAG_ACTION={action_label}"
    )
    if (root / ".git").exists():
        print(f"GIT_TIP: Optional Git archive branch workflow -> git checkout -b archive/{date_tag}")

    return {"moved": moved_count, "skipped": skipped, "dest": str(archive_base), "dry_run": dry_run}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Safely move approved stale files to _archive/<YYYY-MM-DD>_<label>/ and prune from local RAG"
    )
    parser.add_argument("paths", nargs="*", help="Explicit file paths to archive")
    parser.add_argument("--root", default=".", help="Workspace root directory")
    parser.add_argument("--label", default="cleanup", help="Archive subfolder label -> _archive/<YYYY-MM-DD>_<label>/")
    parser.add_argument("--from-list", default=None, help="Newline-delimited candidate list from audit_stale_files.py --export-list")
    parser.add_argument("--audit-file", default=".agent_runtime/stale_files_audit.md", help="Audit markdown checklist file")
    parser.add_argument("--all", action="store_true", help="Archive all items listed in audit file (even unchecked)")
    parser.add_argument("--keep-in-rag", action="store_true", help="Mark chunks as status='archived' instead of deleting them")
    parser.add_argument("--dry-run", action="store_true", help="Preview files to archive without moving or modifying DB")
    parser.add_argument("--reindex", action="store_true", help="Run silent local RAG reindex right after archiving")
    parser.add_argument("--db", default="./.agent_runtime/local_rag.db", help="Path to SQLite RAG DB")
    parser.add_argument("--state", default="./.agent_runtime/rag_state.json", help="Path to state hashes file")
    args = parser.parse_args()

    selected = list(args.paths)
    if args.from_list:
        selected.extend(parse_list_file(Path(args.from_list)))
    if not selected:
        selected = parse_audit_file(Path(args.audit_file), include_unchecked=args.all)

    archive_files(
        selected,
        root_dir=args.root,
        db_path=args.db,
        state_file=args.state,
        label=args.label,
        keep_in_rag=args.keep_in_rag,
        dry_run=args.dry_run,
        reindex=args.reindex,
    )
