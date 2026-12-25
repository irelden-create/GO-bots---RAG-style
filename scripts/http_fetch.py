#!/usr/bin/env python3
"""Shared HTTP fetch helper, smart charset decoding, and atomic file writes
for the universal scripts/ ingestion pipeline.

Features:
- Retries (default 3) with exponential backoff on transient network/HTTP errors (429, 5xx, URLError, timeout)
- HTTP 429 / 403 rate-limit & Retry-After header handling (GitHub X-RateLimit-Remaining aware)
- Streaming max_bytes size cap (checked both via Content-Length and during chunked read)
- Optional ETag / Last-Modified conditional caching (JSON metadata + cached payload files)
- Smart charset detection: Content-Type header -> HTML <meta charset> -> UTF-8 -> cp1251 fallback
- Atomic write helpers (tmp file + os.replace)
"""

from __future__ import annotations

import email.utils
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

DEFAULT_MAX_BYTES = 20 * 1024 * 1024  # 20 MB default cap (prevents accidental 76 MB pulls)
RETRYABLE_HTTP_CODES = {408, 425, 429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SEC = 15.0

_CT_CHARSET_RE = re.compile(r"""charset\s*=\s*["']?([A-Za-z0-9._-]+)""", re.IGNORECASE)
_META_CHARSET_RE = re.compile(
    rb"""<meta[^>]+charset\s*=\s*["']?([A-Za-z0-9._-]+)""", re.IGNORECASE
)
_XML_ENC_RE = re.compile(
    rb"""<\?xml[^>]+encoding\s*=\s*["']([A-Za-z0-9._-]+)["']""", re.IGNORECASE
)


class SizeLimitError(ValueError):
    """Raised when an HTTP response exceeds the configured max_bytes limit."""


@dataclass
class FetchResult:
    url: str
    status: int
    data: bytes
    content_type: str
    headers: dict[str, str]
    from_cache: bool = False
    not_modified: bool = False
    etag: str | None = None
    last_modified: str | None = None


def atomic_write_bytes(path: str | Path, data: bytes) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, str(p))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_text(path: str | Path, text: str, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))


def atomic_write_json(path: str | Path, obj: Any, indent: int = 2) -> None:
    atomic_write_text(path, json.dumps(obj, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")


def _normalize_encoding(enc: str | None) -> str | None:
    if not enc:
        return None
    e = enc.strip().strip("\"';").lower()
    aliases = {
        "utf8": "utf-8",
        "utf-8": "utf-8",
        "win-1251": "cp1251",
        "windows-1251": "cp1251",
        "cp1251": "cp1251",
        "koi8r": "koi8-r",
        "latin1": "latin-1",
    }
    return aliases.get(e, e)


def detect_charset(data: bytes, content_type: str = "") -> str | None:
    if content_type:
        m = _CT_CHARSET_RE.search(content_type)
        if m:
            return _normalize_encoding(m.group(1))
    head = data[:4096]
    m2 = _META_CHARSET_RE.search(head)
    if m2:
        return _normalize_encoding(m2.group(1).decode("ascii", errors="ignore"))
    m3 = _XML_ENC_RE.search(head)
    if m3:
        return _normalize_encoding(m3.group(1).decode("ascii", errors="ignore"))
    return None


def decode_bytes(data: bytes, content_type: str = "") -> tuple[str, str]:
    """Decode bytes using Content-Type / HTML <meta charset> -> UTF-8 -> cp1251 -> utf-8 replace.
    Returns (text, encoding_used)."""
    if not data:
        return "", "utf-8"
    if data.startswith(b"\xef\xbb\xbf"):
        try:
            return data.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            pass

    hinted = detect_charset(data, content_type)
    candidates: list[str] = []
    if hinted:
        candidates.append(hinted)
    for enc in ("utf-8", "cp1251"):
        if enc not in candidates:
            candidates.append(enc)

    for enc in candidates:
        try:
            return data.decode(enc, errors="strict"), enc
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace"), "utf-8-replace"


def read_text_smart(path: str | Path) -> tuple[str, str]:
    """Read a local text file with smart utf-8 -> cp1251 fallback."""
    data = Path(path).read_bytes()
    return decode_bytes(data)


def _parse_retry_after(val: str | None) -> float | None:
    if not val:
        return None
    val = val.strip()
    if val.isdigit():
        return min(float(int(val)), MAX_RETRY_AFTER_SEC)
    try:
        dt = email.utils.parsedate_to_datetime(val)
        delta = dt.timestamp() - time.time()
        if delta > 0:
            return min(delta, MAX_RETRY_AFTER_SEC)
    except Exception:
        pass
    return None


def _is_rate_limit_403(headers: Any) -> tuple[bool, float | None]:
    if not headers:
        return False, None
    rem = headers.get("X-RateLimit-Remaining") or headers.get("x-ratelimit-remaining")
    retry_after = _parse_retry_after(headers.get("Retry-After") or headers.get("retry-after"))
    if retry_after is not None:
        return True, retry_after
    if rem is not None and str(rem).strip() == "0":
        reset = headers.get("X-RateLimit-Reset") or headers.get("x-ratelimit-reset")
        if reset and str(reset).strip().isdigit():
            wait = max(0.5, float(int(reset) - int(time.time())))
            return True, min(wait, MAX_RETRY_AFTER_SEC)
        return True, 2.0
    return False, None


def _load_cache(cache_file: Path) -> dict[str, dict[str, Any]]:
    if not cache_file.exists():
        return {}
    try:
        obj = json.loads(cache_file.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _cache_blob_path(cache_file: Path, url: str) -> Path:
    h = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    return cache_file.parent / f".{cache_file.stem}_blobs" / f"{h}.bin"


def fetch_url(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
    backoff_base: float = 0.8,
    max_bytes: int | None = DEFAULT_MAX_BYTES,
    cache_file: str | Path | None = None,
) -> FetchResult:
    """Fetch URL bytes with retries, backoff, rate-limit handling, max_bytes cap,
    and optional ETag/Last-Modified conditional caching."""
    req_headers: dict[str, str] = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)

    cache_path = Path(cache_file).expanduser() if cache_file else None
    cache_map: dict[str, dict[str, Any]] = {}
    cached_entry: dict[str, Any] | None = None
    cached_blob: Path | None = None

    if cache_path:
        cache_map = _load_cache(cache_path)
        cached_entry = cache_map.get(url)
        cached_blob = _cache_blob_path(cache_path, url)
        if cached_entry and cached_blob.exists():
            if cached_entry.get("etag"):
                req_headers.setdefault("If-None-Match", cached_entry["etag"])
            if cached_entry.get("last_modified"):
                req_headers.setdefault("If-Modified-Since", cached_entry["last_modified"])

    attempts = max(1, int(retries))
    last_err: Exception | None = None

    for attempt in range(attempts):
        req = urllib.request.Request(url, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200) or 200
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                content_type = resp_headers.get("content-type", "").lower()

                if max_bytes is not None:
                    cl = resp_headers.get("content-length")
                    if cl and cl.strip().isdigit() and int(cl.strip()) > max_bytes:
                        raise SizeLimitError(
                            f"Download Content-Length ({cl} bytes) exceeded max_bytes ({max_bytes}) for {url}"
                        )

                chunks: list[bytes] = []
                total = 0
                while True:
                    buf = resp.read(65536)
                    if not buf:
                        break
                    total += len(buf)
                    if max_bytes is not None and total > max_bytes:
                        raise SizeLimitError(
                            f"Download exceeded max_bytes ({max_bytes} bytes) for {url}"
                        )
                    chunks.append(buf)
                data = b"".join(chunks)

                etag = resp_headers.get("etag")
                last_mod = resp_headers.get("last-modified")
                if cache_path and cached_blob and (etag or last_mod):
                    try:
                        atomic_write_bytes(cached_blob, data)
                        cache_map[url] = {
                            "etag": etag,
                            "last_modified": last_mod,
                            "content_type": content_type,
                            "bytes": len(data),
                            "cached_at": int(time.time()),
                        }
                        atomic_write_json(cache_path, cache_map)
                    except OSError:
                        pass

                return FetchResult(
                    url=resp.geturl() or url,
                    status=status,
                    data=data,
                    content_type=content_type,
                    headers=resp_headers,
                    from_cache=False,
                    not_modified=False,
                    etag=etag,
                    last_modified=last_mod,
                )

        except urllib.error.HTTPError as e:
            if e.code == 304 and cached_entry and cached_blob and cached_blob.exists():
                data = cached_blob.read_bytes()
                return FetchResult(
                    url=url,
                    status=304,
                    data=data,
                    content_type=cached_entry.get("content_type", ""),
                    headers={k.lower(): v for k, v in (e.headers.items() if e.headers else [])},
                    from_cache=True,
                    not_modified=True,
                    etag=cached_entry.get("etag"),
                    last_modified=cached_entry.get("last_modified"),
                )

            last_err = e
            is_retryable = e.code in RETRYABLE_HTTP_CODES
            wait_sec: float | None = None
            if e.code == 429:
                wait_sec = _parse_retry_after(e.headers.get("Retry-After") if e.headers else None)
            elif e.code == 403:
                rl, ra = _is_rate_limit_403(e.headers)
                if rl:
                    is_retryable = True
                    wait_sec = ra

            if is_retryable and attempt + 1 < attempts:
                delay = wait_sec if wait_sec is not None else min(backoff_base * (2 ** attempt), MAX_RETRY_AFTER_SEC)
                time.sleep(delay)
                continue
            raise

        except SizeLimitError:
            raise

        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_err = e
            if attempt + 1 < attempts:
                delay = min(backoff_base * (2 ** attempt), MAX_RETRY_AFTER_SEC)
                time.sleep(delay)
                continue
            raise

    if last_err is not None:
        raise last_err
    raise RuntimeError(f"Failed to fetch {url}")
