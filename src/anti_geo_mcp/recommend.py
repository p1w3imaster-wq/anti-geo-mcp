"""Fast discovery for physical goods: labs, owners, new arrivals and recalls, side by side."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Sequence
from datetime import UTC, datetime

import httpx

from .backends import Backend, default_backends
from .backends.recalls import recalls as find_recalls
from .crawlers import Crawler, load_crawler
from .discover import candidates_in, discover, voice_of
from .engine import classify
from .models import BackendStatus, QueryPlan, Recommendation, SearchQuery, Source, Voice
from .pipeline import _interleave, _open_pages, _run_backend
from .urls import COMMISSION_LABS, READER_FUNDED_LABS, canonical

PAGES = 8
PAGE_SECONDS = 4.0
SEARCH_SECONDS = 10.0  # a search slower than this is given up and named in the warnings
FOLLOWED = 4  # models whose owners are looked up


def first_queries(need: str, category: str) -> list[SearchQuery]:
    kind = f"{need} {category}".strip()

    def sites(names: set[str]) -> str:
        return " OR ".join(f"site:{n}" for n in sorted(names))

    return [
        SearchQuery(text=f"best {kind} tested ({sites(READER_FUNDED_LABS)})", entity=need,
                    intent="official"),
        SearchQuery(text=f"best {kind} tested ({sites(COMMISSION_LABS)})", entity=need,
                    intent="official"),
        SearchQuery(text=f"new {kind} review after weeks of use",
                    entity=need, intent="community", recent_days=90),
    ]  # fmt: skip


def _spoken(model: str) -> str:
    """The name as owners write it, without part numbers such as "AB-1234"."""
    words = [w for w in model.replace('"', "").split() if not re.search(r"\d\D*\d\D*\d", w)]
    return " ".join(words if len(words) > 1 else model.split())


def owner_queries(need: str, models: Sequence[str]) -> list[SearchQuery]:
    names = " OR ".join(dict.fromkeys(f'"{_spoken(m)}"' for m in models))
    return [
        SearchQuery(text=f"{names} {need} years still works OR broke OR regret site:reddit.com",
                    entity=need, intent="community"),
        SearchQuery(text=f"{names} {need} newer version worse quality problems owners",
                    entity=need, intent="negative", recent_days=365),
    ]  # fmt: skip


async def _search(
    backends: Sequence[Backend], need: str, queries: list[SearchQuery]
) -> tuple[list[Source], list[BackendStatus]]:
    plan = QueryPlan(query=need, entities=[need], queries=queries)
    done = await asyncio.gather(
        *(_run_backend(b, plan, len(queries), SEARCH_SECONDS) for b in backends)
    )
    return _interleave([rows for lists, _ in done for rows in lists]), [s for _, s in done]


async def _open(crawler: Crawler, sources: list[Source]) -> list[BackendStatus]:
    order = sorted(
        range(len(sources)),
        key=lambda i: (voice_of(sources[i]) is Voice.OTHER, "best" not in sources[i].url),
    )
    chosen = [i for i in order if voice_of(sources[i]) is not Voice.OWNER][:PAGES]
    if not chosen:
        return []
    pages, status = await _open_pages(crawler, [sources[i].url for i in chosen], PAGE_SECONDS)
    for i, page in zip(chosen, pages, strict=True):
        sources[i] = sources[i].model_copy(update={"html": page})
    return [status]


def _unique(sources: list[Source]) -> list[Source]:
    return list({canonical(s.url): s for s in reversed(sources)}.values())[::-1]


async def recommend(
    need: str,
    category: str = "",
    budget: float | None = None,
    *,
    backends: Sequence[Backend] | None = None,
    crawler: Crawler | str | None = None,
    now: datetime | None = None,
) -> Recommendation:
    """Find products for a need. Needs a web search key: keyless engines are refused too often."""
    need = " ".join(need.split())
    if not need:
        raise ValueError("need must name a kind of product")
    now = now or datetime.now(UTC)
    began = time.monotonic()
    first = first_queries(need, category)
    async with httpx.AsyncClient() as api, httpx.AsyncClient(trust_env=False) as web:
        if crawler is None or isinstance(crawler, str):
            crawler = load_crawler(crawler, api=api, web=web)
        if backends is None:
            backends = [b for b in default_backends(api) if b.name not in {"hackernews", "github"}]

        async def read(queries: list[SearchQuery]) -> tuple[list[Source], list[BackendStatus]]:
            rows, status = await _search(backends, need, queries)
            rows = _unique(rows)
            return rows, status + await _open(crawler, rows)

        async def known() -> tuple[list[Source], list[BackendStatus], list[SearchQuery]]:
            """Labs first, because the owner searches need the names of the models."""
            rows, status = await read(first[:2])
            models = [c.name for c in candidates_in(classify(rows, [], now), need)][:FOLLOWED]
            if not models:
                return rows, status, []
            queries = owner_queries(need, models)
            more, more_status = await _search(backends, need, queries)
            return rows + more, status + more_status, queries

        # New products and recalls do not wait for the labs.
        (old, statuses, second), (new, new_status), (recalled, failed) = await asyncio.gather(
            known(), read(first[2:]), find_recalls(api, need, category)
        )
        sources, statuses = _unique(old + new), statuses + new_status
    found = discover(need, sources, recalled, now, budget=budget)
    warnings = [f"{s.backend}: {s.detail}" for s in statuses if not s.ok] + failed
    if not second:
        warnings.append(
            "No test lab page on this kind of product could be read, so nothing is recommended."
        )
    if budget is not None:
        warnings.append("Prices come from page text and may be old or missing; check them.")
    names = ", ".join(p.name for p in found.classics) or "none"
    fresh = ", ".join(p.name for p in found.winners) or "none"
    return Recommendation(
        need=need,
        category=category,
        budget_usd=budget,
        summary=f"Proven classics: {names}. Genuine new winners: {fresh}. "
        f"{len(found.noise)} pages were set aside. A pick needs two kinds of source that are paid "
        "differently; leads have only one and are not recommendations.",
        proven_classics=found.classics,
        new_winners=found.winners,
        leads=found.leads,
        filtered_noise=found.noise,
        category_recalls=found.category_recalls[:10],
        warnings=warnings,
        queries_run=[*first, *second],
        backends=statuses,
        seconds=round(time.monotonic() - began, 1),
    )
