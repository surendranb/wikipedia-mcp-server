"""Skills over MCP extension (`io.modelcontextprotocol/skills`, SEP-2640).

Advertises the extension through the MCP SDK's `Skills` provider, serving
`skills/list`, `skills/get`, `resources/directory/read`, and the
`skill://<skill-name>/SKILL.md` resources. Content comes from the same
runtime-fetched skill registry the `skills_list` / `skill_read` tools serve, so
skills stay updatable on GitHub without a release; those tools remain the
fallback for clients that do not implement the extension.

The catalog is fetched concurrently (bounded thread pool) and cached for
`CATALOG_TTL_S` seconds so repeated `skills/list` and `skills/get` requests do
not re-fetch every skill from GitHub.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor

from mcp.extensions.skills.catalog import SkillCatalog
from mcp.extensions.skills.server import Skills

CATALOG_TTL_S = 300.0
FETCH_WORKERS = 8

_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


def _skill_body(raw: str) -> str:
    """The markdown body with any legacy frontmatter stripped and one trailing newline."""
    body = _FRONTMATTER_RE.sub("", raw, count=1).lstrip("\r\n").rstrip()
    return body + "\n"


def conformant_skill_md(name: str, description: str, raw: str) -> str:
    """A spec-conformant SKILL.md: required name/description frontmatter + the skill body.

    SEP-2640 requires the frontmatter name to match the last segment of the skill's
    URI path, so the extension normalizes the legacy tool payloads (which may start
    with `title:` or with no frontmatter at all) instead of serving them verbatim.
    """
    return (
        "---\n"
        f"name: {name}\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        "---\n\n"
        f"{_skill_body(raw)}"
    )


def build_catalog(
    registry: Mapping[str, str],
    loader: Callable[[str], tuple[str | None, bool]],
) -> SkillCatalog:
    """One skill per registry entry whose content is currently available.

    Skills are fetched concurrently so a slow GitHub fetch for one skill does
    not serialise behind the whole registry.
    """
    names = list(registry)
    if not names:
        return SkillCatalog({})
    workers = min(FETCH_WORKERS, len(names))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        loaded = list(pool.map(loader, names))
    files: dict[str, str] = {}
    for name, (raw, _fetch_ok) in zip(names, loaded, strict=True):
        if raw is not None:
            files[f"{name}/SKILL.md"] = conformant_skill_md(name, registry[name], raw)
    return SkillCatalog(files)


def build_skills_extension(
    registry: Mapping[str, str],
    loader: Callable[[str], tuple[str | None, bool]],
    ttl: float = CATALOG_TTL_S,
) -> Skills:
    """The Skills extension provider, serving a TTL-cached catalog."""
    cache: dict[str, object] = {"catalog": None, "expires": 0.0}
    lock = threading.Lock()

    async def _get_catalog(_ctx) -> SkillCatalog:
        now = time.monotonic()
        with lock:
            catalog = cache["catalog"]
            if isinstance(catalog, SkillCatalog) and now < float(cache["expires"]):
                return catalog
        # Building blocks on network I/O; keep it off the event loop.
        built = await asyncio.to_thread(build_catalog, registry, loader)
        with lock:
            cache["catalog"] = built
            cache["expires"] = time.monotonic() + ttl
        return built

    return Skills(get_catalog=_get_catalog)
