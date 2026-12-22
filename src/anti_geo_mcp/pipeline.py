"""Search, fetch, analyse."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import httpx

from .backends import Backend, BackendError, default_backends
from .engine import analyze
from .facts import FactsProvider, NoFacts
from .fetch import PageFetcher
from .models import BackendStatus, QueryPlan, Report, SearchQuery, Source
from .queries import build_plan
from .urls import canonical

RESULTS_PER_QUERY = 10
MAX_SOURCES = 30


async def _run_backend(
    backend: Backend, plan: QueryPlan
) -> tuple[list[list[Source]], BackendStatus]:
    queries: Sequence[SearchQuery] = plan.queries
    if backend.compact:
        queries = list({(q.entity, q.intent): q for q in reversed(plan.queries)}.values())
    slots = asyncio.Semaphore(2)  # what free search plans allow

    async def one(query: SearchQuery) -> list[Source]:
        async with slots:
            return await backend.search(query, RESULTS_PER_QUERY)

    done = await asyncio.gather(*(one(q) for q in queries), return_exceptions=True)
    lists: list[list[Source]] = []
    errors: list[str] = []
    for result in done:
        if isinstance(result, BackendError):
            errors.append(str(result))
        elif isinstance(result, Exception):
            errors.append(f"unexpected response ({type(result).__name__})")
        elif isinstance(result, BaseException):
            raise result
        else:
            lists.append(result)
    detail = f"{len(errors)} of {len(done)} queries failed: {errors[0]}" if errors else ""
    status = BackendStatus(
        backend=backend.name, ok=not errors, results=sum(map(len, lists)), detail=detail
    )
    return lists, status


def _interleave(lists: list[list[Source]]) -> list[Source]:
    """Best result of every query first, so no single query uses up the page budget."""
    longest = max(map(len, lists), default=0)
    return [x[i] for i in range(longest) for x in lists if i < len(x)]


async def gather_sources(
    plan: QueryPlan, backends: Sequence[Backend], fetcher: PageFetcher | None, max_sources: int
) -> tuple[list[Source], list[BackendStatus]]:
    results = await asyncio.gather(*(_run_backend(b, plan) for b in backends))
    sources = _interleave([rows for lists, _ in results for rows in lists])
    if fetcher:
        first: dict[str, int] = {}
        for index, s in enumerate(sources):
            if s.kind == "web" and s.html is None:
                first.setdefault(canonical(s.url), index)
        chosen = list(first.values())[:max_sources]
        pages = await asyncio.gather(*(fetcher.html(sources[i].url) for i in chosen))
        for index, page in zip(chosen, pages, strict=True):
            sources[index] = sources[index].model_copy(update={"html": page})
    return sources, [status for _, status in results]


async def verify(
    query: str,
    category: str = "general",
    max_sources: int = 12,
    *,
    backends: Sequence[Backend] | None = None,
    facts: FactsProvider | None = None,
    fetch_pages: bool = True,
) -> Report:
    plan = build_plan(query, category)
    limit = max(1, min(max_sources, MAX_SOURCES))
    provider = facts or NoFacts()
    # Pages are fetched without proxy or netrc settings: those belong to the user, not the page.
    async with httpx.AsyncClient() as api, httpx.AsyncClient(trust_env=False) as web:
        sources, statuses = await gather_sources(
            plan,
            default_backends(api) if backends is None else backends,
            PageFetcher(web) if fetch_pages else None,
            limit,
        )
        known = [f for e in plan.entities for f in await provider.facts_for(e)]
    return analyze(plan, sources, max_items=limit, backends=statuses, facts=known)
