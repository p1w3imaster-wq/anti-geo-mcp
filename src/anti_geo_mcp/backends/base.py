from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from ..models import SearchQuery, Source


class BackendError(Exception):
    """A search could not be done. The message is shown to the user, so it holds no secrets."""


class Backend(Protocol):
    name: str
    compact: bool
    """True when one query per product and intent is enough, because the backend builds its own."""

    async def search(self, query: SearchQuery, limit: int) -> list[Source]: ...


async def request_json(client: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> Any:
    try:
        response = await client.request(method, url, timeout=15, **kwargs)
    except httpx.HTTPError as error:
        raise BackendError(f"unreachable ({type(error).__name__})") from error
    if response.status_code in {403, 429}:
        raise BackendError(f"rate limited or refused (HTTP {response.status_code})")
    if response.status_code == 402:
        raise BackendError("out of credits for this billing period")
    if response.status_code == 401:
        raise BackendError("API key rejected")
    if response.status_code >= 400:
        raise BackendError(f"HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as error:
        raise BackendError("unreadable response") from error


def when(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        found = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)
