# Mini-Test for the `links/` Folder

- **Base package cleanliness check:** `links/links_list.md` contains no external `http://`/`https://` links and exactly 1 working internal anchor (`../manifests/USER_MEMO_TEMPLATE.md`).
- **Check command:** `python3 links/verify_links_smoke.py`, expecting `LINKS_VERIFY_OK` and exit code `0`.
