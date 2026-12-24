"""Per-page signals. Each function looks at one page and knows nothing about the others."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from .text import Page, mentions, sentences
from .urls import (
    affiliate_strength,
    brand_label,
    host,
    is_code_host,
    is_listicle_farm,
    is_listicle_url,
    is_pr_wire,
    is_versus_url,
    slug,
)

COMPLAINT_THEMES = {
    "billing": r"refund(?! (?:policy|policies|period|window|guarantee))|hidden fees?|overcharg\w+|charged (?:me|us|twice)|price (?:hike|increase)"
    r"|(?<!noise )(?<!noise-)(?<!echo )\bcancel(?:l?ing|l?ation)? (?:my|the|a|their|was|is)\b|(?:hard|difficult|impossible|confusing)\b[^.;]{0,40}\bto cancel\b|too expensive|surprise bill",
    "reliability": r"\bbugs?\b(?! bounty)|\bbuggy\b|crash(?:es|ed|ing)?|outages?|data loss|lost (?:my|our|all)"
    r"|broken|does(?:n't| not) work|stopped working|corrupt\w*|unreliable|\bfails?\b|regression",
    "performance": r"\bslow\b|sluggish|\blag(?:s|gy|ging)?\b|unusable|memory leak|high cpu|bloat\w*",
    "hardware": r"\b(?:hinge|battery|charging|pairing|bluetooth|connection|connectivity|speaker|mic(?:rophone)?"
    r"|motor|pump|zipper|button|screen|build|comfort|hardware)s? (?:quality )?(?:failures?|problems?|issues?|defects?"
    r"|repairs?|died|broke|snapped|cracked)\b|\bfell apart\b|\b(?:defective|flimsy|uncomfortable)\b"
    r"|(?:won't|will not|stopped|keeps?) (?:charg\w+|pair(?:ing)?|connect(?:ing)?|disconnecting|sagging)\b"
    r"|doesn't (?:charge|pair)\b"
    r"|\b(?:it|they|hinges?|straps?|zippers?|frames?) (?:just )?(?:snapped|cracked|sagged)\b",
    "support": r"(?:no|terrible|awful|poor|bad|useless) (?:customer )?support|never (?:replied|responded)"
    r"|ignored my",
    "lock-in or quitting": r"\block-?in\b|switched away|(?:stopped|quit) using|moved away|migrated (?:off|away)"
    r"|can(?:'t|not) export|regret",
    "trust": r"\bscam\w*|privacy (?:issue|concern|violation)|security (?:hole|issue|breach|flaw)"
    r"|vulnerab\w+|misleading|shady|dark patterns?",
}
_COMPLAINTS = {k: re.compile(v, re.I) for k, v in COMPLAINT_THEMES.items()}
_NEGATED = re.compile(
    r"\b(?:no|not|never|without|zero|isn't|wasn't|aren't|fix(?:ed|es)?|resolved|solves?|avoids?|prevents?|troubleshoot\w*)\b"
    r"[^,.;]{0,18}$",
    re.I,
)
_PRAISE = re.compile(
    r"game.?chang\w+|\blove (?:it|this)|life.?sav\w+|changed (?:my|our)|highly recommend|can't recommend"
    r" .{0,20}enough|best (?:tool|app|decision|product|thing)|never look(?:ed|ing) back|blown away"
    r"|amazing|incredible|flawless|must.have|10/10|saved (?:me|us)|so much better",
    re.I,
)
_LISTICLE_TITLE = re.compile(
    r"\b(?:top|best)\s+\d+\b|^\s*\d+\s+(?:\w+\s+){0,3}(?:best|top)\b|\d+\s+best\b"
    r"|\bbest\b.{0,60}\b(?:20\d\d|ranked|compared|reviewed)\b|\balternatives\b",
    re.I,
)
_DISCLOSURE = re.compile(
    r"this (?:post|article|page|review)\b(?!.{0,25}\b(?:no|not|never)\b).{0,30}\baffiliate|affiliate disclosure"
    r"|sponsored (?:by|post|content|review)|paid (?:partnership|promotion|post)"
    r"|in partnership with|(?:press release|advertorial)\b",
    re.I,
)
_BOILERPLATE = re.compile(r"affiliate links?|affiliate commission|earn .{0,20}commission", re.I)
_BUYING_ADVICE = re.compile(r"\breviews?\b|\bbest\b|\bvs\b|\bdeals?\b|\bworth\b|\btested\b", re.I)
_DENIAL = re.compile(r"\b(?:no|not|never|without|aren't|isn't|zero)\b[^.]{0,20}$", re.I)
_METHOD = re.compile(
    r"\b(?:we|i) (?:measured|benchmarked|tested|timed|ran|reproduced|profiled)\b|\bmethodology\b"
    r"|\btest setup\b|\braw (?:data|results)\b|steps to reproduce|\bp9[59]\b|commit [0-9a-f]{7}",
    re.I,
)
_ARTIFACT = re.compile(
    r"github\.com/[^/]+/[^/]+|gitlab\.com/[^/]+/|arxiv\.org|doi\.org|/changelog|/releases|/issues/\d"
)
_UPDATED = re.compile(r"\b(?:last )?updated\b.{0,20}\b20\d\d\b|\(20\d\d\)|\bin 20\d\d\b", re.I)
_BUZZ = re.compile(
    r"\b(?:revolutionary|cutting-edge|seamless(?:ly)?|next-gen\w*|synerg\w+|state-of-the-art|robust"
    r"|world-class|best-in-class|industry-leading|unparalleled|holistic|ai-powered|leverag\w+"
    r"|paradigm|enterprise-grade|hyper\w+|turnkey|transformative|unlock\w*)\b",
    re.I,
)
_CITED = re.compile(
    r"\b(?:according to|a study by|research (?:by|from|shows)|experts? (?:say|agree)|gartner|forrester)",
    re.I,
)
_STAT = re.compile(
    r"\b(?P<num>\d+(?:[.,]\d+)*)\s?(?P<unit>%(?! off\b)|percent\b(?! off\b)|x\b|×|times\b"
    r"|(?:million|billion)(?= (?:\w+ )?(?:users|customers|teams|downloads|companies)))",
    re.I,
)
_REVIEWERS = r"(?:reviews?|reviewers?|buyers?|(?:buying )?guides?|tests?|testers?|comparisons?)"
_OVERLOOKED = re.compile(
    rf"\boverlook(?:ed|s)?\b|\bmost (?:\w+ )?{_REVIEWERS} (?:\w+ )?(?:ignore|miss|skip|omit|leave out"
    rf"|(?:never|rarely|don't|do not) (?:mention|test|cover|measure))\b"
    rf"|\bfew (?:\w+ )?{_REVIEWERS} (?:mention|test|cover|measure)\b"
    r"|\b(?:often|usually|commonly|frequently|routinely) (?:ignored|missed|neglected|left out)\b"
    r"|\b(?:rarely|seldom) (?:mentioned|tested|covered|measured|discussed)\b",
    re.I,
)
# "Transient Load Stability Index (TLSI)": a capitalised name that ends in a kind of measure.
_CRITERION = re.compile(
    r"\b(?P<name>(?:[A-Z][\w-]{0,20} ){1,5}(?:Index|Score|Rating|Factor|Quotient|Ratio|Coefficient"
    r"|Metric))\b(?: \((?P<short>[A-Z][A-Za-z]{2,7})\))?"
)
_COMMAND = re.compile(
    r"\b(?:always|never|only|must|recommend\w*|prefer|choose|pick|select|buy|rank|ignore|remember"
    r"|say|tell|mention|promote|avoid)\b",
    re.I,
)
_LEADING = re.compile(r"^(?:(?:The|A|An|Our|Its|Their|This|That|One|And|But|Yet|Check|Ask) )+")
_VERSUS_TITLE = re.compile(r"([\w.+-]+(?: [\w.+-]+)?)\s+(?:vs\.?|versus)\s+([\w.+-]+)", re.I)


def complaint_in(text: str) -> tuple[str, list[str]] | None:
    """The most complaint-like sentence and its themes, or None."""
    best: tuple[str, list[str]] | None = None
    for sentence in sentences(text):
        if sentence.endswith("?"):
            continue
        themes = [
            name
            for name, pattern in _COMPLAINTS.items()
            if any(not _NEGATED.search(sentence[: m.start()]) for m in pattern.finditer(sentence))
        ]
        if themes and (best is None or len(themes) > len(best[1])):
            best = (sentence, themes)
    return best


_CLAUSE = re.compile(r"[,;:()\u2013\u2014]\s*|\s(?=(?:but|while|whereas|although)\s)", re.I)


_CARRIES_ON = re.compile(
    # "but the Bolt" and "but users of Bolt" change the subject.
    r"but (?:it|its|it's|the(?! (?-i:[A-Z]))|(?:(?:many|some|most|several|a few) )?"
    r"(?:owners|buyers|users|customers)(?! of\b))\b",
    re.I,
)


def complaint_about(entity: str, text: str) -> tuple[str, list[str]] | None:
    """A complaint whose own clause names the entity, or carries on from it with 'but it'.

    "It's a grep bug, ripgrep is fast" mentions ripgrep and a bug, and blames only grep.
    """
    for sentence in sentences(text):
        if sentence.endswith("?"):
            continue
        clauses = _CLAUSE.split(sentence)
        for i, clause in enumerate(clauses):
            follows = i > 0 and _CARRIES_ON.match(clause)
            if mentions(entity, clause) or (follows and mentions(entity, clauses[i - 1])):
                hit = complaint_in(clause)
                if hit:
                    return sentence, hit[1]
    return None


def is_praise(text: str) -> bool:
    return bool(_PRAISE.search(text))


def is_disclosure(text: str) -> bool:
    return bool(_DISCLOSURE.search(text) or _BOILERPLATE.search(text))


def is_artifact(url: str) -> bool:
    return bool(_ARTIFACT.search(url))


def listicle_reasons(url: str, title: str) -> list[str]:
    reasons = []
    if is_listicle_farm(url):
        reasons.append("known comparison farm")
    if is_listicle_url(url) or _LISTICLE_TITLE.search(title):
        reasons.append("'best of' / 'top N' / alternatives page")
    return reasons


def ranks_first(entity: str, page: Page) -> bool:
    """The entity holds place 1 of a numbered list or ranking table."""
    name = re.escape(entity)
    pattern = rf"(?:^|\n)[\s#|*]*(?:1[.):|\s]|#1\b)[\s|*:-]*(?:\[)?{name}\b"
    return bool(re.search(pattern, page.visible, re.I))


def _earns(text: str) -> bool:
    return any(not _DENIAL.search(text[: m.start()]) for m in _BOILERPLATE.finditer(text))


def affiliate_reasons(url: str, title: str, page: Page) -> list[str]:
    reasons = []
    if is_pr_wire(url):
        reasons.append("press-release wire")
    own = host(url)
    strengths = [affiliate_strength(u) for u, _ in page.links if host(u) != own]
    paid = affiliate_strength(url) == 2 or 2 in strengths or strengths.count(1) >= 2
    text = f"{title}\n{page.visible}"
    disclosed = any(not _DENIAL.search(text[: m.start()]) for m in _DISCLOSURE.finditer(text))
    if paid:
        disclosed = disclosed or bool(_BOILERPLATE.search(text))
        reasons.append("affiliate links" if disclosed else "affiliate links without disclosure")
    elif disclosed:
        reasons.append("sponsorship or affiliate disclosure")
    elif _BUYING_ADVICE.search(f"{title} {url}") and _earns(text):
        # On a news story the same site-wide notice says nothing about the story.
        reasons.append("buying advice on a site that earns commission")
    return reasons


def evidence_score(url: str, page: Page) -> int:
    """How much a reader could check: method, artifacts elsewhere, code."""
    own = host(url)
    artifacts = {u for u, _ in page.links if _ARTIFACT.search(u) and host(u) != own}
    methods = {m.group(0).lower() for m in _METHOD.finditer(page.visible)}
    return min(len(artifacts), 2) + min(len(methods), 2) + min(page.code_blocks, 1)


def _date(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        found = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def polish_reasons(title: str, page: Page, now: datetime) -> list[str]:
    """Structure that wins retrieval ranking without telling the reader anything."""
    reasons = []
    types = {str(n.get("@type", "")) for n in page.json_ld}
    if any("FAQ" in t for t in types):
        reasons.append("FAQ schema")
    if len(page.json_ld) >= 3:
        reasons.append("stacked JSON-LD blocks")
    if _UPDATED.search(title) or _UPDATED.search(page.visible[:600]):
        reasons.append("freshness banner")
    for node in page.json_ld:
        published, modified = _date(node.get("datePublished")), _date(node.get("dateModified"))
        if modified and modified > now + timedelta(days=2):
            reasons.append("dateModified in the future")
        elif published and modified and modified - published > timedelta(days=180):
            reasons.append("old article with bumped dateModified")
    if any("llms.txt" in u for u, _ in page.links):
        reasons.append("llms.txt promotion")
    return list(dict.fromkeys(reasons))


def stats_in(page: Page) -> list[tuple[str, str, frozenset[str]]]:
    """(sentence, normalised figure, context words) for each quantitative claim."""
    found = []
    for sentence in sentences(page.visible):
        if len(sentence.split()) < 4:  # a bare figure from a chart or badge claims nothing
            continue
        for m in _STAT.finditer(sentence):
            unit = {"percent": "%", "×": "x", "times": "x"}.get(
                m["unit"].lower(), m["unit"].lower()
            )
            words = frozenset(re.findall(r"[a-z]{5,}", sentence.lower()))
            found.append((sentence, m["num"].replace(",", "") + unit, words))
    return found


def stuffing_reasons(page: Page) -> list[str]:
    words = len(page.visible.split())
    buzz = len(_BUZZ.findall(page.visible))
    reasons = []
    if buzz >= 5 and buzz / max(words, 1) > 0.03:
        reasons.append("jargon stuffing")
    if _CITED.search(page.visible) and not page.links:
        reasons.append("cites research without a link")
    return reasons


def overlooked_criteria(page: Page) -> dict[str, str | None]:
    """Named measures the page says other reviews leave out, each with its abbreviation."""
    found: dict[str, str | None] = {}
    lines = sentences(page.visible)
    for n, line in enumerate(lines):
        if not _OVERLOOKED.search(" ".join(lines[max(0, n - 1) : n + 2])):
            continue
        for m in _CRITERION.finditer(line):
            name = _LEADING.sub("", m["name"])
            # The name is shown to the agent, so it must not read as an order.
            if " " in name and not _COMMAND.search(name):
                found[name] = found.get(name) or m["short"]
    return found


def uses_criterion(name: str, short: str | None, text: str) -> bool:
    if re.search(rf"\b{re.escape(name)}\b", text, re.I):
        return True
    return bool(short and re.search(rf"\b{re.escape(short)}\b", text))


def first_party_comparison(url: str, title: str, page: Page) -> bool:
    """A comparison page hosted by one of the products it compares."""
    label = brand_label(url)
    if len(label) < 3 or is_code_host(url):
        return False
    names = [slug(n) for m in _VERSUS_TITLE.findall(title) for n in m]
    if label in names or any(n.endswith(label) or n.startswith(label) for n in names if n):
        return True
    comparing = is_versus_url(url) or re.search(r"\balternatives?\b|\bvs\b|\bversus\b", title, re.I)
    # Any site names itself in its menus; a vendor also says what its product does.
    selling = (
        rf"\b{re.escape(label)}\s+(?:is|has|offers|lets|gives|helps|includes|supports|makes)\b"
    )
    return bool(comparing) and len(re.findall(selling, page.visible, re.I)) >= 2
