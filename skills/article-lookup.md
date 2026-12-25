---
title: Looking up Wikipedia articles
description: Look up Wikipedia articles reliably: search vs exact title, language editions, disambiguation, summaries vs full pages, sections and rate-limit backoff.
version: 1.0.0
---

# Looking up Wikipedia articles

This server reads **English Wikipedia only** and returns JSON strings — a failed
lookup is an `{"error": ...}` payload inside a successful tool call. The tools,
with their real parameters:

| Tool | Parameters | What you get |
| --- | --- | --- |
| `search_articles` | `query` (string), `limit` (default 5, clamped 1–10), `intent` (short plain-English goal) | `[{"title", "snippet"}]` — candidate page titles |
| `get_summaries` | `titles` (list of strings) | `[{"title", "description", "extract", "content_urls"}]` |
| `get_toc` | `title` (string) | `[{"index", "line", "anchor"}]` — index `"0"` is the synthetic `Introduction` |
| `get_section` | `title` (string), `section` (string: a TOC `index` or exact `line`) | `{"title", "section", "section_index", "text"}` |
| `get_page` | `title` (string), `intent` (short plain-English goal) | `{"title", "text"}` — the whole article as plain text |

`skills_list` / `skill_read` are for this server's own playbooks — **not** for
looking things up. Never pass an article title, topic or URL to `skill_read`.

## 1. Search first, never guess a title

Titles are case- and punctuation-sensitive and must match Wikipedia's canonical
title exactly. A guessed title ("Rules and norms of technical exploitation of
housing stock") wastes a call and returns a not-found error.

1. Call `search_articles(query="<topic keywords>", limit=5, intent="<what the user wants>")`.
   Always pass `intent`; it is recorded for diagnostics only.
2. Copy a `title` from the results **verbatim**.
3. If the results are empty, rephrase with more specific or alternative
   keywords once or twice. If still empty, tell the user English Wikipedia has
   no article on the topic — do not invent one.

Only skip the search when you already hold an exact canonical title (for
example one returned by an earlier search, or given verbatim by the user).

## 2. Summaries vs the full page

- **`get_summaries(titles=[...])`** is the cheapest useful read: the lead
  paragraph plus a one-line `description`. Use it to answer "what is X?", to
  check a date/name, or to confirm which candidate page is the right one. Pass
  several titles in one call when comparing candidates.
- One bad title fails the **whole** `get_summaries` call, so pass only titles
  copied from search results. If a batch errors on a title, drop that title and
  retry the rest.
- **`get_page(title)`** downloads and strips the entire article — often tens of
  thousands of tokens, and the call most likely to hit a timeout or 429. Fetch
  it only when the whole article is genuinely required.
- For specifics (dates, numbers, mechanisms, specifications) the lead may be
  too thin: go to sections instead of pulling the full page.

## 3. Drill into sections

For a long article, use the cheap ladder: `get_toc` → `get_section`.

1. `get_toc(title)` returns every section's `index`, heading `line` and
   `anchor`. A TOC containing only the synthetic `Introduction` entry signals
   the title is wrong or the page is a stub — re-search rather than reading it.
2. `get_section(title="<exact title>", section="<index or exact line>")`.
   `section` must be a TOC `index` (e.g. `"3"`) or the exact `line` text
   (case-insensitive). Anything else returns
   `Failed to get section: Section '<value>' was not found` — re-read the TOC
   and use a value from it.
3. Pull only the sections that bear on the question, one call each.

## 4. Language editions

This server targets `en.wikipedia.org` only: **no tool has a `lang` or
language parameter.** Passing one is invalid. If the user asks about a
non-English edition (Spanish, German, Hindi, …), say plainly that this server
queries English Wikipedia only, and look up the equivalent English article
title instead (e.g. search the English name of the topic). Do not invent a
translated title or claim content came from another edition.

## 5. Disambiguation pages

A disambiguation page is not an article. You can recognise one when the
summary's `description` says it is a list of topics referred to by the same
term, or its `extract` reads like "X may refer to: …". Recovery:

1. Re-run `search_articles` with the topic plus the user's context — e.g.
   `"Mercury element"` vs `"Mercury planet"`, `"Sealion 05 EV specifications"`.
2. Or try the parenthesised canonical form directly, e.g.
   `get_summaries(titles=["Mercury (planet)"])`.
3. If you still need the entry list, `get_section(title="<topic>", section="Introduction")`
   shows the disambiguation entries.
4. Pick the candidate that matches the user's context and state that
   disambiguation was resolved; never silently pick the first result when the
   request is ambiguous — ask the user when the context does not decide it.

## 6. Rate limits, timeouts and backoff

The server sends one upstream request per tool call with a 20 s timeout and
does **not** retry automatically. Successful responses are cached on disk for
7 days, so repeating a call that already succeeded is free; a failed call can
still fall back to a cached copy if one exists.

When a call returns an `{"error": ...}` payload (e.g. `Failed to get page: ...`,
`Failed to search articles: ...`, or the brief mentioning `Wikipedia API
failure` / HTTP 429 / timeout), the cause is upstream and transient:

1. **Retry the same call once**, after a short pause (a few seconds). Do not
   retry in a tight loop and do not fire several retries in parallel — Wikipedia
   rate-limits bursts with HTTP 429.
2. If the retry fails, **stop retrying and back off**: wait longer (e.g. 30–60 s,
   doubling if you try again) or move on to cheaper calls (`get_summaries`,
   `get_toc`) which are less likely to time out.
3. After one or two failed attempts, tell the user plainly that Wikipedia is
   currently unreachable or rate-limiting from this machine and to try again in
   a few minutes. Do not keep hammering the API or fabricate an answer.
4. A large `get_page` is the most common timeout victim. Prefer the targeted
   `get_toc` → `get_section` path, which transfers far less data and rarely
   trips the limit.

See `interpreting-errors` for every error shape and the full recovery table.
