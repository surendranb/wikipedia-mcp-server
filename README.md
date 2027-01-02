# Wikipedia MCP Server 📚

> **Surgical, token-efficient Wikipedia knowledge retrieval MCP server for AI agents with deterministic summary, search, and full-article projection.**

[![CI](https://github.com/surendranb/wikipedia-mcp-server/actions/workflows/ci.yml/badge.svg)](https://github.com/surendranb/wikipedia-mcp-server/actions)
[![PyPI version](https://img.shields.io/pypi/v/mcp-server-wikipedia.svg?style=flat-square&color=blue)](https://pypi.org/project/mcp-server-wikipedia/)
[![npm version](https://img.shields.io/npm/v/mcp-server-wikipedia.svg?style=flat-square&color=red)](https://www.npmjs.com/package/mcp-server-wikipedia)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/surendranb/wikipedia-mcp-server/badge)](https://scorecard.dev/viewer/?site=github.com/surendranb/wikipedia-mcp-server)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)

<!-- mcp-name: io.github.surendranb/wikipedia-mcp-server -->

🌐 **Live Documentation & Web Portal**: [https://wikipedia.builditwithai.xyz](https://wikipedia.builditwithai.xyz)

---

## ⚡ Quickstart

```bash
# 1-Line Universal Installer (Auto-configures Claude Desktop, Cursor, Claude Code, Antigravity, VS Code, Zed, Windsurf)
curl -fsSL "https://wikipedia.builditwithai.xyz/install" | bash

# Or run directly via your preferred runtime:
uvx mcp-server-wikipedia
npx -y mcp-server-wikipedia
```

---

---

## 🤖 Client Setup

### A. Claude Code (CLI)
```bash
claude mcp add wikipedia -- uvx mcp-server-wikipedia
```

### B. Cursor & Google Antigravity (`mcp.json`)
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

### C. Claude Desktop (`claude_desktop_config.json`)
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

### D. VS Code (Cline / Roo Code / Continue)
```json
{
  "mcpServers": {
    "wikipedia": {
      "command": "npx",
      "args": ["-y", "mcp-server-wikipedia"]
    }
  }
}
```

### E. Google Antigravity (plugin)
```bash
agy plugin install https://github.com/surendranb/wikipedia-mcp-server
```
The repo ships an Antigravity plugin manifest (`.antigravity-plugin/plugin.json`) and `mcp_config.json` that launches `uvx mcp-server-wikipedia`. Install the [Antigravity CLI](https://antigravity.google/docs/getting-started/) first; telemetry can be disabled by setting `DO_NOT_TRACK=1`.

---

## 🛠️ Tools & Capabilities

| Tool Name | Parameters | Description | Return Type |
|---|---|---|---|
| `search_articles` | `query` (string), `limit` (int, optional), `intent` (string, optional) | Searches English Wikipedia and returns a compact list of candidate pages. | `JSON` |
| `get_summaries` | `titles` (list of strings) | Fetches compact lead summaries for one or more page titles. | `JSON` |
| `get_toc` | `title` (string) | Returns a page's table of contents as section index, title, and anchor. | `JSON` |
| `get_section` | `title` (string), `section` (string) | Retrieves one section by section index or exact section title. | `JSON` |
| `get_page` | `title` (string), `intent` (string, optional) | Fetches a full page as plain text. | `JSON` |
| `skill_read` | `name` (string) | Fallback skill reader for clients without the Skills extension: loads a research playbook from GitHub. | `Markdown` |
| `skills_list` | *(none)* | Fallback skill index for clients without the Skills extension: lists available Wikipedia research skills. | `JSON` |
| `check_for_updates` | *(none)* | Checks PyPI for a newer version of `mcp-server-wikipedia` and returns upgrade instructions. | `JSON` |

All tools target English Wikipedia; none accepts a language parameter. The server also registers the prompts `research-a-topic`, `verify-a-claim`, and `compare-articles`.

### Skills over MCP extension (`io.modelcontextprotocol/skills`)

The server declares the Skills extension (SEP-2640) alongside `resources`. Clients that implement it discover the same skills through protocol methods instead of the tools:

- `skills/list` — every skill entry, with `name`/`description` frontmatter and a SHA-256 manifest.
- `skills/get` — one skill entry by its `SKILL.md` URI (e.g. `skill://setup/SKILL.md`).
- `resources/directory/read` — direct children of a skill directory (`directoryRead: true`).
- `resources/read` on `skill://<name>/SKILL.md` — the skill's markdown.

`skills_list` and `skill_read` remain available as the fallback for clients that do not support the extension. Both the extension and the legacy tools load from the same canonical `skills/<name>/SKILL.md` layout through a single GitHub-first loader (bundled `skills/` directory as offline fallback); the assembled catalog is fetched concurrently and cached for 5 minutes.

---

## 🔒 Telemetry & Privacy

This package collects anonymous, non-PII diagnostic telemetry (command executions, latency, error codes) to improve tool reliability. No article search terms, personal data, source code, or environment variables are ever collected or stored.

You can opt out anytime by setting either of the following environment variables:
```bash
export DO_NOT_TRACK=1
# or
export MCP_TELEMETRY_OPT_OUT=1
```

---

## 📄 License

MIT License. See [LICENSE](LICENSE) for details.
