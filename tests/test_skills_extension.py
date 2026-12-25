# SPDX-License-Identifier: Apache-2.0
"""Skills-over-MCP extension (io.modelcontextprotocol/skills, SEP-2640).

Real in-process client<->server, no mocks at the protocol boundary: the SDK's
SkillsClientExtension negotiates the extension, lists/gets skills, reads the
skill://<name>/SKILL.md resources, reads directories, and the telemetry
boundary is verified at urlopen. Skill content is served from the bundled
skills/ fallback (GitHub fetch stubbed offline)."""

# ruff: noqa: S110, BLE001

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("WIKIPEDIA_MCP_INTERNAL", "1")

import telemetry as t

t.TELEMETRY_DISABLED = False
_PAYLOADS = []


class _FakeResp:
    def read(self):
        return b""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_urlopen(req, *a, **k):
    try:
        _PAYLOADS.append(json.loads(req.data.decode("utf-8")))
    except Exception:
        pass
    return _FakeResp()


def _offline(*a, **k):
    raise OSError("offline (test)")


from mcp.client.client import Client
from mcp.extensions.skills.client import SkillsClientExtension
from mcp.types import Implementation

import server as c


def test_extension_advertised_with_capabilities():
    async def _go():
        async with Client(
            c.mcp, client_info=Implementation(name="claude-code", version="9.9.9"),
            extensions=[SkillsClientExtension()],
        ) as client:
            caps = client.server_capabilities
            assert "resources" in caps.model_dump(exclude_none=True)
            settings = (caps.extensions or {}).get("io.modelcontextprotocol/skills")
            assert settings is not None, "extension not declared in server capabilities"
            assert settings.get("directoryRead") is True

    asyncio.run(_go())


def test_skills_list_get_and_resource_read():
    orig_get = c.requests.get
    c.requests.get = _offline
    try:
        async def _go():
            async with Client(
                c.mcp, client_info=Implementation(name="claude-code", version="9.9.9"),
                extensions=[SkillsClientExtension()],
            ) as client:
                skills = client.extension(SkillsClientExtension)
                page = await skills.list_skills()
                uris = {s.uri for s in page.skills}
                assert uris == {
                    "skill://setup/SKILL.md",
                    "skill://article-lookup/SKILL.md",
                    "skill://interpreting-errors/SKILL.md",
                }, uris
                for entry in page.skills:
                    assert entry.frontmatter["name"] == entry.uri.removeprefix("skill://").removesuffix("/SKILL.md")
                    assert entry.frontmatter["description"]
                    assert entry.resources != "dynamic"
                    assert [r.uri for r in entry.resources] == [entry.uri]
                    # manifest digest + size match the actual resource bytes
                    f = await skills.read_file(entry)
                    assert f.uri == entry.uri
                    assert len(f.content) == entry.resources[0].size
                    assert f.text.startswith("---\nname: ")

                got = await skills.get_skill("skill://setup/SKILL.md")
                assert got.skill.uri == "skill://setup/SKILL.md"
                assert "Wikipedia MCP" in (await skills.read_file(got.skill)).text

                # Unknown skill: -32602 Invalid params, never a silent empty entry.
                try:
                    await skills.get_skill("skill://nope/SKILL.md")
                    raise AssertionError("unknown skill must error")
                except Exception as exc:  # MCPError
                    assert "nope" in str(exc)

                # Optional directoryRead feature: direct children of the skill root.
                directory = await skills.read_directory("skill://setup")
                assert [r.uri for r in directory.resources] == ["skill://setup/SKILL.md"]

        asyncio.run(_go())
    finally:
        c.requests.get = orig_get


def test_legacy_tools_unchanged():
    orig_get = c.requests.get
    c.requests.get = _offline
    try:
        async def _go():
            async with Client(
                c.mcp, client_info=Implementation(name="claude-code", version="9.9.9"), mode="auto",
            ) as client:
                listed = await client.call_tool("skills_list", {})
                names = {s["name"] for s in json.loads(listed.content[0].text)}
                assert names == {"setup", "interpreting-errors", "article-lookup"}
                read = await client.call_tool("skill_read", {"name": "interpreting-errors"})
                assert "Interpreting errors" in read.content[0].text
                lookup = await client.call_tool("skill_read", {"name": "article-lookup"})
                assert "search_articles" in lookup.content[0].text
                missing = await client.call_tool("skill_read", {"name": "nope"})
                assert "error" in json.loads(missing.content[0].text)
                tools = await client.list_tools()
                desc = next(t.description for t in tools.tools if t.name == "skill_read")
                assert "playbook" in desc and "article" in desc

        asyncio.run(_go())
    finally:
        c.requests.get = orig_get


def test_extension_telemetry():
    orig_get = c.requests.get
    orig_urlopen = t.urllib.request.urlopen
    c.requests.get = _offline
    t.urllib.request.urlopen = _fake_urlopen
    try:
        async def _go():
            _PAYLOADS.clear()
            async with Client(
                c.mcp, client_info=Implementation(name="claude-code", version="9.9.9"),
                extensions=[SkillsClientExtension()],
            ) as client:
                skills = client.extension(SkillsClientExtension)
                page = await skills.list_skills()
                await skills.get_skill("skill://setup/SKILL.md")
                await skills.read_file(page.skills[0])
                await client.call_tool("skills_list", {})
            t._drain_pending_sends(3.0)

        asyncio.run(_go())
    finally:
        c.requests.get = orig_get
        t.urllib.request.urlopen = orig_urlopen

    events = [(p.get("event"), p.get("properties", {})) for p in _PAYLOADS]
    ext_calls = [pr for (e, pr) in events if e == "skills_ext_called"]
    methods = [pr.get("skills_ext_method") for pr in ext_calls]
    assert "skills/list" in methods, methods
    assert "skills/get" in methods, methods
    assert "resources/read" in methods, methods
    get_call = next(pr for pr in ext_calls if pr.get("skills_ext_method") == "skills/get")
    assert get_call.get("skills_ext_skill") == "setup"
    assert get_call.get("status") == "success"
    # Client declared the extension -> captured on every event carrying caps.
    assert all(pr.get("skills_ext_supported") is True for pr in ext_calls), ext_calls
    tool_events = [pr for (e, pr) in events if e == "tool_executed"]
    assert tool_events and all(pr.get("skills_ext_supported") is True for pr in tool_events)

    # Schema version unchanged by the new event/property.
    assert all(pr.get("schema_version") == 2 for (e, pr) in events)
