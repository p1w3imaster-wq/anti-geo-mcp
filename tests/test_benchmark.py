"""The README's tables must be what the benchmark prints, and fixtures must be safe to publish."""

import json
import re

from conftest import post
from conftest import run as judged

from anti_geo_mcp.models import Source, Tactic
from benchmarks.complaints import CASES, score
from benchmarks.playbooks import _playbooks, outcome
from benchmarks.run import FIXTURES, HERE, README, blocks, replace_block, run


def test_readme_tables_are_reproducible():
    text = README.read_text()
    for name, body in blocks().items():
        assert replace_block(text, name, body) == text, f"run benchmarks.run --write ({name})"


def test_readme_states_the_complaint_score():
    found, real, wrong, other = score()
    stated = f"found {found} of {real} complaints and wrongly flagged {wrong} of {other} others"
    assert stated in " ".join(README.read_text().split())


def test_no_complaint_is_lost_even_when_the_rules_miss_it():
    cases = [c["text"] for c in json.loads(CASES.read_text()) if c["complaint"]]
    report = judged([post(i, text) for i, text in enumerate(cases)], max_items=100)
    seen = {r.url for r in [*report.real_complaints, *report.unsorted_remarks]}
    assert len(seen) == len(cases) and report.unsorted_remarks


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
