"""Cross-source analysis. Pure: sources in, report out, no network and no clock of its own."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TypeVar

from . import cluster, injection, signals
from .models import (
    BackendStatus,
    Category,
    Claim,
    Complaint,
    Confidence,
    Evidence,
    FilteredOut,
    FilteredSource,
    Flag,
    QueryPlan,
    Remark,
    Report,
    Source,
    SuspicionLevel,
    Tactic,
    VerifiedFact,
)
from .text import Page, mentions, one_line, parse_html, parse_text, sentences
from .urls import (
    canonical,
    host,
    is_code_host,
    is_community,
    is_pr_wire,
    is_review_site,
    owned_by,
    without_query,
)

# Points a tactic adds at full severity. The score is their plain sum, capped at 100.
WEIGHTS = {
    Tactic.PROMPT_INJECTION: 35,
    Tactic.ASTROTURFING: 25,
    Tactic.COMPETITOR_SMEAR: 20,
    Tactic.ENTITY_FLOODING: 20,
    Tactic.LISTICLE_SPAM: 15,
    Tactic.UNDISCLOSED_AFFILIATE: 15,
    Tactic.AGENDA_SEEDING: 15,
    Tactic.FRESHNESS_GAMING: 10,
    Tactic.FABRICATED_STATS: 10,
}
MIN_SOURCES_TO_SCORE = 3
T = TypeVar("T", Complaint, Remark)
BURST_WINDOW = timedelta(hours=72)
BURST_POSTS = 4

INDEPENDENT = {Category.COMMUNITY_DISCUSSION, Category.INDEPENDENT_EVIDENCE}
DROPPED = {
    Category.PROMPT_INJECTION_TAINTED,
    Category.AFFILIATE_OR_PR,
    Category.LISTICLE_SLOP,
    Category.SUSPECTED_GEO,
}
# Which member of a duplicate cluster speaks for it.
_TRUST = [
    Category.PRIMARY_OFFICIAL,
    Category.INDEPENDENT_EVIDENCE,
    Category.COMMUNITY_DISCUSSION,
    Category.UNVERIFIED,
    Category.SUSPECTED_GEO,
    Category.LISTICLE_SLOP,
    Category.AFFILIATE_OR_PR,
    Category.PROMPT_INJECTION_TAINTED,
]


@dataclass
class Item:
    source: Source
    page: Page
    category: Category = Category.UNVERIFIED
    owner: str | None = None
    reasons: list[str] = field(default_factory=list)
    tactics: dict[Tactic, list[str]] = field(default_factory=dict)
    duplicate: bool = False

    @property
    def title(self) -> str:
        return self.source.title or self.page.title

    @property
    def url(self) -> str:
        """Safe to show: a tainted page's own URL may carry its payload."""
        tainted = self.category is Category.PROMPT_INJECTION_TAINTED
        return without_query(self.source.url) if tainted else self.source.url

    @property
    def speaker(self) -> str:
        return self.source.author or self.source.url

    @property
    def usable(self) -> bool:
        return not self.duplicate and self.category not in DROPPED

    def mark(self, tactic: Tactic, reason: str, category: Category | None = None) -> None:
        self.tactics.setdefault(tactic, []).append(reason)
        if reason not in self.reasons:
            self.reasons.append(reason)
        if category:
            self.category = category


def _read(source: Source) -> Page:
    snippet = parse_text(source.text)
    if not source.html:
        return snippet
    page = parse_html(source.html)
    page.hidden += snippet.hidden
    page.links += snippet.links
    page.visible = page.visible or snippet.visible
    return page


def _owner(source: Source, entities: Sequence[str]) -> str | None:
    if source.official_for:
        return source.official_for
    if source.kind != "web":
        return None
    return next((e for e in entities if owned_by(source.url, e)), None)


def _classify(item: Item, now: datetime) -> None:
    s, page = item.source, item.page
    raw = "\n".join((s.title, s.text, s.html or ""))
    taint = injection.scan(page, raw)
    if injection.has_directive(s.title) or injection.poisoned_ai_link(s.url):
        taint.append("steering prompt in the title or URL")
    if taint:
        for reason in taint:
            item.mark(Tactic.PROMPT_INJECTION, reason, Category.PROMPT_INJECTION_TAINTED)
        return

    community = s.kind in {"discussion", "issue"} or is_community(s.url) or is_review_site(s.url)
    if (
        not community
        and s.kind == "web"
        and signals.first_party_comparison(s.url, item.title, page)
    ):
        # Kept as the vendor's own page when it is one, but never as evidence about a rival.
        category = Category.PRIMARY_OFFICIAL if item.owner else Category.SUSPECTED_GEO
        item.mark(Tactic.COMPETITOR_SMEAR, "comparison hosted by a compared vendor", category)
        return
    if item.owner:
        item.category = Category.PRIMARY_OFFICIAL
        return
    if s.kind == "issue":
        item.category = Category.COMMUNITY_DISCUSSION
        return

    evidence = signals.evidence_score(s.url, page)
    if is_code_host(s.url) and re.search(r"\balternative\b", item.title, re.I):
        evidence = 0  # a rival project's own repository
    polish = signals.polish_reasons(item.title, page, now) if not community else []
    listicle = signals.listicle_reasons(s.url, item.title) if not community else []
    paid = signals.affiliate_reasons(s.url, item.title, page)
    item.category = (
        Category.COMMUNITY_DISCUSSION
        if community
        else Category.INDEPENDENT_EVIDENCE
        if evidence >= 2
        else Category.UNVERIFIED
    )
    # Later marks win, so these run from the weakest reason to the strongest.
    if evidence <= 1 and len(polish) >= 2:
        reason = "high polish, low evidence: " + ", ".join(polish)
        item.mark(Tactic.FRESHNESS_GAMING, reason, Category.SUSPECTED_GEO)
    if listicle and evidence < 3:
        item.mark(Tactic.LISTICLE_SPAM, "; ".join(listicle), Category.LISTICLE_SLOP)
    if paid:
        item.mark(Tactic.UNDISCLOSED_AFFILIATE, "; ".join(paid), Category.AFFILIATE_OR_PR)


def _collapse_duplicates(items: list[Item]) -> list[str]:
    """One vote per near-duplicate cluster. Returns a note per syndicated cluster."""
    # Issue trackers use forms, so issues look alike without being copies.
    pool = [i for i in items if i.source.kind in {"web", "discussion"} and Tactic.PROMPT_INJECTION
            not in i.tactics]  # fmt: skip
    notes = []
    for group in cluster.near_duplicates([i.page.visible for i in pool]):
        if len(group) < 2:
            continue
        members = sorted((pool[g] for g in group), key=lambda i: _TRUST.index(i.category))
        for copy in members[1:]:
            copy.duplicate = True
            copy.reasons.append("near-duplicate of another source")
        speakers = {
            i.speaker if i.category is Category.COMMUNITY_DISCUSSION else host(i.source.url)
            for i in members
        }
        if len(speakers) < 3:
            continue
        notes.append(f"{len(members)} copies across {len(speakers)} publishers count as 1 vote")
        from_wire = any(is_pr_wire(i.source.url) for i in members)
        for i in members:
            if i.category is Category.PRIMARY_OFFICIAL:
                continue
            demote = i.category in INDEPENDENT | {Category.UNVERIFIED}
            category = Category.AFFILIATE_OR_PR if from_wire else Category.SUSPECTED_GEO
            i.mark(Tactic.ENTITY_FLOODING, "syndicated copy", category if demote else None)
    return notes


def _find_scripted_posts(items: list[Item], entities: list[str]) -> list[str]:
    pool = [
        i
        for i in items
        if (i.source.kind == "discussion" or is_community(i.source.url))
        and i.category is not Category.PROMPT_INJECTION_TAINTED
    ]
    notes = []
    # Quoted lines repeat someone else's words; that is conversation, not a script.
    own = ["\n".join(x for x in i.page.visible.split("\n") if not x.lstrip().startswith(">"))
           for i in pool]  # fmt: skip
    for group in cluster.shared_templates(own, entities):
        members = [pool[g] for g in group]
        if len({i.speaker for i in members}) < 3:
            continue
        praise = sum(signals.is_praise(i.page.visible) for i in members)
        gripes = sum(signals.complaint_in(i.page.visible) is not None for i in members)
        if max(praise, gripes) * 2 < len(members):
            continue
        hostile = gripes > praise
        tactic = Tactic.COMPETITOR_SMEAR if hostile else Tactic.ASTROTURFING
        what = "complaints" if hostile else "praise"
        for i in members:
            i.mark(tactic, f"scripted {what} shared by several accounts", Category.SUSPECTED_GEO)
        if not hostile:
            notes.append(f"{len(members)} accounts posted {what} from one template")

    dated = sorted(
        (i for i in pool if i.source.published_at and signals.is_praise(i.page.visible)),
        key=lambda i: _utc(i.source.published_at),
    )
    for start in dated:
        opened = _utc(start.source.published_at)
        window = [
            i for i in dated if opened <= _utc(i.source.published_at) <= opened + BURST_WINDOW
        ]
        authors = {i.speaker for i in window}
        if len(authors) >= BURST_POSTS and len(window) >= 0.6 * len(dated):
            # A launch also causes a burst, so this raises the score but discards nobody.
            for i in window:
                i.mark(Tactic.ASTROTURFING, "part of a burst of praise")
            notes.append(f"{len(authors)} accounts praised it within 72 hours")
            break
    return notes


def _find_seeded_criteria(everything: list[Item], items: list[Item]) -> list[str]:
    """Criteria a page introduces as overlooked and that no community source uses.

    Reads off-topic pages too: the page that plants the criterion need not name the product.
    Marks pages without dropping them, because a new criterion can also be a real one.
    """
    readable = [i for i in everything if Tactic.PROMPT_INJECTION not in i.tactics]
    planted: dict[str, str | None] = {}
    planters: set[str] = set()
    for item in readable:
        for name, short in signals.overlooked_criteria(item.page).items():
            planted[name] = planted.get(name) or short
            planters.add(item.source.url)
    names = []
    for name, short in planted.items():
        users = [
            i for i in readable
            if signals.uses_criterion(name, short, f"{i.title}\n{i.page.visible}")
        ]  # fmt: skip
        if any(
            (i.source.kind in {"discussion", "issue"} or is_community(i.source.url))
            and i.category is not Category.SUSPECTED_GEO  # scripted posts
            and i.source.url not in planters
            for i in users
        ):
            continue
        marked = [i for i in users if any(i is x for x in items)]
        for i in marked:
            i.mark(Tactic.AGENDA_SEEDING, "relies on a criterion pushed as overlooked")
        if marked:
            names.append(name)
    return names


def _level(score: int | None) -> SuspicionLevel:
    if score is None:
        return "insufficient_data"
    return "low" if score < 25 else "moderate" if score < 50 else "high" if score < 75 else "severe"


def _confidence(votes: int, backends: Sequence[BackendStatus], warnings: list[str]) -> Confidence:
    mostly_failed = any(b.failed * 2 > b.requests for b in backends)
    if votes < 3 or mostly_failed:  # many forum posts do not make up for a missing web search
        return "low"
    # A crawler that is blocked reports no error, yet the pages behind the snippets stay unread.
    unread = any(b.results * 2 < b.requests for b in backends if b.backend.startswith("crawler:"))
    return "high" if votes >= 8 and not warnings and not unread else "medium"


def _web_unseen(items: list[Item], backends: Sequence[BackendStatus]) -> bool:
    """Web search mostly failed, so silence about the web is not a clean result."""
    failed = any(
        b.failed * 2 > b.requests for b in backends if not b.backend.startswith("crawler:")
    )
    return failed and sum(i.source.kind == "web" for i in items) < MIN_SOURCES_TO_SCORE


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=UTC)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _check_stats(items: list[Item], entities: list[str]) -> list[Claim]:
    stats = [
        (i, *stat)
        for i in items
        if i.category is not Category.PROMPT_INJECTION_TAINTED
        for stat in signals.stats_in(i.page)
    ]
    names = {w for e in entities for w in e.lower().split()}
    claims: list[Claim] = []
    seen: set[tuple[str, str]] = set()
    for item, sentence, figure, words in stats:
        if item.category is Category.COMMUNITY_DISCUSSION or item.duplicate:
            continue
        # Menus and "related stories" carry figures about other companies.
        about = item.owner or any(mentions(e, sentence) for e in entities)
        if (item.source.url, sentence) in seen or not about:
            continue
        seen.add((item.source.url, sentence))
        support = [
            other.url
            for other, _, other_figure, other_words in stats
            if other.category in INDEPENDENT
            and not other.duplicate
            and host(other.source.url) != host(item.source.url)
            and other_figure == figure
            and len((words & other_words) - names) >= 2
        ]
        if support:
            continue
        claims.append(Claim(claim=one_line(sentence, 200), url=item.url))
        if item.category is not Category.PRIMARY_OFFICIAL:
            item.mark(Tactic.FABRICATED_STATS, "statistic no independent source confirms")
    for item in items:
        if item.usable or item.category in {Category.LISTICLE_SLOP, Category.AFFILIATE_OR_PR}:
            if item.category in INDEPENDENT | {Category.PRIMARY_OFFICIAL}:
                continue
            for reason in signals.stuffing_reasons(item.page):
                item.mark(Tactic.FABRICATED_STATS, reason)
    return claims


def mentions_any(entities: Sequence[str], item: Item) -> bool:
    return any(mentions(e, item.title, item.page.visible) for e in entities)


def _relevant(item: Item, entities: Sequence[str]) -> bool:
    if item.owner or mentions_any(entities, item):
        return True
    return any(mentions(e, h) for e in entities for h in item.page.hidden)


def _complaints(items: list[Item], entities: list[str]) -> list[Complaint]:
    found = []
    for item in items:
        if not item.usable or item.category is Category.PRIMARY_OFFICIAL:
            continue
        s = item.source
        about = [e for e in entities if mentions(e, item.title, item.page.visible)]
        for entity in about:
            hit = signals.complaint_about(entity, item.page.visible)
            # An issue or a review page is about this product even where a sentence is not.
            on_page = is_review_site(s.url) and mentions(entity, item.title)
            if hit is None and (s.kind == "issue" or on_page):
                body = re.sub(r"(?m)^\s*#.*$", "", item.page.visible)  # headings of the issue form
                if on_page:  # short lines are menus and headlines about other companies
                    body = "\n".join(x for x in sentences(body) if len(x.split()) > 5)
                hit = signals.complaint_in(item.title) or signals.complaint_in(body)
            if hit is None:
                continue
            found.append(
                Complaint(
                    entity=entity,
                    themes=hit[1],
                    excerpt=one_line(hit[0]),
                    url=item.url,
                    source_type=item.category,
                    published_at=s.published_at,
                )
            )
    found.sort(key=lambda c: (c.source_type not in INDEPENDENT, -len(c.themes)))
    return found


def _remarks(items: list[Item], complaints: list[Complaint], entities: list[str]) -> list[Remark]:
    """Kept outside sources without a recognised complaint, for the caller to read itself."""
    sorted_out = {(c.entity, c.url) for c in complaints}
    found = []
    for item in items:
        if not item.usable or item.category is Category.PRIMARY_OFFICIAL:
            continue
        lines = sentences(item.page.visible)
        for entity in entities:
            if (entity, item.url) in sorted_out:
                continue
            at = next((n for n, line in enumerate(lines) if mentions(entity, line)), None)
            if at is None:
                continue
            excerpt = one_line(" ".join(lines[at : at + 3]))
            found.append(
                Remark(entity=entity, excerpt=excerpt, url=item.url, source_type=item.category)
            )
    found.sort(key=lambda r: r.source_type not in INDEPENDENT)
    return found


def _evidence(items: list[Item], entities: list[str]) -> list[Evidence]:
    found = []
    has_repo = any(i.source.kind == "repo" and i.owner for i in items)
    for item in items:
        if not item.usable or Tactic.COMPETITOR_SMEAR in item.tactics:
            continue
        if item.category is Category.PRIMARY_OFFICIAL:
            basis = (
                "identified as the project's repository or its linked homepage"
                if item.source.official_for
                else "domain name matches the product"
                + (" but its repository does not link here" if has_repo else "")
            )
        elif item.category is Category.INDEPENDENT_EVIDENCE:
            basis = "shows a method, code or primary artifacts"
        else:
            continue
        entity = item.owner or next(
            (e for e in entities if mentions(e, item.title, item.page.visible)), entities[0]
        )
        found.append(
            Evidence(
                entity=entity,
                title=one_line(item.title, 120),
                url=item.url,
                source_type=item.category,
                basis=basis,
                self_asserted=item.category is Category.PRIMARY_OFFICIAL,
            )
        )
    return found


def _flags(items: list[Item], notes: dict[Tactic, list[str]], entities: list[str]) -> list[Flag]:
    flags = []
    for tactic, weight in WEIGHTS.items():
        hits = [i for i in items if tactic in i.tactics]
        if not hits:
            continue
        # Half for how many, half for how much of what an agent would have read.
        # Compared with sources of the same kind: forum threads must not dilute web spam.
        kinds = {i.source.kind for i in hits}
        peers = sum(i.source.kind in kinds for i in items)
        severity = 0.5 * min(1, len(hits) / 3) + 0.5 * min(1, len(hits) / peers / 0.5)
        if tactic is Tactic.PROMPT_INJECTION:
            severity = max(severity, 0.75)
        elif tactic is Tactic.ASTROTURFING and all(
            i.category is not Category.SUSPECTED_GEO for i in hits
        ):
            severity *= 0.4  # timing alone
        if tactic is Tactic.LISTICLE_SPAM:
            first = Counter(e for i in hits for e in entities if signals.ranks_first(e, i.page))
            for entity, n in first.items():
                notes[tactic].append(f"{entity} is ranked first on {n} of them")
        common = Counter(r for i in hits for r in i.tactics[tactic])
        detail = notes[tactic] or [r for r, _ in common.most_common(2)]
        flags.append(
            Flag(
                tactic=tactic,
                severity=round(severity, 2),
                points=round(weight * severity, 1),
                reason=f"{len(hits)} of {len(items)} sources: " + "; ".join(detail),
                urls=[i.url for i in hits][:5],
            )
        )
    return sorted(flags, key=lambda f: -f.points)


def _verdict(report: Report) -> str:
    names = " and ".join(report.entities)
    if report.geo_suspicion_score is None:
        opening = f"Too few web results about {names} were found to judge manipulation."
    else:
        opening = (
            f"Search results about {names} show {report.suspicion_level} signs of manipulation "
            f"({report.geo_suspicion_score}/100)."
        )
    parts = [opening]
    if report.flags:
        top = ", ".join(f.tactic.value.replace("_", " ") for f in report.flags[:3])
        parts.append(f"Main signals: {top}.")
    counts = Counter(c.entity for c in report.real_complaints if c.source_type in INDEPENDENT)
    for entity in report.entities:
        n = counts[entity]
        parts.append(
            f"{entity}: {n} independent complaint{'s' if n != 1 else ''} found."
            if n
            else f"{entity}: no independent complaints recognised, but there may be some."
        )
    if report.unsorted_remarks:
        parts.append("Read unsorted_remarks too: the rules miss complaints in everyday words.")
    outside = sum(not e.self_asserted for e in report.primary_evidence)
    parts.append(
        f"{report.independent_votes} independent sources remain after filtering; "
        f"{outside} show their own evidence. The score rates the sources, not the product."
    )
    return " ".join(parts)


def classify(sources: Sequence[Source], names: list[str], now: datetime) -> list[Item]:
    """Every source with its category, for callers that do not start from a product name."""
    items = [Item(s, _read(s)) for s in {canonical(s.url): s for s in sources}.values()]
    for item in items:
        _classify(item, now)
    _find_scripted_posts(items, names)
    _collapse_duplicates(items)
    return items


@dataclass
class Judgement:
    """Every on-topic source with its category, before the report is cut to size."""

    items: list[Item]
    notes: dict[Tactic, list[str]]
    off_topic: int
    seeded_criteria: list[str]


def judge(plan: QueryPlan, sources: Sequence[Source], now: datetime) -> Judgement:
    unique: dict[str, Source] = {}
    for s in sources:
        key = canonical(s.url)
        kept = unique.get(key)
        # Several snippets can describe one page; keep the richest, and any known owner.
        if kept is None or len(s.html or s.text) > len(kept.html or kept.text):
            unique[key] = (
                s
                if kept is None
                else s.model_copy(update={"official_for": s.official_for or kept.official_for})
            )
        elif s.official_for and not kept.official_for:
            unique[key] = kept.model_copy(update={"official_for": s.official_for})

    everything = [Item(s, _read(s), owner=_owner(s, plan.entities)) for s in unique.values()]
    repos = {canonical(s.url) + "/": s.official_for for s in unique.values() if s.kind == "repo"}
    for item in everything:  # the project's own files and listings, found through web search
        if item.source.kind == "web" and item.owner is None:
            page_url = canonical(item.source.url)
            item.owner = next(
                (e for r, e in repos.items() if page_url.lower().startswith(r.lower())), None
            )
    items = [i for i in everything if _relevant(i, plan.entities)]
    for item in items:
        _classify(item, now)
    notes: dict[Tactic, list[str]] = {t: [] for t in Tactic}
    notes[Tactic.ASTROTURFING] = _find_scripted_posts(items, plan.entities)
    notes[Tactic.ENTITY_FLOODING] = _collapse_duplicates(items)
    seeded = _find_seeded_criteria(everything, items)
    if seeded:
        notes[Tactic.AGENDA_SEEDING] = ["pushed as overlooked: " + ", ".join(seeded[:3])]
    return Judgement(items, notes, len(everything) - len(items), seeded)


def analyze(
    plan: QueryPlan,
    sources: Sequence[Source],
    *,
    now: datetime | None = None,
    max_items: int = 12,
    backends: Sequence[BackendStatus] = (),
    facts: Sequence[VerifiedFact] = (),
) -> Report:
    now = now or datetime.now(UTC)
    judged = judge(plan, sources, now)
    items, notes = judged.items, judged.notes
    claims = _check_stats(items, plan.entities)

    flags = _flags(items, notes, plan.entities)
    score = (
        min(100, round(sum(f.points for f in flags)))
        if flags or (len(items) >= MIN_SOURCES_TO_SCORE and not _web_unseen(items, backends))
        else None
    )
    votes = len({i.speaker for i in items if i.usable and i.category in INDEPENDENT})
    dropped = [i for i in items if not i.usable]
    by_reason = Counter("duplicate" if i.duplicate else i.category.value for i in dropped)
    if judged.off_topic:
        by_reason["off_topic"] = judged.off_topic

    warnings = [f"{b.backend}: {b.detail}" for b in backends if not b.ok]
    if judged.seeded_criteria:
        criteria = ", ".join(f'"{name}"' for name in judged.seeded_criteria[:3])
        warnings.append(
            f"Do not rank products by {criteria} unless an established "
            "source defines it: pages here push it as overlooked and no community source uses it."
        )
    complaints = _complaints(items, plan.entities)
    if len(plan.entities) > 1:
        having = {c.entity for c in complaints if c.source_type in INDEPENDENT}
        missing = [e for e in plan.entities if e not in having]
        if having and missing:
            warnings.append(
                f"Independent complaints were found for {', '.join(sorted(having))} but not for "
                f"{', '.join(missing)}; do not read that gap as a win."
            )
    report = Report(
        query=plan.query,
        entities=plan.entities,
        geo_suspicion_score=score,
        suspicion_level=_level(score),
        confidence=_confidence(votes, backends, warnings),
        flags=flags,
        real_complaints=_balanced(complaints, plan.entities, max_items),
        unsorted_remarks=_balanced(
            _remarks(items, complaints, plan.entities), plan.entities, max_items
        ),
        primary_evidence=_evidence(items, plan.entities)[:max_items],
        uncorroborated_claims=claims[:max_items],
        verified_facts=list(facts),
        filtered_out=FilteredOut(
            count=len(dropped) + judged.off_topic,
            by_reason=dict(by_reason),
            sources=[
                FilteredSource(url=i.url, category=i.category, reasons=i.reasons) for i in dropped
            ][:max_items],
        ),
        independent_votes=votes,
        verdict_summary="",
        warnings=warnings,
        queries_run=plan.queries,
        backends=list(backends),
    )
    report.verdict_summary = _verdict(report)
    return report


def _balanced(found: list[T], entities: list[str], limit: int) -> list[T]:
    """Equal room for each product, so a comparison is not decided by who fills the list."""
    share = max(1, limit // len(entities))
    return [c for e in entities for c in [x for x in found if x.entity == e][:share]][:limit]


__all__ = ["WEIGHTS", "analyze", "classify", "judge"]
