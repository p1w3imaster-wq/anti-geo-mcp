"""Search backends. Add one by implementing ``Backend`` and listing it in ``default_backends``."""

from __future__ import annotations

import os
from collections.abc import Mapping

import httpx

from .base import Backend, BackendError
from .github import GitHub
from .hackernews import HackerNews
from .keyed import Brave, Firecrawl, Tavily
from .public_web import PublicWeb

__all__ = ["Backend", "BackendError", "default_backends"]


def default_backends(
    client: httpx.AsyncClient, env: Mapping[str, str] | None = None
) -> list[Backend]:
    """Zero-key sources always; keyed web search replaces the scraped fallback when configured."""
    env = os.environ if env is None else env
    keyed: list[Backend] = [
        cls(client, env[variable])
        for variable, cls in (
            ("FIRECRAWL_API_KEY", Firecrawl),
            ("BRAVE_API_KEY", Brave),
            ("TAVILY_API_KEY", Tavily),
        )
        if env.get(variable)
    ]
    return [
        HackerNews(client),
        GitHub(client, env.get("GITHUB_TOKEN")),
        *(keyed or [PublicWeb(client)]),
    ]
