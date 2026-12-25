#!/usr/bin/env python3
"""Fetch and clean web pages (HTML, raw Markdown, PDF URLs) into compact ATX Markdown
with optional DOMAIN_OVERRIDES, shared http_fetch retries/size-cap/charset detection,
and same-site crawling (crawl_depth / max_pages)."""

import argparse
import json
import os
import re
import sys
import tempfile
import urllib.parse
from collections import deque
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from http_fetch import DEFAULT_MAX_BYTES, decode_bytes, fetch_url

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf,text/markdown,*/*;q=0.8",
}

# Note: <header> is handled conditionally in BS4 (only stripped if it contains no h1/h2)
# so article titles inside <header><h1>...</h1></header> are preserved.
BASE_SKIP_TAGS = {
    "script", "style", "nav", "footer",
    "aside", "noscript", "iframe", "form", "svg",
}

SKIP_CRAWL_EXTS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css",
    ".js", ".ico", ".zip", ".mp4", ".mp3", ".woff", ".woff2", ".pdf",
)

# Domain-specific overrides (extensible via --overrides-json, env RAG_DOMAIN_OVERRIDES,
# or optional domain_overrides.json next to this script — no need to edit source code).
DOMAIN_OVERRIDES: dict[str, dict] = {}


def _get_domain(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    return (parsed.hostname or "").lower()


def load_domain_overrides(overrides: dict | None = None, overrides_file: str | None = None) -> dict[str, dict]:
    merged: dict[str, dict] = {k.lower(): dict(v) for k, v in DOMAIN_OVERRIDES.items()}
    candidate_files = []
    default_json = Path(__file__).resolve().parent / "domain_overrides.json"
    if default_json.exists():
        candidate_files.append(default_json)
    env_file = os.environ.get("RAG_DOMAIN_OVERRIDES")
    if env_file:
        candidate_files.append(Path(env_file).expanduser())
    if overrides_file:
        candidate_files.append(Path(overrides_file).expanduser())

    for fp in candidate_files:
        if fp.exists():
            data = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(v, dict):
                        merged[k.lower()] = v

    if overrides:
        for k, v in overrides.items():
            if isinstance(v, dict):
                merged[k.lower()] = v
    return merged


def match_domain_override(url: str, overrides_map: dict[str, dict]) -> dict:
    host = _get_domain(url)
    if not host or not overrides_map:
        return {}
    if host in overrides_map:
        return overrides_map[host]
    parts = host.split(".")
    for i in range(1, len(parts) - 1):
        parent = ".".join(parts[i:])
        if parent in overrides_map:
            return overrides_map[parent]
    return {}


def _parse_skip_rules(extra_skip_tags) -> tuple[set[str], list[str], set[tuple[str | None, str]], set[tuple[str | None, str]]]:
    plain_tags = set(BASE_SKIP_TAGS)
    css_selectors: list[str] = []
    class_rules: set[tuple[str | None, str]] = set()
    id_rules: set[tuple[str | None, str]] = set()
    if not extra_skip_tags:
        return plain_tags, css_selectors, class_rules, id_rules
    for item in extra_skip_tags:
        s = str(item).strip()
        if not s:
            continue
        if "." in s:
            css_selectors.append(s)
            tag_part, cls_part = s.split(".", 1)
            class_rules.add((tag_part.lower() or None, cls_part.strip()))
        elif "#" in s:
            css_selectors.append(s)
            tag_part, id_part = s.split("#", 1)
            id_rules.add((tag_part.lower() or None, id_part.strip()))
        else:
            plain_tags.add(s.lower())
    return plain_tags, css_selectors, class_rules, id_rules


class _FallbackHTMLTextExtractor(HTMLParser):
    HEADING_MAP = {"h1": "\n# ", "h2": "\n## ", "h3": "\n### ", "h4": "\n#### "}

    def __init__(self, extra_skip_tags=None):
        super().__init__()
        self._plain_tags, _, self._class_rules, self._id_rules = _parse_skip_rules(extra_skip_tags)
        self._skip_depth = 0
        self._in_title = False
        self._in_pre = False
        self._list_depth = 0
        self._title_parts: list[str] = []
        self._parts: list[str] = []
        self.links: list[str] = []

    def _should_skip(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        if tag in self._plain_tags:
            return True
        if not self._class_rules and not self._id_rules:
            return False
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        classes = set(attr_map.get("class", "").split())
        el_id = attr_map.get("id", "").strip()
        for rule_tag, cls in self._class_rules:
            if cls in classes and (rule_tag is None or rule_tag == tag):
                return True
        for rule_tag, rid in self._id_rules:
            if rid == el_id and (rule_tag is None or rule_tag == tag):
                return True
        return False

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "title":
            self._in_title = True
            return
        if t == "a":
            for k, v in attrs:
                if k.lower() == "href" and v and not v.startswith(("#", "mailto:", "tel:", "javascript:")):
                    self.links.append(v)
        if self._skip_depth > 0:
            self._skip_depth += 1
            return
        if self._should_skip(t, attrs):
            self._skip_depth = 1
            return
        if t in ("ul", "ol"):
            self._list_depth += 1
        elif t in self.HEADING_MAP:
            self._parts.append(self.HEADING_MAP[t])
        elif t == "li":
            indent = "  " * max(0, self._list_depth - 1)
            self._parts.append(f"\n{indent}- ")
        elif t == "pre":
            self._in_pre = True
            self._parts.append("\n```\n")
        elif t == "code" and not self._in_pre:
            self._parts.append("`")
        elif t == "p":
            self._parts.append("\n\n")
        elif t == "br":
            self._parts.append("\n")
        elif t == "tr":
            self._parts.append("\n| ")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "title":
            self._in_title = False
            return
        if self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if t in ("ul", "ol"):
            self._list_depth = max(0, self._list_depth - 1)
        elif t == "pre":
            self._in_pre = False
            self._parts.append("\n```\n")
        elif t == "code" and not self._in_pre:
            self._parts.append("`")
        elif t in self.HEADING_MAP or t == "p":
            self._parts.append("\n")
        elif t in ("td", "th"):
            self._parts.append(" | ")

    def handle_data(self, data):
        if self._in_title:
            self._title_parts.append(data)
            return
        if self._skip_depth == 0:
            if self._in_pre:
                self._parts.append(data)
                return
            txt = re.sub(r"\s+", " ", data)
            if txt.strip():
                self._parts.append(txt)

    def get_text(self) -> str:
        raw = "".join(self._parts)
        raw = re.sub(r"[ \t]+\n", "\n", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw).strip()
        title = re.sub(r"\s+", " ", "".join(self._title_parts)).strip()
        if title and not raw.startswith("# "):
            raw = f"# {title}\n\n{raw}" if raw else f"# {title}"
        return raw


def _extract_links_from_html(html: str) -> list[str]:
    links: list[str] = []
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            href = (a.get("href") or "").strip()
            if href and not href.startswith(("#", "mailto:", "tel:", "javascript:")):
                links.append(href)
        return links
    except ImportError:
        p = _FallbackHTMLTextExtractor()
        p.feed(html)
        return p.links


def _bs4_to_atx_md(html: str, extra_skip_tags=None) -> str:
    from bs4 import BeautifulSoup, NavigableString, Tag

    soup = BeautifulSoup(html, "html.parser")
    plain_tags, css_selectors, _, _ = _parse_skip_rules(extra_skip_tags)

    # Extract <title> before modifying tree
    page_title = ""
    if soup.title and soup.title.string:
        page_title = re.sub(r"\s+", " ", soup.title.string).strip()
    elif soup.title:
        page_title = re.sub(r"\s+", " ", soup.title.get_text(" ", strip=True)).strip()

    for tag in soup(list(plain_tags)):
        tag.decompose()
    # Strip <header> only when it does not contain main headings (h1/h2)
    if "header" not in plain_tags:
        for hdr in list(soup.find_all("header")):
            if not hdr.find(["h1", "h2"]):
                hdr.decompose()
    for sel in css_selectors:
        try:
            for el in soup.select(sel):
                el.decompose()
        except Exception:
            pass

    root = soup.body or soup
    out: list[str] = []

    def _inline_md(node) -> str:
        """Render inline content while preserving <code> as backticks."""
        if isinstance(node, NavigableString):
            return re.sub(r"\s+", " ", str(node))
        if not isinstance(node, Tag):
            return ""
        nm = (node.name or "").lower()
        if nm == "code":
            c = node.get_text()
            c = re.sub(r"\s+", " ", c).strip()
            if not c:
                return ""
            return f"`` {c} ``" if "`" in c else f"`{c}`"
        if nm == "br":
            return "\n"
        parts = [_inline_md(ch) for ch in node.children]
        return re.sub(r"[ \t]+", " ", "".join(parts)).strip()

    def _inline_text(node) -> str:
        return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()

    def _render_table(tbl: Tag):
        rows = []
        for tr in tbl.find_all("tr"):
            cells = [_inline_text(c).replace("|", "\\|") for c in tr.find_all(["th", "td"], recursive=False)]
            if not cells:
                cells = [_inline_text(c).replace("|", "\\|") for c in tr.find_all(["th", "td"])]
            if any(cells):
                rows.append("| " + " | ".join(cells) + " |")
        if rows:
            out.append("\n" + rows[0])
            cols = rows[0].count("|") - 1
            if cols > 0:
                out.append("| " + " | ".join(["---"] * cols) + " |")
            out.extend(rows[1:])
            out.append("")

    def _render_list(lst: Tag, depth: int = 0):
        ordered = (lst.name or "").lower() == "ol"
        idx = 1
        for child in lst.children:
            if not isinstance(child, Tag) or (child.name or "").lower() != "li":
                continue
            indent = "  " * depth
            bullet = f"{idx}." if ordered else "-"
            idx += 1

            inline_buf: list[str] = []
            nested_blocks: list[Tag] = []
            for sub in child.children:
                if isinstance(sub, Tag) and (sub.name or "").lower() in ("ul", "ol", "pre", "table"):
                    nested_blocks.append(sub)
                else:
                    piece = _inline_md(sub)
                    if piece:
                        inline_buf.append(piece)
            head_txt = re.sub(r"[ \t]+", " ", " ".join(inline_buf)).strip()
            if head_txt:
                out.append(f"{indent}{bullet} {head_txt}")
            for nb in nested_blocks:
                nb_name = (nb.name or "").lower()
                if nb_name in ("ul", "ol"):
                    _render_list(nb, depth=depth + 1)
                elif nb_name == "pre":
                    code = nb.get_text().strip("\n")
                    if code:
                        pad = "  " * (depth + 1)
                        fenced = "\n".join(pad + ln for ln in code.splitlines())
                        out.append(f"{pad}```\n{fenced}\n{pad}```")
                elif nb_name == "table":
                    _render_table(nb)

    def _walk(node):
        if isinstance(node, NavigableString):
            txt = re.sub(r"\s+", " ", str(node)).strip()
            if txt:
                out.append(txt)
            return
        if not isinstance(node, Tag):
            return
        name = (node.name or "").lower()
        if name in ("h1", "h2", "h3", "h4"):
            lvl = int(name[1])
            txt = _inline_text(node)
            if txt:
                out.append(f"\n{'#' * lvl} {txt}\n")
            return
        if name == "table":
            _render_table(node)
            return
        if name in ("ul", "ol"):
            out.append("")
            _render_list(node, depth=0)
            out.append("")
            return
        if name == "li":
            txt = _inline_md(node)
            if txt:
                out.append(f"- {txt}")
            return
        if name == "pre":
            code = node.get_text().strip("\n")
            if code:
                out.append(f"\n```\n{code}\n```\n")
            return
        if name == "p":
            txt = _inline_md(node)
            if txt:
                out.append(f"\n{txt}\n")
            return
        for child in node.children:
            _walk(child)

    _walk(root)
    cleaned = "\n".join(out)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    if page_title and not cleaned.startswith("# "):
        cleaned = f"# {page_title}\n\n{cleaned}" if cleaned else f"# {page_title}"
    return cleaned


def clean_html_to_md(html: str, url: str = "", overrides: dict | None = None, overrides_file: str | None = None, extra_skip_tags=None) -> str:
    """Clean HTML string to compact ATX Markdown, applying matching DOMAIN_OVERRIDES."""
    ov_map = load_domain_overrides(overrides=overrides, overrides_file=overrides_file)
    dom_ov = match_domain_override(url, ov_map) if url else {}
    combined_skip = list(dom_ov.get("extra_skip_tags") or [])
    if extra_skip_tags:
        combined_skip.extend(extra_skip_tags)

    try:
        return _bs4_to_atx_md(html, extra_skip_tags=combined_skip)
    except ImportError:
        parser = _FallbackHTMLTextExtractor(extra_skip_tags=combined_skip)
        parser.feed(html)
        return parser.get_text()


def _is_same_site_content_url(base_url: str, candidate_url: str) -> bool:
    b = urllib.parse.urlparse(base_url)
    c = urllib.parse.urlparse(candidate_url)
    if c.scheme not in ("http", "https") or c.netloc.lower() != b.netloc.lower():
        return False
    if c.path.lower().endswith(SKIP_CRAWL_EXTS):
        return False
    return True


def _fetch_raw(
    url: str,
    headers: dict,
    timeout: int,
    max_bytes: int | None = DEFAULT_MAX_BYTES,
    retries: int = 3,
    cache_file: str | None = None,
) -> tuple[bytes, str]:
    res = fetch_url(
        url,
        headers=headers,
        timeout=timeout,
        retries=retries,
        max_bytes=max_bytes,
        cache_file=cache_file,
    )
    return res.data, res.content_type


def _extract_pdf_bytes(raw_bytes: bytes, url: str, pdf_mode: str = "layout", pdf_tables: str = "auto") -> str:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from extract_docs import extract_clean_pdf

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
        tf.write(raw_bytes)
        tmp_path = tf.name
    try:
        return extract_clean_pdf(tmp_path, pdf_mode=pdf_mode, pdf_tables=pdf_tables)["content"]
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def fetch_and_clean_url(
    url: str,
    overrides: dict | None = None,
    overrides_file: str | None = None,
    timeout: int = 25,
    crawl_depth: int = 0,
    max_pages: int = 20,
    github_mode: str = "docs",
    github_max_files: int = 60,
    github_include: list[str] | None = None,
    max_bytes: int | None = DEFAULT_MAX_BYTES,
    cache_file: str | None = None,
    pdf_mode: str = "layout",
    pdf_tables: str = "auto",
) -> dict:
    """Fetch a URL (GitHub repo/tree/blob, HTML, raw MD, or PDF) and return cleaned ATX Markdown.
    When crawl_depth > 0, crawls same-domain internal links up to max_pages."""
    # Delegate GitHub repo/tree/blob/raw URLs to dedicated GitHub adapter
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from extract_github import is_github_url, extract_github_url

    if is_github_url(url):
        return extract_github_url(
            url,
            mode=github_mode,
            max_files=github_max_files,
            include_globs=github_include,
            timeout=max(timeout, 30),
        )

    ov_map = load_domain_overrides(overrides=overrides, overrides_file=overrides_file)
    dom_ov = match_domain_override(url, ov_map)
    headers = dict(DEFAULT_HEADERS)
    if dom_ov.get("headers"):
        headers.update(dom_ov["headers"])

    raw_bytes, content_type = _fetch_raw(
        url, headers=headers, timeout=timeout, max_bytes=max_bytes, cache_file=cache_file
    )

    # PDF URL auto-handling
    if raw_bytes[:4] == b"%PDF" or "application/pdf" in content_type or url.lower().split("?", 1)[0].endswith(".pdf"):
        if raw_bytes[:4] != b"%PDF":
            raise ValueError(f"Expected PDF at {url}, got content-type '{content_type}' without %PDF signature")
        cleaned = _extract_pdf_bytes(raw_bytes, url, pdf_mode=pdf_mode, pdf_tables=pdf_tables)
        return {"source": url, "type": "web_pdf", "content": cleaned, "pages_crawled": 1}

    text, _enc = decode_bytes(raw_bytes, content_type=content_type)
    is_raw_md = (
        url.lower().split("?", 1)[0].endswith((".md", ".markdown", ".txt"))
        or "text/markdown" in content_type
        or "text/plain" in content_type
    )
    if is_raw_md:
        cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
        cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        return {"source": url, "type": "web", "content": cleaned, "pages_crawled": 1}

    if crawl_depth <= 0:
        cleaned = clean_html_to_md(text, url=url, overrides=overrides, overrides_file=overrides_file)
        return {"source": url, "type": "web", "content": cleaned, "pages_crawled": 1}

    # Same-site BFS crawl
    visited: set[str] = set()
    queue: deque[tuple[str, int, str | None]] = deque([(url, 0, text)])
    sections: list[str] = []
    page_errors: list[str] = []

    while queue and len(visited) < max_pages:
        cur_url, depth, prefetched = queue.popleft()
        norm = cur_url.split("#", 1)[0].rstrip("/")
        if norm in visited:
            continue
        visited.add(norm)

        try:
            if prefetched is not None:
                html = prefetched
            else:
                b, ct = _fetch_raw(
                    cur_url, headers=headers, timeout=timeout, max_bytes=max_bytes, cache_file=cache_file
                )
                if b[:4] == b"%PDF" or "application/pdf" in ct:
                    continue
                html, _ = decode_bytes(b, content_type=ct)

            md_body = clean_html_to_md(html, url=cur_url, overrides=overrides, overrides_file=overrides_file)
            if md_body:
                sections.append(f"## PAGE: {cur_url}\n\n{md_body}")

            if depth < crawl_depth:
                for href in _extract_links_from_html(html):
                    abs_url = urllib.parse.urljoin(cur_url, href).split("#", 1)[0]
                    if _is_same_site_content_url(url, abs_url) and abs_url.rstrip("/") not in visited:
                        queue.append((abs_url, depth + 1, None))
        except Exception as e:
            # Do not inject PAGE_ERROR sections into indexed Markdown; log to stderr instead.
            msg = f"{cur_url}: {e}"
            page_errors.append(msg)
            print(f"[CRAWL_PAGE_ERROR] {msg}", file=sys.stderr)

    return {
        "source": url,
        "type": "web",
        "content": "\n\n---\n\n".join(sections),
        "pages_crawled": len(visited),
        "page_errors": page_errors,
    }


def main():
    parser = argparse.ArgumentParser(description="Fetch and clean a URL into compact ATX Markdown.")
    parser.add_argument("url", help="Target HTTP/HTTPS URL")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON file with DOMAIN_OVERRIDES")
    parser.add_argument("--crawl-depth", type=int, default=0, help="Same-domain crawl depth (default 0)")
    parser.add_argument("--max-pages", type=int, default=20, help="Max pages when crawling (default 20)")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help=f"Max response bytes (default {DEFAULT_MAX_BYTES})")
    parser.add_argument("--cache-file", default=None, help="Optional JSON cache file for ETag/Last-Modified")
    parser.add_argument("--github-mode", default="docs", choices=("docs", "docs+specs", "code", "all"), help="GitHub adapter file mode (default: docs)")
    parser.add_argument("--max-files", type=int, default=60, help="GitHub adapter max files (default: 60)")
    parser.add_argument("--include", action="append", default=None, help="GitHub adapter include glob (repeatable)")
    parser.add_argument("--out", default=None, help="Optional output .md file path")
    args = parser.parse_args()
    doc = fetch_and_clean_url(
        args.url,
        overrides_file=args.overrides_json,
        crawl_depth=args.crawl_depth,
        max_pages=args.max_pages,
        github_mode=args.github_mode,
        github_max_files=args.max_files,
        github_include=args.include,
        max_bytes=args.max_bytes,
        cache_file=args.cache_file,
    )
    if args.out:
        Path(args.out).write_text(doc["content"] + "\n", encoding="utf-8")
        print(f"WROTE {args.out} ({len(doc['content'])} chars, pages={doc.get('pages_crawled', 1)})")
    else:
        print(doc["content"])


if __name__ == "__main__":
    main()
