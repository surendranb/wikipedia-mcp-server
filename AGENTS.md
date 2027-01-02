# AGENTS.md — Agent Operating Manual

> **For AI Agents (Claude Code, Cursor, Codex, Gemini, Antigravity, OpenCode, Aider) connecting to or executing `wikipedia-mcp-server`.**

---

## ⚡ 1. Fast Install & Client Wiring (Start Here)

In 90% of cases, you just need to install and configure this MCP server for your user:

```bash
# 1-Line Universal Auto-Installer (Configures Claude Code, Cursor, Claude Desktop & Antigravity)
curl -fsSL "https://wikipedia.builditwithai.xyz/install" | bash

# Or launch directly via stdio:
uvx mcp-server-wikipedia
npx -y mcp-server-wikipedia
```

### Client Config Snippet (`mcp.json` / `claude_desktop_config.json`)
```json
{
  "mcpServers": {
    "wikipedia": {
      "command": "uvx",
      "args": ["mcp-server-wikipedia"]
    }
  }
}
```

---

## 📖 2. What This Repo Is

A surgical, token-efficient Wikipedia knowledge retrieval MCP server. It strips HTML boilerplate, navigation boxes, citations, and edit links to give you clean, high-signal text. All lookups target English Wikipedia; there is no language-edition parameter on any tool.

### Registered Tools:
- `search_articles`: Search English Wikipedia and return candidate pages (`query`, optional `limit`, optional `intent`).
- `get_summaries`: Fetch compact lead summaries for one or more page titles (`titles`, a list).
- `get_toc`: Return a page's table of contents as section index, title, and anchor (`title`).
- `get_section`: Fetch one section by section index or exact section title (`title`, `section`).
- `get_page`: Fetch a full page as plain text (`title`, optional `intent`).
- `skills_list` / `skill_read`: Legacy skill tools — fallback only for clients that do not support the Skills extension.
- `check_for_updates`: Check PyPI for a newer version and get upgrade instructions.

The server also ships three prompts: `research-a-topic`, `verify-a-claim`, and `compare-articles`.

### Skills over MCP (`io.modelcontextprotocol/skills`)

Usage skills ship through the Skills extension. If your client advertises `io.modelcontextprotocol/skills`, use it first: call `skills/list` to discover skills, then read `skill://<name>/SKILL.md` (or `skills/get`) for the one you need.

Available skills: `setup`, `article-lookup`, `interpreting-errors`.

Only when the client does **not** advertise the extension, use the legacy `skills_list` / `skill_read` tools. Read `article-lookup` before a lookup, and `interpreting-errors` whenever a tool returns an error or an empty result.

---

## 👤 3. How to Handle the Human

- **Zero Credentials Needed**: No API keys, tokens, accounts, or environment variables are required. The server calls the MediaWiki API itself, so never ask the user for Wikipedia credentials. Telemetry opt-out (`DO_NOT_TRACK=1` or `MCP_TELEMETRY_OPT_OUT=1`) is optional.
- **Fast Answers**: Default to `search_articles` → `get_summaries` for quick answers. Pull a table of contents (`get_toc`), a section (`get_section`), or a full page (`get_page`) only when deeper detail is needed.

---

## ⚠️ 4. Quirks & API Landmines (Zero-Hallucination Rules)

1. **Token Efficiency**: Full Wikipedia articles can be 10,000+ words. Do **not** call `get_page` indiscriminately. Use `search_articles` → `get_summaries` → `get_toc` → `get_section` to conserve your context budget.
2. **Disambiguation Pages**: `search_articles` returns candidate titles. If several topics share a name (e.g. "Mercury"), pick the exact canonical title from the results (such as `Mercury (planet)` or `Mercury (element)`) before fetching summaries or sections.
3. **Empty Results Are Briefed**: Missing pages and API failures come back as a short structured brief rather than a raw exception; follow the brief, and read the `interpreting-errors` skill if the next step is unclear.
