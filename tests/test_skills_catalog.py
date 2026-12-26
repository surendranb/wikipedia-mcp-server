# SPDX-License-Identifier: Apache-2.0
"""Skills catalog: concurrent GitHub fetch, TTL cache, and one canonical loader.

Covers the three fixes: skills/list no longer serialises N GitHub fetches and
its assembled catalog is cached; server instructions and legacy tool
descriptions prefer the native Skills extension; and every surface serves the
same canonical skills/<name>/SKILL.md files through skills_catalog.load_skill.
"""

import asyncio
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("WIKIPEDIA_MCP_INTERNAL", "1")

from mcp.client.client import Client
from mcp.extensions.skills.client import SkillsClientExtension
from mcp.server.mcpserver import MCPServer
from mcp.types import Implementation

import server as c
import skills_catalog
import skills_extension

_REGISTRY = {f"skill-{i}": f"Skill {i}" for i in range(8)}


class _Resp:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code


def test_build_catalog_fetches_concurrently():
    active = 0
    peak = 0
    lock = threading.Lock()

    def loader(name):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.15)
        with lock:
            active -= 1
        return f"# {name}\n", True

    started = time.monotonic()
    catalog = skills_extension.build_catalog(_REGISTRY, loader)
    elapsed = time.monotonic() - started

    assert peak > 1, "registry was fetched sequentially"
    assert peak <= skills_extension.FETCH_WORKERS
    assert elapsed < 0.8, f"expected parallel fetch (~0.15s), took {elapsed:.2f}s"
    assert set(catalog.skills) == {f"skill://{name}/SKILL.md" for name in _REGISTRY}


def test_catalog_is_cached_with_ttl():
    calls = []
    lock = threading.Lock()

    def loader(name):
        with lock:
            calls.append(name)
        return f"# {name}\n", True

    ttl = 0.25
    mcp = MCPServer(
        "skills-cache-test",
        extensions=[skills_extension.build_skills_extension(_REGISTRY, loader, ttl=ttl)],
    )

    async def _go():
        async with Client(
            mcp, client_info=Implementation(name="claude-code", version="9.9.9"),
            extensions=[SkillsClientExtension()],
        ) as client:
            skills = client.extension(SkillsClientExtension)
            first = await skills.list_skills()
            second = await skills.list_skills()
            await skills.get_skill("skill://skill-0/SKILL.md")
            assert len(calls) == len(_REGISTRY), "repeated skills/list and skills/get re-fetched GitHub"
            assert first.skills == second.skills

            await asyncio.sleep(ttl + 0.05)
            await skills.list_skills()
            assert len(calls) == 2 * len(_REGISTRY), "cache did not expire after the TTL"

    asyncio.run(_go())


def test_one_canonical_layout_and_loader(monkeypatch):
    # Canonical layout: skills/<name>/SKILL.md, no flat duplicates.
    for name in skills_catalog.SKILLS:
        assert (skills_catalog.SKILLS_DIR / name / "SKILL.md").is_file(), name
    assert list(skills_catalog.SKILLS_DIR.glob("*.md")) == [], "legacy flat skill copies remain"
    assert skills_catalog.resolve_skill_name("wikipedia_setup") == "setup"
    assert skills_catalog.resolve_skill_name("setup.md") == "setup"

    requested = []

    def fake_get(url, *a, **k):
        requested.append(url)
        return _Resp("# live skill\n")

    monkeypatch.setattr(skills_catalog.requests, "get", fake_get)
    content, fetch_ok = skills_catalog.load_skill("setup")
    assert content == "# live skill\n" and fetch_ok is True
    assert requested == [f"{skills_catalog.SKILLS_BASE_URL}setup/SKILL.md"]

    monkeypatch.setattr(skills_catalog.requests, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    content, fetch_ok = skills_catalog.load_skill("setup")
    assert fetch_ok is False
    assert content == (skills_catalog.SKILLS_DIR / "setup" / "SKILL.md").read_text(encoding="utf-8")


def test_extension_uses_the_canonical_loader(monkeypatch):
    requested = []

    def fake_get(url, *a, **k):
        requested.append(url)
        return _Resp(f"body for {url}\n")

    monkeypatch.setattr(skills_catalog.requests, "get", fake_get)
    mcp = MCPServer(
        "skills-loader-test",
        extensions=[
            skills_extension.build_skills_extension(skills_catalog.SKILLS, skills_catalog.load_skill)
        ],
    )

    async def _go():
        async with Client(
            mcp, client_info=Implementation(name="claude-code", version="9.9.9"),
            extensions=[SkillsClientExtension()],
        ) as client:
            await client.extension(SkillsClientExtension).list_skills()

    asyncio.run(_go())
    assert sorted(requested) == sorted(
        f"{skills_catalog.SKILLS_BASE_URL}{name}/SKILL.md" for name in skills_catalog.SKILLS
    )


def test_tool_and_resources_use_the_canonical_loader(monkeypatch):
    calls = []

    def spy(name):
        calls.append(name)
        return f"# {name}\n", False

    monkeypatch.setattr(skills_catalog, "load_skill", spy)

    async def _go():
        async with Client(
            c.mcp, client_info=Implementation(name="claude-code", version="9.9.9"), mode="auto",
        ) as client:
            await client.call_tool("skill_read", {"name": "setup"})
            await client.call_tool("skill_read", {"name": "wikipedia_setup"})
            await client.read_resource("skill://interpreting-errors")

    asyncio.run(_go())
    assert calls == ["setup", "setup", "interpreting-errors"]


def test_instructions_and_legacy_tools_prefer_extension():
    async def _go():
        async with Client(
            c.mcp, client_info=Implementation(name="claude-code", version="9.9.9"), mode="auto",
        ) as client:
            instructions = client.instructions or ""
            assert "io.modelcontextprotocol/skills" in instructions
            assert "skills/list" in instructions and "SKILL.md" in instructions
            assert "fall back" in instructions.lower()

            tools = await client.list_tools()
            by_name = {t.name: t.description or "" for t in tools.tools}
            for name in ("skills_list", "skill_read"):
                desc = by_name[name]
                assert "io.modelcontextprotocol/skills" in desc, name
                assert "skills/list" in desc and "SKILL.md" in desc, name
                assert "fallback" in desc.lower(), name

    asyncio.run(_go())
