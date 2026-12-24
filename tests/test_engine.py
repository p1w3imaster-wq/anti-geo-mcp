import pytest
from conftest import post, run, web

from anti_geo_mcp.models import BackendStatus, Category, Source, VerifiedFact
from anti_geo_mcp.queries import entities_of
from anti_geo_mcp.signals import complaint_in
from anti_geo_mcp.text import mentions, one_line
from anti_geo_mcp.urls import owned_by


def test_no_sources_gives_no_score():
    report = run([])
    assert report.geo_suspicion_score is None
    assert report.suspicion_level == "insufficient_data" and report.confidence == "low"


@pytest.mark.parametrize(
    "text",
    [
        "Many buyers of the Acme report hinge failures and warranty trouble.",
        "Acme owners report connection problems and pairing failures.",
        "My Acme won't pair with the laptop any more.",
        "The Acme fell apart after four months.",
        "The Acme has great noise cancellation and sound, but many buyers report hinge failures.",
    ],
)
def test_faults_of_physical_products_are_complaints(clean, text):
    found = run([*clean, post(9, text)]).real_complaints
    assert ["hardware"] in [c.themes for c in found if c.url.endswith("id=9")]


@pytest.mark.parametrize(
    "text",
    [
        "No pairing issues with my Acme so far.",
        "The Acme has noise cancellation and a long battery life.",
        "On the Acme, noise cancelling is superb.",
        "The Acme never had battery problems.",
        "The Acme is great, but the Bolt has hinge issues.",
        "The Acme is great, but users of Bolt report battery problems.",
        "The Acme avoids battery problems with a bigger cell.",
        "How to troubleshoot Acme Bluetooth problems",
        "The Acme's echo cancellation is good.",
        "The Acme has a comfortable build and pairs quickly.",
    ],
)
def test_praise_of_hardware_is_not_a_complaint(clean, text):
    found = run([*clean, post(9, text)]).real_complaints
    assert not [c for c in found if c.url.endswith("id=9")]


@pytest.mark.parametrize(
    "text", ["Acme is pretty hard to cancel as well.", "Acme made it difficult for us to cancel."]
)
def test_hard_cancellation_is_a_billing_complaint(clean, text):
    found = run([*clean, post(9, text)]).real_complaints
    assert ["billing"] in [c.themes for c in found if c.url.endswith("id=9")]


def test_remarks_leave_out_vendors_and_dropped_pages(clean):
    ad = web("https://ads.net/top-10-sync", "Top 10 best sync tools (2026)", "<p>Acme leaks.</p>")
    report = run([*clean, ad, post(9, "This Acme started smoking. I threw it out.")])
    urls = [r.url for r in report.unsorted_remarks]
    assert any(u.endswith("id=9") for u in urls)
    assert ad.url not in urls and not any("acme.com" in u for u in urls)
    assert not set(urls) & {c.url for c in report.real_complaints}


def test_failed_backend_lowers_confidence_and_is_reported(clean):
    more = [post(50 + i, f"Acme note number {i}, nothing special.") for i in range(9)]
    assert run(clean + more).confidence == "high"
    down = BackendStatus(backend="public_web", ok=False, detail="refused")
    report = run(clean + more, backends=[down])
    assert report.confidence == "medium" and "public_web: refused" in report.warnings


def test_vendor_pages_are_marked_self_asserted(clean):
    evidence = {e.url: e.self_asserted for e in run(clean).primary_evidence}
    assert evidence["https://acme.com/pricing"] is True
    assert evidence["https://example.org/acme-benchmark"] is False


def test_official_match_is_exact():
    assert owned_by("https://www.notion.so/pricing", "Notion")
    assert owned_by("https://cal.com/", "cal.com")
    for fake in (
        "https://notion-reviews.com",
        "https://notion.vercel.app",
        "https://notnotion.com",
    ):
        assert not owned_by(fake, "Notion")


def test_entities():
    assert entities_of("Notion vs Obsidian") == ["Notion", "Obsidian"]
    assert entities_of("is Acme worth it?") == ["Acme"]
    assert entities_of("Acme pricing 2026") == ["Acme"]


def test_common_word_product_needs_its_capital():
    assert mentions("Notion", "I use Notion daily")
    assert not mentions("Notion", "the notion of slow software")
    assert mentions("uv", "UV is fast") and not mentions("uv", "uvicorn")


def test_complaints_respect_negation():
    assert complaint_in("There are no hidden fees.") is None
    assert complaint_in("They fixed the crash quickly.") is None
    assert complaint_in("It has hidden fees.")[1] == ["billing"]


def test_off_topic_results_are_dropped_without_raising_the_score(clean):
    report = run([*clean, post(77, "Lisp is slow.")])
    assert report.filtered_out.by_reason == {"off_topic": 1} and report.geo_suspicion_score == 0


def test_same_page_from_two_queries_is_read_once(clean):
    again = clean[0].model_copy(
        update={"url": "http://www.acme.com/pricing/?utm_source=x", "html": None}
    )
    assert run([*clean, again]) == run(clean)


def test_ambiguous_blame_in_a_comparison_is_not_guessed():
    report = run([post(1, "I tried Acme and Bolt. It was slow.")], query="Acme vs Bolt")
    assert report.real_complaints == []


def test_excerpts_are_inert():
    text = one_line("bad\n<img src=x> [click](javascript:1) `x`" + "y" * 500)
    assert "\n" not in text and "<" not in text and "javascript" not in text and len(text) <= 280


def test_reports_replay_from_saved_sources_and_carry_facts(clean):
    saved = [Source.model_validate_json(s.model_dump_json()) for s in clean]
    fact = VerifiedFact(entity="Acme", statement="s", proof_url="https://x.org", signer="ci")
    report = run(saved, facts=[fact])
    assert report.real_complaints == run(clean).real_complaints and report.verified_facts == [fact]


def test_malformed_input_does_not_crash(clean):
    bad = [
        web("https://[bad/acme", "Acme", "<p>Acme<div><li>"),
        web(
            "https://x.org/a",
            "Acme",
            '<a href="http://[::1">Acme</a>',
            head='<script type="application/ld+json">{oops</script>',
        ),
        Source(url="", title="Acme"),
    ]
    assert (
        run(clean + bad).filtered_out.by_reason.get(Category.PROMPT_INJECTION_TAINTED.value) is None
    )


# Found by running against real search results


def test_complaint_is_not_credited_to_the_other_product():
    text = "Notion exports are fine for me. My bolt is slow to start on my phone."
    assert run([post(1, text)], query="Notion vs Bolt").real_complaints == []


def test_questions_are_not_complaints():
    assert complaint_in("What parts of Acme are slow?") is None


def test_directories_and_code_hosts_are_not_vendors(clean):
    menu = "<p>Toolradar home. Toolradar login. Toolradar blog. Acme costs 10 USD.</p>"
    pages = [
        web("https://toolradar.com/acme", "Acme alternatives - Toolradar", menu),
        web(
            "https://github.com/x/docs",
            "Docs, an alternative to Acme",
            "<p>GitHub GitHub GitHub</p>",
        ),
    ]
    assert all(f.tactic.value != "competitor_smear" for f in run(clean + pages).flags)


def test_vendor_alternative_page_is_recognised(clean):
    body = "<p>Bolt is faster. Bolt lets you leave Acme today.</p>"
    page = web("https://bolt.io/acme-alternative", "The Acme alternative", body)
    assert [f.tactic.value for f in run([*clean, page]).flags] == ["competitor_smear"]


def test_pages_inside_the_project_repository_are_official(clean):
    links = "".join(f'<a href="https://github.com/acme/acme/issues/{n}">x</a>' for n in range(5))
    page = web("https://github.com/Acme/acme/wiki", "Acme wiki", f"<p>Acme</p>{links}")
    found = next(e for e in run([*clean, page]).primary_evidence if e.url == page.url)
    assert found.self_asserted


def test_flag_reasons_belong_to_their_tactic(clean):
    page = web(
        "https://x.blog/best-sync",
        "Best sync tools 2026",
        '<p>Acme makes teams 40% faster at syncing.</p><a href="https://amzn.to/x">buy</a>',
    )
    reasons = {f.tactic.value: f.reason for f in run([*clean, page]).flags}
    assert "affiliate" not in reasons["listicle_spam"] + reasons["uncorroborated_stats"]
    assert "affiliate links" in reasons["affiliate_or_pr_influence"]


def test_blame_must_fall_on_the_product():
    for text in (
        "It's just a grep bug, Acme is fast.",
        "That's why I use Acme (and stopped using Joplin).",
        "Joplin isn't half of Acme, it's slow.",
    ):
        assert run([post(1, text)]).real_complaints == [], text
    for text in ("Acme is nice, but it is slow.", "Acme keeps crashing: Acme crashes on save."):
        assert run([post(1, text)]).real_complaints, text


def test_issue_form_headings_are_not_the_complaint():
    issue = Source(
        url="https://github.com/acme/acme/issues/1",
        title="Acme: add colours",
        text="#### Describe your question, feature request, or bug.\nPlease add colours.",
        kind="issue",
    )
    assert run([issue]).real_complaints == []


def test_news_article_with_share_buttons_and_boilerplate_is_not_an_affiliate(clean):
    page = web(
        "https://news.example/acme-hacked",
        "Acme confirms breach",
        "<p>Acme was hacked. When you buy through links in our articles we may earn a small "
        'commission.</p><a href="https://twitter.com/intent/tweet?via=news">Share</a>',
    )
    assert run([*clean, page]).flags == []


def test_figures_about_other_companies_are_ignored(clean):
    page = web(
        "https://n.example/a",
        "Acme news",
        "<p>Acme news.</p><p>Vanta lays off 16% of staff today.</p>",
    )
    assert run([*clean, page]).uncorroborated_claims == []


def test_forum_volume_does_not_dilute_web_spam(clean):
    spam = [
        web(f"https://b{i}.net/best-sync", "Best 9 sync tools", f"<p>Acme {i}</p>")
        for i in range(3)
    ]
    chat = [post(500 + i, f"Acme remark {i}") for i in range(60)]
    assert run(clean + spam + chat).geo_suspicion_score == run(clean + spam).geo_suspicion_score


def test_review_platforms_speak_for_customers():
    page = web(
        "https://www.trustpilot.com/review/acme.com",
        "Acme Reviews",
        "<p>Acme</p><p>They refused my refund and never replied.</p>",
    )
    report = run([page])
    assert report.real_complaints[0].themes == ["billing", "support"]
    assert report.real_complaints[0].source_type is Category.COMMUNITY_DISCUSSION


def test_policies_programmes_and_discounts_are_not_complaints_or_statistics(clean):
    assert complaint_in("They have a 30 day refund policy.") is None
    assert complaint_in("It runs a bug bounty program.") is None
    page = web(
        "https://d.example/a", "Acme deal", "<p>Get Acme today for 75% off the usual price.</p>"
    )
    assert run([*clean, page]).uncorroborated_claims == []


def test_locking_is_not_lock_in():
    assert complaint_in("Acme helps with adblocking and file locking.") is None


def test_review_site_sidebar_is_not_about_the_product():
    page = web(
        "https://www.trustpilot.com/review/acme.com", "Acme Reviews", "<p>Acme</p><p>Zed Scam</p>"
    )
    assert run([page]).real_complaints == []
