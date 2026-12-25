"""A parsed full text (TEI XML, as GROBID writes it) as a plain document.

``parse`` keeps the title, the abstract, the body with its headings, the tables with their
captions and cells, the figures' captions, the notes, and the back parts (data availability,
funding, acknowledgments, appendix ...). The reference list is left out. Nothing is cut.

Python's own XML parser reads the file: it loads no external entity and makes no request.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

#: Elements that hold blocks of their own: a paragraph's text stops before them.
_BLOCKS = frozenset({"figure", "note", "table", "listBibl", "div"})
#: Elements inside a word or a sentence: no space is added after them.
_INLINE = frozenset({"ref", "hi", "emph", "g"})
_WORD = re.compile(r"\w+")
#: How much of the body counts as the text's opening, in characters.
OPENING_CHARACTERS = 3000


class TeiError(ValueError):
    """The file is not a TEI document that can be read. The message never holds its text."""


@dataclass(frozen=True)
class Section:
    """A heading (or "") with its paragraphs. ``kind`` is a back part's type."""

    heading: str
    paragraphs: tuple[str, ...]
    kind: str = ""


@dataclass(frozen=True)
class Table:
    caption: str
    rows: tuple[tuple[str, ...], ...]


@dataclass
class Document:
    title: str = ""
    abstract: tuple[str, ...] = ()
    body: list[Section] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    captions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    back: list[Section] = field(default_factory=list)
    licences: list[str] = field(default_factory=list)

    def body_text(self) -> str:
        """The body's headings and paragraphs, without tables, notes and back parts."""
        return "\n".join(p for s in self.body for p in (s.heading, *s.paragraphs) if p)

    def opening(self) -> str:
        """Where a title stands when the parser did not name it: the first lines."""
        return "\n".join([self.title, *self.abstract, self.body_text()[:OPENING_CHARACTERS]])

    def statements(self) -> Iterator[str]:
        """Every paragraph that could say what license the article is under."""
        yield from self.licences
        yield from self.notes
        yield from self.abstract
        for s in (*self.body, *self.back):
            yield from s.paragraphs

    def headings(self) -> list[str]:
        return [s.heading for s in (*self.body, *self.back) if s.heading]


def _name(el: ET.Element) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _pieces(el: ET.Element, *, stop: frozenset[str]) -> Iterator[str]:
    if el.text:
        yield el.text
    for child in el:
        name = _name(child)
        if name and name not in stop:
            yield from _pieces(child, stop=stop)
            if name not in _INLINE:
                yield " "
        if child.tail:
            yield child.tail


def _text(el: ET.Element | None, *, stop: frozenset[str] = frozenset()) -> str:
    return " ".join("".join(_pieces(el, stop=stop)).split()) if el is not None else ""


def _children(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el if _name(c) == name]


def _first(el: ET.Element | None, *names: str) -> ET.Element | None:
    for name in names:
        if el is None:
            return None
        found = _children(el, name)
        el = found[0] if found else None
    return el


def parse(xml: bytes) -> Document:
    """The document of a TEI file. Raises ``TeiError`` when it cannot be read as one."""
    try:
        root = ET.fromstring(xml)
    except (ET.ParseError, ValueError, LookupError):
        raise TeiError("the file is not well-formed XML") from None
    if _name(root) != "TEI":
        raise TeiError("the file is not a TEI document")
    doc = Document()
    file_desc = _first(root, "teiHeader", "fileDesc")
    titles = _children(_first(file_desc, "titleStmt"), "title") if file_desc is not None else []
    main = [t for t in titles if t.get("type") == "main"] or titles
    doc.title = _text(main[0]) if main else ""
    availability = _first(file_desc, "publicationStmt", "availability")
    if availability is not None:
        parts = [_text(availability), *(e.get("target") or "" for e in availability.iter())]
        doc.licences = [p for p in parts if p]
    abstract = _first(root, "teiHeader", "profileDesc", "abstract")
    if abstract is not None:
        holder = Document()
        _walk(abstract, holder, holder.body, "")
        doc.abstract = tuple(p for s in holder.body for p in (s.heading, *s.paragraphs) if p)
    text = _first(root, "text")
    for part, kind in (("front", "front"), ("body", ""), ("back", "back")):
        for el in _children(text, part) if text is not None else []:
            _walk(el, doc, doc.back if kind else doc.body, kind)
    return doc


def _walk(el: ET.Element, doc: Document, out: list[Section], kind: str) -> None:
    """Add ``el``'s sections to ``out``; tables, captions and notes go to the document. The
    order of the text is kept, and a nested ``div`` is a section of its own."""
    kind = el.get("type") or kind if _name(el) == "div" else kind
    heading, paragraphs = "", []

    def flush() -> None:
        nonlocal heading, paragraphs
        if heading or paragraphs:
            out.append(Section(heading, tuple(paragraphs), kind))
        heading, paragraphs = "", []

    def loose(text: str | None) -> None:
        if text and text.strip():
            paragraphs.append(" ".join(text.split()))

    loose(el.text)
    for child in el:
        name = _name(child)
        if name == "div":
            if child.get("type") != "references":
                flush()
                _walk(child, doc, out, kind)
        elif name == "figure":
            _figure(child, doc)
        elif name == "table":
            doc.tables.append(Table("", _rows(child)))
        elif name == "note":
            _note(child, doc)
        elif name == "listBibl" or not name:
            pass
        elif name == "head":
            flush()
            number = child.get("n")
            heading = " ".join(x for x in (number, _text(child)) if x)
        else:
            said = _text(child, stop=_BLOCKS)
            if said:
                paragraphs.append(said)
            for inner in _inner_blocks(child):
                if _name(inner) == "figure":
                    _figure(inner, doc)
                elif _name(inner) == "note":
                    _note(inner, doc)
                elif _name(inner) == "table":
                    doc.tables.append(Table("", _rows(inner)))
                elif _name(inner) == "div":
                    _walk(inner, doc, out, kind)
        loose(child.tail)
    flush()


def _inner_blocks(el: ET.Element) -> Iterator[ET.Element]:
    """The blocks inside a paragraph, outermost only."""
    for child in el:
        if _name(child) in _BLOCKS:
            yield child
        else:
            yield from _inner_blocks(child)


def _note(el: ET.Element, doc: Document) -> None:
    said = _text(el)
    if said:
        number = el.get("n")
        doc.notes.append(f"[{number}] {said}" if number else said)


def _rows(table: ET.Element) -> tuple[tuple[str, ...], ...]:
    rows = []
    for row in table.iter():
        if _name(row) == "row":
            cells = tuple(_text(c) for c in row if _name(c) == "cell")
            if any(cells):
                rows.append(cells)
    return tuple(rows)


def _figure(el: ET.Element, doc: Document) -> None:
    caption = " ".join(
        p for p in (_text(c) for c in el if _name(c) in ("head", "figDesc", "p")) if p
    )
    tables = [t for t in el.iter() if _name(t) == "table"]
    notes = [n for n in el if _name(n) == "note"]
    if tables or el.get("type") == "table":
        rows = tuple(r for t in tables for r in _rows(t))
        extra = " ".join(_text(n) for n in notes)
        doc.tables.append(Table(" ".join(x for x in (caption, extra) if x), rows))
        return
    if caption:
        doc.captions.append(caption)
    for n in notes:
        _note(n, doc)


def lost_words(xml: bytes, doc: Document) -> tuple[int, int]:
    """(the words of the file's text, those that ``parse`` did not keep), the reference list left
    out: to see that nothing is lost. Counts only."""
    text = _first(ET.fromstring(xml), "text")
    if text is None:
        return 0, 0
    source = Counter(_WORD.findall("".join(_outside_references(text))))
    parts: list[str] = [*doc.captions, *doc.notes]
    for s in (*doc.body, *doc.back):
        parts += [s.heading, *s.paragraphs]
    for t in doc.tables:
        parts += [t.caption, *(c for row in t.rows for c in row)]
    kept = Counter(_WORD.findall("\n".join(parts)))
    return sum(source.values()), sum((source - kept).values())


def _outside_references(el: ET.Element) -> Iterator[str]:
    if _name(el) == "listBibl" or el.get("type") == "references":
        return
    if el.text:
        yield el.text
    for child in el:
        yield from _outside_references(child)
        if _name(child) not in _INLINE:
            yield " "
        if child.tail:
            yield child.tail


#: The back parts' names in the text that a coder and the model read.
KIND_NAMES = {
    "acknowledgement": "Acknowledgments",
    "funding": "Funding",
    "availability": "Data availability",
    "annex": "Appendix",
    "contribution": "Author contributions",
    "conflict": "Conflicts of interest",
}


def section_name(section: Section) -> str:
    """A section's heading; for a back part without one, its type in words."""
    return section.heading or KIND_NAMES.get(section.kind, "")


def full_text(title: str, doc: Document) -> str:
    """The text that the model reads, whole: the work's title, the abstract, the body, the
    tables, the captions, the notes and the back parts, under plain headings."""
    lines = [f"Title: {title or doc.title}"]
    if doc.abstract:
        lines += ["", "ABSTRACT", *doc.abstract]
    lines += ["", "BODY"]
    for s in doc.body:
        lines += ["", *([f"## {s.heading}"] if s.heading else []), *s.paragraphs]
    if doc.back:
        lines += ["", "BACK MATTER"]
        for s in doc.back:
            name = section_name(s)
            lines += ["", *([f"## {name}"] if name else []), *s.paragraphs]
    if doc.notes:
        lines += ["", "NOTES", *doc.notes]
    if doc.captions:
        lines += ["", "FIGURE CAPTIONS", *doc.captions]
    if doc.tables:
        lines += ["", "TABLES"]
        for t in doc.tables:
            lines += ["", f"Table: {t.caption}" if t.caption else "Table"]
            lines += [" | ".join(row) for row in t.rows]
    return "\n".join(lines).strip() + "\n"
