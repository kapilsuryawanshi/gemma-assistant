"""The text in a Word, PowerPoint or PDF file, for the quick bar. The file is read here, on this computer.

Word and PowerPoint files are zip files with XML in them, so they need no package. What's found is written as plain
text that a model can follow: headings start with #, tables are rows with | between the cells, and each slide or
page has its number in front, so an answer can say where something is.

What's only in a picture (a diagram, a scanned page) isn't text. The text says that there is a picture, and a short
PDF that's all scans comes back as pictures.

Nothing in here needs a window, the model or assistant.py.
"""

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from posixpath import dirname, join, normpath
from xml.etree import ElementTree

WORD = (".docx", ".docm", ".dotx", ".dotm")
SLIDES = (".pptx", ".pptm", ".ppsx", ".ppsm", ".potx", ".potm")
PDF = (".pdf",)
OLD = {".doc": "Word", ".dot": "Word", ".ppt": "PowerPoint", ".pps": "PowerPoint"}   # from before 2007
KINDS = WORD + SLIDES + PDF

SCANNED_PAGES = 4               # a PDF of only pictures is given as pictures up to this many pages
LARGEST_PART = 100_000_000      # bytes of XML in one part of a file; more isn't a normal document
PROTECTED = b"\xd0\xcf\x11\xe0"   # how a new-style Office file starts when it's encrypted (and how an old-style one does)


class Unreadable(Exception):
    """The file can't be read. The message says why, and what to do about it."""


@dataclass
class FileText:
    text: str = ""
    size: str = ""          # "12 pages"
    images: int = 0         # pictures in it that aren't read
    missing: str = ""       # pages that aren't in the text, to tell the user
    pictures: list = field(default_factory=list)   # of the pages, when there's no text at all


def is_document(path):
    return Path(path).suffix.lower() in (*KINDS, *OLD)


def read(path):
    """A FileText, or raises Unreadable."""
    path = Path(path)
    kind, name = path.suffix.lower(), path.name
    if kind in OLD:
        new = ".docx" if OLD[kind] == "Word" else ".pptx"
        raise Unreadable(f"{name} is in the old {OLD[kind]} format. Open it in {OLD[kind]}, save it as {new}, and attach that.")
    try:
        with open(path, "rb") as fh:
            start = fh.read(4)
    except PermissionError:
        raise Unreadable(f"Windows doesn't let me open {name}. If it's open in another program, close it there and try again.") from None
    if kind in PDF:
        found = _pdf(path)
    elif start == PROTECTED:
        raise Unreadable(f"{name} is protected with a password or a company label, so only Office can open it. "
                         "Copy the text there and paste it here.")
    else:
        try:
            with zipfile.ZipFile(path) as z:
                found = (_word if kind in WORD else _slides)(_Package(z))
        except (zipfile.BadZipFile, ElementTree.ParseError, KeyError) as e:
            raise Unreadable(f"{name} seems to be damaged: I can't find the text in it.") from e
    found.text = re.sub(r"\n{3,}", "\n\n", found.text.replace("\xa0", " ").replace("\0", "")).strip()
    if not found.text and not found.pictures:
        raise Unreadable(f"There's no text in {name}." + (" It only has pictures: capture the one you want to ask about from the screen." if found.images else ""))
    return found


# ================================================================ Word and PowerPoint

def _tag(el):
    """The name without its namespace: there are two sets of namespaces for the same things."""
    return el.tag.rpartition("}")[2] if isinstance(el.tag, str) else ""


def _get(el, name):
    """An attribute, whatever its namespace."""
    return next((v for k, v in el.attrib.items() if k.rpartition("}")[2] == name), None) if el is not None else None


def _child(el, *names):
    for name in names:
        el = next((c for c in el if _tag(c) == name), None) if el is not None else None
    return el


def _all(el, name):
    return [e for e in el.iter() if _tag(e) == name] if el is not None else []


class _Package:
    """The parts of an Office file, and which part refers to which."""

    def __init__(self, z):
        self.zip, self.names = z, set(z.namelist())

    def xml(self, name):
        if self.zip.getinfo(name).file_size > LARGEST_PART:
            raise Unreadable("That file is too large to read.")
        return ElementTree.fromstring(self.zip.read(name))

    def refers(self, name):
        """{id: (kind, the part it points to)}"""
        rels = join(dirname(name), "_rels", name.rpartition("/")[2] + ".rels")
        out = {}
        for r in self.xml(rels) if rels in self.names else ():
            if r.get("TargetMode") != "External":
                target = r.get("Target", "")
                part = target.lstrip("/") if target.startswith("/") else normpath(join(dirname(name), target))
                if part in self.names:
                    out[r.get("Id")] = (r.get("Type", "").rpartition("/")[2], part)
        return out

    def main(self, fallback):
        return next((part for kind, part in self.refers("").values() if kind == "officeDocument"), fallback)


def _row(cells):
    return "| " + " | ".join(" ".join(c.replace("|", "/").split()) for c in cells) + " |"


def _picture(props):
    """A line for a picture. props: the element with its description, which Office often fills in by itself."""
    said = " ".join((_get(props, "descr") or "").split())
    return f"[Picture: {said}]" if said and not re.search(r"\.\w{3,4}$", said) else "[Picture]"   # (not a file name)


def _drawn(el, package, refers):
    """The text in a chart or a SmartArt diagram that this element refers to."""
    out = []
    for e in el.iter():
        if _tag(e) == "chart" and (ref := refers.get(_get(e, "id"))):
            out += _chart(package.xml(ref[1]))
        elif _tag(e) == "relIds" and (ref := refers.get(_get(e, "dm"))):
            points = [_words(p) for p in _all(package.xml(ref[1]), "pt")]
            out += ["[Diagram]", *(f"- {p}" for p in points if p)]
    return out


def _words(el):
    """All text under a DrawingML element on one line."""
    paragraphs = ("".join((t.text or "") if _tag(t) == "t" else " " for t in p.iter() if _tag(t) in ("t", "br")) for p in _all(el, "p"))
    return " ".join(" ".join(paragraphs).split())


def _chart(root):
    out = [f"[Chart{': ' + title if (title := _words(_child(root, 'chart', 'title'))) else ''}]"] if _child(root, "chart", "title") is not None \
        else ["[Chart]"]
    for series in _all(root, "ser"):
        def values(*names):
            for name in names:
                if (el := _child(series, name)) is not None:
                    return {_get(p, "idx"): "".join(v.text or "" for v in _all(p, "v")) for p in _all(el, "pt")}
            return {}
        name, labels, numbers = " ".join(values("tx").values()), values("cat", "xVal"), values("val", "yVal")
        points = ", ".join(f"{labels.get(i, int(i or 0) + 1)}: {_number(v)}" for i, v in numbers.items())
        out.append(f"- {name or 'Values'}: {points}")
    return out


def _number(text):
    """Without the digits that come from how a computer keeps a number (0.30000000000000004)."""
    try:
        return f"{float(text):.10g}"
    except ValueError:
        return text


# ---------------------------------------------------------------- Word

def _word(package):
    main = package.main("word/document.xml")
    refers = package.refers(main)
    reader = _WordReader(package, refers)
    lines = reader.block(_child(package.xml(main), "body"))
    for kind, heading in (("footnotes", "Footnotes"), ("endnotes", "Endnotes"), ("comments", "Comments in the document")):
        part = next((p for k, p in refers.values() if k == kind), None)
        notes = []
        for note in package.xml(part) if part else ():
            if _get(note, "type") in ("separator", "continuationSeparator", "continuationNotice"):
                continue
            if said := " ".join(" ".join(reader.block(note)).split()):
                who = _get(note, "author") if kind == "comments" else _get(note, "id")
                notes.append(f"- {who}: {said}" if who else f"- {said}")
        if notes:
            lines += ["", f"# {heading}", *notes]
    return FileText("\n".join(lines), images=reader.pictures)


class _WordReader:
    SKIP = {"del", "moveFrom", "Fallback", "pPr", "rPr", "sectPr", "tblPr", "tblGrid", "sdtPr"}  # deleted, there twice, or no text

    def __init__(self, package, refers):
        self.package, self.refers, self.pictures = package, refers, 0
        self.styles = {}   # {id: (name, heading level, is it a list, the style it's based on)}
        part = next((p for k, p in refers.values() if k == "styles"), None)
        for s in _all(package.xml(part), "style") if part else ():
            level = _get(_child(s, "pPr", "outlineLvl"), "val")
            self.styles[_get(s, "styleId")] = ((_get(_child(s, "name"), "val") or "").lower(), level,
                                               _child(s, "pPr", "numPr") is not None, _get(_child(s, "basedOn"), "val"))

    def _style(self, props):
        """(its name, heading level 1.. or 0, is it a list) of a paragraph."""
        style, name, listed = _get(_child(props, "pStyle"), "val"), "", False
        level, seen = _get(_child(props, "outlineLvl"), "val"), set()
        while style in self.styles and style not in seen:
            seen.add(style)
            own, its_level, its_list, style = self.styles[style]
            name, level, listed = name or own, level if level is not None else its_level, listed or its_list or own.startswith("list ")
            if own == "title" and level is None:
                level = "0"
        return name, int(level) + 1 if level is not None and level.isdigit() and int(level) < 9 else 0, listed

    def block(self, el):
        """The lines of what's in a body, a cell or a text box."""
        lines = []
        for e in el if el is not None else ():
            tag = _tag(e)
            if tag == "p":
                lines += self.paragraph(e)
            elif tag == "tbl":
                lines += ["", *self.table(e), ""]
            elif tag not in self.SKIP:   # content controls, tracked insertions and such: what's in them counts
                lines += self.block(e)
        return lines

    def paragraph(self, p):
        props = _child(p, "pPr")
        name, level, listed = self._style(props)
        if name.startswith("toc ") or name == "table of figures":
            return []
        words, apart = [], []
        self._runs(p, words, apart)
        text = "".join(words).strip()
        if not text:
            return apart or [""]
        number = _child(props, "numPr")
        if level:
            text = ["", "#" * min(level, 6) + " " + " ".join(text.split())]
        elif listed or number is not None and _get(_child(number, "numId"), "val") != "0":
            deeper = re.fullmatch(r"list \D*(\d)", name)   # "list bullet 2"
            depth = _get(_child(number, "ilvl"), "val") or (str(int(deeper[1]) - 1) if deeper else "0")
            text = ["  " * int(depth) + "- " + text]
        else:
            text = [text]
        return text + apart

    def _runs(self, el, words, apart):
        """words: the text itself. apart: lines for what stands beside it, such as a text box."""
        for e in el:
            tag = _tag(e)
            if tag == "t":
                words.append(e.text or "")
            elif tag in ("tab", "br", "cr", "noBreakHyphen"):
                words.append({"tab": "\t", "noBreakHyphen": "-"}.get(tag, "\n"))
            elif tag == "footnoteReference":
                words.append(f" [footnote {_get(e, 'id')}]")
            elif tag == "txbxContent":
                apart += self.block(e)
            elif tag in ("drawing", "pict", "object"):
                if any(_tag(x) in ("blip", "imagedata") for x in e.iter()):
                    self.pictures += 1
                    apart.append(_picture(next(iter(_all(e, "docPr")), None)))
                apart += _drawn(e, self.package, self.refers)
                self._runs(e, words, apart)
            elif tag not in self.SKIP:
                self._runs(e, words, apart)

    def table(self, tbl):
        rows = []
        for tr in _within(tbl, "tr", self.SKIP):
            if _child(tr, "trPr", "del") is not None:
                continue
            cells = [[ln for ln in self.block(tc) if ln.strip()] for tc in _within(tr, "tc", self.SKIP)]
            rows.append(cells)
        if all(len(cells) <= 1 for cells in rows):   # only there for the layout
            return [ln for cells in rows for cell in cells for ln in cell]
        return [_row([" ; ".join(cell) for cell in cells]) for cells in rows]


def _within(el, name, skip):
    """The nearest elements with this name, not the ones inside those."""
    for e in el:
        if _tag(e) == name:
            yield e
        elif _tag(e) not in skip:
            yield from _within(e, name, skip)


# ---------------------------------------------------------------- PowerPoint

NOT_CONTENT = {"sldNum", "dt", "ftr", "hdr", "sldImg"}


def _slides(package):
    main = package.main("ppt/presentation.xml")
    refers, lines, count, pictures = package.refers(main), [], 0, 0
    for entry in _all(package.xml(main), "sldId"):
        part = refers.get(next((v for k, v in entry.attrib.items() if k.startswith("{")), None))   # (it has a plain id too)
        if part is None:
            continue
        count += 1
        slide, its = package.xml(part[1]), package.refers(part[1])
        title, body, n = _shapes(_child(slide, "cSld", "spTree"), package, its)
        pictures += n
        lines += ["", f"# Slide {count}{': ' + title if title else ''}" + (" (hidden)" if slide.get("show") == "0" else ""), *body]
        for kind, notes in its.values():
            if kind == "notesSlide":
                said = _shapes(_child(package.xml(notes), "cSld", "spTree"), package, {})[1]
                if any(ln.strip() for ln in said):
                    lines += ["Speaker notes:", *said]
    return FileText("\n".join(lines), f"{count} slide{'' if count == 1 else 's'}", pictures)


def _shapes(tree, package, refers):
    """(the title, the lines of the rest, how many pictures there are)"""
    title, lines, pictures = "", [], 0
    for e in tree if tree is not None else ():
        tag = _tag(e)
        if tag == "sp":
            place = next(iter(_all(_child(e, "nvSpPr"), "ph")), None)
            kind = None if place is None else place.get("type", "obj")
            if kind in NOT_CONTENT:
                continue
            if kind in ("title", "ctrTitle") and not title:
                title = _words(_child(e, "txBody"))
                continue
            for p in _all(_child(e, "txBody"), "p"):
                if text := "".join((t.text or "") if _tag(t) == "t" else " " for t in p.iter() if _tag(t) in ("t", "br", "tab")).strip():
                    level = _get(_child(p, "pPr"), "lvl") or "0"
                    lines.append(("  " * int(level) + "- " if kind in ("obj", "body") else "") + text)
        elif tag == "pic":
            pictures += 1
            lines.append(_picture(_child(e, "nvPicPr", "cNvPr")))
        elif tag == "graphicFrame":
            lines += [_row([_words(tc) for tc in tr if _tag(tc) == "tc"]) for tr in _all(e, "tr")]
            lines += _drawn(e, package, refers)
        elif tag in ("grpSp", "AlternateContent", "Choice"):   # (not Fallback: the same thing once more)
            its_title, more, n = _shapes(e, package, refers)
            title, pictures = title or its_title, pictures + n
            lines += more
    return title, lines, pictures


# ================================================================ PDF

UNREAD = "[This page is a picture, so its text can't be read.]"


def _pdf(path):
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise Unreadable("Reading PDF files needs a package that isn't installed yet. In a terminal, run: python -m pip install pypdfium2  "
                         "Then attach the file again.") from None
    try:
        pdf = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as e:
        if "password" in str(e).lower():
            raise Unreadable(f"{path.name} needs a password to open. Save a copy without one, and attach that.") from e
        raise Unreadable(f"{path.name} seems to be damaged: I can't find the text in it.") from e
    try:
        pages, scans = [], []
        for number, page in enumerate(pdf, 1):
            words = page.get_textpage()
            # (at the end of a line, \ufffe is the hyphen of a word that goes on on the next one)
            text = re.sub("\ufffe\\s*", "", words.get_text_bounded().replace("\r\n", "\n")).strip()
            if len(text) < 20 and any(True for _ in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE])):
                scans.append(number)
                text = f"{text}\n{UNREAD}".strip()
            pages.append(f"[Page {number}]\n{text}")
            words.close()
            page.close()
        size = f"{len(pages)} page{'' if len(pages) == 1 else 's'}"
        if len(scans) < len(pages) or not pages:
            missing = (f"{len(scans)} of its {len(pages)} pages {'are' if len(scans) > 1 else 'is'} only a picture (page {_listed(scans)}), "
                       "so what's on {'them' if len(scans) > 1 else 'it'} is missing. To ask about one, capture it from the screen." if scans else "")
            empty = all(t.partition("\n")[2].strip() in ("", UNREAD) for t in pages)
            return FileText("" if empty else "\n\n".join(pages), size, missing=missing)
        if len(pages) > SCANNED_PAGES:
            raise Unreadable(f"{path.name} is a scan: its {len(pages)} pages are pictures without text. Up to {SCANNED_PAGES} pages can be "
                             "looked at as pictures, so attach a shorter PDF, or capture the page you want to ask about.")
        pictures = []
        for page in pdf:
            pictures.append(page.render(scale=1600 / max(page.get_size())).to_pil().convert("RGB"))
            page.close()
        return FileText("", size, pictures=pictures)
    finally:
        pdf.close()


def _listed(numbers):
    shown = ", ".join(map(str, numbers[:6]))
    return shown + ("\u2026" if len(numbers) > 6 else "")
