"""Adversarial fan-out: every entity gets the same official, negative and community queries."""

from __future__ import annotations

import re

from .models import Intent, QueryPlan, SearchQuery

_VERSUS = re.compile(r"\s+(?:vs\.?|versus)\s+", re.I)
_LEAD = re.compile(r"^(?:is|are|should i (?:use|buy)|(?:honest )?reviews? (?:of|for))\s+", re.I)
_TAIL = re.compile(
    r"\s+(?:reviews?|any good|good|worth it|legit|safe|pricing|alternatives?)(?:\s+20\d\d)?$", re.I
)

NEGATIVE = (
    "complaints problems",
    "bugs issues",
    "refund cancel hidden fees",
    "why I quit switched away",
    "scam",
)


def entities_of(query: str) -> list[str]:
    text = re.sub(r"\s+", " ", query).strip().rstrip("?!. ")
    found: list[str] = []
    for part in _VERSUS.split(text):
        name = _LEAD.sub("", part.strip())
        while (shorter := _TAIL.sub("", name)) != name:
            name = shorter
        if name and name.lower() not in {f.lower() for f in found}:
            found.append(name)
    return found[:3]


def build_plan(query: str, category: str = "general") -> QueryPlan:
    entities = entities_of(query)
    if not entities:
        raise ValueError("query must name a product or tool")
    cat = "" if category.strip().lower() in {"", "general"} else category.strip()
    hint = f" {cat}" if cat else ""
    queries: list[SearchQuery] = []

    def add(intent: Intent, entity: str, words: str) -> None:
        queries.append(
            SearchQuery(
                text=f'"{entity}"{hint} {words}', entity=entity, intent=intent, category=cat
            )
        )

    for entity in entities:
        add("official", entity, "official site pricing documentation")
        for words in NEGATIVE:
            add("negative", entity, words)
        add("community", entity, "forum discussion long term experience")
    return QueryPlan(query=query, entities=entities, category=category, queries=queries)
