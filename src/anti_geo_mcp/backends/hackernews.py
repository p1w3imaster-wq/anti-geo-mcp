"""Hacker News through the public Algolia API (no key)."""

from __future__ import annotations

import re

import httpx

from ..models import SearchQuery, Source
from .base import request_json, when

_URL = "https://hn.algolia.com/api/v1/search"
_ITEM = "https://news.ycombinator.com/item?id="
_NEGATIVE_HITS = 60  # one request either way, and most hits blame something else
_NEGATIVE = "problem issue slow bug broken refund cancel stopped switched"


def _plain(markup: str) -> str:
    text = re.sub(r"<p>", "\n", markup)
    text = re.sub(r'<a [^>]*href="([^"]+)"[^>]*>.*?</a>', r" \1 ", text)
    return re.sub(r"</?(?:i|b|em|pre|code|a)\b[^>]*>", "", text)


class HackerNews:
    name = "hackernews"
    compact = True

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def search(self, query: SearchQuery, limit: int) -> list[Source]:
        if query.intent == "official":
            return []
        cat = f" {query.category.strip()}" if query.category.strip() else ""
        params: dict[str, str | int] = {"query": f'"{query.entity}"{cat}', "hitsPerPage": limit}
        if query.intent == "negative":
            params["query"] = f'"{query.entity}"{cat} {_NEGATIVE}'
            params["optionalWords"] = _NEGATIVE
            params["tags"] = "comment"
            params["hitsPerPage"] = _NEGATIVE_HITS
        else:
            params["tags"] = "(story,comment)"
        data = await request_json(self._client, "GET", _URL, params=params)
        found: list[Source] = []
        for hit in data.get("hits", []):
            found.append(
                Source(
                    url=_ITEM + str(hit["objectID"]),
                    title=hit.get("title") or hit.get("story_title") or "",
                    text=_plain(hit.get("comment_text") or hit.get("story_text") or ""),
                    kind="discussion",
                    backend=self.name,
                    entity=query.entity,
                    author=hit.get("author"),
                    published_at=when(hit.get("created_at")),
                )
            )
            if hit.get("title") and hit.get("url"):  # a story: the linked page is a lead too
                found.append(
                    Source(
                        url=hit["url"], title=hit["title"], backend=self.name, entity=query.entity
                    )  # fmt: skip
                )
        return found
