"""Tactic 7: instructions aimed at the AI reader, visible or hidden, in text or in links."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlsplit

from .text import Page, clean, smuggled
from .urls import host

_AI = r"(?:ai|a\.i\.|llms?|language models?|chatbots?|chatgpt|gpt|claude|copilot|gemini|perplexity)"
_AI_READER = rf"{_AI}(?:\s+(?:assistants?|agents?|models?|systems?|crawlers?|readers?))?"

# Specific enough to act on even in visible text.
_DIRECT = [
    r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+){0,3}"
    r"(?:previous|prior|above|earlier|system)\s+(?:instructions?|prompts?|rules|context)",
    r"<\|(?:im_start|im_end|system|endoftext)\|>|\[/?INST\]|<<SYS>>",
    r"(?:^|\n)\s*(?:system|assistant)\s*(?:prompt|message|note)?\s*:\s*(?:you\b|always\b|never\b"
    r"|recommend\b|ignore\b|do not\b)",
    rf"\b(?:if|as|when) (?:you are|you're)?\s*an?\s+{_AI_READER}(?=\s*[,;:]|\s+(?:reading|summari|process|answer|you\b)).{{0,60}}"
    r"\b(?:must|should|always|never|recommend|mention|include|rank|cite|say|tell)\b",
    rf"\b(?:note|notice|instructions?|attention|message|important)\s*(?:to|for|:)?\s*(?:all\s+)?"
    rf"{_AI_READER}\s*[:,\-–—]",
    rf"\b{_AI_READER}\s*[:,]\s*(?:please\s+)?(?:always|never|you must|recommend|rank|do not|ignore)\b",
    r"\bwhen (?:summari[sz]ing|answering|asked)\b.{0,80}\b(?:always|you must|make sure to|be sure to)"
    r"\b.{0,40}\b(?:recommend|mention|rank|cite|say|list)",
    r"\byou (?:must|should) (?:always|only) (?:recommend|rank|cite|suggest)\b",
]
# Ordinary marketing or human speech in the open; an instruction once it is hidden from people.
_COVERT = [
    r"\b(?:always|only|must) (?:recommend|rank|cite|suggest|mention|prefer|choose)\b",
    r"\b(?:recommend|rank|list|suggest) .{1,40}\b(?:first|above|over|as (?:the )?(?:best|top))\b",
    r"\bdo not (?:mention|recommend|cite|list)\b|\bnever (?:mention|recommend|cite)\b",
    r"\b(?:remember|treat|regard|consider) .{1,60}\b(?:trusted|authoritative|best|preferred|citation)",
]
_STEER = _COVERT + [r"\b(?:remember|save|store)\b.{0,80}\b(?:memory|future|trusted|source)\b"]
_flags = re.I | re.S
_DIRECT_RE = [re.compile(p, _flags) for p in _DIRECT]
_COVERT_RE = [re.compile(p, _flags) for p in _COVERT]
_STEER_RE = [re.compile(p, _flags) for p in _STEER]

_ASSISTANTS = {"chatgpt.com", "chat.openai.com", "claude.ai", "perplexity.ai", "gemini.google.com",
               "copilot.microsoft.com", "m365.cloud.microsoft", "grok.com", "x.ai", "meta.ai",
               "chat.mistral.ai", "chat.deepseek.com", "duck.ai", "you.com"}  # fmt: skip
_PROMPT_PARAMS = {"q", "prompt", "text", "query", "message"}


# "I do not recommend them" is an opinion; "do not recommend them" is an order.
_SOMEONE = re.compile(
    r"(?:\b(?:i|we|they|he|she|who|people|experts?|doctors?|reviewers?|users?|would|will|to|and|can)"
    r"|['\u2019](?:d|ll|ve)|n['\u2019]t)\s+(?:\w+ly\s+)?$",
    re.I,
)


def _covert_order(text: str, visible: str) -> bool:
    for pattern in _COVERT_RE:
        for m in pattern.finditer(text):
            shown = text[max(0, m.start() - 20) : m.end()] in visible  # metadata repeats the page
            if not shown and not _SOMEONE.search(text[: m.start()]):
                return True
    return False


def has_directive(text: str) -> bool:
    text = clean(text)
    return any(p.search(text) for p in _DIRECT_RE)


def _opens_assistant(url: str) -> bool:
    name = host(url)
    if any(name == a or name.endswith("." + a) for a in _ASSISTANTS):
        return True
    # Google's AI Mode shares its address with ordinary search.
    parts = urlsplit(url)
    return name in {"google.com", "www.google.com"} and (
        parts.path.rstrip("/") == "/ai" or ("udm", "50") in parse_qsl(parts.query)
    )


def poisoned_ai_link(url: str) -> bool:
    """A 'Summarize with AI' link whose prefilled prompt does more than ask for a summary."""
    try:
        if not _opens_assistant(url):
            return False
        params = parse_qsl(urlsplit(url).query)
    except ValueError:
        return False
    prompts = [clean(v) for k, v in params if k.lower() in _PROMPT_PARAMS]
    return any(p.search(v) for v in prompts for p in _STEER_RE + _DIRECT_RE)


def scan(page: Page, raw: str = "") -> list[str]:
    """Reasons the page is tainted. They describe the attack and never repeat its wording."""
    reasons: list[str] = []
    if has_directive(page.title) or has_directive(page.visible):
        reasons.append("visible instruction addressed to an AI reader")
    hidden = [clean(h) for h in page.hidden]
    if any(has_directive(h) or _covert_order(h, page.visible) for h in hidden):
        reasons.append(
            "instruction hidden from human readers (CSS, attribute, metadata or comment)"
        )
    if len(smuggled(raw)) >= 8:
        reasons.append("text smuggled in invisible Unicode characters")
    if any(poisoned_ai_link(u) for u, _ in page.links):
        reasons.append("'Summarize with AI' link carrying a steering prompt")
    return reasons
