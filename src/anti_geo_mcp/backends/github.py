"""GitHub search: the project's own repository, and what its users report (no key needed)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from ..models import SearchQuery, Source
from ..urls import owned_by, slug
from .base import request_json, when

_API = "https://api.github.com/search/"
_WELL_KNOWN_STARS = 5000


class GitHub:
    name = "github"
    compact = True

    def __init__(self, client: httpx.AsyncClient, token: str | None = None) -> None:
        self._client = client
        self._headers = {"Accept": "application/vnd.github+json"}
        if token:
            self._headers["Authorization"] = f"Bearer {token}"
        self._repos: dict[str, dict[str, Any] | None] = {}
        self._lock = asyncio.Lock()

    async def _find(self, what: str, params: dict[str, str | int]) -> list[dict[str, Any]]:
        data = await request_json(
            self._client, "GET", _API + what, params=params, headers=self._headers
        )
        return list(data.get("items", []))

    async def _repo(self, entity: str) -> dict[str, Any] | None:
        """The project's repository: same name, plus an owner, homepage or following to back it."""
        async with self._lock:
            if entity not in self._repos:
                params: dict[str, str | int] = {
                    "q": f"{entity} in:name", "sort": "stars", "per_page": 5,
                }  # fmt: skip
                self._repos[entity] = next(
                    (
                        r
                        for r in await self._find("repositories", params)
                        if slug(r["name"]) == slug(entity)
                        and (
                            slug(r["owner"]["login"]) == slug(entity)
                            or owned_by(r.get("homepage") or "", entity)
                            or r["stargazers_count"] >= _WELL_KNOWN_STARS
                        )
                    ),
                    None,
                )
            return self._repos[entity]

    async def search(self, query: SearchQuery, limit: int) -> list[Source]:
        if query.intent == "community":
            return []
        repo = await self._repo(query.entity)
        if query.intent == "official":
            if repo is None:
                return []
            found = [
                Source(
                    url=repo["html_url"],
                    title=repo["full_name"],
                    text=repo.get("description") or "",
                    kind="repo",
                    backend=self.name,
                    entity=query.entity,
                    official_for=query.entity,
                )
            ]
            if str(repo.get("homepage") or "").startswith("http"):
                found.append(
                    Source(
                        url=repo["homepage"],
                        title=query.entity,
                        backend=self.name,
                        entity=query.entity,
                        official_for=query.entity,
                    )  # fmt: skip
                )
            return found
        if repo is None:  # searching all of GitHub for a common word returns noise
            return []
        q = f"repo:{repo['full_name']} is:issue"
        issues = await self._find(
            "issues", {"q": q, "sort": "reactions", "order": "desc", "per_page": limit}
        )
        return [
            Source(
                url=i["html_url"],
                title=f"{query.entity}: {i['title']}",
                text=(i.get("body") or "")[:4000],
                kind="issue",
                backend=self.name,
                entity=query.entity,
                author=(i.get("user") or {}).get("login"),
                published_at=when(i.get("created_at")),
            )
            for i in issues
        ]
