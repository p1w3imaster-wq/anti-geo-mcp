# Anti-GEO MCP — Open-Source Roadmap (v0.1 → v0.2.5+)

**Principle:** MITNC-1.0 (`LicenseRef-MITNC-1.0`, MIT + No Claude, source-available), strictly non-commercial, no monetization or paid hosting. Neutral public trust infrastructure.

## v0.1 — Defensive Retrieval MCP Server (Done)
- Python MCP server exposing `verify_product(query, category, max_sources)`
- Covers all 8 GEO attack vectors documented in `GEO_THREAT_MODEL.md` (listicle matrices, astroturfing bursts, undisclosed affiliates/PR, freshness/GEO-16 gaming, uncorroborated stats, first-party smear pages, hidden prompt injection / "Summarize with AI" poisoning, and syndicated entity flooding)
- Pluggable search backends (zero-key defaults: HN Algolia + GitHub API + public web fallback; optional Firecrawl/Brave/Tavily via env vars)
- Transparent `geo_suspicion_score` (0–100), real complaints with URLs, filtered-slop audit, and unit tests for every attack vector

## v0.2 — Benchmarks, Before/After Showcase & Pluggable Crawlers (Done)
- Run reproducible side-by-side evaluations on 5 heavily GEO-polluted real-world product/tool categories (Standard AI search vs. Anti-GEO MCP)
- Publish reproducible evaluation scripts, anonymized/public source audits, and a crisp Before/After comparison in `README.md`
- Use real failure modes discovered in v0.2 to determine which exact product claims are easiest to fake and therefore most need cryptographic proof in v0.3
- Ongoing daily GEO scout (`Defense 9`: agenda seeding, arXiv:2611.20045)

## v0.2.5 — Physical Goods Focus & Fast Product Discovery (Prototype)
Software and developer tools can already be verified directly by agents reading source code, issues, and tests. Physical consumer goods and paid services suffer the heaviest affiliate/GEO pollution and cannot be verified by running code, so the next phase focuses on consumer products:

- **New tool (`recommend_product(need, category, budget)`)**: Skip generic affiliate SEO pages and run 3 parallel high-signal tracks (~5s target) instead of slow full-web filtering:
  - **Track A (Proven Classics)**: Self-funded lab testing sites (e.g., independent hardware test benches) and long-term owners in vertical hobbyist communities (weighted by account history across topics, not new accounts).
  - **Track B (Genuine New Winners & Regressions, past 90 days)**: Separate truly great new releases from Day-1 PR embargoes using week 2-4 self-bought tests, teardowns, verifiable spec jumps, and real upgrader threads comparing against the prior generation, while catching recent silent downgrades or QC drops on older classics.
  - **Track C (Cross-Incentive Triangulation & Hard Signals)**: Treat positive astroturfing and negative competitor smear symmetrically. Require independent agreement across at least two differently incentivized sources before promoting a claim; run free public safety/recall APIs (CPSC, openFDA, NHTSA) and return/auto-renewal term checks in parallel as red-flag guardrails.
- **Actionable 3-part output**: Side-by-side **Proven Classics** and **Genuine New Winners** (with transparent release-age notes and real drawbacks), plus **Filtered Noise** (dropped affiliate listicles, Day-1 PR waves, and single-platform smear bursts).

## Future Directions (Exploratory, not scheduled)
Kept open until `v0.2.5` gets real-world usage and community feedback — no premature protocol building:

- **Community Anti-GEO Rulesets (SponsorBlock / uBlock-style)**: Open, community-maintained lists of affiliate/PR farm domains, trusted independent testing sources per category, and evidence-backed silent-downgrade / QC regression notes that MCP clients can sync automatically — zero merchant adoption required
- **Hard Market Signals**: Resale value retention / "barely used" secondhand dump rates, long-term ownership follow-ups (1–2+ year updates vs. Day-1 unboxings), and historical warranty/return-policy diffs alongside official recall records
