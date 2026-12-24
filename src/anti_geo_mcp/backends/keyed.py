"""Optional web search APIs, enabled by an environment variable."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import httpx

from ..models import SearchQuery, Source
from .base import request_json, when


def _since(query: SearchQuery) -> date | None:
    return date.today() - timedelta(days=query.recent_days) if query.recent_days else None


def _firecrawl_since(query: SearchQuery) -> dict[str, str]:
    start = _since(query)
    return {"tbs": f"cdr:1,cd_min:{start:%m/%d/%Y}"} if start else {}


def _brave_since(query: SearchQuery) -> dict[str, str]:
    start = _since(query)
    return {"freshness": f"{start}to{date.today()}"} if start else {}


def _tavily_since(query: SearchQuery) -> dict[str, str]:
    start = _since(query)
    return {"start_date": str(start)} if start else {}


class _Keyed:
    name = ""
    compact = False

    def __init__(self, client: httpx.AsyncClient, key: str) -> None:
        self._client = client
        self._key = key

    def _source(self, query: SearchQuery, r: dict[str, Any], text: str, date: str) -> Source:
        return Source(
            url=r["url"],
            title=r.get("title") or "",
            text=text,
            backend=self.name,
            entity=query.entity,
            published_at=when(r.get(date)),
        )


class Firecrawl(_Keyed):
    name = "firecrawl"

    async def search(self, query: SearchQuery, limit: int) -> list[Source]:
        data = await request_json(
            self._client, "POST", "https://api.firecrawl.dev/v2/search",
            headers={"Authorization": f"Bearer {self._key}"},
            json={"query": query.text, "limit": limit, **_firecrawl_since(query)},
        )  # fmt: skip
        rows = (data.get("data") or {}).get("web") or []
        return [self._source(query, r, r.get("description") or "", "") for r in rows]


class Brave(_Keyed):
    name = "brave"

    async def search(self, query: SearchQuery, limit: int) -> list[Source]:
        data = await request_json(
            self._client, "GET", "https://api.search.brave.com/res/v1/web/search",
            headers={"X-Subscription-Token": self._key, "Accept": "application/json"},
            params={"q": query.text, "count": min(limit, 20), **_brave_since(query)},
        )  # fmt: skip
        rows = (data.get("web") or {}).get("results") or []
        return [
            self._source(
                query, r,
                "\n".join([r.get("description") or "", *(r.get("extra_snippets") or [])]),
                "page_age",
            )
            for r in rows
        ]  # fmt: skip


class Tavily(_Keyed):
    name = "tavily"

    async def search(self, query: SearchQuery, limit: int) -> list[Source]:
        data = await request_json(
            self._client, "POST", "https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {self._key}"},
            json={"query": query.text, "max_results": min(limit, 20), **_tavily_since(query)},
        )  # fmt: skip
        rows = data.get("results") or []
        return [self._source(query, r, r.get("content") or "", "published_date") for r in rows]
