"""Word, PowerPoint and PDF files, and texts that are too long for the context window."""
import threading
import types
import zipfile
from unittest.mock import MagicMock

import pytest

import assistant
import filetext
import longtext
from conversation import Conversation
from ollama_client import TooLong

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://mc" xmlns:wps="http://wps"'
A = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
     'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:c="http://c"')
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def rels(*items):
    return "<Relationships>" + "".join(f'<Relationship Id="{i}" Type="{REL}{kind}" Target="{to}"/>' for i, kind, to in items) + "</Relationships>"


def packed(path, parts):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return path


def word(tmp_path, body, **parts):
    styles = (f'<w:styles {W}><w:style w:styleId="Kop1"><w:name w:val="heading 1"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
              '<w:style w:styleId="Mine"><w:name w:val="My heading"/><w:basedOn w:val="Kop1"/></w:style>'
              '<w:style w:styleId="TOC1"><w:name w:val="toc 1"/></w:style></w:styles>')
    return packed(tmp_path / "a.docx", {
        "_rels/.rels": rels(("r1", "officeDocument", "word/document.xml")),
        "word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>",
        "word/_rels/document.xml.rels": rels(("r1", "styles", "styles.xml"), *((k, k, f"{k}.xml") for k in parts)),
        "word/styles.xml": styles, **{f"word/{k}.xml": v for k, v in parts.items()}})


def p(text, style="", more=""):
    return f'<w:p><w:pPr>{f"""<w:pStyle w:val="{style}"/>""" if style else ""}{more}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'


def test_a_word_file_keeps_its_structure(tmp_path):
    cell = "<w:tc>{}</w:tc>".format
    body = (p("Scope ... 3", "TOC1") + p("Scope", "Mine") + p("We move it.") +
            p("first", more='<w:numPr><w:ilvl w:val="1"/><w:numId w:val="4"/></w:numPr>') +
            f"<w:tbl><w:tr>{cell(p('Item'))}{cell(p('Cost'))}</w:tr><w:tr>{cell(p('Build'))}{cell(p('5') + p('euros'))}</w:tr></w:tbl>")
    found = filetext.read(word(tmp_path, body))
    assert found.text == "# Scope\nWe move it.\n  - first\n\n| Item | Cost |\n| Build | 5 ; euros |"
    assert not found.missing and not found.images


def test_tracked_changes_text_boxes_and_controls(tmp_path):
    body = ("<w:p><w:r><w:t>Keep </w:t></w:r><w:del><w:r><w:delText>old</w:delText></w:r></w:del><w:ins><w:r><w:t>new</w:t></w:r></w:ins></w:p>"
            f"<w:sdt><w:sdtPr/><w:sdtContent>{p('In a control')}</w:sdtContent></w:sdt>"
            f"<w:p><w:r><mc:AlternateContent><mc:Choice><w:txbxContent>{p('Boxed')}</w:txbxContent></mc:Choice>"
            f"<mc:Fallback><w:txbxContent>{p('Boxed')}</w:txbxContent></mc:Fallback></mc:AlternateContent></w:r></w:p>")
    assert filetext.read(word(tmp_path, body)).text == "Keep new\nIn a control\nBoxed"


def test_comments_and_footnotes_come_at_the_end(tmp_path):
    body = '<w:p><w:r><w:t>Agreed</w:t><w:footnoteReference w:id="2"/></w:r></w:p>'
    text = filetext.read(word(tmp_path, body, comments=f'<w:comments {W}><w:comment w:author="Mia">{p("Really?")}</w:comment></w:comments>',
                              footnotes=f'<w:footnotes {W}><w:footnote w:type="separator">{p("x")}</w:footnote>'
                                        f'<w:footnote w:id="2">{p("By phone")}</w:footnote></w:footnotes>')).text
    assert text == "Agreed [footnote 2]\n\n# Footnotes\n- 2: By phone\n\n# Comments in the document\n- Mia: Really?"


def shape(text, kind=None):
    holder = f'<p:nvPr>{f"""<p:ph type="{kind}"/>""" if kind else ""}</p:nvPr>'
    return f"<p:sp><p:nvSpPr>{holder}</p:nvSpPr><p:txBody><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>"


def slide(shapes, more=""):
    return f"<p:sld {A}{more}><p:cSld><p:spTree>{shapes}</p:spTree></p:cSld></p:sld>"


def test_slides_come_in_order_with_notes_and_charts(tmp_path):
    chart = (f'<c:chartSpace {A}><c:chart><c:ser><c:tx><c:pt idx="0"><c:v>Cost</c:v></c:pt></c:tx><c:cat><c:pt idx="0"><c:v>2026</c:v></c:pt></c:cat>'
             '<c:val><c:pt idx="0"><c:v>0.30000000000000004</c:v></c:pt></c:val></c:ser></c:chart></c:chartSpace>')
    path = packed(tmp_path / "a.pptx", {
        "_rels/.rels": rels(("r1", "officeDocument", "ppt/presentation.xml")),
        "ppt/presentation.xml": f'<p:presentation {A}><p:sldIdLst><p:sldId id="256" r:id="b"/><p:sldId id="257" r:id="a"/></p:sldIdLst></p:presentation>',
        "ppt/_rels/presentation.xml.rels": rels(("a", "slide", "slides/slide1.xml"), ("b", "slide", "/ppt/slides/slide2.xml")),
        "ppt/slides/slide1.xml": slide(shape("Second", "title") + f'<p:grpSp>{shape("In a group")}</p:grpSp>' + shape("7", "sldNum") +
                                       '<p:graphicFrame><c:chart r:id="c1"/></p:graphicFrame><p:pic><p:nvPicPr><p:cNvPr descr="logo.png"/></p:nvPicPr></p:pic>',
                                       ' show="0"'),
        "ppt/slides/_rels/slide1.xml.rels": rels(("c1", "chart", "../charts/chart1.xml")),
        "ppt/charts/chart1.xml": chart,
        "ppt/slides/slide2.xml": slide(shape("A point", "body") + shape("First", "title")),
        "ppt/slides/_rels/slide2.xml.rels": rels(("n", "notesSlide", "../notesSlides/n.xml")),
        "ppt/notesSlides/n.xml": slide(shape("Say this", "body"))})
    found = filetext.read(path)
    assert found.text == ("# Slide 1: First\n- A point\nSpeaker notes:\n- Say this\n\n"
                          "# Slide 2: Second (hidden)\nIn a group\n[Chart]\n- Cost: 2026: 0.3\n[Picture]")
    assert (found.size, found.images) == ("2 slides", 1)


def pdf(path, pages):
    """pages: the text on each one, or None for only a picture."""
    objects, kids = ["<< /Type /Catalog /Pages 2 0 R >>", "", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
                     "<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\nstream\n0\nendstream"], []
    for text in pages:
        draw = f"BT /F 12 Tf 50 700 Td ({text}) Tj ET" if text is not None else "q 500 0 0 700 0 0 cm /I Do Q"
        objects.append(f"<< /Length {len(draw)} >>\nstream\n{draw}\nendstream")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents {len(objects)} 0 R "
                       "/Resources << /Font << /F 3 0 R >> /XObject << /I 4 0 R >> >> >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(kids)}] >>"
    out, places = "%PDF-1.4\n", []
    for i, o in enumerate(objects, 1):
        places.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    table = "".join(f"{at:010} 00000 n \n" for at in places)
    path.write_bytes(f"{out}xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
                     f"startxref\n{len(out)}\n%%EOF".encode("latin-1"))
    return path


def test_pdf_pages_and_scans(tmp_path):
    pytest.importorskip("pypdfium2")
    found = filetext.read(pdf(tmp_path / "a.pdf", ["The price is five euros", None]))
    assert found.text.startswith("[Page 1]\nThe price is five euros\n\n[Page 2]\n[This page is a picture")
    assert found.size == "2 pages" and "1 of its 2 pages is only a picture (page 2)" in found.missing
    scan = filetext.read(pdf(tmp_path / "b.pdf", [None, None]))
    assert not scan.text and [max(i.size) for i in scan.pictures] == [1600, 1600]
    with pytest.raises(filetext.Unreadable, match="is a scan: its 5 pages"):
        filetext.read(pdf(tmp_path / "c.pdf", [None] * 5))


@pytest.mark.parametrize("name, data, why", [
    ("a.doc", b"x", "save it as .docx"), ("a.docx", b"\xd0\xcf\x11\xe0rest", "password or a company label"),
    ("a.docx", b"no zip", "damaged"), ("a.pptx", b"", "damaged")])
def test_why_a_file_cant_be_read(tmp_path, name, data, why):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(filetext.Unreadable, match=why):
        filetext.read(tmp_path / name)


def test_an_empty_document(tmp_path):
    with pytest.raises(filetext.Unreadable, match="no text"):
        filetext.read(word(tmp_path, "<w:p/>"))


# ---------------------------------------------------------------- too long for the window

def test_parts_break_at_headings_and_lose_nothing():
    text = "\n\n".join(f"# {i}. Part\n" + "\n".join(f"line {i}.{j} of some length" for j in range(60)) for i in range(8))
    parts = longtext.split(text, 2000)
    assert all(len(part) <= 2000 for part in parts)
    assert [ln for part in parts for ln in part.split("\n") if ln.startswith("line")] == [ln for ln in text.split("\n") if ln.startswith("line")]
    assert parts[1].startswith("# 1. Part") or parts[1].startswith("# 0. Part (continued)\nline")
    assert "".join(longtext.split("x" * 5000, 2000)) == "x" * 5000


def test_several_files_keep_their_names_in_every_part():
    text, source = longtext.joined_texts([("# A\n" + "aa " * 900, "a.docx"), ("bb " * 900, "b.docx")])
    assert source == "a.docx and b.docx"
    parts = longtext.split(text, 1500)
    assert all(p.startswith("### File: ") for p in parts)
    assert parts[1].startswith("### File: a.docx\n# A (continued)\n")
    assert all("b.docx" in p and "# A" not in p.partition("b.docx")[2] for p in parts if "bb" in p)
    assert longtext.joined_texts([("x", "a")]) == ("x", "a")


def test_notes_leave_out_parts_with_nothing_and_halve_what_doesnt_fit():
    seen, steps = [], []

    def ask(prompt, most):
        part = prompt.split(" ---\n", 1)[1].split("\n--- End of part")[0]
        if len(part) > 2500:
            raise TooLong(9, 5)
        seen.append(part)
        return "- the price is 5 (page 2)" if "price" in part else "NOTHING."
    text = "[Page 1]\n" + "word " * 500 + "\n[Page 2]\nprice " + "word " * 500
    assert longtext.take_notes(ask, text, "a.pdf", "Price?", 4000, 1000, lambda *s: steps.append(s)) == "- the price is 5 (page 2)"
    assert "".join(seen).count("word") == 1000 and steps[0] == (1, 2) and steps[-1][0] == steps[-1][1]


def test_notes_that_are_too_long_are_summed_up():
    def ask(prompt, most):
        return "- short" if "Make them shorter" in prompt else "- " + "x" * 900
    assert longtext.take_notes(ask, "word " * 1000, "a", "q", 2000, 1000) == "- short\n- short"


@pytest.fixture
def bar(home, monkeypatch):
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.web, a.goals, a.args = home, "Jarvis", None, None, types.SimpleNamespace(model="m", ask_tokens=9999, no_learn=True, stt="whisper")
    a.presence, a.speaker, a.memory, a.reminders, a.toolbox = MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
    a.memory.notes_block.return_value, a.memory.select_topics.return_value, a.reminders.pending.return_value = "", {}, []
    a.convo, a.ask_history, a.ask_cancel = Conversation(home, "m", a.presence, "Jarvis"), [], threading.Event()
    a.called, a.bar_reads, a.told_room = None, False, None
    a._checkin_gap, a._think, a._command_in_bar, a.copy_reply = lambda: 60, lambda _: False, lambda _: False, lambda _: None
    a.text_system_prompt, a._screen_result = lambda: "s", lambda *_: None
    a.asked, a.sent, a.again = [], [], True

    def answer(_model, messages, **_):
        a.sent.append(messages)
        return iter(["An answer."])
    monkeypatch.setattr(assistant, "stream_chat", answer)
    monkeypatch.setattr(assistant, "ollama_chat", lambda _m, messages, **_: a.asked.append(messages) or "- it costs 5 euros")
    monkeypatch.setattr(assistant, "ollama_json", lambda *_: {"needs": "text" if a.again else "answer"})
    monkeypatch.setattr(assistant, "context_room", lambda _: 4096)
    return a


def ask(a, question, text, first):
    a.handle_ask({"instruction": question, "context": text if first else None, "source": "Offer.docx", "files": [(text, "Offer.docx")]})
    return a.sent[-1][-1]["content"]


def test_a_text_that_fits_is_sent_whole_and_only_once(bar):
    assert "--- Text from Offer.docx ---\nShort offer" in ask(bar, "Summarize", "Short offer", True)
    assert "Short offer" not in ask(bar, "And the price?", "Short offer", False) and "Short offer" in bar.sent[-1][1]["content"]
    assert not bar.asked


def test_several_files_are_all_looked_at(bar):
    text = longtext.joined_texts([("Five euros", "a.docx"), ("Six euros", "b.pdf")])[0]
    assert "These are 2 files. Look in each" in ask(bar, "Which is cheaper?", text, True)
    assert "These are" not in ask(bar, "And now?", "Another text", True)
    long = longtext.joined_texts([("Five euros. " * 1500, "a.docx"), ("Six euros", "b.pdf")])[0]
    sent = ask(bar, "Which is cheaper?", long, True)
    assert "- it costs 5 euros" in sent and "These are 2 files" in sent


def test_a_long_text_is_read_in_parts_and_again_only_when_needed(bar):
    text = "Some words of the offer. " * 1000
    sent = ask(bar, "What does it cost?", text, True)
    parts = len(bar.asked)
    assert parts > 1 and "- it costs 5 euros" in sent and "Some words" not in sent
    bar.presence.face.bar_status.assert_any_call(f"Reading part 2 of {parts}\u2026")
    bar.again = False
    assert "notes from" not in ask(bar, "Make it shorter", text, False) and len(bar.asked) == parts
    bar.again = True
    assert "- it costs 5 euros" in ask(bar, "Who does the work?", text, False) and len(bar.asked) == 2 * parts


def test_stopping_while_it_reads(bar, monkeypatch):
    def stopped(*_, **__):
        raise assistant.Interrupted()
    monkeypatch.setattr(assistant, "ollama_chat", stopped)
    bar.handle_ask({"instruction": "What does it cost?", "context": "Some words. " * 2000, "source": "Offer.docx"})
    bar.presence.face.bar_done.assert_called_once_with(True)
    assert not bar.sent and not bar.ask_history


def test_only_the_file_that_is_missing_goes_along_again(bar):
    ask(bar, "Summarize", "Short offer", True)
    bar.handle_ask({"instruction": "Compare", "files": [("Short offer", "Offer.docx"), ("The plan", "Plan.docx")]})
    assert "--- Text from Plan.docx ---\nThe plan" in bar.sent[-1][-1]["content"] and "Short offer" not in bar.sent[-1][-1]["content"]
