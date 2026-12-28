"""Which site pages a change touched, for Admin > Deploys "What changed".

Each bullet links to the page(s) its PR changed. Worked out from:
  * the files each commit changed under web-app/frontend/src (GIT_CHANGED.txt
    in a release image, written by deploy/write-git-facts.sh; git in a checkout)
  * the frontend's own imports: a changed component is followed up to the
    page files (pages/**) that use it
  * App.jsx routes: page file -> address on the site
A file used by more than MAX_PAGES_PER_FILE pages (a shared button, the API
client) says nothing about where to look, so it adds no link. Server-only
changes get no link. Everything is read from local files, once per worker.
"""

from __future__ import annotations

import logging
import re
import subprocess
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_PREFIX = "web-app/frontend/src/"
GIT_CHANGED_FILE = "GIT_CHANGED.txt"
MAX_PAGES_PER_FILE = 3
MAX_LINKS = 3
EXTS = (".jsx", ".js", ".tsx", ".ts")

# Pages reached only through an address with a player id etc.
PARAM_PAGE_FALLBACK = {"pages/Player": "/me"}

_IMPORT = re.compile(
    r"""(?:from\s+['"]([^'"]+)['"]|import\(\s*['"]([^'"]+)['"]\s*\)|^\s*import\s+['"]([^'"]+)['"])""",
    re.M,
)
_LAZY = re.compile(r"""const\s+(\w+)\s*=\s*lazyPage\(\s*\(\)\s*=>\s*import\(\s*['"]@/([^'"]+)['"]""")
_STATIC = re.compile(r"""^import\s+(\w+)\s+from\s+['"]@/([^'"]+)['"]""", re.M)
_ROUTE = re.compile(
    r"""\{\s*(?:path:\s*(?:'([^']*)'|(ES_BASE))|(index):\s*true)\s*,\s*element:\s*(.*?)\s*\}\s*,?\s*$""",
    re.M,
)
_TAG = re.compile(r"<(\w+)")


def _strip_ext(rel: str) -> str:
    for ext in EXTS:
        if rel.endswith(ext):
            return rel[: -len(ext)]
    return rel


def _resolve(spec: str, importer: str, known: set[str]) -> str | None:
    """Import specifier -> module key (path under src, no extension)."""
    if spec.startswith("@/"):
        base = spec[2:]
    elif spec.startswith("."):
        parts = importer.split("/")[:-1]
        for bit in spec.split("/"):
            if bit == "..":
                if parts:
                    parts.pop()
            elif bit not in (".", ""):
                parts.append(bit)
        base = "/".join(parts)
    else:
        return None  # a package
    base = _strip_ext(base)
    if base in known:
        return base
    if f"{base}/index" in known:
        return f"{base}/index"
    return None


def build_index(src: Path) -> tuple[dict[str, set[str]], dict[str, str]]:
    """(module -> modules importing it, page module -> site address)."""
    files = {}
    for path in src.rglob("*"):
        if path.suffix in EXTS and "__tests__" not in path.parts and ".test." not in path.name:
            files[_strip_ext(path.relative_to(src).as_posix())] = path
    known = set(files)
    importers: dict[str, set[str]] = {}
    for mod, path in files.items():
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for m in _IMPORT.finditer(text):
            target = _resolve(next(g for g in m.groups() if g), mod, known)
            if target and target != mod:
                importers.setdefault(target, set()).add(mod)
    return importers, _routes(src / "App.jsx")


def _routes(app: Path) -> dict[str, str]:
    try:
        text = app.read_text(encoding="utf-8")
    except OSError:
        return {}
    comp = {name: _strip_ext(mod) for name, mod in _LAZY.findall(text)}
    comp.update({name: _strip_ext(mod) for name, mod in _STATIC.findall(text)})
    es_base = (re.search(r"ES_BASE\s*=\s*'([^']+)'", _read(app.parent / "utils" / "explorerSite.js")) or [None, None])[1]
    static, with_params = {}, {}
    for path, is_es_base, is_index, element in _ROUTE.findall(text):
        if "Navigate" in element or "Redirect" in element:
            continue
        if is_es_base or is_index:
            path = es_base
        elif path and not path.startswith("/"):
            if path == "*" or not es_base:
                continue
            path = f"{es_base}/{path}"  # the only nested route list is the Explorer site
        if not path or "*" in path:
            continue
        pages = [comp[t] for t in _TAG.findall(element) if comp.get(t, "").startswith("pages/")]
        if not pages:
            continue
        page = pages[-1]
        target = with_params if ":" in path else static
        target.setdefault(page, path)
    static_paths = set(static.values())
    for page, path in with_params.items():
        if page in static:
            continue
        if page in PARAM_PAGE_FALLBACK:
            static[page] = PARAM_PAGE_FALLBACK[page]
            continue
        # /top-8/:folder -> /top-8 when that is a real page
        head = path.split("/:")[0]
        if head in static_paths:
            static[page] = head
    return static


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def pages_for_module(mod: str, importers: dict[str, set[str]]) -> set[str]:
    """Page modules that are, or (through imports) use, this module."""
    if mod.startswith("pages/"):
        return {mod}
    seen, todo, pages = {mod}, [mod], set()
    while todo:
        cur = todo.pop()
        for parent in importers.get(cur, ()):
            if parent in seen:
                continue
            seen.add(parent)
            if parent.startswith("pages/"):
                pages.add(parent)
            elif parent != "App" and parent != "main":
                todo.append(parent)
    return pages


def parse_changed(text: str) -> dict[str, list[str]]:
    """'\\x1e<sha>\\n<file>\\n<file>...' records -> {sha: [files]}."""
    out = {}
    for record in text.split("\x1e"):
        lines = [l.strip() for l in record.strip().splitlines() if l.strip()]
        if lines:
            out[lines[0]] = lines[1:]
    return out


def load_changed(repo_root: Path = REPO_ROOT) -> dict[str, list[str]]:
    try:
        if (repo_root / ".git").exists():
            text = subprocess.run(
                ["git", "-C", str(repo_root), "log", "HEAD", "--first-parent", "--since=30 days ago",
                 "--format=%x1e%H", "--name-only", "--", SRC_PREFIX],
                capture_output=True, text=True, timeout=10, check=True,
            ).stdout
        else:
            text = _read(repo_root / GIT_CHANGED_FILE)
    except Exception:
        logger.warning("changed files lookup failed", exc_info=True)
        return {}
    return parse_changed(text)


@lru_cache(maxsize=1)
def _facts(repo_root: Path = REPO_ROOT):
    try:
        importers, routes = build_index(repo_root / SRC_PREFIX)
    except Exception:
        logger.warning("frontend index failed", exc_info=True)
        importers, routes = {}, {}
    return load_changed(repo_root), importers, routes


def links_for_files(files: list[str], importers, routes) -> list[str]:
    """Site addresses for one commit's changed files, pages changed directly first."""
    direct, via = [], []
    for f in files:
        if not f.startswith(SRC_PREFIX) or "__tests__" in f:
            continue
        mod = _strip_ext(f[len(SRC_PREFIX):])
        pages = pages_for_module(mod, importers)
        if len(pages) > MAX_PAGES_PER_FILE:
            continue
        (direct if mod.startswith("pages/") else via).extend(sorted(pages))
    links = []
    for page in direct + via:
        path = routes.get(page)
        if path and path not in links:
            links.append(path)
    return links[:MAX_LINKS]


def links_for_commit(sha: str, facts=None) -> list[str]:
    changed, importers, routes = facts if facts is not None else _facts()
    return links_for_files(changed.get(sha, []), importers, routes)
