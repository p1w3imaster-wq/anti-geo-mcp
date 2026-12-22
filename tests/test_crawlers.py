import asyncio
import importlib.metadata as md
import json

import httpx
import pytest
from conftest import post, run

from anti_geo_mcp import crawlers, pipeline
from anti_geo_mcp.backends import BackendError
from anti_geo_mcp.fetch import HttpFetcher
from anti_geo_mcp.models import BackendStatus, Source


class Mine:
    name = "mine"

    def __init__(self):
        self.asked = []

    async def html(self, url):
        self.asked.append(url)
        if "broken" in url:
            raise RuntimeError("boom")
        return "<title>Acme</title><p>Acme is slow on large folders.</p>"


class Results:
    name, compact = "results", True

    def __init__(self, *urls):
        self.urls = urls

    async def search(self, query, limit):
        return [Source(url=u, title="Acme") for u in self.urls]


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    async def check(url):
        if "inside" in url:
            raise pipeline.Refused("private")

    monkeypatch.setattr(pipeline, "check_public", check)


def verify(crawler, *urls):
    return asyncio.run(pipeline.verify("Acme", backends=[Results(*urls)], crawler=crawler))


def load(name=None, handler=None, **env):
    c = httpx.AsyncClient(transport=httpx.MockTransport(handler or (lambda r: httpx.Response(500))))
    return crawlers.load_crawler(name, api=c, web=c, env=env)


def test_custom_crawler_object_is_used():
    mine = Mine()
    report = verify(mine, "https://a.org/x")
    assert mine.asked == ["https://a.org/x"]
    assert report.real_complaints[0].excerpt == "Acme is slow on large folders."
    assert report.backends[-1].backend == "crawler:mine" and report.backends[-1].results == 1


def test_no_crawler_is_sent_to_a_private_address():
    mine = Mine()
    verify(mine, "http://inside.org/x", "https://a.org/x")
    assert mine.asked == ["https://a.org/x"]


def test_a_failing_page_is_reported_and_the_rest_is_kept():
    report = verify(Mine(), "https://broken.org/x", "https://a.org/x")
    assert report.real_complaints
    assert any("1 failed: RuntimeError" in w for w in report.warnings)


def test_selection():
    assert isinstance(load(), HttpFetcher)
    assert load("firecrawl", FIRECRAWL_API_KEY="k").name == "firecrawl"
    assert load(ANTI_GEO_CRAWLER="firecrawl", FIRECRAWL_API_KEY="k").name == "firecrawl"
    assert load("http", ANTI_GEO_CRAWLER="firecrawl").name == "http"
    with pytest.raises(ValueError, match="needs FIRECRAWL_API_KEY"):
        load("firecrawl")
    with pytest.raises(ValueError, match="available: firecrawl, http"):
        load("nope")


def test_installed_plugin_is_found_by_name(monkeypatch):
    entry = md.EntryPoint("mine", f"{__name__}:Mine", crawlers.ENTRY_POINTS)
    monkeypatch.setattr(crawlers, "entry_points", lambda group: [entry])
    assert load("mine").name == "mine"


def test_firecrawl_is_asked_to_obey_robots():
    def handler(request):
        sent = json.loads(request.content)
        assert sent["webBotAuth"] is True and sent["proxy"] == "basic"
        status = 404 if "gone" in sent["url"] else 200
        return httpx.Response(
            200, json={"data": {"rawHtml": "<p>hi</p>", "metadata": {"statusCode": status}}}
        )

    crawler = load("firecrawl", handler, FIRECRAWL_API_KEY="k")
    assert asyncio.run(crawler.html("https://a.org")) == "<p>hi</p>"
    assert asyncio.run(crawler.html("https://a.org/gone")) is None


def test_firecrawl_out_of_credits():
    crawler = load("firecrawl", lambda r: httpx.Response(402), FIRECRAWL_API_KEY="k")
    with pytest.raises(BackendError, match="out of credits"):
        asyncio.run(crawler.html("https://a.org"))


def test_confidence_is_low_when_most_web_searches_failed():
    posts = [post(i, f"Acme remark {i}") for i in range(20)]
    down = BackendStatus(backend="public_web", ok=False, requests=7, failed=6, detail="refused")
    assert run(posts, backends=[down]).confidence == "low"
