"""Which products deserve attention for a need. Pure: sources in, picks out, no network, no clock.

A pick needs two voices that are paid in different ways: a lab living on subscriptions, a lab living
on commissions, or owners. Everything else is a lead or noise. The same bar applies to praise and to
complaints, so neither a fan campaign nor a smear can decide alone.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlsplit

from . import signals
from .engine import Item, classify
from .models import Drawback, Noise, Pick, Quote, Recall, Source, Tactic, Voice
from .text import mentions, one_line, sentences
from .urls import (
    affiliate_strength,
    is_code_host,
    is_commission_lab,
    is_community,
    is_pr_wire,
    is_reader_funded_lab,
)

NEW_DAYS = 90
SETTLED_DAYS = 14  # a review earlier than this after release is launch coverage
LABS = {Voice.READER_FUNDED_LAB, Voice.COMMISSION_LAB}
# Words that tell two models of one brand apart: "Crisp" is not "Crisp Pro".
_VARIANT = {"pro", "max", "plus", "ultra", "mini", "xl", "lite", "se", "air", "slim", "dual"}
_FILLER = {"the", "a", "review", "with", "and", "in", "series", "quart", "qt", "inch", "new"}
_SIZES = {"extra", "large", "small", "medium", "compact", "budget", "cheap", "premium", "overall"}
_SHOP = re.compile(r"(?:^|\.)(?:amazon\.|bestbuy\.com|walmart\.com|target\.com|homedepot\.com)")
# "Acme Crisp 500", not "Buying guides", "Acme Cri..." or "Our 2026 awards"
_NAME = re.compile(
    r"(?!.*(?:\.\.\.|\\|\b202\d\b))(?:[A-Z0-9]\S*(?: [a-z]\S*)? [A-Z0-9]|[a-z][A-Z])"
)
_BUTTON = re.compile(r"^(?:buy|shop|see|check|view|get|read|compare|find|best|all)\b|\$", re.I)
_YEARS = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|many|several)(?:\+|-ish)?"
_LASTED = re.compile(
    rf"\b{_YEARS} (?:years?|yrs?)\b.{{0,60}}\b(?:still|strong|fine|perfect\w*|great"
    r"|no (?:issues|problems))"
    r"|\bstill (?:works?|working|going|runs?|running|use|using|love)\b"
    r".{0,60}\b(?:years?|yrs?)\b",
    re.I,
)
_BOUGHT = re.compile(
    r"\b(?:i|we)(?:'ve| have)? (?:bought|purchased|paid for)\b|\bmy own money\b"
    r"|\bbought (?:it|them) (?:myself|ourselves)\b|\bteardown\b"
    r"|\bafter (?:\w+ ){0,2}(?:weeks|months) (?:of|with)\b",
    re.I,
)
_SUPPLIED = re.compile(
    r"\bembargo\b|\breview (?:unit|sample)s?\b|\bpress (?:sample|release|event)s?\b|\bgifted\b"
    r"|\b(?:sent|provided|supplied|loaned) (?:to )?(?:us|me)\b"
    r"|\bprovided by the (?:maker|manufacturer|brand)\b",
    re.I,
)
_TERMS = re.compile(
    r"\bauto(?:matic(?:ally)?)?[- ]?renew\w*|\brestocking fee|\bfinal sale\b|\bnon-?refundable\b"
    r"|\bsubscription (?:is )?required\b|\brequires? a subscription\b",
    re.I,
)
_REGRESSED = re.compile(
    r"\b(?:newer|new|current|latest) (?:version|model|ones?|batch)\b"
    r".{0,60}\b(?:worse|cheaper|flims\w+|downgrad\w+)"
    r"|\bquality (?:has |have )?(?:gone|went) (?:down|downhill)"
    r"|\bnot as good as (?:the old|they used|it used)"
    r"|\bsilent(?:ly)? (?:downgrad\w+|changed)"
    r"|\bolder (?:model|version)s? (?:was|were|is|are) better",
    re.I,
)
_MONTHS = (
    "january february march april may june july august september october november december".split()
)
_RELEASED = re.compile(
    r"\b(?:released|launched|came out|went on sale|available since|release date)\b[^.\n]{0,30}?"
    rf"\b({'|'.join(m[:3] for m in _MONTHS)})[a-z]*\.? (?:(\d{{1,2}})(?:st|nd|rd|th)?,? )?(20\d\d)",
    re.I,
)
_PRICE = re.compile(r"\$\s?(\d[\d,]*(?:\.\d\d)?)")


def _tokens(name: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", name.lower()) if t not in _FILLER]


@dataclass
class Candidate:
    name: str
    need: set[str]
    voices: dict[Voice, list[Quote]] = field(default_factory=lambda: defaultdict(list))
    rank: float = 0

    @property
    def brand(self) -> str:
        return self.name.split()[0]

    @property
    def model(self) -> list[str]:
        """What is left of the name once brand and kind of product are taken away."""
        return [t for t in _tokens(self.name)[1:] if t not in self.need]

    @property
    def codes(self) -> set[str]:
        return {t for t in self.model if len(t) >= 4 and re.search(r"\d", t)}

    @property
    def numbers(self) -> set[str]:
        return {t for t in self.model if re.search(r"\d", t)}

    def _clashes(self, numbers: set[str]) -> bool:
        """Another number is another model: "Crisp 2" is neither "Crisp" nor "Crisp 3"."""
        if self.numbers and numbers:
            return not self.numbers & numbers
        return any(len(n) == 1 for n in self.numbers ^ numbers)

    def same_as(self, other: Candidate) -> bool:
        a, b = set(self.model), set(other.model)
        if self.brand.lower() != other.brand.lower() or not a or not b:
            return False
        if self.codes and other.codes:
            return bool(self.codes & other.codes)
        if (a ^ b) & _VARIANT or self._clashes(other.numbers):
            return False
        words_a, words_b = ({t for t in s if not t.isdigit()} - self.codes for s in (a, b))
        small, large = sorted((words_a, words_b - other.codes), key=len)
        return bool(small) and small <= large

    def named_in(self, text: str) -> bool:
        """The exact model, not only the brand."""
        for m in re.finditer(rf"\b{re.escape(self.brand)}\b", text, re.I):
            near = re.findall(r"[a-z0-9]+", text[m.end() : m.end() + 60].lower())[:7]
            if self.codes & set(near):
                return True
            words = [t for t in self.model if t not in self.codes and not t.isdigit()]
            if words and set(words) <= set(near):
                span = set(near[: len(self.model) + 1])
                other = {t for t in span if re.search(r"\d", t)}
                if not (span - set(self.model)) & _VARIANT and not self._clashes(other):
                    return True
        return False


def need_words(need: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", need.lower())
    return {w for word in words for w in (word, word.rstrip("s"), word + "s")}


def _names_need(need: str, text: str, enough: Callable[[Iterable[bool]], bool] = all) -> bool:
    words = need.lower().split()
    return enough(bool(re.search(rf"\b{re.escape(w.rstrip('s'))}", text.lower())) for w in words)


def voice_of(source: Source) -> Voice:
    if is_reader_funded_lab(source.url):
        return Voice.READER_FUNDED_LAB
    if is_commission_lab(source.url):
        return Voice.COMMISSION_LAB
    if source.kind == "discussion" or is_community(source.url):
        return Voice.OWNER
    return Voice.OTHER


def lab_picks(item: Item, need: str) -> list[str]:
    """Models a lab links from one of its "best" pages, in the page's order."""
    about = f"{item.source.url} {item.title}"
    if not re.search(r"\bbest\b|recommend|equipment-review", about, re.I):
        return []
    if not _names_need(need, about.replace("-", " ")):
        return []  # a page on another kind of product
    shown = item.page.visible.lower()
    found: list[str] = []
    for link, text in item.page.links:
        name = re.sub(r"\s+", " ", re.sub(r"\bReview$", "", text.strip())).strip()
        words = _tokens(name)
        if not (2 <= len(words) <= 9) or not _NAME.match(name) or _BUTTON.search(name):
            continue
        own_words = set(words) - need_words(need) - _SIZES
        if words[0] not in own_words or len(own_words) < 2:
            continue  # a heading or a recipe, not a brand and a model
        url = urljoin(item.source.url, link)
        path = urlsplit(url).path.lower()
        tail = "/".join(path.strip("/").split("/")[-3:])  # not the site sections before it
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if urlsplit(url).netloc != urlsplit(item.source.url).netloc:
            named = bool(_SHOP.search(urlsplit(url).netloc)) or affiliate_strength(url) == 2
        elif re.search(r"/best\b", path) and link != f"#{slug}":
            named = False
        elif _names_need(need, path.replace("-", " ")) and not link.startswith("#"):
            named = words[0] in tail and sum(w in tail for w in words) >= 0.6 * len(words)
        else:  # a jump link, or a review filed under a wider kind: be sure it is a model
            named = (
                (link == f"#{slug}" or slug in tail)
                and bool(re.search(r"\d", name))
                and shown.count(name.lower()) >= 2
            )
        if named and name not in found:
            found.append(name)
    return found


def _quote(item: Item, text: str) -> Quote:
    return Quote(excerpt=one_line(text), url=item.url, voice=voice_of(item.source))


def _about(candidate: Candidate, item: Item) -> list[str]:
    """Sentences on the exact model, each with the one after it."""
    lines = sentences(f"{item.title}.\n{item.page.visible}")
    return [" ".join(lines[n : n + 2]) for n, line in enumerate(lines) if candidate.named_in(line)]


def _released(texts: Sequence[str], now: datetime) -> int | None:
    for text in texts:
        if m := _RELEASED.search(text):
            month = next(n for n, name in enumerate(_MONTHS, 1) if name.startswith(m[1].lower()))
            try:
                day = datetime(int(m[3]), month, int(m[2] or 1), tzinfo=now.tzinfo)
            except ValueError:
                continue
            if day <= now:
                return (now - day).days
    return None


def candidates_in(items: Sequence[Item], need: str) -> list[Candidate]:
    """Models named by labs, best supported first."""
    kind = need_words(need)
    found: list[Candidate] = []
    for item in items:
        voice = voice_of(item.source)
        if voice not in LABS or Tactic.PROMPT_INJECTION in item.tactics:
            continue
        for place, name in enumerate(lab_picks(item, need)):
            new = Candidate(name, kind)
            known = next((c for c in found if c.same_as(new)), None)
            if known is None:
                found.append(known := new)
            if voice not in known.voices:
                known.voices[voice].append(_quote(item, f"{name} is on the page: {item.title}"))
                known.rank += 1 / (place + 2)
    return sorted(found, key=lambda c: (-len(c.voices), -c.rank))


def _attach_recalls(pick: Pick, candidate: Candidate, recalls: Sequence[Recall]) -> None:
    for recall in recalls:
        if mentions(candidate.brand.lower(), recall.title.lower()):
            scope = "model" if candidate.named_in(recall.title) else "brand"
            pick.recalls.append(recall.model_copy(update={"scope": scope}))


def _pick(candidate: Candidate, items: Sequence[Item], recalls: Sequence[Recall],
          now: datetime) -> Pick:  # fmt: skip
    voices = {v: list(q) for v, q in candidate.voices.items()}
    complaints: list[tuple[Item, str, list[str]]] = []
    unsorted, terms, texts = [], [], []
    price = None
    settled = False
    for item in items:
        if not item.usable and voice_of(item.source) not in LABS:
            continue
        said = _about(candidate, item)
        if not said or Tactic.PROMPT_INJECTION in item.tactics:
            continue
        voice = voice_of(item.source)
        texts += said
        whole = " ".join(said)
        hit = signals.complaint_in(whole)
        regressed = _REGRESSED.search(whole)
        if hit or regressed:
            themes = [*(hit[1] if hit else []), *(["got worse"] if regressed else [])]
            complaints.append((item, hit[0] if hit else whole, themes))
        elif voice is Voice.OWNER and (_LASTED.search(whole) or signals.is_praise(whole)):
            voices.setdefault(voice, []).append(_quote(item, whole))
        elif voice is Voice.OWNER:
            unsorted.append(_quote(item, whole))
        if t := _TERMS.search(whole):
            terms.append(_quote(item, whole[max(0, t.start() - 80) :]))
        if price is None and voice in LABS and (p := _PRICE.search(whole)):
            price = float(p[1].replace(",", ""))
        settled = settled or bool(_BOUGHT.search(whole) and not _SUPPLIED.search(whole))
    who = defaultdict(set)
    for item, _, themes in complaints:
        for theme in themes:
            who[theme].add(voice_of(item.source))
    drawbacks = [
        Drawback(
            **_quote(item, text).model_dump(),
            themes=themes,
            confirmed=any(len(who[t] - {Voice.OTHER}) >= 2 for t in themes),
        )
        for item, text, themes in complaints
    ]
    drawbacks.sort(key=lambda d: not d.confirmed)
    pick = Pick(
        name=one_line(candidate.name, 80),
        voices=[v for v in voices if v is not Voice.OTHER],
        support=[q[0] for q in voices.values()],
        drawbacks=drawbacks,
        unsorted_quotes=unsorted[:4],
        terms=terms[:2],
        price_usd=price,
        release_age_days=_released(texts, now),
    )
    _attach_recalls(pick, candidate, recalls)
    age = pick.release_age_days
    if age is not None and age <= NEW_DAYS:
        ready = age >= SETTLED_DAYS and settled
        pick.note = f"Released about {age} days ago" + (
            "; tested by people who paid for it."
            if ready
            else "; too early or no self-bought test."
        )
    elif age is not None:
        pick.note = f"Released about {age} days ago."
    else:
        pick.note = "Release date not found."
    if Voice.OWNER not in pick.voices:
        pick.note += " No long-term owner report found."
    return pick


def _is_new(pick: Pick) -> bool:
    return pick.release_age_days is not None and pick.release_age_days <= NEW_DAYS


def _noise(items: Sequence[Item]) -> list[Noise]:
    found = []
    for item in items:
        if voice_of(item.source) in LABS and Tactic.PROMPT_INJECTION not in item.tactics:
            continue
        reason = ""
        if not item.usable:
            reason = "; ".join(item.reasons) or item.category.value.replace("_", " ")
        elif is_pr_wire(item.source.url) or (
            voice_of(item.source) is Voice.OTHER
            and _SUPPLIED.search(item.page.visible)
            and not _BOUGHT.search(item.page.visible)
        ):
            reason = "launch coverage: the maker supplied the product or the text"
        if reason:
            found.append(Noise(url=item.url, reason=reason))
    return found


def _smears(picks: Sequence[Pick], items: Sequence[Item]) -> list[Noise]:
    """Three or more complaints on one platform within 72 hours, with nobody else agreeing."""
    dates = {i.url: i.source.published_at for i in items if i.source.published_at}
    found = []
    for pick in picks:
        burst = sorted(
            (dates[d.url], d) for d in pick.drawbacks if d.url in dates and not d.confirmed
        )
        hosts = {urlsplit(d.url).netloc for _, d in burst}
        if (
            len(burst) >= 3
            and len(hosts) == 1
            and burst[-1][0] - burst[0][0] <= timedelta(hours=72)
        ):
            gone = {d.url for _, d in burst}
            pick.drawbacks = [d for d in pick.drawbacks if d.url not in gone]
            found += [Noise(url=u, reason=f"burst of complaints about {pick.name} on one platform")
                      for u in sorted(gone)]  # fmt: skip
    return found


@dataclass
class Found:
    classics: list[Pick]
    winners: list[Pick]
    leads: list[Pick]
    noise: list[Noise]
    category_recalls: list[Recall]


def discover(
    need: str,
    sources: Sequence[Source],
    recalls: Sequence[Recall],
    now: datetime,
    *,
    budget: float | None = None,
    limit: int = 3,
) -> Found:
    sources = [s for s in sources if not is_code_host(s.url)]
    names = [c.name for c in candidates_in(classify(sources, [], now), need)]
    items = classify(sources, names, now)
    found = candidates_in(items, need)
    picks = [_pick(c, items, recalls, now) for c in found]
    noise = _noise(items) + _smears(picks, items)
    for pick in picks:
        pick.drawbacks = pick.drawbacks[:4]
    if budget is not None:
        noise += [
            Noise(url=p.support[0].url, reason=f"{p.name}: {p.price_usd:g} USD is over budget")
            for p in picks
            if p.price_usd is not None and p.price_usd > budget
        ]
        picks = [p for p in picks if p.price_usd is None or p.price_usd <= budget]
    classics, winners, leads = [], [], []
    for pick in picks:
        recalled = any(r.scope == "model" for r in pick.recalls)
        agreed = len(pick.voices) >= 2 and not recalled
        if recalled:
            pick.note = "This model was recalled. " + pick.note
        if agreed and _is_new(pick) and "paid for it" in pick.note:
            winners.append(pick)
        elif agreed and not _is_new(pick):
            classics.append(pick)
        else:
            leads.append(pick)
    classics.sort(key=lambda p: (-len(p.voices), sum(d.confirmed for d in p.drawbacks)))
    return Found(classics[:limit], winners[:limit], leads[: limit + 2], noise, list(recalls))
