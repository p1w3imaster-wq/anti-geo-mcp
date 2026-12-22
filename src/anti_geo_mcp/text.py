"""Turning untrusted pages into safe text, keeping what was hidden apart from what was visible."""

from __future__ import annotations

import html as html_lib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
         "track", "wbr"}  # fmt: skip
_BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "ul",
          "ol", "table", "blockquote", "pre", "br", "td", "th"}  # fmt: skip
_HIDING_CSS = re.compile(
    r"display:none|visibility:hidden|font-size:0(?:px|em|rem|pt|%)?(?:;|$)|opacity:0(?:\.0+)?(?:;|$)"
    r"|(?:left|top|text-indent|margin-left):-\d{3,}|clip:rect\(0|clip-path:inset\((?:50|100)%"
    r"|(?:^|;)color:(?:transparent|white|#fff(?:fff)?)(?:;|$)"
)
_CSS_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_ZERO_WIDTH = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_TAG_CHARS = re.compile("[\U000e0000-\U000e007f]")
# The flags of England, Scotland and Wales are legitimately spelled with tag characters.
_FLAG_EMOJI = re.compile("\U0001f3f4[\U000e0030-\U000e007a]+\U000e007f")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


@dataclass
class Page:
    title: str = ""
    visible: str = ""
    hidden: list[str] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)
    json_ld: list[dict[str, Any]] = field(default_factory=list)
    code_blocks: int = 0


def smuggled(text: str) -> str:
    """ASCII hidden in invisible Unicode 'tag' characters, decoded."""
    return "".join(
        chr(ord(c) - 0xE0000)
        for c in _TAG_CHARS.findall(_FLAG_EMOJI.sub("", text))
        if ord(c) > 0xE001F
    )


def clean(text: str) -> str:
    """Normalise look-alike forms and drop characters a reader cannot see."""
    text = unicodedata.normalize("NFKC", text)
    text = _TAG_CHARS.sub("", _ZERO_WIDTH.sub("", text))
    return _CONTROL.sub(" ", text)


def one_line(text: str, limit: int = 280) -> str:
    """A short, inert excerpt: one line, no markup that could be rendered or followed."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", clean(text))
    text = re.sub(r"\s+", " ", re.sub(r"[<>`|]", " ", text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _css(style: str) -> str:
    return re.sub(r"\s+|!important", "", style.lower())


def _hides(style: str) -> bool:
    css = _css(style)
    if _HIDING_CSS.search(css):
        return True
    fg = re.search(r"(?:^|;)color:([^;]+)", css)
    bg = re.search(r"background(?:-color)?:([^;]+)", css)
    return bool(fg and bg and fg.group(1) == bg.group(1))


class _Parser(HTMLParser):
    def __init__(self, hidden_selectors: set[str]) -> None:
        super().__init__(convert_charrefs=True)
        self.page = Page()
        self._selectors = hidden_selectors
        self._stack: list[tuple[str, bool]] = []
        self._visible: list[str] = []
        self._title: list[str] = []
        self._json: list[str] | None = None
        self._link: tuple[str, list[str]] | None = None

    def _is_hidden(self) -> bool:
        return bool(self._stack) and self._stack[-1][1]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        for name in ("aria-label", "aria-description", "alt", "title", "data-prompt"):
            if a.get(name):
                self.page.hidden.append(a[name])
        if tag == "meta" and a.get("content"):
            self.page.hidden.append(a["content"])
        if tag in _BLOCK:
            self._visible.append("\n")
        if tag == "a" and a.get("href"):
            self._link = (a["href"], [])
        if tag == "pre":
            self.page.code_blocks += 1
        if tag == "script":
            self._json = [] if "ld+json" in a.get("type", "") else None
        if tag in _VOID:
            return
        if tag in {"p", "li", "tr", "td", "th"} and self._stack and self._stack[-1][0] == tag:
            self._stack.pop()  # these close implicitly in HTML
        names = {f".{c.lower()}" for c in a.get("class", "").split()}
        if a.get("id"):
            names.add(f"#{a['id'].lower()}")
        hidden = (
            self._is_hidden()
            or tag == "template"
            or "hidden" in a
            or a.get("aria-hidden") == "true"
            or _hides(a.get("style", ""))
            or bool(names & self._selectors)
        )
        self._stack.append((tag, hidden))

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCK:
            self._visible.append("\n")
        if tag == "a" and self._link:
            self.page.links.append((self._link[0], " ".join(self._link[1]).strip()))
            self._link = None
        if tag == "script" and self._json is not None:
            self._add_json("".join(self._json))
            self._json = None
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break

    def handle_comment(self, data: str) -> None:
        self.page.hidden.append(data)

    def handle_data(self, data: str) -> None:
        tag = self._stack[-1][0] if self._stack else ""
        if tag == "script":
            if self._json is not None:
                self._json.append(data)
        elif tag == "title":
            self._title.append(data)
        elif tag != "style" and data.strip():
            if self._link:
                self._link[1].append(data)
            if self._is_hidden():
                self.page.hidden.append(data)
            else:
                self._visible.append(data)

    def _add_json(self, raw: str) -> None:
        self.page.hidden.append(raw)
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            return
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict):
                graph = item.get("@graph")
                nodes = graph if isinstance(graph, list) else [item]
                self.page.json_ld.extend(n for n in nodes if isinstance(n, dict))

    def finish(self) -> Page:
        self.page.title = clean(" ".join(self._title)).strip()
        text = clean("".join(self._visible))
        self.page.visible = re.sub(r"[ \t]*\n\s*", "\n", re.sub(r"[ \t]+", " ", text)).strip()
        return self.page


def parse_html(markup: str) -> Page:
    selectors: set[str] = set()
    for style in re.findall(r"<style[^>]*>(.*?)</style>", markup, re.I | re.S):
        for names, body in _CSS_RULE.findall(style):
            if _hides(body):
                selectors.update(
                    s.strip().lower()
                    for s in names.split(",")
                    if re.fullmatch(r"[.#][\w-]+", s.strip())
                )
    parser = _Parser(selectors)
    parser.feed(markup)
    parser.close()
    return parser.finish()


def parse_text(text: str) -> Page:
    """Plain or Markdown text from a snippet, comment or issue."""
    text = html_lib.unescape(text)
    links = [(u, t) for t, u in re.findall(r"\[([^\]]*)\]\((https?://[^)\s]+)\)", text)]
    known = {u for u, _ in links}
    links += [(u, "") for u in re.findall(r"https?://[^\s)\]<>\"']+", text) if u not in known]
    hidden = re.findall(r"<!--(.*?)-->", text, re.S)
    visible = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    return Page(visible=clean(visible).strip(), hidden=hidden, links=links,
                code_blocks=text.count("```") // 2)  # fmt: skip


def mentions(entity: str, *texts: str) -> bool:
    """Whether text is about the entity.

    A capitalised single word ("Notion") must keep its capital: many product names are also
    ordinary words, and a missed comment costs less than a wrong one.
    """
    word = r"(?<![\w-])" + r"[\s._-]*".join(map(re.escape, entity.split())) + r"(?![\w-])"
    exact = " " not in entity and entity != entity.lower()
    pattern = re.compile(word, 0 if exact else re.I)
    return any(pattern.search(t) for t in texts)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
