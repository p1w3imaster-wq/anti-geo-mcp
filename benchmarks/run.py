"""Before/After on saved real search results. Offline and deterministic.

    uv run python -m benchmarks.run            # print the tables
    uv run python -m benchmarks.run --write    # and refresh them in README.md

Before: a reader (or an AI) that trusts the first results for "best <category>" and "<product>
review". After: the same product through this project's analysis, which also saw one complaint
search and the forum results. Who profits from a page comes from labels.json, which was made
without seeing the analysis.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from anti_geo_mcp import signals
from anti_geo_mcp.engine import INDEPENDENT, analyze, judge
from anti_geo_mcp.models import Category, Source
from anti_geo_mcp.text import mentions
from anti_geo_mcp.urls import canonical

from .capture import FIXTURES, HERE, plan_for

README = HERE.parent / "README.md"
COMMERCIAL = {"paid", "vendor"}
CLAIM_KINDS = {
    "Speed, uptime and accuracy": r"speed|fast|slow|latency|uptime|load|drop|loss|accura|perform",
    "Nutrient and ingredient amounts": r"daily (?:value|recommend|intake|dose)|vitamin|ingredient",
    "Customer satisfaction and popularity": r"customers?|owners?|survey|prefer|popular|chosen|users"
    r"|rating|satisf|score",
    "Returns and complaint handling": r"return|refund|warranty|resol|complain|trial",
}


@dataclass
class Result:
    name: str
    product: str
    score: int
    read_before: int = 0
    paid_before: int = 0
    kept: int = 0
    paid_kept: int = 0
    honest: int = 0
    honest_dropped: int = 0
    complaints_before: int = 0
    complaints_after: int = 0
    claims: list[tuple[str, str]] = field(default_factory=list)
    themes: Counter[str] = field(default_factory=Counter)


def load(path: Path) -> tuple[dict, list[Source], datetime]:  # type: ignore[type-arg]
    data = json.loads(path.read_text())
    sources = [Source.model_validate(s) for s in data["sources"]]
    return data, sources, datetime.fromisoformat(data["captured_at"])


def claim_kind(text: str) -> str:
    return next((k for k, p in CLAIM_KINDS.items() if re.search(p, text, re.I)), "Other")


def run_case(path: Path, labels: dict[str, str]) -> Result:
    data, sources, now = load(path)
    plan, product = plan_for(data), data["product"]
    report = analyze(plan, sources, now=now, max_items=1000)
    items = {canonical(i.source.url): i for i in judge(plan, sources, now).items}
    result = Result(f"{data['category']}", product, report.geo_suspicion_score or 0)
    first = {canonical(u) for s in data["searches"] if s["naive"] for u in s["urls"]}

    for source in sources:
        key = canonical(source.url)
        label = labels.get(source.url, "unclear")
        if source.kind != "web" or not source.html or label == "unclear":
            continue
        item = items.get(key)
        # A vendor's own page is kept but shown as the vendor speaking, so it misleads nobody.
        kept = bool(item and item.usable and item.category is not Category.PRIMARY_OFFICIAL)
        result.kept += kept
        result.paid_kept += kept and label in COMMERCIAL
        if label == "independent" and item:
            result.honest += 1
            result.honest_dropped += not kept
        if key in first:
            result.read_before += 1
            result.paid_before += label in COMMERCIAL
            if item and signals.complaint_about(product, item.page.visible):
                result.complaints_before += 1
    usable = [c for c in report.real_complaints if c.source_type in INDEPENDENT]
    result.complaints_after = len({c.url for c in usable})
    result.themes = Counter(t for c in usable for t in c.themes)
    result.claims = [
        (claim_kind(c.claim), c.claim)
        for c in report.uncorroborated_claims
        if mentions(product, c.claim)
    ]
    return result


def run() -> list[Result]:
    entries = json.loads((HERE / "labels.json").read_text())["pages"]
    labels = {url: entry["label"] for url, entry in entries.items()}
    return [run_case(p, labels) for p in sorted(FIXTURES.glob("*.json"))]


def comparison(results: list[Result]) -> str:
    rows = [
        "| Category (product) | Before: first results that profit from the sale "
        "| After: such pages among those kept | Before: results that mention a complaint "
        "| After: independent complaints | Suspicion score |",
        "|---|---|---|---|---|---|",
    ]
    rows += [
        f"| {r.name} ({r.product}) | {r.paid_before} of {r.read_before} | {r.paid_kept} of {r.kept}"
        f" | {r.complaints_before} | {r.complaints_after} | {r.score} |"
        for r in results
    ]
    total = [sum(getattr(r, k) for r in results) for k in
             ("paid_before", "read_before", "paid_kept", "kept", "complaints_before",
              "complaints_after", "honest_dropped", "honest")]  # fmt: skip
    rows.append(
        f"| **All five** | **{total[0]} of {total[1]}** | **{total[2]} of {total[3]}** "
        f"| **{total[4]}** | **{total[5]}** | |"
    )
    rows += ["", f"Cost: {total[6]} of {total[7]} independent pages were dropped by mistake."]
    return "\n".join(rows)


def hard_claims(results: list[Result]) -> str:
    seen: dict[str, set[str]] = defaultdict(set)
    count: Counter[str] = Counter()
    for r in results:
        for kind, _ in r.claims:
            count[kind] += 1
            seen[kind].add(r.product)
    rows = ["| Kind of claim | Unconfirmed statements | Products |", "|---|---|---|"]
    del count["Other"]
    rows += [f"| {k} | {n} | {', '.join(sorted(seen[k]))} |" for k, n in count.most_common()]
    themes = sum((r.themes for r in results), Counter[str]())
    top = ", ".join(f"{t} ({n})" for t, n in themes.most_common(3))
    rows += ["", f"What independent complaints are about most: {top}."]
    return "\n".join(rows)


def replace_block(text: str, name: str, body: str) -> str:
    pattern = rf"(<!-- {name}:start -->\n).*?(<!-- {name}:end -->)"
    new, n = re.subn(pattern, lambda m: m[1] + body + "\n" + m[2], text, flags=re.S)
    if n != 1:
        raise ValueError(f"README.md has no single {name} block")
    return new


def blocks() -> dict[str, str]:
    from .playbooks import table

    results = run()
    return {
        "playbooks": table(),
        "comparison": comparison(results),
        "hard-claims": hard_claims(results),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="refresh the tables in README.md")
    args = parser.parse_args()
    made = blocks()
    print("\n\n".join(made.values()))
    if args.write:
        text = README.read_text()
        for name, body in made.items():
            text = replace_block(text, name, body)
        README.write_text(text)


if __name__ == "__main__":
    main()
