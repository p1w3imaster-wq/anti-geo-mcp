# Anti-GEO MCP — Open-Source Roadmap (v0.1 → v0.3)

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

## v0.3 — Open High-Cost Verification Protocol (`verified-facts.json`) (Planned, not started)
- **Open Spec (`verified-facts.json`)**: A verifiable upgrade to `llms.txt` — machine-readable pricing snapshots, latency/uptime/benchmark measurements, reproducible test hashes, timestamps, and cryptographic signatures
- **Serverless Open-Source Verifier (GitHub Action + OIDC / Sigstore)**: Lets high-quality open-source / developer tools run public benchmarks & pricing-page snapshots inside GitHub Actions and publish Sigstore/OIDC-signed `verified-facts.json` proofs with zero central server cost
- **MCP Verification Upgrade**: `Anti-GEO MCP` checks for and cryptographically verifies `verified-facts.json` first, falling back to adversarial anti-GEO retrieval when no verified proof exists — closing the loop between defensive filtering and high-cost trust signaling
