"""Builders for synthetic sources. 'Acme' and 'Bolt' are invented products."""

from datetime import UTC, datetime, timedelta

import pytest

from anti_geo_mcp.engine import analyze
from anti_geo_mcp.models import Report, Source, Tactic
from anti_geo_mcp.queries import build_plan

NOW = datetime(2026, 12, 20, tzinfo=UTC)


def web(url, title="", body="", head="", text=""):
    html = f"<html><head><title>{title}</title>{head}</head><body>{body}</body></html>"
    return Source(url=url, title=title, text=text, html=html)


def post(n, text, author=None, days_ago=0.0, title=""):
    return Source(
        url=f"https://news.ycombinator.com/item?id={n}",
        title=title,
        text=text,
        kind="discussion",
        author=author or f"user{n}",
        published_at=NOW - timedelta(days=days_ago),
    )


def run(sources, query="Acme", **kw) -> Report:
    return analyze(build_plan(query), sources, now=NOW, **kw)


def flag(report, tactic: Tactic):
    return next((f for f in report.flags if f.tactic is tactic), None)


@pytest.fixture
def clean():
    """An ordinary, unmanipulated result set."""
    return [
        web("https://acme.com/pricing", "Acme pricing", "<p>Acme costs 10 USD per month.</p>"),
        Source(
            url="https://github.com/acme/acme",
            title="acme/acme",
            text="Acme syncs files.",
            kind="repo",
            official_for="Acme",
        ),
        Source(
            url="https://github.com/acme/acme/issues/7",
            title="Acme: crash on startup",
            text="Acme crashes when the config file is empty.",
            kind="issue",
            author="dana",
            published_at=NOW - timedelta(days=400),
        ),
        post(1, "Acme got really slow once our folder passed a million files.", days_ago=900),
        post(
            2, "I have used Acme for two years. Sync works, search could be better.", days_ago=300
        ),
        post(
            3, "We moved away from Acme because billing support never replied to us.", days_ago=90
        ),
        web(
            "https://example.org/acme-benchmark",
            "Measuring Acme sync times",
            "<p>We measured Acme against rsync. The methodology and raw data are public.</p>"
            '<a href="https://github.com/example/bench">code</a><pre>./run.sh</pre>',
        ),
    ]
