"""Backends, fetching and the MCP surface, with the network faked."""

import asyncio
import socket

import httpx
import mcp
import pytest

from anti_geo_mcp import pipeline
from anti_geo_mcp.backends import BackendError, default_backends
from anti_geo_mcp.backends.public_web import parse_duckduckgo
from anti_geo_mcp.fetch import HttpFetcher
from anti_geo_mcp.models import SearchQuery, Source
from anti_geo_mcp.server import server

Q = SearchQuery(text='"Acme" complaints', entity="Acme", intent="negative")


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def backend(name, handler, **env):
    return next(b for b in default_backends(client(handler), env) if b.name == name)


def test_backend_selection():
    def names(**env):
        return [b.name for b in default_backends(client(lambda r: None), env)]

    assert names() == ["hackernews", "github", "public_web"]
    assert names(BRAVE_API_KEY="k", TAVILY_API_KEY="k") == [
        "hackernews",
        "github",
        "brave",
        "tavily",
    ]


@pytest.mark.parametrize(
    ("name", "env", "payload"),
    [
        (
            "firecrawl",
            "FIRECRAWL_API_KEY",
            {"data": {"web": [{"url": "https://a.org", "title": "T", "description": "D"}]}},
        ),
        (
            "brave",
            "BRAVE_API_KEY",
            {"web": {"results": [{"url": "https://a.org", "title": "T", "description": "D"}]}},
        ),
        (
            "tavily",
            "TAVILY_API_KEY",
            {"results": [{"url": "https://a.org", "title": "T", "content": "D"}]},
        ),
    ],
)
def test_keyed_backends(name, env, payload):
    def handler(request):
        assert "sekret" in str(request.headers.raw) and "sekret" not in str(request.url)
        return httpx.Response(200, json=payload)

    (found,) = asyncio.run(backend(name, handler, **{env: "sekret"}).search(Q, 5))
    assert (found.url, found.title, found.text.strip()) == ("https://a.org", "T", "D")


def test_hackernews_reads_comments_and_story_links():
    hits = [
        {"objectID": 1, "comment_text": "Acme &amp; co<p>is <i>slow</i>", "story_title": "S", "author": "a",
         "created_at": "2025-01-01T00:00:00Z"},
        {"objectID": 2, "title": "Acme", "url": "https://acme.com", "author": "b"},
    ]  # fmt: skip
    found = asyncio.run(
        backend("hackernews", lambda r: httpx.Response(200, json={"hits": hits})).search(Q, 5)
    )
    assert [s.kind for s in found] == ["discussion", "discussion", "web"]
    assert found[0].text == "Acme &amp; co\nis slow" and found[0].published_at.year == 2025


def test_hackernews_includes_category_to_disambiguate():
    seen = []

    def handler(request):
        seen.append(request.url.params["query"])
        return httpx.Response(200, json={"hits": []})

    q = SearchQuery(
        text='"Obsidian" note taking app bugs',
        entity="Obsidian",
        intent="negative",
        category="note taking app",
    )
    asyncio.run(backend("hackernews", handler).search(q, 5))
    assert seen and '"Obsidian" note taking app' in seen[0]


def repo(name, owner, stars, homepage=""):
    return {"name": name, "full_name": f"{owner}/{name}", "owner": {"login": owner}, "stargazers_count": stars,
            "homepage": homepage, "html_url": f"https://github.com/{owner}/{name}", "description": "d"}  # fmt: skip


def test_github_ignores_a_lookalike_repository():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"items": [repo("acme", "stranger", 40)]})

    assert asyncio.run(backend("github", handler).search(Q, 5)) == []
    assert calls == ["/search/repositories"]


def test_github_searches_issues_of_the_real_repository():
    def handler(request):
        if request.url.path.endswith("repositories"):
            return httpx.Response(
                200, json={"items": [repo("acme", "team", 40, "https://acme.com")]}
            )
        assert "repo:team/acme" in request.url.params["q"]
        issue = {
            "html_url": "https://github.com/team/acme/issues/1",
            "title": "crash",
            "body": None,
            "user": None,
        }
        return httpx.Response(200, json={"items": [issue]})

    (found,) = asyncio.run(backend("github", handler).search(Q, 5))
    assert found.kind == "issue" and found.title == "Acme: crash"


def test_public_web_stops_at_a_challenge():
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(202 if "duck" in request.url.host else 429, text="anomaly-modal")

    web = backend("public_web", handler)

    async def twice():
        for _ in range(2):
            with pytest.raises(BackendError, match="refusing automated"):
                await web.search(Q, 5)

    asyncio.run(twice())
    assert len(calls) == 2  # one try per engine, never repeated


def test_duckduckgo_parsing_skips_ads():
    row = '<a class="result__a" href="{}">T <b>x</b></a><a class="result__snippet" href="#">S &amp; s</a>'
    page = row.format("//duckduckgo.com/l/?uddg=https%3A%2F%2Fa.org%2Fp") + row.format(
        "https://duckduckgo.com/y.js?ad=1"
    )
    assert parse_duckduckgo(page) == [("https://a.org/p", "T x", "S & s")]


@pytest.fixture
def dns(monkeypatch):
    async def lookup(self, name, port, **kw):
        address = {"inside.org": "10.0.0.5", "localhost": "127.0.0.1"}.get(name, "93.184.216.34")
        if name[0].isdigit():
            address = name
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", lookup)


def fetch(handler, url):
    return asyncio.run(HttpFetcher(client(handler)).html(url))


def page(request):
    if request.url.path == "/robots.txt":
        return httpx.Response(200, text="User-agent: *\nDisallow: /private")
    if request.url.path == "/jump":
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})
    assert request.url.host == "a.org", "reached a host it should not"
    return httpx.Response(200, html="<p>hi</p>")


def test_fetch_public_page(dns):
    assert fetch(page, "https://a.org/x") == "<p>hi</p>"


@pytest.mark.parametrize(
    "url",
    ["https://a.org/private/x", "https://a.org/jump", "http://localhost/", "http://inside.org/",
     "http://169.254.169.254/", "file:///etc/passwd", "http://a.org:8080/", "https://u:p@a.org/"],
)  # fmt: skip
def test_fetch_refuses(dns, url):
    assert fetch(page, url) is None


class Fake:
    name, compact = "fake", False

    async def search(self, query, limit):
        if "scam" in query.text:
            raise BackendError("down")
        return [
            Source(
                url="https://news.ycombinator.com/item?id=5",
                text="Acme is slow.",
                kind="discussion",
            )
        ]


def test_tool_over_mcp(monkeypatch):
    monkeypatch.setattr(pipeline, "default_backends", lambda c: [Fake()])

    async def call():
        async with mcp.Client(server) as session:
            tools = (await session.list_tools()).tools
            return tools, await session.call_tool("verify_product", {"query": "Acme"})

    tools, result = asyncio.run(call())
    assert [t.name for t in tools] == ["verify_product", "recommend_product"]
    assert all(t.annotations.read_only_hint for t in tools)
    report = result.structured_content
    assert report["real_complaints"][0]["excerpt"] == "Acme is slow."
    assert report["warnings"] == ["fake: 1 of 7 queries failed: down"]


def test_running_out_of_credits_is_explained():
    firecrawl = backend("firecrawl", lambda r: httpx.Response(402), FIRECRAWL_API_KEY="k")
    with pytest.raises(BackendError, match="out of credits"):
        asyncio.run(firecrawl.search(Q, 5))
