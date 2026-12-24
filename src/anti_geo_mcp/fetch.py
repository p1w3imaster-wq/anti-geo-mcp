"""Polite, read-only fetching of public pages named by untrusted search results."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from . import __version__

USER_AGENT = f"anti-geo-mcp/{__version__}"
MAX_BYTES = 1_500_000
_MAX_REDIRECTS = 4
# Slots times this covers the largest request (30 pages) within the pipeline's 15 seconds, so
# hanging sites cannot use up the time of the ones that answer.
SITE_SECONDS = 7.0
SLOTS = 15
PER_HOST = 2


class Refused(Exception):
    """The page will not be fetched; its search snippet is used instead."""


async def check_public(url: str) -> None:
    """Reject anything that is not a public web address, so results cannot reach inside."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username:
        raise Refused("not a plain web address")
    if parts.port not in {None, 80, 443}:
        raise Refused("unusual port")
    try:
        found = await asyncio.get_running_loop().getaddrinfo(
            parts.hostname, parts.port or 443, type=socket.SOCK_STREAM
        )
    except (OSError, UnicodeError) as error:
        raise Refused("name does not resolve") from error
    if not all(ipaddress.ip_address(entry[4][0]).is_global for entry in found):
        raise Refused("not a public address")


class HttpFetcher:
    """The built-in crawler: plain HTTP, robots.txt respected, no JavaScript."""

    name = "http"

    def __init__(self, client: httpx.AsyncClient, concurrency: int = SLOTS) -> None:
        self._client = client
        self._slots = asyncio.Semaphore(concurrency)
        self._hosts: dict[str, asyncio.Semaphore] = {}
        self._robots: dict[str, RobotFileParser | None] = {}

    async def _get(self, url: str) -> tuple[str, httpx.Response, bytes]:
        for _ in range(_MAX_REDIRECTS + 1):
            await check_public(url)
            async with self._client.stream(
                "GET", url, headers={"User-Agent": USER_AGENT}, follow_redirects=False, timeout=8
            ) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                body = b""
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                return url, response, body[:MAX_BYTES]
        raise Refused("too many redirects")

    async def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            rules: RobotFileParser | None = None
            try:
                _, response, body = await self._get(origin + "/robots.txt")
                if response.status_code == 200:
                    rules = RobotFileParser()
                    rules.parse(body.decode("utf-8", "replace").splitlines())
            except (httpx.HTTPError, httpx.InvalidURL, Refused):
                pass
            self._robots[origin] = rules
        found = self._robots[origin]
        return found is None or found.can_fetch(USER_AGENT, url)

    async def html(self, url: str) -> str | None:
        """The page's HTML, or None when it is refused, blocked, not HTML or failing.

        Raises TimeoutError when the site does not answer in time.
        """
        name = urlsplit(url).netloc.lower()
        same_host = self._hosts.setdefault(name, asyncio.Semaphore(PER_HOST))
        async with same_host, self._slots, asyncio.timeout(SITE_SECONDS):
            try:
                await check_public(url)
                if not await self._allowed(url):
                    return None
                _, response, body = await self._get(url)
            except (httpx.HTTPError, httpx.InvalidURL, Refused, ValueError):
                return None
        if response.status_code != 200 or "html" not in response.headers.get("content-type", ""):
            return None
        return body.decode(response.encoding or "utf-8", "replace")
