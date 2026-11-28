"""Parse the annotated Terms snapshot into a clause index.

Input: ``terms_annotated.html``, where every <li> carries ``data-m``, the list marker the
browser actually rendered (see annotate.js). Output: one record per clause, with
Part-qualified IDs.

ID conventions (they follow the document's own cross-reference style):
- Part A literal clauses keep their printed number: ``A.16.1``, ``A.14.1.1``.
- Lettered items directly under a numbered section are dotted, exactly how the Terms
  cross-reference them ("clause 4.2 above" means the item rendered as 4(b)):
  ``B.I.4.2`` (alias ``B.I.4(b)``).
- Sub-items of a clause use parentheses: ``A.16.1(c)``, ``B.IA.1.3(h)(xvi)``.
- Section nodes: ``A.16``, ``B.I.4``. Definitions: ``A.DEF.chargeback``.
- Unnumbered paragraphs: ``A.intro.1``, ``B.I.7.intro.1``. Footer notices: ``N.intro.k``.

The structure of this page is irregular (Part A prints its numbers as text, Part B mostly
uses CSS-numbered lists, one list in Part B, Part I restarts at "a" to mean nested items),
so every rule below is tied to something observed in the snapshot. tests/test_parse.py pins
the clauses the assignment's seed questions depend on.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from .textnorm import clean

BLOCK_TAGS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "td", "th", "ol", "ul", "br"}

PART_TITLES = {
    "A": "Part A: General Terms and Conditions",
    "N": "Privacy, grievance redressal and nodal officer notices",
}


@dataclass
class Clause:
    id: str
    label: str
    part: str
    part_title: str
    section: str | None
    section_title: str | None
    kind: str  # section | clause | item | definition | intro
    own_text: str
    order: int
    group: str | None = None
    number: str | None = None    # how the Terms cross-reference it, e.g. "4.2"
    shown_as: str | None = None  # how the page renders it, e.g. "4(b)"
    aliases: list[str] = field(default_factory=list)
    parent: str | None = None
    children: list[str] = field(default_factory=list)
    text: str = ""  # own_text plus all descendants, in document order
    xrefs: list[dict] = field(default_factory=list)


def block_text(el: Tag, skip_nested_lists: bool = False) -> str:
    """Text of an element with spaces only at block boundaries (keeps "Terms," intact)."""
    el = copy.copy(el)
    if skip_nested_lists:
        for sub in el.find_all(["ol", "ul"]):
            sub.decompose()
    out: list[str] = []

    def walk(node):
        for ch in node.children:
            if isinstance(ch, Comment):
                continue  # React hydration markers such as <!--$-->
            if isinstance(ch, NavigableString):
                out.append(str(ch))
            elif isinstance(ch, Tag):
                if ch.name in BLOCK_TAGS:
                    out.append(" ")
                walk(ch)
                if ch.name in BLOCK_TAGS:
                    out.append(" ")

    walk(el)
    return clean("".join(out))


def _part_label(part: str) -> str:
    if part == "A":
        return "Part A"
    if part == "N":
        return "Notices"
    if part.startswith("B."):
        return f"Part B, Part {part[2:]}"
    return part


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:48]


ROMAN = re.compile(r"^[ivxl]+$")
PART_H4 = re.compile(r"^part\s+([ivx]+[ab]?)\b\s*[:\-–]?\s*(.*)$", re.I)
LIT_NUM = re.compile(r"^(\d+(?:\.\d+)+)\.?\s*(\S.*)$", re.S)
LIT_SECTION = re.compile(r"^(\d+)\.\s+([A-Z][^.]{0,70})$")
LIT_LETTER = re.compile(r"^([a-z])[\.\)]\s*(\S.*)$", re.S)
PAREN_ITEM = re.compile(r"^\(([a-z]{1,2}|[ivxl]+)\)\s*(\S.*)$", re.S)
ROMANS = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"}
DOUBLE_BR = re.compile(r"<br\s*/?>\s*<br\s*/?>", re.I)
XREF_SUFFIXED = re.compile(r"\b[Cc]lauses?\s+(\d+(?:\.\d+)*[A-Z])\b")
XREF = re.compile(
    r"\b[Cc]lauses?\s+"
    r"(?P<nums>\d+(?:\.\d+)*(?:\s*\([a-z0-9]+\))*(?![A-Za-z0-9]|\.\d)"
    r"(?:\s*(?:,|and|&|or)\s*\d+(?:\.\d+)*(?:\s*\([a-z0-9]+\))*(?![A-Za-z0-9]|\.\d))*)"
    r"(?:\s*\(and all sub-clauses thereof\))?"
    r"(?P<of>\s+(?:of|under|as provided under)\s+(?:the\s+|this\s+)?Part\s+[AB](?:\s*,?\s*Part\s+[IVX]+[AB]?)?(?::\s*General Terms and Conditions)?)?"
)


class Parser:
    def __init__(self, html: str):
        soup = BeautifulSoup(html, "lxml")
        self.root = soup.find("section")
        if self.root is None:
            raise ValueError("snapshot has no <section>")
        self.clauses: dict[str, Clause] = {}
        self.order = 0
        self.warnings: list[str] = []
        self.li_clause: dict[int, str] = {}
        self.part = None
        self.part_title = None
        self._reset_section(None, None)
        self.intro_counter: dict[str, int] = {}
        self.appendix_n = 0
        self.table = None  # {"headers": [...], "cells": [...], "target": clause id}

    # ----- state helpers -------------------------------------------------
    def _reset_section(self, section, title):
        self.section = section
        self.section_title = title
        self.group = None
        self.cur = None          # clause that plain paragraphs attach to
        self.lit_parent = None   # most recent literally numbered clause ("16.1")
        self.top_letters: list[str] = []  # lettered items directly under the section
        self.nested_parent = None         # set when a lettered run restarts at "a"
        self.roman_parent = "__unset__"
        self.paren = {"roman": None, "letter": None, "letter_parent": None}

    def _label(self, number, shown):
        lab = f"{_part_label(self.part)}, Clause {number}"
        return lab + (f" (shown as {shown})" if shown and shown != number else "")

    def _child(self, parent_id, marker, text) -> str:
        par = self.clauses[parent_id]
        if par.number:
            number = f"{par.number}({marker})"
            shown = f"{par.shown_as or par.number}({marker})"
            label = self._label(number, shown)
        else:
            number = shown = None
            label = f"{par.label}({marker})"
        return self._new(f"{parent_id}({marker})", label, "item", text, parent=parent_id, number=number, shown=shown)

    def _new(self, cid, label, kind, text, aliases=(), parent=None, number=None, shown=None) -> str:
        if cid in self.clauses:
            n = 2
            while f"{cid}~{n}" in self.clauses:
                n += 1
            self.warnings.append(f"duplicate id {cid}; stored as {cid}~{n}")
            cid = f"{cid}~{n}"
        self.order += 1
        self.clauses[cid] = Clause(
            id=cid, label=label, part=self.part, part_title=self.part_title,
            section=self.section, section_title=self.section_title, kind=kind,
            own_text=text, order=self.order, group=self.group,
            number=number, shown_as=shown or number,
            aliases=list(aliases), parent=parent,
        )
        return cid

    def _append(self, cid, text):
        if cid and text:
            c = self.clauses[cid]
            c.own_text = clean(f"{c.own_text} {text}")

    def _intro(self, text):
        key = f"{self.part}.{self.section}.intro" if self.section else f"{self.part}.intro"
        k = self.intro_counter.get(key, 0) + 1
        self.intro_counter[key] = k
        where = f"Clause {self.section}, " if self.section else ""
        cid = self._new(f"{key}.{k}", f"{_part_label(self.part)}, {where}unnumbered paragraph {k}", "intro", text)
        self.cur = cid
        return cid

    def _section_node(self, num, title):
        self._reset_section(num, title)
        cid = f"{self.part}.{num}"
        if cid not in self.clauses:
            self._new(cid, f"{_part_label(self.part)}, Clause {num} ({title})", "section", title, number=num)

    # ----- the walk ------------------------------------------------------
    def _blocks(self):
        for el in self.root.find_all(["h3", "h4", "h5", "li", "p"]):
            anc = [p for p in el.parents if isinstance(p, Tag)]
            if el.name == "p" and any(p.name == "li" for p in anc):
                continue
            if el.name in ("h4", "h5") and any(p.name == "li" for p in anc):
                continue
            yield el, anc

    def _ancestor_li_clause(self, anc):
        for p in anc:
            if p.name == "li" and id(p) in self.li_clause:
                return self.li_clause[id(p)]
        return None

    @staticmethod
    def _segments(el: Tag) -> list[str]:
        """A <p> can hold several numbered clauses separated by <br><br> (e.g. Part VIII 2.1.2/2.1.3)."""
        inner = el.decode_contents()
        if not DOUBLE_BR.search(inner):
            return [block_text(el)]
        out = []
        for frag in DOUBLE_BR.split(inner):
            t = block_text(BeautifulSoup(f"<p>{frag}</p>", "lxml").p)
            if t:
                out.append(t)
        return out

    def _is_plain(self, t: str) -> bool:
        return not (LIT_NUM.match(t) or LIT_SECTION.match(t) or LIT_LETTER.match(t) or PAREN_ITEM.match(t)
                    or t.lower().startswith("appendix"))

    def _flush_table(self):
        tb, self.table = self.table, None
        if not tb or not tb["cells"]:
            return
        h, cells = tb["headers"], tb["cells"]
        n = max(len(h), 1)
        rows = [cells[i:i + n] for i in range(0, len(cells), n)]
        if n == 2:
            body = " ".join(f"{r[0]}: {r[1] if len(r) > 1 else ''}".rstrip() + ("" if r[-1].endswith(".") else ".") for r in rows)
        else:
            body = " | ".join(h) + ": " + "; ".join(" | ".join(r) for r in rows) + "."
        target = tb["target"]
        if target:
            self._append(target, body)
        else:
            self._intro(body)

    def run(self):
        for el, anc in self._blocks():
            if el.name != "p" and el.name != "h5":
                self._flush_table()
            if el.name == "h3":
                self._on_h3(block_text(el))
            elif el.name == "h4":
                self._on_h4(block_text(el))
            elif el.name == "h5":
                t = block_text(el)
                if self.table is None or self.table["cells"]:
                    self._flush_table()
                    self.table = {"headers": [t], "cells": [], "target": self.cur}
                else:
                    self.table["headers"].append(t)
            elif el.name == "p":
                for t in self._segments(el):
                    if self.table is not None:
                        if self._is_plain(t):
                            self.table["cells"].append(t)
                            continue
                        self._flush_table()
                    self._on_p(t)
            elif el.name == "li":
                self._on_li(el, anc)
        self._flush_table()
        self._finalise()
        return self

    def _on_h3(self, t):
        u = t.upper()
        if "PART A" in u:
            self.part, self.part_title = "A", PART_TITLES["A"]
            self._reset_section(None, None)
        elif "PART B" in u:
            self.part, self.part_title = "B", "Part B: Specific Terms and Conditions"
            self._reset_section(None, None)

    def _on_h4(self, t):
        m = PART_H4.match(t)
        if m:
            self.part = "B." + m.group(1).upper()
            self.part_title = t
            self._reset_section(None, None)
            return
        if t.strip().upper() == "DEFINITIONS" and self.part == "A":
            self._reset_section("DEF", "Definitions")
            self._new("A.DEF", "Part A, Definitions", "section", "Definitions")
            return
        if t.strip().upper() == "PRIVACY":
            self.part, self.part_title = "N", PART_TITLES["N"]
            self._reset_section(None, None)
            return
        self.group = t  # sub-heading inside a Part (e.g. Part IB "PAYMENT PROCESSING")

    def _on_p(self, t):
        if self.part is None:
            return
        m = LIT_NUM.match(t)
        if m:
            lit = m.group(1)
            parts = lit.split(".")
            parent, label = None, self._label(lit, lit)
            if len(parts) >= 3:
                cand = f"{self.part}.{'.'.join(parts[:-1])}"
                chain, x = [], self.lit_parent
                while x:
                    chain.append(x)
                    x = self.clauses[x].parent
                if cand in chain:
                    parent = cand
                elif cand in self.clauses and self.lit_parent:
                    # Printed out of sequence (Part A prints "14.1.1" after 14.10): keep the printed
                    # number, but don't nest it under 14.1, whose subject is unrelated.
                    prev = self.clauses[self.lit_parent].number
                    label = f"{label} (printed after {prev})"
                    self.warnings.append(f"out-of-sequence number {self.part}.{lit} printed after {prev}; kept as a sibling")
            body = m.group(2).strip()
            cid = self._new(f"{self.part}.{lit}", label, "clause", body, parent=parent, number=lit)
            self.cur = self.lit_parent = cid
            self.nested_parent = None
            self.roman_parent = "__unset__"
            self.paren = {"roman": None, "letter": None, "letter_parent": None}
            return
        m = PAREN_ITEM.match(t)
        if m and self.lit_parent and self.part != "N":
            self._on_paren(m.group(1), m.group(2).strip())
            return
        m = LIT_SECTION.match(t)
        if m and self.part != "N":
            self._section_node(m.group(1), m.group(2).strip())
            return
        m = LIT_LETTER.match(t)
        if m and self.part != "N" and self.section != "DEF":
            self._on_letter(m.group(1), m.group(2).strip(), li_parent=None)
            return
        if t.lower().startswith("appendix"):
            self.appendix_n += 1
            self.section = self.section_title = None  # appendices belong to the Part, not to the last section
            self.lit_parent = None
            self.cur = self._new(f"{self.part}.appendix.{self.appendix_n}", f"{_part_label(self.part)}, {t}", "intro", t)
            return
        if t.isupper() and len(t) < 160 and not t.endswith(".") and self.part not in ("N",):
            self.group = t
            self.cur = None
            self.lit_parent = None
            return
        if self.part == "N" or self.cur is None or self.clauses[self.cur].kind == "intro":
            self._intro(t)
        else:
            self._append(self.cur, t)

    def _on_paren(self, m, text):
        """Paragraph-level "(i)" / "(a)" items inside a literally numbered clause (Part B, Part I, 9.2.x)."""
        L, st = self.lit_parent, self.paren
        last_letter = st["letter"]
        roman = (m in ROMANS and len(m) > 1) or (m == "i" and not (last_letter and last_letter.endswith("(h)"))) \
            or (m in ("v", "x") and st["roman"] is not None)
        if roman:
            cid = self._child(L, m, text)
            st.update(roman=cid, letter=None, letter_parent=None)
        else:
            if m == "a":
                if last_letter and self.clauses[last_letter].own_text.rstrip().endswith(":"):
                    parent = last_letter
                else:
                    parent = st["roman"] or L
                st["letter_parent"] = parent
            else:
                parent = st["letter_parent"] or st["roman"] or L
            cid = self._child(parent, m, text)
            st["letter"] = cid
        self.cur = cid

    def _on_letter(self, letter, text, li_parent):
        idx = ord(letter) - 96
        if li_parent:
            cid = self._child(li_parent, letter, text)
        elif self.lit_parent:
            cid = self._child(self.lit_parent, letter, text)
        elif self.section is None:
            self.warnings.append(f"lettered item with no section in {self.part}: {text[:60]}")
            return self._intro(text)
        else:
            if letter == "a" and self.top_letters:
                self.nested_parent = self.top_letters[-1]
            if self.nested_parent:
                cid = self._child(self.nested_parent, letter, text)
            else:
                sec = self.section
                parent = f"{self.part}.{sec}" if f"{self.part}.{sec}" in self.clauses else None
                cid = self._new(
                    f"{self.part}.{sec}.{idx}", self._label(f"{sec}.{idx}", f"{sec}({letter})"),
                    "clause", text, aliases=[f"{self.part}.{sec}({letter})"], parent=parent,
                    number=f"{sec}.{idx}", shown=f"{sec}({letter})",
                )
                self.top_letters.append(cid)
        self.cur = cid
        self.roman_parent = "__unset__"
        return cid

    def _on_li(self, el, anc):
        marker = el.get("data-m", "")
        style = el.get("data-style", "")
        h4 = el.find("h4")
        text = block_text(el, skip_nested_lists=True)
        li_parent = self._ancestor_li_clause(anc)

        if h4 is not None:  # numbered section header
            title = re.sub(r"^[.\s]+|[.\s]+$", "", block_text(h4))
            self._section_node(marker, title)
            self.li_clause[id(el)] = f"{self.part}.{marker}"
            return

        if "alpha" in style or "latin" in style:
            cid = self._on_letter(marker, text, li_parent)
        elif "roman" in style:
            if li_parent:
                parent = li_parent
            else:
                if marker == "i" or self.roman_parent == "__unset__":
                    self.roman_parent = self.cur
                parent = self.roman_parent
            if parent:
                cid = self._child(parent, marker, text)
            else:
                sec = self.section
                sp = f"{self.part}.{sec}"
                cid = self._new(f"{sp}({marker})", self._label(f"{sec}({marker})", None), "item", text,
                                parent=sp if sp in self.clauses else None, number=f"{sec}({marker})")
        elif style == "decimal":
            if li_parent:
                cid = self._child(li_parent, marker, text)
            else:
                self._reset_section(marker, None)
                cid = self._new(f"{self.part}.{marker}", self._label(marker, marker), "clause", text, number=marker)
                self.lit_parent = None
            self.cur = cid
        else:  # bullets
            if self.section == "DEF" and not li_parent:
                m = re.match(r'^[“"]\s*([^”"]+?)\s*[”"]', text)
                term = m.group(1).strip() if m else text[:40]
                cid = self._new(f"A.DEF.{_slug(term)}", f"Part A, Definitions, “{term}”", "definition", text)
            else:
                target = li_parent or self.cur
                if target:
                    self._append(target, text)
                    self.li_clause[id(el)] = target
                    return
                cid = self._intro(text)
        self.li_clause[id(el)] = cid
        if "roman" not in style:
            self.cur = cid

    # ----- post-processing ----------------------------------------------
    def _finalise(self):
        for c in self.clauses.values():
            if c.parent is None:
                m = re.match(r"^(.*)\([a-z0-9]+\)$", c.id)
                if m and m.group(1) in self.clauses:
                    c.parent = m.group(1)
                elif c.kind != "section" and c.section and f"{c.part}.{c.section}" in self.clauses \
                        and f"{c.part}.{c.section}" != c.id:
                    c.parent = f"{c.part}.{c.section}"
            if c.parent:
                self.clauses[c.parent].children.append(c.id)

        def full(cid):
            c = self.clauses[cid]
            if c.text:
                return c.text
            parts = [c.own_text] + [full(k) for k in sorted(c.children, key=lambda k: self.clauses[k].order)]
            c.text = clean(" ".join(p for p in parts if p))
            return c.text

        for cid in self.clauses:
            full(cid)
        for c in self.clauses.values():
            c.xrefs = resolve_xrefs(c, self.clauses)


def _part_from_of(of: str | None, current: str) -> str:
    if not of:
        return current
    s = of.replace(",", " ")
    m = re.search(r"Part\s+B\s+Part\s+([IVX]+[AB]?)\b", s) or re.search(r"Part\s+([IVX]+[AB]?)\b(?!.*Part)", s)
    if re.search(r"Part\s+A\b", s):
        return "A"
    if m:
        return "B." + m.group(1)
    return current


def resolve_xrefs(c: Clause, clauses: dict[str, Clause]) -> list[dict]:
    out = []
    for m in XREF.finditer(c.own_text):
        part = _part_from_of(m.group("of"), c.part)
        nums = re.findall(r"\d+(?:\.\d+)*(?:\s*\([a-z0-9]+\))*", m.group("nums"))
        resolved = []
        for n in nums:
            n = re.sub(r"\s+", "", n)
            cand = f"{part}.{n}"
            base = re.sub(r"\(.*$", "", cand)
            for k in (cand, base):
                if k in clauses:
                    resolved.append(k)
                    break
                alias_hit = next((x.id for x in clauses.values() if k in x.aliases), None)
                if alias_hit:
                    resolved.append(alias_hit)
                    break
        out.append({"raw": m.group(0).strip(), "resolved": resolved})
    for m in XREF_SUFFIXED.finditer(c.own_text):
        out.append({"raw": m.group(0), "resolved": [], "note": "letter-suffixed reference; no such clause in this document"})
    return out


def content_sha256(clauses: list[dict]) -> str:
    """Hash of (id, own_text) pairs: stable across markup changes, sensitive to wording."""
    h = hashlib.sha256()
    for c in clauses:
        h.update(c["id"].encode())
        h.update(b"\x00")
        h.update(c["own_text"].encode())
        h.update(b"\x01")
    return h.hexdigest()


def parse_file(html_path: Path) -> tuple[list[dict], list[str]]:
    p = Parser(html_path.read_text(encoding="utf-8")).run()
    recs = [asdict(c) for c in sorted(p.clauses.values(), key=lambda c: c.order)]
    return recs, p.warnings


def write_index(recs: list[dict], path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def load_index(path: Path) -> dict[str, dict]:
    out = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            out[r["id"]] = r
    return out
