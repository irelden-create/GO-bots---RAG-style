#!/usr/bin/env python3
"""Smoke-check for links/ directory (zero external URLs in clean template, valid internal anchor)."""
import re
import sys
from pathlib import Path

LINKS_DIR = Path(__file__).resolve().parent
MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
EXT_URL_RE = re.compile(r"https?://", re.IGNORECASE)


def main() -> int:
    list_file = LINKS_DIR / "links_list.md"
    if not list_file.exists():
        print("[FAIL] Missing links/links_list.md", file=sys.stderr)
        return 1
    text = list_file.read_text(encoding="utf-8")
    ext_hits = EXT_URL_RE.findall(text)
    if ext_hits:
        print(f"[FAIL] Found {len(ext_hits)} external URL(s) in clean template", file=sys.stderr)
        return 1
    rel_links = MD_LINK_RE.findall(text)
    if len(rel_links) != 1:
        print(f"[FAIL] Expected 1 internal anchor link, found {len(rel_links)}", file=sys.stderr)
        return 1
    target = (LINKS_DIR / rel_links[0]).resolve()
    if not target.exists():
        print(f"[FAIL] Broken internal anchor: {rel_links[0]}", file=sys.stderr)
        return 1
    print(f"[PASS] links_list.md clean (0 external URLs, 1 valid internal anchor -> {rel_links[0]})")
    print("LINKS_VERIFY_OK")
    return 0


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Smoke-check links/links_list.md: zero external URLs and one valid internal anchor."
    )
    parser.parse_args()
    raise SystemExit(main())
