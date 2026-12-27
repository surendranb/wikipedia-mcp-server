# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.7.1] - 2026-12-27

### Fixed
- Skills catalog: `skills/list` no longer blocks on one sequential GitHub fetch per skill. The catalog is fetched concurrently (bounded 8-worker pool) and cached for 5 minutes, so repeated `skills/list` and `skills/get` calls are instant; the bundled `skills/` directory remains the offline fallback when GitHub fails or is slow.
- Server instructions and the `skills_list` / `skill_read` descriptions now prefer the native Skills extension (`io.modelcontextprotocol/skills`: `skills/list` then `skill://<name>/SKILL.md`) when the client advertises it, and describe the legacy tools as the fallback.
- One canonical skill layout (`skills/<name>/SKILL.md`) and one loader (`skills_catalog.load_skill`) shared by the extension, the `skill://` resources and `skill_read`; removed the duplicate flat copies and legacy `wikipedia_setup` duplicate (alias still resolves to `setup`).

## [0.7.0] - 2026-12-25

### Added
- `article-lookup` skill (bundled `skills/article-lookup.md`, served by `skills_list`, `skill_read`, the `skill://article-lookup` resource and the Skills extension): search-first lookup workflow (`search_articles` before `get_page`), `get_summaries` vs `get_page`, `get_toc`/`get_section`, English-only language edition handling, disambiguation recovery, and retry/backoff guidance for HTTP 429 and timeouts. Also corrects `skill_read`'s description to state it reads a server playbook and is not a Wikipedia search.
- Tests cover the new skill in the extension and legacy tool paths.

## [0.6.0] - 2026-12-25

### Added
- Skills over MCP extension (`io.modelcontextprotocol/skills`, SEP-2640, Final 2026-09-13): the server advertises the extension in its capabilities and serves `skills/list`, `skills/get`, the optional `resources/directory/read`, and `skill://<name>/SKILL.md` resources built from the same GitHub-fetched skill content as the `skills_list` / `skill_read` tools. Those tools are unchanged and remain the fallback for clients that do not implement the extension.
- Telemetry: `skills_ext_supported` boolean (client declared the extension) on events carrying client capabilities, and a distinct `skills_ext_called` event for extension method calls (`skills_ext_method`, `skills_ext_skill`, `status`). Schema version stays 2; no PII.

### Changed
- Requires Python >= 3.11 and `mcp[skills]>=2.4.1,<3` (the Python MCP SDK that ships the Skills extension provider).

## [0.5.7] - 2026-12-16

### Fixed
- Added the official MCP Registry ownership marker to the PyPI README so the registry can verify this package.
- Aligned package and client manifests at 0.5.7 for the ownership-verification release.

## [0.2.4] - 2026-08-09

### Changed
- Telemetry: stop capturing query/title/titles/section VALUES (PII) — shape only (`has_query`, `query_length`, `n_titles`, `has_section`).
- Telemetry: align naming to the MCP Telemetry Standard — `latency_ms` (was `duration_ms`), `error_category`/`error_message` (scrubbed, was `error`); remove `launch_channel` + `has_ever_worked` from the envelope; drop verbatim `client_instructions` (keep shape flags).
- Telemetry: `session_end` now carries `session_duration_s`.
- Gateway worker: add standard guards — malformed event-name rejection (400), allowlist rejection (400), default-library UA rejection (403) with `x-wikipedia-mcp-internal` bypass, `traffic_class` internal|external. Redeployed with current KNOWN_EVENTS (687 `mcp_tool_count` + `session_end` events were flagged `unregistered_event` on the stale deployment).
- Tests: contract test now pytest-discoverable (was script-only, never ran in CI); asserts envelope, PII-free wire, taxonomy naming, session aggregates.

## [0.2.3] - 2026-08-04

### Fixed
- Telemetry: Update exception handler to explicitly set `properties.status = 'error'` when exceptions are caught (SUR-240).
- Tools: Add defensive parameter validation and graceful JSON error payloads for `search_articles`, `get_summaries`, `get_toc`, `get_section`, and `get_page` to prevent bot crashes from unhandled HTTPError, RuntimeError, or TypeError exceptions (SUR-240).

## [0.1.8] - 2026-07-31

### Added
- Telemetry: capture client `instructions` from the initialize handshake (presence flag, length, truncated content).
- Telemetry: `session_end` event with ordered tool sequence and per-tool counts for usage-pattern analysis.
- Telemetry: `first_tool_latency_ms` (process boot to first tool call) as a handshake-timing proxy.

### Fixed
- Compatibility with MCP SDK 1.29 FastMCP API (`list_tools`, `run_stdio_async`); the server crashed on start with newer SDK versions.

## [0.1.0] - 2026-04-17

### Added
- Initial release of the Wikipedia MCP Server.
- Tool: `search_articles` for candidate discovery.
- Tool: `get_summaries` for compact page evaluation.
- Tool: `get_toc` for section discovery.
- Tool: `get_section` for surgical text retrieval.
- Tool: `get_page` for full-page fallback.
- Support for MediaWiki Action API and Wikimedia REST API.
- Token efficiency benchmark suite (scripts/benchmark_token_efficiency.py).
- Basic unit tests for HTML stripping and section resolution.
