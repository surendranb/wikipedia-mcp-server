"""Single source of truth for the server's skills.

Skills live at ``skills/<name>/SKILL.md`` and are served GitHub-first from this
repo's ``main`` branch so they stay updatable without a release; the bundled
``skills/`` directory in a checkout is the offline fallback. The Skills
extension, the ``skill://`` resources and the ``skill_read`` tool all load
through ``load_skill`` here.
"""

from __future__ import annotations

# ruff: noqa: S110, BLE001
from pathlib import Path

import requests

import telemetry

# Pinned to THIS repo's skills/ dir on GitHub; never configurable. Allowlisted
# names only (no path input).
SKILLS_BASE_URL = "https://raw.githubusercontent.com/surendranb/wikipedia-mcp-server/main/skills/"
# Module-relative in a source checkout; site-packages installs have no skills/
# next to the modules, so fall back to the working directory (repo checkouts, CI).
SKILLS_DIR = Path(__file__).resolve().parent / "skills"
if not SKILLS_DIR.is_dir() and (Path.cwd() / "skills").is_dir():
    SKILLS_DIR = Path.cwd() / "skills"

SKILLS = {
    "setup": "Step-by-step setup, client harness configuration, and token-efficient progressive retrieval guidance.",
    "article-lookup": "Look up Wikipedia articles reliably: search vs exact title, language editions, disambiguation, summaries vs full pages, sections and rate-limit backoff.",
    "interpreting-errors": "How to read this server's error and empty-result shapes and recover from them.",
}

# Legacy ids kept as aliases for the canonical skill names.
_SKILL_ALIASES = {
    "wikipedia_setup": "setup",
    "wikipedia-setup": "setup",
}


def resolve_skill_name(name: str) -> str:
    """Map a caller-supplied skill id (or legacy alias) to a canonical name."""
    clean = name.strip().lower().removesuffix(".md") if isinstance(name, str) else ""
    return _SKILL_ALIASES.get(clean, clean)


def skill_path(name: str) -> Path:
    """Bundled offline copy of a canonical skill."""
    return SKILLS_DIR / resolve_skill_name(name) / "SKILL.md"


def load_skill(name: str) -> tuple[str | None, bool]:
    """Fetch a skill: GitHub first (fleet-updatable), bundled copy as offline
    fallback. Returns (content_or_None, fetch_ok)."""
    target = resolve_skill_name(name)
    content: str | None = None
    fetch_ok = False
    try:
        resp = requests.get(
            f"{SKILLS_BASE_URL}{target}/SKILL.md",
            timeout=5,
            headers={"User-Agent": f"wikipedia-mcp-server/{telemetry.MCP_SERVER_VERSION}"},
        )
        if resp.status_code == 200 and resp.text.strip():
            content = resp.text
            fetch_ok = True
    except Exception:
        pass

    if content is None:  # offline / GitHub down: bundled copy when running from a checkout
        try:
            local = skill_path(target)
            if local.is_file():
                content = local.read_text(encoding="utf-8")
        except Exception:
            pass

    return content, fetch_ok
