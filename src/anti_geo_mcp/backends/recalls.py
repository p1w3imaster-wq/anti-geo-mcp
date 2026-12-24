"""Free public recall data: CPSC (consumer goods), openFDA (food, devices), NHTSA (vehicles)."""

from __future__ import annotations

import asyncio
import re
from datetime import date, timedelta
from typing import Any

import httpx

from ..models import Recall
from ..text import one_line
from .base import BackendError, request_json

YEARS = 5
_VEHICLE = re.compile(r"\b((?:19|20)\d\d)\s+([A-Za-z-]+)\s+([A-Za-z0-9-]+)")
_FDA_KINDS = {
    "food": r"food|supplement|vitamin|protein|powder|snack|drink|formula",
    "device": r"massag|thermometer|monitor|mask|hearing|blood|medical|cpap|toothbrush",
    "drug": r"sunscreen|medicine|ointment|antiperspirant|acne",
}


async def _cpsc(client: httpx.AsyncClient, need: str) -> list[Recall]:
    since = date.today() - timedelta(days=365 * YEARS)
    rows = await request_json(
        client, "GET", "https://www.saferproducts.gov/RestWebServices/Recall",
        params={"format": "json", "RecallTitle": singular(need), "RecallDateStart": str(since)},
    )  # fmt: skip
    return [
        Recall(agency="CPSC", title=one_line(r.get("Title") or "", 160), url=r.get("URL") or "",
               date=(r.get("RecallDate") or "")[:10])
        for r in rows
    ]  # fmt: skip


async def _fda(client: httpx.AsyncClient, need: str, kind: str) -> list[Recall]:
    try:
        data = await request_json(
            client, "GET", f"https://api.fda.gov/{kind}/enforcement.json",
            params={"search": f'product_description:"{singular(need)}"', "limit": 20,
                    "sort": "report_date:desc"},
        )  # fmt: skip
    except BackendError as error:
        if "404" in str(error):  # openFDA's way of saying "no matches"
            return []
        raise
    oldest = f"{date.today() - timedelta(days=365 * YEARS):%Y%m%d}"
    return [
        Recall(
            agency="FDA",
            title=one_line(
                f"{r.get('recalling_firm', '')}: {r.get('product_description', '')} "
                f"({r.get('reason_for_recall', '')})",
                200,
            ),
            url="https://www.accessdata.fda.gov/scripts/ires/index.cfm",
            date=r.get("report_date") or "",
        )
        for r in data.get("results", [])
        if (r.get("report_date") or "") >= oldest
    ]


async def _nhtsa(client: httpx.AsyncClient, year: str, make: str, model: str) -> list[Recall]:
    data = await request_json(
        client, "GET", "https://api.nhtsa.gov/recalls/recallsByVehicle",
        params={"make": make, "model": model, "modelYear": year},
    )  # fmt: skip
    return [
        Recall(agency="NHTSA", scope="model", date=r.get("ReportReceivedDate") or "",
               title=one_line(f"{year} {make} {model}: {r.get('Component', '')}", 160),
               url=f"https://www.nhtsa.gov/recalls?nhtsaId={r.get('NHTSACampaignNumber', '')}")
        for r in data.get("results", [])
    ]  # fmt: skip


def singular(need: str) -> str:
    return re.sub(r"(?<=[a-z]{3})(?<!s)s$", "", need.strip().lower())


async def recalls(
    client: httpx.AsyncClient, need: str, category: str = ""
) -> tuple[list[Recall], list[str]]:
    """Recalls for this kind of product, and which agencies could not be asked."""
    jobs: dict[str, Any] = {"CPSC": _cpsc(client, need)}
    for kind, words in _FDA_KINDS.items():
        if re.search(words, f"{need} {category}", re.I):
            jobs[f"FDA {kind}"] = _fda(client, need, kind)
    if vehicle := _VEHICLE.search(need):
        jobs["NHTSA"] = _nhtsa(client, *vehicle.groups())
    done = await asyncio.gather(*jobs.values(), return_exceptions=True)
    found: list[Recall] = []
    failed = []
    for name, result in zip(jobs, done, strict=True):
        if isinstance(result, BaseException):
            failed.append(f"{name} recalls: {result or type(result).__name__}")
        else:
            found += result
    return found, failed
