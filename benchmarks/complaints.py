"""How well the complaint rules read sentences they were not written for.

    uv run python -m benchmarks.complaints

A separate AI wrote and labelled complaints.json without seeing the rules. Do not tune the rules on
it: write a new set instead, or the score stops meaning anything.
"""

from __future__ import annotations

import json
from pathlib import Path

from anti_geo_mcp.signals import complaint_about

CASES = Path(__file__).parent / "complaints.json"


def score() -> tuple[int, int, int, int]:
    """Complaints found, complaints in all, others wrongly flagged, others in all."""
    cases = json.loads(CASES.read_text())
    hits = [(c["complaint"], complaint_about("Acme", c["text"]) is not None) for c in cases]
    real = [hit for complaint, hit in hits if complaint]
    other = [hit for complaint, hit in hits if not complaint]
    return sum(real), len(real), sum(other), len(other)


if __name__ == "__main__":
    found, real, wrong, other = score()
    print(f"found {found} of {real} complaints and wrongly flagged {wrong} of {other} others")
