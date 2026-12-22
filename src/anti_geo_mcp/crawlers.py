"""Pluggable page crawlers: how a public page's HTML is obtained.

A crawler is any object with a ``name`` and an async ``html(url)``. Built in: ``http`` (default)
and ``firecrawl``. Other packages add theirs through the ``anti_geo_mcp.crawlers`` entry-point
group, and ``ANTI_GEO_CRAWLER`` or ``--crawler`` selects one by name.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from importlib.metadata import entry_points
from typing import Protocol, cast

import httpx

from .backends.base import request_json
from .fetch import HttpFetcher

ENTRY_POINTS = "anti_geo_mcp.crawlers"


class Crawler(Protocol):
    name: str

    async def html(self, url: str) -> str | None:
        """HTML of one public page, or None when it cannot or must not be read.

        Called at the same time for several URLs, each already checked to be a public web
        address. A crawler must follow robots.txt and must not log in, solve CAPTCHAs or get
        around a paywall. Raising marks that page as failed; the search snippet is used instead.
        """
        ...


class FirecrawlCrawler:
    """Firecrawl's scrape API: renders JavaScript, costs 1 credit per page."""

    name = "firecrawl"

    def __init__(self, client: httpx.AsyncClient, key: str) -> None:
        self._client = client
        self._key = key

    async def html(self, url: str) -> str | None:
        data = await request_json(
            self._client,
            "POST",
            "https://api.firecrawl.dev/v2/scrape",
            headers={"Authorization": f"Bearer {self._key}"},
            # webBotAuth makes Firecrawl identify itself and obey robots.txt; the basic proxy
            # rules out its stealth mode.
            json={"url": url, "formats": ["rawHtml"], "webBotAuth": True, "proxy": "basic"},
        )
        page = data.get("data") or {}
        status = (page.get("metadata") or {}).get("statusCode", 200)
        return page.get("rawHtml") if status == 200 else None


def load_crawler(
    name: str | None,
    *,
    api: httpx.AsyncClient,
    web: httpx.AsyncClient,
    env: Mapping[str, str] | None = None,
) -> Crawler:
    """The crawler called ``name``, or the one the environment selects, or the built-in one."""
    env = os.environ if env is None else env
    name = name or env.get("ANTI_GEO_CRAWLER") or "http"
    if name == "http":
        return HttpFetcher(web)
    if name == "firecrawl":
        key = env.get("FIRECRAWL_API_KEY")
        if not key:
            raise ValueError("the firecrawl crawler needs FIRECRAWL_API_KEY")
        return FirecrawlCrawler(api, key)
    found = {e.name: e for e in entry_points(group=ENTRY_POINTS)}
    if name not in found:
        known = ", ".join(sorted({"http", "firecrawl", *found}))
        raise ValueError(f"unknown crawler {name!r}; available: {known}")
    return cast(Crawler, found[name].load()())
