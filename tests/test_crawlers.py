import asyncio
import importlib.metadata as md
import json

import httpx
import pytest
from conftest import post, run

from anti_geo_mcp import crawlers, fetch, pipeline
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


@pytest.mark.parametrize(("opened", "expected"), [(5, "medium"), (6, "high")])
def test_confidence_is_not_high_when_most_pages_stayed_shut(opened, expected):
    posts = [post(i, f"Acme remark {i}") for i in range(20)]
    crawler = BackendStatus(backend="crawler:http", ok=True, results=opened, requests=12)
    assert run(posts, backends=[crawler]).confidence == expected


def test_no_score_when_web_search_failed_and_no_web_page_was_seen():
    posts = [post(i, f"Acme remark {i}") for i in range(20)]
    down = BackendStatus(backend="public_web", ok=False, requests=7, failed=7, detail="refused")
    report = run(posts, backends=[down])
    assert report.geo_suspicion_score is None and report.suspicion_level == "insufficient_data"
    up = BackendStatus(backend="public_web", ok=True, requests=7, failed=0)
    assert run(posts, backends=[up]).geo_suspicion_score == 0


def test_a_hanging_site_does_not_hold_up_the_report(monkeypatch):
    class Slow(Mine):
        async def html(self, url):
            await asyncio.sleep(60 if "hang" in url else 0)
            return await super().html(url)

    monkeypatch.setattr(pipeline, "PAGE_SECONDS", 0.05)
    report = verify(Slow(), "https://hang.org/x", "https://a.org/x")
    assert report.real_complaints
    assert any("no answer within 0.05 seconds" in w for w in report.warnings)


def test_hanging_sites_leave_time_for_the_others(monkeypatch):
    async def public(url):
        return None

    async def handler(request):
        await asyncio.sleep(60 if "slow" in request.url.host else 0)
        return httpx.Response(200, html="<p>Acme</p>")

    monkeypatch.setattr(fetch, "check_public", public)
    monkeypatch.setattr(pipeline, "check_public", public)
    monkeypatch.setattr(fetch, "SITE_SECONDS", 0.2)
    monkeypatch.setattr(pipeline, "PAGE_SECONDS", 0.6)
    urls = [f"https://slow{i}.org/" for i in range(20)] + [f"https://ok{i}.org/" for i in range(10)]

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as web:
            return await pipeline._open_pages(fetch.HttpFetcher(web), urls)

    pages, status = asyncio.run(go())
    assert [p is not None for p in pages] == [False] * 20 + [True] * 10
    assert status.failed == 20 and "no answer in time" in status.detail


def test_one_host_gets_at_most_two_requests_at_once(monkeypatch):
    async def public(url):
        return None

    active = peak = 0

    async def handler(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return httpx.Response(200, html="<p>Acme</p>")

    monkeypatch.setattr(fetch, "check_public", public)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as web:
            crawler = fetch.HttpFetcher(web)
            await asyncio.gather(*(crawler.html(f"https://a.org/{i}") for i in range(8)))

    asyncio.run(go())
    assert peak == 2


def test_a_hanging_search_does_not_hold_up_the_report(monkeypatch):
    class Hanging(Results):
        async def search(self, query, limit):
            if query.intent == "negative":
                await asyncio.sleep(60)
            return await super().search(query, limit)

    monkeypatch.setattr(pipeline, "SEARCH_SECONDS", 0.05)
    report = asyncio.run(
        pipeline.verify("Acme", backends=[Hanging("https://a.org/x")], crawler=Mine())
    )
    assert report.real_complaints
    assert any("results: 1 of 3 queries failed: no answer" in w for w in report.warnings)
