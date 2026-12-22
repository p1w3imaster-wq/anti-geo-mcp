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

Client configuration:

```json
{
  "mcpServers": {
    "anti-geo": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/anti-geo-mcp", "anti-geo-mcp"]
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

**Set one web key if you can.** The keyless web engines often refuse automated queries. When they
do, the server says so in `warnings` and you get Hacker News and GitHub only. Configured keys
replace the keyless web search, and your query is sent to every source in use.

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
