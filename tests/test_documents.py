"""Opening and saving documents, long texts, history and the in-app benchmark."""
import base64
import io
import json
import zipfile

import docx
import pytest

from bastion import history
from bastion.app.api import Api
from bastion.bench import pages
from bastion.documents import DocumentError, read_document, redact_docx
from bastion.engine import default_engine


def make_docx() -> bytes:
    d = docx.Document()
    d.core_properties.author = "Rahul Sharma"
    d.add_heading("Offer letter: Project Falcon", 1)
    p = d.add_paragraph("We offer you ")
    p.add_run("$145,000 base salary").bold = True
    p.add_run(" plus a $20,000 bonus. Mail hr@acmecorp.com.")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Manager"
    t.cell(0, 1).text = "Rahul Sharma"
    d.add_paragraph("The Sprint Review is on Monday.")
    d.sections[0].header.paragraphs[0].text = "Confidential: Goldman Sachs engagement"
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def make_pdf(text: str) -> bytes:
    """A minimal valid one-page PDF with a text layer (no extra libraries needed)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()


# ------------------------------------------------------------------ reading

def test_read_text_files_in_common_encodings():
    assert read_document("a.txt", "Rahul in Pune".encode("utf-8-sig")).text == "Rahul in Pune"
    assert read_document("a.csv", "Rahul,Pune".encode("utf-16")).text == "Rahul,Pune"
    assert read_document("a.log", "caf\xe9".encode("cp1252")).text == "café"


def test_read_docx_includes_tables_and_headers():
    doc = read_document("offer.docx", make_docx())
    assert doc.kind == "docx"
    for part in ("Project Falcon", "$145,000 base salary", "Rahul Sharma", "Goldman Sachs engagement"):
        assert part in doc.text


def test_read_pdf_text_layer():
    doc = read_document("r.pdf", make_pdf("Priya Venkatesh reported it"))
    assert doc.kind == "pdf" and doc.pages == 1 and "Priya Venkatesh" in doc.text


def test_scanned_pdf_without_text_is_explained():
    doc = read_document("scan.pdf", make_pdf(""))
    assert doc.text == "" and "no text layer" in doc.note


@pytest.mark.parametrize("name,data,message", [
    ("photo.png", b"\x89PNG...", "not supported"),
    ("broken.docx", b"not a zip", "damaged"),
    ("broken.pdf", b"%PDF-1.4 nonsense", "could not be read"),
    ("huge.txt", b"x" * (25 * 1024 * 1024 + 1), "larger than"),
])
def test_bad_files_get_a_plain_message(name, data, message):
    with pytest.raises(DocumentError, match=message):
        read_document(name, data)


def test_zip_bomb_docx_is_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", b"0" * (201 * 1024 * 1024))
    with pytest.raises(DocumentError, match="unusually large"):
        read_document("bomb.docx", buf.getvalue())


# ------------------------------------------------------------------ redacted Word copy

def test_redacted_docx_keeps_structure_and_formatting():
    data, found = redact_docx(make_docx(), default_engine())
    d = docx.Document(io.BytesIO(data))
    assert found >= 6
    assert d.paragraphs[0].style.name == "Heading 1" and d.paragraphs[0].text == "Offer letter: [COMPANY_INFO]"
    runs = [(r.text, bool(r.bold)) for r in d.paragraphs[1].runs]
    assert ("[SENSITIVE_INFO] base salary", True) in runs          # bold survived
    assert d.tables[0].cell(0, 1).text == "[NAME]"
    assert d.sections[0].header.paragraphs[0].text == "Confidential: [CLIENT_NAME] engagement"
    assert d.paragraphs[-1].text == "The Sprint Review is on Monday."  # untouched
    assert d.core_properties.author == ""                             # metadata cleared
    with zipfile.ZipFile(io.BytesIO(data)) as zf:  # every part of the file, unpacked
        whole = "".join(zf.read(n).decode("utf-8", "replace") for n in zf.namelist())
    for secret in ("Rahul Sharma", "145,000", "hr@acmecorp.com", "Goldman Sachs", "Project Falcon"):
        assert secret not in whole, secret


# ------------------------------------------------------------------ long texts

def test_long_text_in_chunks_matches_short_runs():
    eng = default_engine()
    para = "Rahul Sharma met Priya at 450 Lexington Ave, New York.\n"
    text = para * 800  # ~45,000 characters: several chunks
    r = eng.run_long(text, chunk_chars=5000)
    assert r.text == eng.run(para).text * 800
    assert all(text[s.start:s.end] in ("Rahul Sharma", "Priya", "450 Lexington Ave, New York") for s in r.spans)


# ------------------------------------------------------------------ history

def test_history_keeps_only_redacted_text(tmp_path, monkeypatch):
    monkeypatch.setenv("BASTION_HOME", str(tmp_path))
    history.add("[NAME] met [NAME]", action="copied", source="typed", words=3, found=2,
                counts={"NAME": 2}, elapsed_ms=1.2)
    raw = history.history_path().read_text()
    assert "[NAME] met [NAME]" in raw and set(json.loads(raw)) >= {"time", "action", "source", "redacted"}
    assert history.entries()[0]["found"] == 2


def test_history_limit_off_switch_and_clear(tmp_path, monkeypatch):
    monkeypatch.setenv("BASTION_HOME", str(tmp_path))
    for i in range(history.MAX_ENTRIES + 5):
        history.add(f"entry {i}", action="copied", source="typed", words=2, found=0, counts={}, elapsed_ms=1)
    entries = history.entries()
    assert len(entries) == history.MAX_ENTRIES and entries[0]["redacted"] == f"entry {history.MAX_ENTRIES + 4}"
    history.set_enabled(False)
    assert history.add("x", action="copied", source="typed", words=1, found=0, counts={}, elapsed_ms=1) is None
    history.clear()
    assert history.entries() == []


# ------------------------------------------------------------------ the app's methods

@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("BASTION_HOME", str(tmp_path))
    a = Api()
    a.start_loading()
    return a


def test_open_and_save_word_file_through_the_api(api, tmp_path):
    r = api.open_file("offer.docx", base64.b64encode(make_docx()).decode())
    assert r["kind"] == "docx" and r["can_save_docx"] and "Rahul Sharma" in r["text"]
    out = api._save_to(str(tmp_path / "out.docx"), "", True)
    assert out["saved"] and docx.Document(out["path"]).tables[0].cell(0, 1).text == "[NAME]"
    txt = api._save_to(str(tmp_path / "out.txt"), "Rahul Sharma lives in Pune.", False)
    assert (tmp_path / "out.txt").read_text() == "[NAME] lives in [ADDRESS]."
    assert txt["found"] == 2
    saved = history.entries()
    assert saved and all("Rahul" not in e["redacted"] for e in saved) and saved[0]["action"] == "saved"


def test_open_file_errors_are_messages_not_crashes(api):
    assert "not supported" in api.open_file("x.exe", base64.b64encode(b"MZ").decode())["error"]
    assert api.open_file("x.txt", "not base64!!")["error"]


def test_benchmark_runs_in_the_background(api):
    import time

    api.benchmark_start(20)
    for _ in range(600):
        s = api.benchmark_status()
        if not s["running"]:
            break
        time.sleep(0.05)
    assert s["done"] == 20 and s["words"] == 20 * 500 and s["found"] > 0 and "error" not in s
    assert s["times_faster"] > 1


def test_benchmark_pages_are_varied_and_repeatable():
    a, b = pages(5), pages(5)
    assert a == b and len(set(a)) == 5 and all(len(p.split()) == 500 for p in a)
