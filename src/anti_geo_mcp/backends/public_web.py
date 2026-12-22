"""Best-effort web search without a key: DuckDuckGo's HTML page, then Marginalia.

Both may refuse automated use at any time. A refusal is reported and respected: no CAPTCHA
solving, no disguised browser, no retry.
"""

from __future__ import annotations

import asyncio
import html
import re
from urllib.parse import parse_qs, urlsplit

import httpx

from ..fetch import USER_AGENT
from ..models import SearchQuery, Source
from .base import BackendError, request_json

_RESULT = re.compile(
    r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=class="result__a"|\Z)', re.S
)
_SNIPPET = re.compile(r'class="result__snippet"[^>]*>(.*?)</a>', re.S)


def _strip(markup: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", markup)).strip()


def parse_duckduckgo(page: str) -> list[tuple[str, str, str]]:
    found = []
    for href, title, rest in _RESULT.findall(page):
        href = html.unescape(href)
        url = parse_qs(urlsplit(href).query).get("uddg", [href])[0]
        if not url.startswith("http") or "duckduckgo.com/y.js" in url:  # y.js marks an ad
            continue
        snippet = _SNIPPET.search(rest)
        found.append((url, _strip(title), _strip(snippet.group(1)) if snippet else ""))
    return found


class PublicWeb:
    name = "public_web"
    compact = False

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._lock = asyncio.Lock()  # one request at a time to services that owe us nothing
        self._refused: set[str] = set()

    async def search(self, query: SearchQuery, limit: int) -> list[Source]:
        async with self._lock:
            for engine in (self._duckduckgo, self._marginalia):
                if engine.__name__ in self._refused:
                    continue
                try:
                    rows = await engine(query.text, limit)
                except BackendError:
                    self._refused.add(engine.__name__)
                    continue
                return [
                    Source(url=u, title=t, text=s, backend=self.name, entity=query.entity)
                    for u, t, s in rows[:limit]
                ]
        raise BackendError(
            "keyless web search is refusing automated queries right now (results lean on Hacker "
            "News, GitHub and official pages); set FIRECRAWL_API_KEY, BRAVE_API_KEY or "
            "TAVILY_API_KEY for web coverage"
        )

    async def _duckduckgo(self, text: str, limit: int) -> list[tuple[str, str, str]]:
        try:
            response = await self._client.get(
                "https://html.duckduckgo.com/html/", params={"q": text}, timeout=10,
                headers={"User-Agent": USER_AGENT},
            )  # fmt: skip
        except httpx.HTTPError as error:
            raise BackendError("unreachable") from error
        if response.status_code != 200 or "anomaly-modal" in response.text:
            raise BackendError("challenge page")
        return parse_duckduckgo(response.text)

    async def _marginalia(self, text: str, limit: int) -> list[tuple[str, str, str]]:
        data = await request_json(
            self._client, "GET", "https://api2.marginalia-search.com/search",
            headers={"API-Key": "public"}, params={"query": text, "count": limit},
        )  # fmt: skip
        return [
            (r["url"], r.get("title") or "", r.get("description") or "")
            for r in data.get("results", [])
        ]
