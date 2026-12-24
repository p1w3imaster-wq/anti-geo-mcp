"""Command line: no arguments starts the MCP server, `verify` prints one report."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence

from . import __version__
from .models import Recommendation, Report
from .pipeline import MAX_SOURCES, verify
from .recommend import recommend
from .text import clean


def _sources(text: str) -> int:
    value = int(text)
    if not 1 <= value <= MAX_SOURCES:
        raise argparse.ArgumentTypeError(f"must be between 1 and {MAX_SOURCES}")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="anti-geo-mcp",
        description="Research products without being steered by GEO. "
        "With no command, starts the MCP server on stdio.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command")
    check = commands.add_parser("verify", help="check one product and print the report")
    check.add_argument("query", help="a product, or 'X vs Y'")
    check.add_argument("--category", default="general", help="e.g. 'headphones' (narrows search)")
    check.add_argument(
        "--max-sources", type=_sources, default=12, metavar="N", help=f"1-{MAX_SOURCES}, default 12"
    )
    check.add_argument("--crawler", help="http (default), firecrawl, or an installed plug-in")
    check.add_argument("--json", action="store_true", help="print the full report as JSON")
    find = commands.add_parser("recommend", help="find physical products for a need (prototype)")
    find.add_argument("need", help="a kind of product, e.g. 'air fryer'")
    find.add_argument("--category", default="", help="narrows it, e.g. 'small kitchen'")
    find.add_argument("--budget", type=float, metavar="USD", help="highest price")
    find.add_argument("--json", action="store_true", help="print the full result as JSON")
    return parser


def render_picks(found: Recommendation) -> str:
    lines = [found.summary]
    for title, picks in (
        ("Proven classics", found.proven_classics),
        ("Genuine new winners", found.new_winners),
        ("Leads, one kind of source only", found.leads),
    ):
        lines += ["", title] if picks else []
        for p in picks:
            price = f", about {p.price_usd:g} USD" if p.price_usd else ""
            lines.append(f"  {p.name} ({', '.join(v.value for v in p.voices)}{price}) {p.note}")
            lines += [f"    + {q.excerpt}\n      {q.url}" for q in p.support]
            lines += [f"    - {d.excerpt}\n      {d.url}" for d in p.drawbacks]
            lines += [f"    ? {q.excerpt}\n      {q.url}" for q in p.unsorted_quotes]
            lines += [f"    ! recall ({r.scope}, {r.date}) {r.title}" for r in p.recalls]
            lines += [f"    ! terms: {q.excerpt}" for q in p.terms]
    if found.filtered_noise:
        lines += ["", "Filtered noise"]
        lines += [f"  {n.reason}\n    {n.url}" for n in found.filtered_noise]
    if found.warnings:
        lines += ["", "Warnings", *(f"  {w}" for w in found.warnings)]
    return "\n".join(clean(x) for x in "\n".join(lines).split("\n"))


def render(report: Report) -> str:
    """The report for a person. Everything quoted comes from strangers, so it is cleaned."""
    lines = [report.verdict_summary, f"Confidence: {report.confidence}"]

    def section(title: str, rows: list[str]) -> None:
        if rows:
            lines.extend(["", title, *rows])

    section("Signs of manipulation", [f"  +{f.points:g}  {f.reason}" for f in report.flags])
    section(
        "Complaints",
        [
            f"  [{c.entity}: {', '.join(c.themes)}] {c.excerpt}\n    {c.url}"
            for c in report.real_complaints
        ],
    )
    section(
        "Other remarks, not sorted: read them for complaints",
        [f"  [{r.entity}] {r.excerpt}\n    {r.url}" for r in report.unsorted_remarks],
    )
    section(
        "Evidence",
        [
            f"  [{'vendor' if e.self_asserted else 'independent'}] {e.title}\n    {e.url}"
            for e in report.primary_evidence
        ],
    )
    section(
        "Statistics no independent source confirms",
        [f"  {c.claim}\n    {c.url}" for c in report.uncorroborated_claims],
    )
    reasons = report.filtered_out.by_reason.items()
    section("Filtered out", [f"  {n} {reason.replace('_', ' ')}" for reason, n in reasons])
    section("Warnings", [f"  {w}" for w in report.warnings])
    return "\n".join(clean(part) for part in "\n".join(lines).split("\n"))


def main(argv: Sequence[str] | None = None) -> None:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command is None:
        from .server import server

        server.run()
        return
    if args.command == "recommend":
        try:
            found = asyncio.run(recommend(args.need, args.category, args.budget))
        except ValueError as error:
            parser.error(str(error))
        print(found.model_dump_json(indent=2) if args.json else render_picks(found))
        return
    try:
        report = asyncio.run(
            verify(args.query, args.category, args.max_sources, crawler=args.crawler)
        )
    except ValueError as error:
        parser.error(str(error))
    print(report.model_dump_json(indent=2) if args.json else render(report))
