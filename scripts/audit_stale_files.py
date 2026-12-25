import argparse
import json
import os
import re
import time
from collections import defaultdict
from pathlib import Path

EXCLUDE_AUDIT_DIRS = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__",
    "_archive", ".agent_runtime", "manifests", "scripts", "prompt",
    "links", "materials", "kb",
}
PROTECTED_CONFIG_FILES = {
    "stale_files_audit.md", "init_go_space.log",
    "COMMUNICATION_RULES.md", "TOKEN_HYGIENE.md",
    "AGENTS.md", "CLAUDE.md", "SYSTEM.md",
    "README.md", "README.ru.md", "LICENSE",
}
PROTECTED_CONFIG_SUFFIXES = ("_MANIFEST.md", "_TOKEN_HYGIENE.md", "_TEMPLATE.md")

# Copy prefixes: "Copy of report.md", "Copy_of_report.md", "a localized copy prefix"
COPY_PREFIX_RE = re.compile(
    r"^(?:copy[\s_-]+of[\s_-]+|\u043a\u043e\u043f\u0438\u044f[\s_-]+)",
    re.IGNORECASE,
)

# Parenthesized counters / copy / status tags: (1), (2), (copy), (final), localized copy tags, (old), (draft)
PAREN_TOKEN_RE = re.compile(
    r"[\s_-]*\(\s*(?:(?P<num>\d+)|(?P<tag>copy|\u043a\u043e\u043f\u0438\u044f|final|old|draft|bak|backup|tmp|deprecated))\s*\)",
    re.IGNORECASE,
)

# Explicit backup / draft / obsolete markers in filename or suffix
BACKUP_MARKER_RE = re.compile(
    r"(?:^|[\s_.-])(?:old|bak|backup|draft|tmp|deprecated|copy|\u043a\u043e\u043f\u0438\u044f)(?=$|[\s_.-])",
    re.IGNORECASE,
)
BACKUP_TRAILING_EXTS = (".orig", ".bak", ".tmp")

# Explicit version tokens: v1, v2, v2.1, _v3, -rev2, _r1, ver2
VERSION_TOKEN_RE = re.compile(
    r"(?:^|[\s_.-])(?:ver|rev|v|r)(\d+(?:\.\d+)*)(?=$|[\s_.-])",
    re.IGNORECASE,
)

# Date & timestamp tokens:
#   YYYY-MM-DD, YYYY_MM_DD, YYYYMMDD, DD.MM.YYYY, optional _HHMM / _HH-MM / _HHMMSS
DATE_YMD_RE = re.compile(
    r"(?:^|[\s_.-])(?P<y>(?:19|20)\d{2})[-_]?(?P<m>0[1-9]|1[0-2])[-_]?(?P<d>0[1-9]|[12]\d|3[01])"
    r"(?:[\s_.-]?(?P<t>[0-2]\d[-:]?[0-5]\d(?:[-:]?[0-5]\d)?))?"
    r"(?=$|[\s_.-])"
)
DATE_DMY_RE = re.compile(
    r"(?:^|[\s_.-])(?P<d>0[1-9]|[12]\d|3[01])\.(?P<m>0[1-9]|1[0-2])\.(?P<y>(?:19|20)\d{2})"
    r"(?:[\s_.-]?(?P<t>[0-2]\d[-:]?[0-5]\d(?:[-:]?[0-5]\d)?))?"
    r"(?=$|[\s_.-])"
)

COMPOUND_TRAILING = (".b64",)


def is_protected_config(fname: str) -> bool:
    return fname in PROTECTED_CONFIG_FILES or fname.endswith(PROTECTED_CONFIG_SUFFIXES)


def split_stem_ext(fname: str):
    """Split filename into (stem, normalized_ext, has_trailing_backup_ext)."""
    name = fname
    trailing_backup = False
    if name.endswith("~") and len(name) > 1:
        trailing_backup = True
        name = name[:-1]
    lower = name.lower()
    for b_ext in BACKUP_TRAILING_EXTS:
        if lower.endswith(b_ext) and len(name) > len(b_ext):
            trailing_backup = True
            name = name[: -len(b_ext)]
            lower = name.lower()
            break

    trailing = []
    for suf in COMPOUND_TRAILING:
        if lower.endswith(suf) and len(name) > len(suf):
            trailing.insert(0, name[-len(suf):])
            name = name[: -len(suf)]
            break

    p = Path(name)
    if p.suffix:
        ext = p.suffix + "".join(trailing)
        stem = p.stem
    else:
        ext = "".join(trailing)
        stem = name
    return stem, ext.lower(), trailing_backup


def extract_version(stem: str):
    matches = list(VERSION_TOKEN_RE.finditer(stem))
    if not matches:
        return None
    return tuple(int(x) for x in matches[-1].group(1).split("."))


def extract_date(stem: str) -> str:
    """Return normalized comparable date string YYYYMMDD[HHMM[SS]] or empty string."""
    best = ""
    for rx in (DATE_YMD_RE, DATE_DMY_RE):
        for m in rx.finditer(stem):
            t_raw = (m.group("t") or "").replace("-", "").replace(":", "")
            cand = f"{m.group('y')}{m.group('m')}{m.group('d')}{t_raw}"
            if cand > best:
                best = cand
    return best


def analyze_paren_tokens(stem: str):
    """Return (max_paren_num, has_copy_or_counter, has_obsolete_paren_tag)."""
    max_num = 0
    has_copy_or_counter = False
    has_obsolete_tag = False
    for m in PAREN_TOKEN_RE.finditer(stem):
        num = m.group("num")
        tag = (m.group("tag") or "").lower()
        if num is not None:
            has_copy_or_counter = True
            max_num = max(max_num, int(num))
        elif tag in {"copy", "\u043a\u043e\u043f\u0438\u044f"}:
            has_copy_or_counter = True
        elif tag in {"old", "draft", "bak", "backup", "tmp", "deprecated"}:
            has_obsolete_tag = True
    return max_num, has_copy_or_counter, has_obsolete_tag


def has_backup_marker(stem: str, trailing_backup: bool) -> bool:
    if trailing_backup:
        return True
    if COPY_PREFIX_RE.search(stem):
        return True
    _, _, has_obs_paren = analyze_paren_tokens(stem)
    if has_obs_paren:
        return True
    return bool(BACKUP_MARKER_RE.search(stem))


def family_base(stem: str) -> str:
    """Normalize stem by stripping prefixes, parenthesized tags, versions, dates, and backup markers."""
    s = COPY_PREFIX_RE.sub("", stem)
    s = PAREN_TOKEN_RE.sub(" ", s)
    s = DATE_DMY_RE.sub(" ", s)
    s = DATE_YMD_RE.sub(" ", s)
    s = VERSION_TOKEN_RE.sub(" ", s)
    s = BACKUP_MARKER_RE.sub(" ", s)
    s = re.sub(r"[\s_.-]+", "_", s).strip("_").lower()
    return s


def is_plain_unversioned(rec: dict) -> bool:
    """True for a live working file with no version, date, copy counter, or backup marker."""
    return (
        rec["version"] is None
        and not rec["date"]
        and not rec["backup"]
        and not rec["is_copy_counter"]
    )


def is_version_marked(rec: dict) -> bool:
    """True for a non-backup sibling that carries an explicit version token or embedded date."""
    return (rec["version"] is not None or bool(rec["date"])) and not rec["backup"]


def rank_key(rec: dict):
    """Higher is newer/canonical: non-obsolete/non-copy > explicit version > embedded date > paren counter > mtime."""
    not_obsolete_or_copy = 0 if (rec["backup"] or rec["is_copy_counter"]) else 1
    ver = rec["version"]
    has_ver = 1 if ver is not None else 0
    ver_tuple = ver if ver is not None else (0,)
    return (not_obsolete_or_copy, has_ver, ver_tuple, rec["date"], rec["paren_num"], rec["mtime"])


DEFAULT_AUDIT_OUT = str(Path(__file__).resolve().parent.parent / ".agent_runtime" / "stale_files_audit.md")


def audit_workspace(root_dir: str = ".", days_unused: int = 30) -> dict:
    root = Path(root_dir).expanduser().resolve()
    now = time.time()

    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if d not in EXCLUDE_AUDIT_DIRS and not d.startswith("_archive")
        ]
        for fname in filenames:
            if is_protected_config(fname):
                continue
            fpath = Path(dirpath) / fname
            if fpath.is_symlink() or not fpath.is_file():
                continue
            try:
                st = fpath.stat()
            except OSError:
                continue
            stem, ext, trailing_backup = split_stem_ext(fname)
            paren_num, is_copy_counter, _ = analyze_paren_tokens(stem)
            backup = has_backup_marker(stem, trailing_backup)
            ver = extract_version(stem)
            date_str = extract_date(stem)
            rel = str(fpath.relative_to(root)) if fpath.is_relative_to(root) else str(fpath)
            files.append({
                "fpath": fpath,
                "rel": rel,
                "fname": fname,
                "stem": stem,
                "ext": ext,
                "parent": str(fpath.parent.resolve()),
                "mtime": st.st_mtime,
                "age_days": (now - st.st_mtime) / 86400,
                "base": family_base(stem),
                "version": ver,
                "date": date_str,
                "paren_num": paren_num,
                "is_copy_counter": is_copy_counter,
                "backup": backup,
            })

    grouped = defaultdict(list)
    for rec in files:
        if rec["base"]:
            grouped[(rec["parent"], rec["base"], rec["ext"])].append(rec)

    families_report = []
    multi_latest_ids = set()
    manual_review_ids = set()
    superseded = {}
    for (_, base, ext), members in sorted(grouped.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
        if len(members) < 2:
            continue
        ranked = sorted(members, key=rank_key, reverse=True)
        archived_members = []
        review_members = []

        # Safety rule: a plain (unversioned, undated, unmarked) file such as plan.md
        # sitting next to versioned/dated copies (plan_v1.md, plan_v2.md) is usually the
        # live working file. Never auto-archive it just because siblings carry version tokens.
        plain = [m for m in members if is_plain_unversioned(m)]
        marked = [m for m in members if is_version_marked(m)]
        if plain and marked:
            newest_plain_mtime = max(m["mtime"] for m in plain)
            newest_marked_mtime = max(m["mtime"] for m in marked)
            plain_ids = {id(m) for m in plain}
            if newest_plain_mtime >= newest_marked_mtime:
                # The unversioned file is at least as fresh as every versioned copy: it is canonical.
                latest = max(plain, key=lambda m: m["mtime"])
                for other in ranked:
                    if id(other) == id(latest):
                        continue
                    superseded[id(other)] = latest["fname"]
                    archived_members.append(other["rel"])
            else:
                # A versioned copy is strictly newer: keep the best versioned copy, archive
                # strictly older versioned copies and marked backups, and send the plain
                # unversioned file(s) to MANUAL REVIEW (never into --export-list).
                latest = sorted(marked, key=rank_key, reverse=True)[0]
                for other in ranked:
                    if id(other) == id(latest):
                        continue
                    if id(other) in plain_ids:
                        review_members.append(other["rel"])
                        manual_review_ids.add(id(other))
                        continue
                    superseded[id(other)] = latest["fname"]
                    archived_members.append(other["rel"])
        else:
            latest = ranked[0]
            for older in ranked[1:]:
                superseded[id(older)] = latest["fname"]
                archived_members.append(older["rel"])
        multi_latest_ids.add(id(latest))
        families_report.append({
            "family": f"{base}{ext}",
            "keep": latest["rel"],
            "archive": archived_members,
            "manual_review": review_members,
        })

    standalone_candidates = []
    archive_paths = []
    bt = chr(96)

    for fam in families_report:
        archive_paths.extend(fam["archive"])

    for rec in sorted(files, key=lambda r: r["rel"]):
        rid = id(rec)
        if rid in superseded or rid in multi_latest_ids or rid in manual_review_ids:
            continue
        if rec["backup"]:
            standalone_candidates.append({
                "path": rec["rel"],
                "reason": "backup/draft/obsolete marker in filename",
            })
            archive_paths.append(rec["rel"])
        elif rec["age_days"] > days_unused:
            standalone_candidates.append({
                "path": rec["rel"],
                "reason": f"unmodified for {int(rec['age_days'])} days",
            })
            archive_paths.append(rec["rel"])

    archive_paths = list(dict.fromkeys(archive_paths))

    lines = [
        "# Version & Stale Files Audit",
        "",
        "Preview moves safely with "
        f"{bt}python3 scripts/archive_stale.py --dry-run{bt} "
        f"(or {bt}--from-list <file> --dry-run{bt}), then run without {bt}--dry-run{bt}.",
        "",
    ]

    if families_report:
        lines.append("## Version Families (KEEP vs ARCHIVE)")
        lines.append("")
        for fam in families_report:
            lines.append(f"### Family: {bt}{fam['family']}{bt}")
            lines.append(f"- **KEEP (canonical):** {bt}{fam['keep']}{bt}")
            for old_rel in fam["archive"]:
                lines.append(f"- [ ] {bt}{old_rel}{bt} — *ARCHIVE (superseded by {Path(fam['keep']).name})*")
            for rev_rel in fam.get("manual_review", []):
                lines.append(
                    f"- {bt}{rev_rel}{bt} — *MANUAL REVIEW (unversioned file next to a newer versioned copy; "
                    "never auto-archived, decide with the user)*"
                )
            lines.append("")

    if standalone_candidates:
        lines.append("## Standalone Backup / Draft / Stale Candidates")
        lines.append("")
        for item in standalone_candidates:
            lines.append(f"- [ ] {bt}{item['path']}{bt} — *{item['reason']}*")
        lines.append("")

    if not families_report and not standalone_candidates:
        lines.append("No stale or superseded version files detected.")
        lines.append("")

    return {
        "root": str(root),
        "scanned_files": len(files),
        "families": families_report,
        "standalone": standalone_candidates,
        "manual_review": sorted(
            rec["rel"] for rec in files if id(rec) in manual_review_ids
        ),
        "archive_candidates": archive_paths,
        "report_md": "\n".join(lines),
    }


def audit_stale_files(
    root_dir: str = ".",
    days_unused: int = 30,
    out_file: str | None = DEFAULT_AUDIT_OUT,
    export_list: str | None = None,
) -> str:
    result = audit_workspace(root_dir=root_dir, days_unused=days_unused)
    if out_file:
        out_p = Path(out_file)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(result["report_md"], encoding="utf-8")
    if export_list:
        exp_p = Path(export_list)
        exp_p.parent.mkdir(parents=True, exist_ok=True)
        exp_p.write_text("\n".join(result["archive_candidates"]) + ("\n" if result["archive_candidates"] else ""), encoding="utf-8")
    return result["report_md"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Multi-pattern version family & stale file audit (zero external deps)"
    )
    parser.add_argument("--root", default=".", help="Workspace root directory to audit")
    parser.add_argument("--days", type=int, default=30, help="Age threshold in days for standalone stale files")
    parser.add_argument("--out", default=DEFAULT_AUDIT_OUT, help="Markdown report output path (default: <package>/.agent_runtime/stale_files_audit.md)")
    parser.add_argument("--no-write", action="store_true", help="Do not write the Markdown report file")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print JSON summary to stdout")
    parser.add_argument("--export-list", default=None, help="Export ARCHIVE candidate paths (one per line) for archive_stale.py --from-list")
    args = parser.parse_args()

    res = audit_workspace(root_dir=args.root, days_unused=args.days)
    if not args.no_write and args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(res["report_md"], encoding="utf-8")
    if args.export_list:
        exp_p = Path(args.export_list)
        exp_p.parent.mkdir(parents=True, exist_ok=True)
        exp_p.write_text(
            "\n".join(res["archive_candidates"]) + ("\n" if res["archive_candidates"] else ""),
            encoding="utf-8",
        )
    if args.as_json:
        summary = {k: v for k, v in res.items() if k != "report_md"}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(res["report_md"])
