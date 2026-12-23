"""The README's tables must be what the benchmark prints, and fixtures must be safe to publish."""

import json
import re

from anti_geo_mcp.models import Source, Tactic
from benchmarks.playbooks import _playbooks, outcome
from benchmarks.run import FIXTURES, HERE, README, blocks, replace_block, run


def test_readme_tables_are_reproducible():
    text = README.read_text()
    for name, body in blocks().items():
        assert replace_block(text, name, body) == text, f"run benchmarks.run --write ({name})"


def test_every_playbook_is_caught():
    playbooks = _playbooks()
    assert len({p.tactic for p in playbooks}) == len(Tactic)
    for p in playbooks:
        assert p.tactic in {f.tactic for f in outcome(p).flags}


def test_filtering_lowers_the_commercial_share():
    for r in run():
        assert r.paid_kept / max(r.kept, 1) < r.paid_before / r.read_before, r.product


def test_fixtures_cover_both_kinds_and_hold_only_short_excerpts():
    fixtures = [json.loads(p.read_text()) for p in FIXTURES.glob("*.json")]
    assert len(fixtures) == 5 and {f["kind"] for f in fixtures} == {"software", "physical"}
    for fixture in fixtures:
        for source in map(Source.model_validate, fixture["sources"]):
            assert len(source.text) <= 1300 and len(source.html or "") <= 9000, source.url
            assert re.fullmatch(r"user\d+|None", str(source.author))


def test_every_seed_page_has_a_label():
    pages = json.loads((HERE / "labels.json").read_text())["pages"]
    cases = json.loads((HERE / "seeds.json").read_text())["cases"]
    assert {u for c in cases for s in c["searches"] for u in s["urls"]} == set(pages)
