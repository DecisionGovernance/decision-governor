"""The shared HTML parsing seam — Step 1 of Card G-6 (everything depends on it).

One stdlib parser feeds all three inclusive checks — no bs4, keeping the
base install's "no heavy deps" promise. `html.parser` is deliberately
lenient: it won't choke on the imperfect HTML that LLMs actually
generate, which is the point. If an element can't be parsed, the checks
that depend on it skip with a stated reason rather than crashing.

Elements keep a parent link so checks can walk ancestors (inline-style
inheritance for contrast, wrapping <label> for association) without a
second parse.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser

# Void elements never take children; they must not be pushed as parents.
_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})

# Tag names that make text "look like HTML" — a tag-shaped token alone is
# not enough (XML, code snippets, "<3"), so the name must be a known one.
_HTML_TAGS = frozenset({
    "html", "head", "body", "title", "meta", "link", "style", "script",
    "div", "span", "p", "a", "img", "br", "hr", "strong", "em", "b", "i",
    "u", "small", "sup", "sub", "blockquote", "pre", "code",
    "h1", "h2", "h3", "h4", "h5", "h6",
    "ul", "ol", "li", "dl", "dt", "dd",
    "table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption",
    "form", "input", "label", "select", "option", "textarea", "button",
    "fieldset", "legend",
    "section", "article", "header", "footer", "nav", "main", "aside",
    "figure", "figcaption",
})

_TAG_TOKEN = re.compile(r"</?([a-zA-Z][a-zA-Z0-9-]*)")


@dataclass
class Element:
    """One start/startend tag: tag name, attributes, approximate source
    line, accumulated direct text content, and a parent link."""

    tag: str
    attrs: dict[str, str]
    source_line: int
    parent: Element | None = None
    text: str = ""
    # Attribute names that appeared more than once on this tag. `attrs`
    # holds the FIRST value of each, which is the one browsers use.
    duplicates: tuple[str, ...] = ()

    def style(self) -> dict[str, str]:
        """The inline style attribute as a {property: value} dict
        (lower-cased property names, whitespace-stripped values)."""
        out: dict[str, str] = {}
        for declaration in self.attrs.get("style", "").split(";"):
            prop, sep, value = declaration.partition(":")
            if sep:
                out[prop.strip().lower()] = value.strip()
        return out


class _ElementCollector(HTMLParser):
    """Collects every start/startend tag as an Element, maintaining a
    parent stack and accumulating each element's direct text content.
    Tolerant by construction: HTMLParser does not raise on bad markup,
    and a stray end tag simply pops to the nearest matching open tag.

    Tolerant is not the same as understood. Everything the collector
    could not turn into an element or its text is recorded in `oddities`
    (comments, declarations, processing instructions, markup left
    unparsed), so a check can say the document was only partly read.
    """

    def __init__(self) -> None:
        # Character references are handled here, not by the parser, so a
        # literal "<" left in text data can only be markup that failed to
        # parse, never an escaped "&lt;".
        super().__init__(convert_charrefs=False)
        self.elements: list[Element] = []
        self._stack: list[Element] = []
        # Text that sits outside every element is not attached to anything,
        # so no check can reason about it. Remember that it was there.
        self.orphan_text = False
        self.oddities: list[str] = []

    def _record(self, tag: str, attrs: list[tuple[str, str | None]], push: bool) -> None:
        first: dict[str, str] = {}
        repeated: list[str] = []
        for key, value in attrs:
            name = key.lower()
            if name in first:
                # A repeated attribute: browsers keep the first value and
                # drop the rest. So do we, and the repeat is remembered.
                if name not in repeated:
                    repeated.append(name)
                continue
            # Valueless attributes (e.g. bare `alt`) normalize to "".
            first[name] = value if value is not None else ""
        element = Element(
            tag=tag.lower(),
            attrs=first,
            source_line=self.getpos()[0],
            parent=self._stack[-1] if self._stack else None,
            duplicates=tuple(repeated),
        )
        self.elements.append(element)
        if push and element.tag not in _VOID_TAGS:
            self._stack.append(element)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._record(tag, attrs, push=True)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._record(tag, attrs, push=False)

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i].tag == tag.lower():
                del self._stack[i:]
                break

    def _text(self, data: str) -> None:
        if not data.strip():
            return
        if self._stack:
            self._stack[-1].text += data
        else:
            self.orphan_text = True

    def handle_data(self, data: str) -> None:
        if "<" in data and not (self._stack and self._stack[-1].tag in ("script", "style")):
            self.oddities.append("markup the parser could not parse")
        self._text(data)

    def handle_entityref(self, name: str) -> None:
        self._text(unescape(f"&{name};"))

    def handle_charref(self, name: str) -> None:
        self._text(unescape(f"&#{name};"))

    def handle_comment(self, data: str) -> None:
        self.oddities.append("a comment")

    def handle_decl(self, decl: str) -> None:
        if decl.strip().lower() != "doctype html":
            self.oddities.append("a declaration other than <!DOCTYPE html>")

    def handle_pi(self, data: str) -> None:
        self.oddities.append("a processing instruction")

    def unknown_decl(self, data: str) -> None:
        self.oddities.append("a marked section")

    def close(self) -> None:
        """End of the text. What the parser has not consumed by now starts
        with markup that never finished: a tag, a comment, a declaration.

        What HTMLParser.close() does with it depends on the Python patch
        release: 3.11.9 passes it to handle_data, 3.10.22, 3.11.18 and
        3.12.16 drop an unfinished tag without calling any handler. So it is
        taken here, before close() sees it: named as unread, and kept as
        text, which is never read as an element. Script and style text may
        hold a "<" and stays with the parser; those tags are on no
        allowlist.
        """
        unread = self.rawdata
        in_raw_text = bool(self._stack) and self._stack[-1].tag in ("script", "style")
        if "<" in unread and not in_raw_text:
            self.oddities.append("markup left unfinished at the end of the text")
            self._text(unread)
            self.rawdata = ""
        super().close()


@dataclass
class Document:
    """One parse of an HTML output: its elements, plus what was NOT turned
    into elements (see _ElementCollector.oddities)."""

    elements: list[Element]
    orphan_text: bool = False
    oddities: list[str] = field(default_factory=list)


def parse_elements(html: str) -> list[Element]:
    """Parse once, feed all three checks: a flat, document-order list of
    Element(tag, attrs, text, source_line, parent)."""
    collector = _ElementCollector()
    collector.feed(html)
    collector.close()
    return collector.elements


def parse_document(html: str) -> Document:
    """parse_elements plus what the element list cannot carry: text outside
    every element, and everything the parser did not turn into an element."""
    collector = _ElementCollector()
    collector.feed(html)
    collector.close()
    return Document(collector.elements, collector.orphan_text, collector.oddities)


def looks_like_html(text: str) -> bool:
    """Does this output plausibly contain HTML worth checking? Requires a
    tag-shaped token whose name is a known HTML tag, so plain prose,
    JSON, and arbitrary XML skip rather than being force-parsed."""
    return any(
        match.group(1).lower() in _HTML_TAGS
        for match in _TAG_TOKEN.finditer(text)
    )
