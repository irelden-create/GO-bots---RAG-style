# The `links/` Folder: Clean Source-List Template

The base package ships no external URLs here, only a clean template [`links_list.md`](links_list.md) with one internal anchor to a repository file, plus the check script [`verify_links_smoke.py`](verify_links_smoke.py).

## How to Use
1. Add your own sources to `links/links_list.md` (or create separate `.md` files per topic).
2. Check the structure and make sure there are no broken local links:
   ```bash
   python3 links/verify_links_smoke.py
   ```
3. When external sources appear that should be loaded into the knowledge base, pass them to `scripts/batch_ingest.py`.
