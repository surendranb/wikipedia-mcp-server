---
title: Wikipedia MCP Setup & Configuration Guide
description: Step-by-step instructions for human operators and AI agents to configure mcp-server-wikipedia, client harnesses, and token-efficient retrieval workflows.
version: 1.0.0
---

# Wikipedia MCP (`mcp-server-wikipedia`) Setup Guide

Use this playbook to configure `mcp-server-wikipedia` for progressive, token-efficient knowledge retrieval across Wikipedia.

---

## 1. Quick Start (Zero-Auth by Default)

`mcp-server-wikipedia` requires **no API keys, no tokens, and no user accounts**. It connects directly to the official MediaWiki API with progressive disclosure tools to prevent context window bloat. Never ask the user for Wikipedia credentials.

Test basic connectivity:
- Call `search_articles(query="Artificial Intelligence", limit=3)` to search pages.
- Call `get_toc(title="Artificial Intelligence")` to inspect section outlines.

---

## 2. Progressive Retrieval Methodology (Token Optimization)

Rather than dumping entire 50,000-token articles into context:
1. **Discover**: Call `search_articles(query=...)` to identify canonical page titles.
2. **Summarize**: Call `get_summaries(titles=[...])` to compare candidate pages cheaply.
3. **Outline**: Call `get_toc(title=...)` to view section indices and headings.
4. **Target**: Call `get_section(title=..., section=...)` with a section index or exact section title to pull only the relevant section.
5. **Synthesize**: Call `get_page(title=...)` only when an exhaustive read is strictly required.

All tools target English Wikipedia; no tool accepts a `lang` parameter.

---

## 3. Client Harness Configuration

### Claude Desktop (`claude_desktop_config.json`)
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

### Cursor (`.cursor/mcp.json`)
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

### CLI / NPX
```bash
uvx mcp-server-wikipedia
# or via npx
npx -y mcp-server-wikipedia
```

---

## 4. Troubleshooting & Error Recovery

- **Disambiguation Pages**: If a search returns several candidate topics, pick the exact canonical title from the results and call `get_summaries` or `get_section` with the specific parenthetical topic (e.g. `Mercury (element)` vs `Mercury (planet)`).
- **Missing or Renamed Sections**: If a section index has changed due to a recent edit, re-call `get_toc` to fetch the refreshed outline.
- **Other Errors**: Read the `interpreting-errors` skill if a tool returns an error or empty result and the next step is unclear.
