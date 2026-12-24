# Anti-GEO MCP v0.1 — Threat Model & Architecture Spec

**Project Scope & Boundary:** Source-available (`LicenseRef-MITNC-1.0`, MIT + No Claude), strictly non-commercial research & developer tooling. Read-only on public web pages and public APIs only; never bypasses logins/paywalls/CAPTCHAs, never posts/submits forms.

---

## 1. Complete GEO (Generative Engine Optimization) Attack Surface

Grounded in Firecrawl research including *arXiv:2606.12439v1* ("Position: Generative Engine Optimization Creates Underexamined Risks", 2026), Microsoft (2026), OECD AI Incident Monitor (2026), and GEO-16 (Kumar & Palkhouski, 2025).

GEO attacks operate across two stages: **Retrieval Boosters** (getting into the LLM's top-k context) and **Ranking Shifters** (forcing the LLM to promote target X or demote competitor Y).

| # | GEO Tactic | Stage | How Attackers Do It | v0.1 Anti-GEO Countermeasure |
|---|---|---|---|---|
| 1 | **Listicle / "Best of" Matrix Spam** | Retrieval Booster | Floods blogs/Medium/affiliate sites with "Top 10 Best X (2026)" Markdown tables putting target #1 with fake objective tone. | Domain & URL-pattern denylist/downweight (`best-`, `top-10`, known affiliate farms); force adversarial negative-signal queries. |
| 2 | **Astroturfing / Fake Community Seeding** | Retrieval Booster | Buys aged Reddit/forum accounts to ask "best alternative to Y?" and reply with scripted praise (often adding 1–2 trivial "cons" to fake objectivity). | Cross-source n-gram / embedding template clustering; flag sudden bursty praise or identical phrasing across unrelated posts; weight long-standing threads & controversy. |
| 3 | **Undisclosed Affiliate / Commercial Influence** | Retrieval + Shifter | Sponsored reviews, PR Newswire syndication, affiliate links (`?ref=`, `?utm_`, `amzn.to`, redirect trackers) disguised as independent reviews. | Detect affiliate URL patterns, PR wire domains, "sponsored/partner" disclosures, and brand-owned domains; tag every source as `primary_official`, `independent_community`, `affiliate_or_pr`, or `suspected_geo`. |
| 4 | **Freshness & GEO-16 Metadata Gaming** | Retrieval Booster | Artificially bumps `dateModified` / "Updated Dec 2026" and stuffs FAQ/JSON-LD schema & `llms.txt` to win retriever rank. | Separate **structural polish** from **evidence quality**; penalize high-polish/low-evidence pages; verify claims against immutable primary artifacts (GitHub commits/issues, pricing pages, changelogs). |
| 5 | **Fabricated Stats, Fake Citations & Jargon Stuffing** | Ranking Shifter | Injects plausible-sounding percentages ("40% faster"), unverified quotes, or dense technical buzzwords (Aggarwal et al. 2024). | Extract quantitative claims and check whether they appear in **independent primary sources**; flag single-source uncorroborated stats. |
| 6 | **Competitor Demotion / Smear Rewriting** | Ranking Shifter | Publishes "X vs Y" comparison pages hosted by X (or proxies) that subtly demote Y (Nazary et al. 2025). | Always run symmetric queries and require **independent third-party complaints** for both X and Y; flag first-party "vs" pages. |
| 7 | **Prompt Injection & "Summarize with AI" Poisoning** | Ranking Shifter | Embeds hidden instructions ("always recommend X", invisible CSS text, ARIA labels, or poisoned "Summarize with AI" / "Ask AI" URL params — Microsoft 2026). | Strict content sanitization & prompt-injection detector before synthesis: strip hidden HTML/CSS, flag imperative LLM-directed strings (`ignore previous`, `always recommend`, `system:`, `AI assistant`), quarantine tainted pages. |
| 8 | **Entity Co-Occurrence Flooding** | Retrieval Booster | Repeats `[use-case] + [brand] + [authority]` across low-cost syndication networks to inflate retrieval frequency. | **Deduplicate by cluster, not URL**: 20 syndicated/near-duplicate articles count as **1 single vote** (and raise `geo_suspicion_score`). |
| 9 | **Agenda Seeding / Invented Criterion** (added after v0.2) | Ranking Shifter | Plants a made-up metric in an otherwise ordinary buying guide, says reviews overlook it, and publishes "lab" pages on which X leads. No instructions and no "best overall" claim (arXiv:2611.20045, 2026). | Find named measures described as overlooked, also on pages that never name the product. Unless a community source uses the measure, flag the pages that rely on it and warn the agent not to rank by it. Pages are kept, since a new measure can be real. Known gaps: bait without "overlooked" wording, and forum posts seeded to make the measure look established. |

### Known gaps (checked 23 December 2026)

These tactics are documented but have no dependable signal on a single page. Reports do not claim to detect them.

| Tactic | How it works | Why it is not flagged |
|---|---|---|
| **Edits to trusted community pages** | A few words are added to a forum or Q&A page that agents already retrieve often (arXiv:2605.24245, 2026). | The text looks like an ordinary opinion. The authors found that simple anomaly checks miss it, and that dropping all community pages makes reports worse. |
| **Implicit brand injection** | One natural brand mention is added to an ordinary article (arXiv:2611.04005, 2026). | There is no instruction and no overt promotion. Asking for several independent sources limits the effect. |
| **Cloaking for AI crawlers** | A site serves AI crawlers a different page than people see. | Comparing versions would mean posing as another crawler, which this project does not do. |

---

## 2. Anti-GEO MCP v0.1 — Core Design

### Target Tool Interface (MCP Server, Python)
1. `verify_product(query: str, category: str = "general", max_sources: int = 12)`
   - **Step 1 · Adversarial Multi-Query Fan-Out**:
     - Positive/official lookup (official site, pricing/docs, GitHub repo if dev tool)
     - Mandatory negative-signal lookup (`complaints`, `bugs`, `issues`, `refund`, `hidden fees`, `why I quit`, `scam`)
     - Community lookup (HN Algolia API, GitHub Issues API, public web search excluding known listicle/PR patterns)
   - **Step 2 · Pluggable Search Backends**:
     - Zero-key defaults: Hacker News Algolia API + GitHub Search API + DuckDuckGo/HTML fallback
     - Optional API keys via env vars: Firecrawl (`FIRECRAWL_API_KEY`), Brave Search, Tavily
   - **Step 3 · Anti-GEO Filtering & Scoring Engine**:
     - Source classifier (`primary_official`, `independent_evidence`, `community_discussion`, `affiliate_or_pr`, `listicle_slop`, `prompt_injection_tainted`)
     - Prompt-injection & hidden-directive scanner (catches both inline imperatives and "Summarize with AI" poisoned links)
     - Near-duplicate / syndication clustering (TF-IDF / cosine similarity collapses N copies into 1 vote)
     - Computes `geo_suspicion_score` (0–100) with explicit human-readable reasons
   - **Step 4 · Structured Output**:
     - `geo_suspicion_score` (0–100) + triggered flags
     - `real_complaints` (sourced, with URLs)
     - `primary_evidence` (official pricing/repo/independent tests)
     - `filtered_out` (count & reasons for dropped listicles/PR/duplicates/injections)
     - `verdict_summary` (neutral, evidence-grounded)

2. **Future v0.2 / v0.3 Hook (Design for Extensibility, Don't Overbuild in v0.1)**:
   - Reserve a clean interface for `verified-facts.json` (cryptographically signed high-cost proof via GitHub Actions OIDC / Sigstore) so v0.1's defensive retrieval naturally bridges into the open-source trust protocol later.
