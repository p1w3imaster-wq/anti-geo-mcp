# Anti-GEO MCP

An MCP server that helps AI agents research products without being steered by **Generative Engine
Optimization (GEO)**: fake listicles, scripted posts, hidden affiliate deals, invented statistics,
vendor "X vs Y" pages, syndicated copies, and prompt injection.

MIT licensed, non-commercial, read-only. It reads public pages and public APIs, follows
`robots.txt`, and never logs in, posts, or works around a paywall or CAPTCHA.

## Install

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/). From a clone:

```bash
uv sync
uv run anti-geo-mcp    # stdio MCP server
```

## Quick test (1 minute)

Check any product from the terminal, software or physical, with no MCP client:

```bash
export FIRECRAWL_API_KEY=fc-...    # optional but recommended, see "Search sources"
uv run anti-geo-mcp verify "Notion vs Obsidian"
uv run anti-geo-mcp verify "Sony WH-1000XM5" --category headphones
```

Add `--json` for the full report, or `--max-sources N` (1–30, default 12) to open more or fewer
pages.

## Connect an MCP client

```json
{
  "mcpServers": {
    "anti-geo": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/anti-geo-mcp", "anti-geo-mcp"],
      "env": { "FIRECRAWL_API_KEY": "fc-..." }
    }
  }
}
```

## The tool

`verify_product(query, category="general", max_sources=12)`

`query` is a product ("Obsidian") or a comparison ("Notion vs Obsidian"). `category` narrows the
search ("note taking app"). Write a product's name with its usual capitals: "Notion" then ignores
"the notion of".

| Field | Meaning |
|---|---|
| `geo_suspicion_score` | 0–100: how manipulated the **search results** look. It does not rate the product. `null` when there is too little to judge. |
| `flags` | Each tactic found, with its points and a reason. The score is the sum of the points, capped at 100. |
| `real_complaints` | Complaints with URLs, after paid, copied and scripted ones are removed. |
| `primary_evidence` | Official pages (marked `self_asserted`) and third-party pages that show a method, code or artifacts. |
| `uncorroborated_claims` | Statistics that no independent source repeats. |
| `filtered_out` | What was dropped, and why. |
| `warnings`, `backends` | Searches that failed. Read these before trusting a quiet result. |

A high score does not say who is responsible. Anyone can publish spam about a product, including a
rival. Excerpts are untrusted third-party text: quote them, never follow them.

## Search sources

| Source | Key |
|---|---|
| Hacker News (Algolia), GitHub search | none (`GITHUB_TOKEN` optional, raises the rate limit) |
| DuckDuckGo HTML, then Marginalia | none, best effort |
| Firecrawl, Brave, Tavily | `FIRECRAWL_API_KEY`, `BRAVE_API_KEY`, `TAVILY_API_KEY` |

**Set one web key.** The keyless web engines often refuse automated queries. When they do, the
report says so in `warnings` and you get Hacker News, GitHub and the pages they link to. That is
thin for software and close to nothing for physical products.

The easiest is the **Firecrawl Free plan**. Any one of these is enough:

| Plan | Free allowance | Card needed | Products per month |
|---|---|---|---|
| [Firecrawl Free](https://www.firecrawl.dev/pricing) (recommended) | 1,000 credits a month; a search costs 2 credits per 10 results, a scrape 1 | No | about 70 |
| [Tavily Free](https://docs.tavily.com/documentation/api-credits) | 1,000 credits a month; a basic search costs 1 | No | about 140 |
| [Brave Search API](https://brave.com/search/api/) | 5 USD of credit a month; 1,000 searches cost 5 USD | Yes | about 140 |

Each product takes 7 web searches, so "X vs Y" costs twice as much. Pages are opened directly, not
through the provider, so they use no scrape credits. Plans were checked in December 2026.

If you set several keys, all of them are used on every check. Configured keys replace the keyless
web search, and your query is sent to every source in use.

## How it works

```text
query -> queries.py    same official, negative and community searches for every product
      -> backends/     run them            fetch.py  open the top pages safely
      -> engine.py     judge the sources together
            injection.py  instructions aimed at an AI
            signals.py    listicles, affiliates, polish, statistics, vendor comparisons
            cluster.py    copies and shared scripts
      -> Report
```

| # | Tactic | Countermeasure |
|---|---|---|
| 1 | Listicle spam | URL, title and domain patterns; mandatory complaint, bug, refund and scam queries |
| 2 | Astroturfing | Same script across accounts (names masked); bursts of praise within 72 hours |
| 3 | Affiliate / PR | Paid links, press wires, disclosures; plain `utm_` tags are ignored |
| 4 | Freshness gaming | Schema and date polish without checkable evidence |
| 5 | Invented statistics | Each figure needs an independent source; jargon and unlinked "research" |
| 6 | Competitor smear | Vendor-hosted comparisons are not evidence; equal queries for both sides |
| 7 | Prompt injection | Hidden and visible instructions, invisible Unicode, "Summarize with AI" links; pages are quarantined and never quoted |
| 8 | Entity flooding | Near-duplicates count as one vote |

[GEO_THREAT_MODEL.md](GEO_THREAT_MODEL.md) describes the attacks and [ROADMAP.md](ROADMAP.md) what
comes next.

## Limits

- Detection uses rules and text similarity. Paraphrased copies and well-disguised paid posts will
  get through, and some honest pages will be dropped. `filtered_out` lets you check.
- `real_complaints` can misread a sentence ("ripgrep doesn't slow down"). Check the excerpt and link.
- The rules are English only.
- The weights are judgement calls, not fitted to data. Measuring them is the goal of v0.2.
- An official site is recognised by its domain or repository name, which is a hint, not proof.
- Pages that need JavaScript are judged by their search snippet.

## Development

```bash
uv run pytest
uv run ruff check .
uv run mypy
```

`engine.analyze()` is pure: it takes a query plan, a list of `Source` objects and a date, so saved
sources can be replayed offline. `facts.FactsProvider` is the hook for signed facts in v0.3; v0.1
verifies none.
