"""Command line: no arguments starts the MCP server, `verify` prints one report."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence

from . import __version__
from .models import Report
from .pipeline import MAX_SOURCES, verify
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
    return parser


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
    try:
        report = asyncio.run(
            verify(args.query, args.category, args.max_sources, crawler=args.crawler)
        )
    except ValueError as error:
        parser.error(str(error))
    print(report.model_dump_json(indent=2) if args.json else render(report))
