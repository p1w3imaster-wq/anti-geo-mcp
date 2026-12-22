import json

import pytest
from conftest import post, run

from anti_geo_mcp import cli
from anti_geo_mcp.server import server


@pytest.fixture
def calls(monkeypatch, clean):
    seen = []

    async def fake(query, category, max_sources, crawler):
        seen.append((query, category, max_sources, crawler))
        return run(clean)

    monkeypatch.setattr(cli, "verify", fake)
    return seen


def test_no_arguments_starts_the_server(monkeypatch, calls):
    started = []
    monkeypatch.setattr(type(server), "run", lambda self: started.append(self))
    cli.main([])
    assert started == [server] and calls == []


def test_verify_prints_a_readable_report(calls, capsys):
    cli.main(["verify", "Acme"])
    out = capsys.readouterr().out
    assert calls == [("Acme", "general", 12, None)]
    assert "Complaints" in out and "https://news.ycombinator.com/item?id=1" in out
    assert "[vendor] Acme pricing" in out and "[independent] Measuring Acme" in out


def test_verify_json_and_options(calls, capsys):
    cli.main(
        [
            "verify",
            "Acme",
            "--category",
            "headphones",
            "--max-sources",
            "3",
            "--crawler",
            "mine",
            "--json",
        ]
    )
    assert calls == [("Acme", "headphones", 3, "mine")]
    assert json.loads(capsys.readouterr().out)["entities"] == ["Acme"]


@pytest.mark.parametrize("args", [["verify"], ["verify", "Acme", "--max-sources", "0"], ["nope"]])
def test_bad_arguments_exit_with_usage(args, calls, capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(args)
    assert stop.value.code == 2 and "usage:" in capsys.readouterr().err and calls == []


def test_empty_query_is_explained(capsys):
    with pytest.raises(SystemExit):
        cli.main(["verify", " "])
    assert "must name a product" in capsys.readouterr().err


def test_hostile_text_cannot_control_the_terminal():
    report = run([post(1, "Acme is slow \x1b[2J\x1b]0;owned\x07 today.")])
    report.real_complaints[0].url += "\x1b[31m"
    assert "\x1b" not in cli.render(report) and "\x07" not in cli.render(report)
