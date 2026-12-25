#!/usr/bin/env python3
"""Fetch and convert GitHub repositories, trees, or single files into clean ATX Markdown
for the universal RAG / local KB ingestion pipeline.

Supports:
  - https://github.com/<owner>/<repo>[.git][/]
  - https://github.com/<owner>/<repo>/tree/<ref>[/<subpath>]
  - https://github.com/<owner>/<repo>/blob/<ref>/<filepath>
  - https://raw.githubusercontent.com/<owner>/<repo>/<ref>/<filepath>

Transport (public repos work without auth; uses GITHUB_TOKEN env var if set):
  - Single blob/raw: direct raw.githubusercontent.com fetch (API fallback).
  - Repo/tree: single-request tarball via codeload.github.com (fallback to
    api.github.com tarball, then shallow git clone).
"""

from __future__ import annotations

import argparse
import base64
import fnmatch
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.parse
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from http_fetch import fetch_url
from typing import Any

USER_AGENT = "UniversalAgent-KB-GitHubAdapter/1.0"

DEFAULT_MAX_FILES = 60
DEFAULT_MAX_FILE_BYTES = 200_000
DEFAULT_MAX_TOTAL_CHARS = 400_000
DEFAULT_MAX_TARBALL_BYTES = 50_000_000

VALID_MODES = ("docs", "docs+specs", "code", "all")

# Non-repo top-level paths on github.com that should stay normal web pages
NON_REPO_OWNERS = {
    "about", "account", "apps", "blog", "codespaces", "collections",
    "contact", "customer-stories", "enterprise", "events", "explore",
    "features", "issues", "login", "marketplace", "new", "notifications",
    "orgs", "organizations", "pricing", "pulls", "search", "security",
    "settings", "signup", "site", "sponsors", "team", "topics", "trending",
    "users", "watching",
}

EXCLUDED_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "bower_components",
    "dist", "build", "out", "target", "vendor", "third_party", "pods",
    ".venv", "venv", "env", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".tox", ".nox", ".next", ".nuxt", ".cache", "coverage",
    ".idea", ".vscode", ".gradle", ".terraform",
}

EXCLUDED_FILENAMES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
    "cargo.lock", "go.sum", "composer.lock", "gemfile.lock", "uv.lock",
    "bun.lock", "bun.lockb", "pipfile.lock", "flake.lock", "shrinkwrap.json",
    ".ds_store", "thumbs.db",
}

EXCLUDED_SUFFIXES = (
    ".min.js", ".min.css", ".bundle.js", ".map",
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".bmp", ".tiff", ".psd",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".zst",
    ".woff", ".woff2", ".ttf", ".eot", ".otf",
    ".mp4", ".mp3", ".wav", ".ogg", ".mov", ".avi", ".mkv", ".webm", ".flac",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".o", ".a", ".lib",
    ".pyc", ".pyo", ".class", ".jar", ".war", ".wasm",
    ".sqlite", ".sqlite3", ".db", ".parquet", ".arrow", ".pkl", ".pickle",
    ".pt", ".pth", ".onnx", ".safetensors", ".ckpt", ".h5", ".hdf5",
)

DOC_DIRS = {
    "docs", "doc", "documentation", "guides", "guide",
    "spec", "specs", "adr", "adrs", "rfcs", "rfc",
    "wiki", "prompts", "skills", "agents",
}

SPEC_DIRS = DOC_DIRS | {"api", "apis", "schema", "schemas", "openapi", "contracts"}

DOC_EXTS = {".md", ".mdx", ".markdown", ".rst", ".txt", ".adoc"}

SPEC_EXTS = {
    ".yaml", ".yml", ".json", ".toml", ".proto",
    ".graphql", ".gql", ".sql", ".avsc", ".xml",
}

CODE_EXTS = {
    ".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".go", ".rs", ".java", ".kt", ".kts", ".cs", ".cpp", ".cc", ".c", ".h", ".hpp",
    ".rb", ".php", ".swift", ".scala", ".sh", ".bash", ".zsh", ".ps1",
    ".tf", ".hcl", ".css", ".scss", ".less", ".html", ".htm", ".vue", ".svelte",
    ".r", ".jl", ".lua", ".pl", ".ex", ".exs", ".erl", ".clj", ".dart",
}

CODE_FILENAMES = {"dockerfile", "makefile", "justfile", "procfile", "cmakelists.txt"}

ROOT_DOC_PREFIXES = (
    "readme", "architecture", "design", "overview",
    "contributing", "changelog", "roadmap", "security", "faq",
)

LANG_BY_EXT = {
    ".py": "python", ".pyi": "python",
    ".ts": "typescript", ".tsx": "tsx",
    ".js": "javascript", ".jsx": "jsx", ".mjs": "javascript", ".cjs": "javascript",
    ".go": "go", ".rs": "rust", ".java": "java", ".kt": "kotlin", ".cs": "csharp",
    ".cpp": "cpp", ".cc": "cpp", ".c": "c", ".h": "c", ".hpp": "cpp",
    ".rb": "ruby", ".php": "php", ".swift": "swift", ".scala": "scala",
    ".sh": "bash", ".bash": "bash", ".zsh": "bash", ".ps1": "powershell",
    ".sql": "sql", ".yaml": "yaml", ".yml": "yaml", ".json": "json",
    ".toml": "toml", ".xml": "xml", ".html": "html", ".htm": "html",
    ".css": "css", ".scss": "scss", ".proto": "protobuf",
    ".graphql": "graphql", ".gql": "graphql", ".tf": "hcl", ".hcl": "hcl",
    ".rst": "rst", ".txt": "text", ".adoc": "asciidoc",
}


def _auth_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"
    if extra:
        headers.update(extra)
    return headers


def parse_github_url(url: str) -> dict[str, Any] | None:
    """Parse a GitHub repo, tree, blob, or raw URL. Returns None if not a supported GitHub target."""
    if not url or not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw.startswith(("http://", "https://")):
        return None

    parsed = urllib.parse.urlsplit(raw)
    host = (parsed.hostname or "").lower()
    if host == "www.github.com":
        host = "github.com"

    parts = [urllib.parse.unquote(p) for p in parsed.path.split("/") if p]

    if host == "raw.githubusercontent.com":
        if len(parts) < 4:
            return None
        owner, repo = parts[0], parts[1]
        if repo.endswith(".git"):
            repo = repo[:-4]
        if len(parts) >= 6 and parts[2] == "refs" and parts[3] in ("heads", "tags"):
            ref = parts[4]
            filepath = "/".join(parts[5:])
        else:
            ref = parts[2]
            filepath = "/".join(parts[3:])
        if not owner or not repo or not ref or not filepath:
            return None
        canonical = f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{filepath}"
        return {
            "kind": "raw",
            "owner": owner,
            "repo": repo,
            "ref": ref,
            "subpath": filepath,
            "canonical_url": canonical,
            "repo_url": f"https://github.com/{owner}/{repo}",
        }

    if host != "github.com":
        return None
    if len(parts) < 2:
        return None

    owner = parts[0]
    if owner.lower() in NON_REPO_OWNERS:
        return None
    repo = parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not owner or not repo:
        return None

    if len(parts) == 2:
        canonical = f"https://github.com/{owner}/{repo}"
        return {
            "kind": "repo",
            "owner": owner,
            "repo": repo,
            "ref": None,
            "subpath": "",
            "canonical_url": canonical,
            "repo_url": canonical,
        }

    section = parts[2].lower()
    if section == "tree" and len(parts) >= 4:
        ref = parts[3]
        subpath = "/".join(parts[4:]).strip("/")
        canonical = f"https://github.com/{owner}/{repo}/tree/{ref}" + (f"/{subpath}" if subpath else "")
        return {
            "kind": "tree",
            "owner": owner,
            "repo": repo,
            "ref": ref,
            "subpath": subpath,
            "canonical_url": canonical,
            "repo_url": f"https://github.com/{owner}/{repo}",
        }

    if section == "blob" and len(parts) >= 5:
        ref = parts[3]
        filepath = "/".join(parts[4:]).strip("/")
        canonical = f"https://github.com/{owner}/{repo}/blob/{ref}/{filepath}"
        return {
            "kind": "blob",
            "owner": owner,
            "repo": repo,
            "ref": ref,
            "subpath": filepath,
            "canonical_url": canonical,
            "repo_url": f"https://github.com/{owner}/{repo}",
        }

    return None


def is_github_url(url: str) -> bool:
    return parse_github_url(url) is not None


def normalize_github_url(url: str) -> str:
    info = parse_github_url(url)
    return info["canonical_url"] if info else url.strip().rstrip("/")


def _http_get_bytes(url: str, timeout: int = 30, max_bytes: int | None = None, extra_headers: dict[str, str] | None = None) -> bytes:
    res = fetch_url(
        url,
        headers=_auth_headers(extra_headers),
        timeout=timeout,
        retries=3,
        max_bytes=max_bytes,
    )
    return res.data


def _is_binary_bytes(data: bytes) -> bool:
    return b"\x00" in data[:4096]


def _is_excluded_path(rel_path: str) -> bool:
    parts = [p for p in rel_path.split("/") if p]
    if not parts:
        return True
    for d in parts[:-1]:
        if d.lower() in EXCLUDED_DIRS:
            return True
    fname = parts[-1].lower()
    if fname in EXCLUDED_FILENAMES:
        return True
    if fname.endswith(EXCLUDED_SUFFIXES):
        return True
    return False


def _matches_include_globs(rel_path: str, include_globs: list[str]) -> bool:
    fname = rel_path.rsplit("/", 1)[-1]
    for pat in include_globs:
        if fnmatch.fnmatch(rel_path, pat) or fnmatch.fnmatch(fname, pat):
            return True
    return False


def _should_include_file(rel_path: str, mode: str, include_globs: list[str] | None = None) -> bool:
    if _is_excluded_path(rel_path):
        return False
    if include_globs:
        return _matches_include_globs(rel_path, include_globs)

    parts = [p for p in rel_path.split("/") if p]
    fname = parts[-1]
    low_name = fname.lower()
    ext = Path(low_name).suffix
    dir_parts = {p.lower() for p in parts[:-1]}

    if mode in ("docs", "docs+specs") and (low_name.startswith("license") or low_name.startswith("copying")):
        return False

    if mode == "all":
        return True

    is_root_doc = len(parts) == 1 and any(low_name.startswith(pref) for pref in ROOT_DOC_PREFIXES)
    is_doc_ext = ext in DOC_EXTS
    in_doc_dir = bool(dir_parts & DOC_DIRS)
    in_spec_dir = bool(dir_parts & SPEC_DIRS)

    if mode == "docs":
        if is_root_doc or is_doc_ext:
            return True
        if in_doc_dir and ext in (DOC_EXTS | {".yaml", ".yml", ".json"}):
            return True
        if in_spec_dir and ext in {".yaml", ".yml", ".json"}:
            return True
        return False

    if mode == "docs+specs":
        if is_root_doc or is_doc_ext or ext in SPEC_EXTS:
            return True
        if in_spec_dir and ext in (DOC_EXTS | SPEC_EXTS):
            return True
        return False

    if mode == "code":
        if is_root_doc or is_doc_ext or ext in SPEC_EXTS or ext in CODE_EXTS or low_name in CODE_FILENAMES:
            return True
        return False

    return False


def _file_priority(rel_path: str) -> tuple[int, int, str]:
    parts = [p for p in rel_path.split("/") if p]
    fname = parts[-1].lower()
    ext = Path(fname).suffix
    dir_parts = [p.lower() for p in parts[:-1]]

    if len(parts) == 1 and fname.startswith("readme"):
        return (0, 0, rel_path.lower())
    if len(parts) == 1 and any(fname.startswith(p) for p in ROOT_DOC_PREFIXES[1:]):
        return (1, 0, rel_path.lower())
    if any(d in DOC_DIRS for d in dir_parts):
        sub_prio = 0 if (fname.startswith("readme") or fname.startswith("index.")) else 1
        return (2, sub_prio, rel_path.lower())
    if ext in {".md", ".mdx", ".markdown", ".rst"}:
        sub_prio = 0 if fname.startswith("readme") else 1
        return (3, sub_prio, rel_path.lower())
    if ext in SPEC_EXTS:
        return (4, len(parts), rel_path.lower())
    return (5, len(parts), rel_path.lower())


def _normalize_markdown_headings(text: str, shift: int = 2) -> str:
    """Shift ATX headings in embedded Markdown files down so outer '## <path>' remains primary."""
    out: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_re = re.compile(r"^(\x60{3,}|~{3,})")
    heading_re = re.compile(r"^(#{1,6})(\s+.*)$")
    for line in text.splitlines():
        stripped = line.lstrip()
        m_fence = fence_re.match(stripped)
        if m_fence:
            tok = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_char = tok[0]
                fence_len = len(tok)
            elif tok[0] == fence_char and len(tok) >= fence_len and stripped[len(tok):].strip() == "":
                in_fence = False
            out.append(line)
            continue
        if not in_fence:
            m_h = heading_re.match(line)
            if m_h:
                new_lvl = min(6, len(m_h.group(1)) + shift)
                out.append("#" * new_lvl + m_h.group(2))
                continue
        out.append(line)
    cleaned = "\n".join(out)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def _render_file_section(rel_path: str, text: str) -> str:
    ext = Path(rel_path).suffix.lower()
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if ext in {".md", ".mdx", ".markdown"}:
        body = _normalize_markdown_headings(text, shift=2)
        return f"## {rel_path}\n\n{body}"
    lang = LANG_BY_EXT.get(ext, "")
    if not lang:
        lname = Path(rel_path).name.lower()
        if lname == "dockerfile":
            lang = "dockerfile"
        elif lname == "makefile":
            lang = "makefile"
    bt = "\x60"
    fence = (bt * 4) if (bt * 3) in text else (bt * 3)
    return f"## {rel_path}\n\n{fence}{lang}\n{text}\n{fence}"


def _fetch_single_file(info: dict[str, Any], timeout: int, max_file_bytes: int) -> tuple[str, str, str]:
    """Fetch a single blob/raw file. Returns (text, resolved_ref, transport)."""
    owner, repo = info["owner"], info["repo"]
    ref, filepath = info["ref"], info["subpath"]

    candidates = [(ref, filepath)]
    path_segs = filepath.split("/")
    if len(path_segs) > 1:
        candidates.append((f"{ref}/{path_segs[0]}", "/".join(path_segs[1:])))

    last_err: Exception | None = None
    for cand_ref, cand_path in candidates:
        raw_url = (
            f"https://raw.githubusercontent.com/{owner}/{repo}/"
            f"{urllib.parse.quote(cand_ref, safe='/')}/{urllib.parse.quote(cand_path, safe='/')}"
        )
        try:
            data = _http_get_bytes(raw_url, timeout=timeout, max_bytes=max_file_bytes + 65536)
            truncated = len(data) > max_file_bytes
            if truncated:
                data = data[:max_file_bytes]
            if _is_binary_bytes(data):
                raise ValueError(f"Binary file cannot be extracted as text: {cand_path}")
            txt = data.decode("utf-8", errors="replace")
            if truncated:
                kb = max(1, max_file_bytes // 1000)
                txt += f"\n\n<!-- [TRUNCATED >{kb}KB] -->"
            return txt, cand_ref, "raw"
        except Exception as e:
            last_err = e

    api_url = (
        f"https://api.github.com/repos/{owner}/{repo}/contents/"
        f"{urllib.parse.quote(filepath, safe='/')}?ref={urllib.parse.quote(ref or '', safe='')}"
    )
    try:
        raw_json = _http_get_bytes(
            api_url,
            timeout=timeout,
            max_bytes=max_file_bytes * 2,
            extra_headers={"Accept": "application/vnd.github+json"},
        )
        payload = json.loads(raw_json.decode("utf-8"))
        if isinstance(payload, dict) and payload.get("encoding") == "base64" and payload.get("content"):
            data = base64.b64decode(payload["content"])
            if _is_binary_bytes(data):
                raise ValueError(f"Binary file cannot be extracted as text: {filepath}")
            truncated = len(data) > max_file_bytes
            txt = data[:max_file_bytes].decode("utf-8", errors="replace")
            if truncated:
                kb = max(1, max_file_bytes // 1000)
                txt += f"\n\n<!-- [TRUNCATED >{kb}KB] -->"
            return txt, ref, "github_api"
    except Exception as e:
        last_err = e

    raise RuntimeError(f"Failed to fetch GitHub file {info['canonical_url']}: {last_err}")


def _extract_files_from_tarball_bytes(
    tar_bytes: bytes,
    subpath: str,
    mode: str,
    include_globs: list[str] | None,
    max_file_bytes: int,
) -> tuple[list[tuple[str, str]], int, int]:
    """Read matching text files from a GitHub tarball. Returns (files, skipped_size, total_candidates)."""
    sub_prefix = subpath.strip("/")
    matched: list[tuple[str, str]] = []
    skipped_size = 0
    total_candidates = 0

    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            parts = member.name.split("/", 1)
            if len(parts) < 2 or not parts[1]:
                continue
            rel = parts[1]
            if sub_prefix:
                if rel == sub_prefix:
                    rel_in_scope = Path(rel).name
                elif rel.startswith(sub_prefix + "/"):
                    rel_in_scope = rel[len(sub_prefix) + 1:]
                else:
                    continue
            else:
                rel_in_scope = rel

            if not _should_include_file(rel_in_scope, mode=mode, include_globs=include_globs):
                continue

            total_candidates += 1
            if member.size > max_file_bytes:
                skipped_size += 1
                continue

            fobj = tf.extractfile(member)
            if fobj is None:
                continue
            data = fobj.read(max_file_bytes + 1)
            if len(data) > max_file_bytes:
                skipped_size += 1
                continue
            if _is_binary_bytes(data):
                continue
            text = data.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            matched.append((rel, text))

    return matched, skipped_size, total_candidates


def _fetch_via_git_clone(
    owner: str,
    repo: str,
    ref: str | None,
    subpath: str,
    mode: str,
    include_globs: list[str] | None,
    max_file_bytes: int,
    timeout: int,
) -> tuple[list[tuple[str, str]], int, int]:
    """Fallback shallow clone into a temporary directory."""
    git_bin = shutil.which("git")
    if not git_bin:
        raise RuntimeError("git binary not available for fallback clone")
    repo_url = f"https://github.com/{owner}/{repo}.git"
    tmpdir = tempfile.mkdtemp(prefix="gh_ingest_")
    try:
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        is_commit_sha = bool(ref and re.fullmatch(r"[0-9a-fA-F]{7,40}", ref))
        if ref and not is_commit_sha:
            cmd = [git_bin, "clone", "--depth", "1", "--single-branch", "--branch", ref, repo_url, tmpdir]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        else:
            cmd = [git_bin, "clone", "--depth", "1", repo_url, tmpdir]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
            if proc.returncode == 0 and is_commit_sha and ref:
                fproc = subprocess.run(
                    [git_bin, "-C", tmpdir, "fetch", "--depth", "1", "origin", ref],
                    capture_output=True, text=True, timeout=timeout, env=env,
                )
                target_ref = "FETCH_HEAD" if fproc.returncode == 0 else ref
                cproc = subprocess.run(
                    [git_bin, "-C", tmpdir, "checkout", target_ref],
                    capture_output=True, text=True, timeout=timeout, env=env,
                )
                if cproc.returncode != 0:
                    raise RuntimeError(f"git checkout {ref} failed: {(cproc.stderr or cproc.stdout).strip()[:300]}")
        if proc.returncode != 0:
            raise RuntimeError(f"git clone failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()[:300]}")

        root = Path(tmpdir)
        scope_root = (root / subpath) if subpath else root
        if not scope_root.exists():
            raise FileNotFoundError(f"Subpath not found in repo: {subpath}")

        matched: list[tuple[str, str]] = []
        skipped_size = 0
        total_candidates = 0
        sub_prefix = subpath.strip("/")

        for fp in scope_root.rglob("*"):
            if not fp.is_file():
                continue
            rel = fp.relative_to(root).as_posix()
            rel_in_scope = rel[len(sub_prefix) + 1:] if (sub_prefix and rel.startswith(sub_prefix + "/")) else rel
            if not _should_include_file(rel_in_scope, mode=mode, include_globs=include_globs):
                continue
            total_candidates += 1
            if fp.stat().st_size > max_file_bytes:
                skipped_size += 1
                continue
            data = fp.read_bytes()
            if _is_binary_bytes(data):
                continue
            text = data.decode("utf-8", errors="replace").strip()
            if text:
                matched.append((rel, text))
        return matched, skipped_size, total_candidates
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _fetch_repo_files(
    info: dict[str, Any],
    mode: str,
    include_globs: list[str] | None,
    max_file_bytes: int,
    timeout: int,
) -> tuple[list[tuple[str, str]], int, int, str, str]:
    """Fetch repo/tree files via tarball (primary) or git clone (fallback)."""
    owner, repo = info["owner"], info["repo"]
    ref = info["ref"]
    subpath = info["subpath"]

    candidates: list[tuple[str | None, str]] = [(ref, subpath)]
    if ref and subpath and "/" in subpath:
        first, rest = subpath.split("/", 1)
        candidates.append((f"{ref}/{first}", rest))
    elif ref and subpath:
        candidates.append((f"{ref}/{subpath}", ""))

    last_err: Exception | None = None
    for cand_ref, cand_sub in candidates:
        tarball_urls: list[tuple[str, str]] = []
        if cand_ref:
            qref = urllib.parse.quote(cand_ref, safe="/")
            tarball_urls.append((f"https://codeload.github.com/{owner}/{repo}/tar.gz/{qref}", "codeload_tarball"))
            tarball_urls.append((f"https://api.github.com/repos/{owner}/{repo}/tarball/{qref}", "api_tarball"))
        else:
            tarball_urls.append((f"https://codeload.github.com/{owner}/{repo}/tar.gz/HEAD", "codeload_tarball"))
            tarball_urls.append((f"https://api.github.com/repos/{owner}/{repo}/tarball", "api_tarball"))

        for tb_url, transport in tarball_urls:
            try:
                tb_bytes = _http_get_bytes(tb_url, timeout=timeout, max_bytes=DEFAULT_MAX_TARBALL_BYTES)
                files, skipped_size, total_cand = _extract_files_from_tarball_bytes(
                    tb_bytes,
                    subpath=cand_sub,
                    mode=mode,
                    include_globs=include_globs,
                    max_file_bytes=max_file_bytes,
                )
                return files, skipped_size, total_cand, (cand_ref or "HEAD"), transport
            except Exception as e:
                last_err = e

    try:
        files, skipped_size, total_cand = _fetch_via_git_clone(
            owner=owner,
            repo=repo,
            ref=ref,
            subpath=subpath,
            mode=mode,
            include_globs=include_globs,
            max_file_bytes=max_file_bytes,
            timeout=max(timeout, 45),
        )
        return files, skipped_size, total_cand, (ref or "HEAD"), "git_clone"
    except Exception as e:
        raise RuntimeError(
            f"Failed to fetch GitHub repository {info['canonical_url']} "
            f"(tarball error: {last_err}; git fallback: {e})"
        )


def extract_github_url(
    url: str,
    mode: str = "docs",
    max_files: int = DEFAULT_MAX_FILES,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_total_chars: int = DEFAULT_MAX_TOTAL_CHARS,
    include_globs: list[str] | None = None,
    timeout: int = 30,
    allow_all_fallback: bool = False,
) -> dict[str, Any]:
    """Fetch a GitHub repo, tree, blob, or raw URL and return clean ATX Markdown."""
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported github mode '{mode}'. Choose from: {', '.join(VALID_MODES)}")

    info = parse_github_url(url)
    if not info:
        raise ValueError(f"Not a supported GitHub repository/file URL: {url}")

    owner, repo = info["owner"], info["repo"]
    canonical_url = info["canonical_url"]

    if info["kind"] in ("blob", "raw"):
        text, resolved_ref, transport = _fetch_single_file(info, timeout=timeout, max_file_bytes=max_file_bytes)
        if len(text) > max_total_chars:
            text = text[:max_total_chars] + "\n\n<!-- truncated at max_total_chars -->"
        header = "\n".join([
            f"# {owner}/{repo} — {info['subpath']}",
            "",
            f"- **source_url:** {canonical_url}",
            f"- **repo:** {info['repo_url']}",
            f"- **ref:** {resolved_ref}",
            f"- **file:** {info['subpath']}",
            f"- **transport:** {transport}",
            "",
        ])
        body = header + "\n" + _render_file_section(info["subpath"], text)
        return {
            "source": canonical_url,
            "type": "github_file",
            "content": body.strip(),
            "pages_crawled": 1,
            "github": {
                "owner": owner,
                "repo": repo,
                "ref": resolved_ref,
                "subpath": info["subpath"],
                "mode": "file",
                "files_included": 1,
                "transport": transport,
            },
        }

    raw_files, skipped_size, total_candidates, resolved_ref, transport = _fetch_repo_files(
        info=info,
        mode=mode,
        include_globs=include_globs,
        max_file_bytes=max_file_bytes,
        timeout=timeout,
    )

    effective_mode = mode
    if not raw_files and mode == "docs" and not include_globs:
        if allow_all_fallback:
            raw_files, skipped_size, total_candidates, resolved_ref, transport = _fetch_repo_files(
                info=info,
                mode="all",
                include_globs=None,
                max_file_bytes=max_file_bytes,
                timeout=timeout,
            )
            effective_mode = "all (docs-fallback)"
        else:
            print(
                f"[WARN] No documentation files matched in mode='docs' for {canonical_url}. "
                f"Not falling back to mode='all' automatically; pass --mode all or --allow-all-fallback if code files are intended.",
                file=sys.stderr,
            )

    raw_files.sort(key=lambda item: _file_priority(item[0]))

    included_sections: list[str] = []
    included_paths: list[str] = []
    used_chars = 0
    skipped_cap = 0

    for rel_path, text in raw_files:
        if len(included_paths) >= max_files:
            skipped_cap += 1
            continue
        section = _render_file_section(rel_path, text)
        if used_chars + len(section) > max_total_chars:
            remaining = max_total_chars - used_chars
            if not included_paths and remaining > 200:
                section = section[:remaining] + "\n\n<!-- truncated at max_total_chars -->"
            else:
                skipped_cap += 1
                continue
        included_paths.append(rel_path)
        included_sections.append(section)
        used_chars += len(section)

    title = f"# {owner}/{repo}" + (f" — {info['subpath']}" if info["subpath"] else "")
    meta_lines = [
        title,
        "",
        f"- **source_url:** {canonical_url}",
        f"- **repo:** {info['repo_url']}",
        f"- **ref:** {resolved_ref}",
    ]
    if info["subpath"]:
        meta_lines.append(f"- **subpath:** {info['subpath']}")
    meta_lines.extend([
        f"- **mode:** {effective_mode}",
        f"- **files_included:** {len(included_paths)} (matched={total_candidates}, skipped_by_cap={skipped_cap}, skipped_by_size={skipped_size})",
        f"- **transport:** {transport}",
        "",
        "## File Tree",
        "",
    ])
    bt = "\x60"
    if included_paths:
        for p in included_paths:
            meta_lines.append(f"- {bt}{p}{bt}")
    else:
        meta_lines.append("- *(no matching text files found)*")

    full_md = "\n".join(meta_lines)
    if included_sections:
        full_md += "\n\n---\n\n" + "\n\n---\n\n".join(included_sections)

    return {
        "source": canonical_url,
        "type": "github",
        "content": full_md.strip(),
        "pages_crawled": len(included_paths),
        "github": {
            "owner": owner,
            "repo": repo,
            "ref": resolved_ref,
            "subpath": info["subpath"],
            "mode": effective_mode,
            "files_included": len(included_paths),
            "files_matched": total_candidates,
            "skipped_by_cap": skipped_cap,
            "skipped_by_size": skipped_size,
            "transport": transport,
            "files": included_paths,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch a GitHub repo, tree, blob, or raw URL into clean ATX Markdown."
    )
    parser.add_argument("url", help="GitHub URL (repo, /tree/..., /blob/..., or raw.githubusercontent.com)")
    parser.add_argument("-o", "--out", default=None, help="Output .md file path (default: stdout)")
    parser.add_argument("--mode", default="docs", choices=VALID_MODES, help="File selection mode (default: docs)")
    parser.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES, help=f"Max files to include (default: {DEFAULT_MAX_FILES})")
    parser.add_argument("--max-file-bytes", type=int, default=DEFAULT_MAX_FILE_BYTES, help=f"Max bytes per file (default: {DEFAULT_MAX_FILE_BYTES})")
    parser.add_argument("--max-total-chars", type=int, default=DEFAULT_MAX_TOTAL_CHARS, help=f"Max total output chars (default: {DEFAULT_MAX_TOTAL_CHARS})")
    parser.add_argument("--include", action="append", default=None, help="Glob pattern to include (repeatable, overrides mode filter)")
    parser.add_argument("--timeout", type=int, default=30, help="HTTP timeout in seconds (default: 30)")
    parser.add_argument("--allow-all-fallback", action="store_true", help="Allow falling back from mode='docs' to mode='all' when 0 docs match")
    args = parser.parse_args(argv)

    doc = extract_github_url(
        args.url,
        mode=args.mode,
        max_files=args.max_files,
        max_file_bytes=args.max_file_bytes,
        max_total_chars=args.max_total_chars,
        include_globs=args.include,
        timeout=args.timeout,
        allow_all_fallback=args.allow_all_fallback,
    )
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(doc["content"] + "\n", encoding="utf-8")
        gh = doc["github"]
        print(
            f"WROTE {out_p} ({len(doc['content'])} chars, files={gh['files_included']}, "
            f"mode={gh['mode']}, transport={gh['transport']}, source={doc['source']})"
        )
    else:
        print(doc["content"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
