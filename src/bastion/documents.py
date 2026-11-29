"""Reading documents and writing redacted copies: .txt/.md/.csv/.log/.json, .docx and .pdf.

Everything happens in memory on this computer. Limits protect against oversized or
malicious files (a .docx is a zip archive: its unpacked size is checked too).

Word files are redacted in place: every paragraph (body, tables, headers and footers)
is redacted and written back inside its own runs, so headings, lists, tables, styles
and even bold or italic words survive. Text without anything sensitive is not touched.
Document properties that can name people (author, last modified by, comments) are cleared. PDFs are read as text (a redacted PDF that
looks like the original needs drawing over the page, which is out of scope); scanned
PDFs without a text layer are reported as such.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from pathlib import PurePath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from bastion.engine import Engine

MAX_FILE_BYTES = 25 * 1024 * 1024           # 25 MB
MAX_UNZIPPED_BYTES = 200 * 1024 * 1024      # a .docx unpacking past this is refused (zip bomb)
TEXT_TYPES = {".txt", ".md", ".csv", ".tsv", ".log", ".json", ".xml", ".html", ".htm", ".yaml", ".yml",
              ".eml", ".rtf", ".ini", ".cfg", ".sql", ".py", ".js", ".ts", ".java", ".cs"}
SUPPORTED = sorted(TEXT_TYPES | {".docx", ".pdf"})


class DocumentError(ValueError):
    """A file that cannot be read: shown to the user as a plain message."""


@dataclass
class Document:
    name: str
    kind: str            # "text", "docx" or "pdf"
    text: str
    data: bytes          # the original bytes (kept in memory only, for a redacted .docx)
    pages: int = 0
    note: str = ""


def _suffix(name: str) -> str:
    return PurePath(name).suffix.lower()


def read_document(name: str, data: bytes) -> Document:
    if len(data) > MAX_FILE_BYTES:
        raise DocumentError(f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    suffix = _suffix(name)
    if suffix == ".docx":
        return _read_docx(name, data)
    if suffix == ".pdf":
        return _read_pdf(name, data)
    if suffix in TEXT_TYPES or not suffix:
        return Document(name, "text", _decode(data), data)
    raise DocumentError(f"{suffix} files are not supported. Supported: {', '.join(SUPPORTED)}.")


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("cp1252", errors="replace")


# ------------------------------------------------------------------------------------ Word

def _check_zip(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if sum(i.file_size for i in zf.infolist()) > MAX_UNZIPPED_BYTES:
                raise DocumentError("The Word file unpacks to an unusually large size and was not opened.")
    except zipfile.BadZipFile as exc:
        raise DocumentError("This .docx file is damaged or not a Word document.") from exc


def _paragraphs(doc: Any) -> list[Any]:
    """Every paragraph in reading order: body (with tables), then headers and footers."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    out: list[Any] = []

    def walk(container: Any) -> None:
        for block in container.iter_inner_content():
            if isinstance(block, Paragraph):
                out.append(block)
            elif isinstance(block, Table):
                for row in block.rows:
                    for cell in row.cells:
                        walk(cell)

    walk(doc)
    for section in doc.sections:
        for part in (section.header, section.footer, section.first_page_header, section.first_page_footer):
            if not part.is_linked_to_previous:
                walk(part)
    return out


def _read_docx(name: str, data: bytes) -> Document:
    _check_zip(data)
    import docx

    try:
        doc = docx.Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise DocumentError("This .docx file could not be read.") from exc
    seen: set[int] = set()
    lines = []
    for p in _paragraphs(doc):
        if id(p._p) in seen:  # merged table cells repeat the same paragraph
            continue
        seen.add(id(p._p))
        lines.append(p.text)
    return Document(name, "docx", "\n".join(lines), data)


def _redact_runs(runs: list[Any], spans: list[Any]) -> None:
    """Replace each span inside the runs, keeping every run's own formatting (bold, italic,
    colour). A tag goes into the run where its span starts; the rest of the span is removed
    from the following runs."""
    owner: list[int] = []  # run index of every character of the paragraph
    for i, run in enumerate(runs):
        owner.extend([i] * len(run.text))
    text = "".join(run.text for run in runs)
    pieces: list[list[str]] = [[] for _ in runs]
    pos = 0
    for span in sorted(spans, key=lambda s: s.start):
        for k in range(pos, span.start):
            pieces[owner[k]].append(text[k])
        pieces[owner[span.start]].append(span.label.tag)
        pos = span.end
    for k in range(pos, len(text)):
        pieces[owner[k]].append(text[k])
    for run, piece in zip(runs, pieces):
        run.text = "".join(piece)


def redact_docx(data: bytes, engine: Engine) -> tuple[bytes, int]:
    """A redacted copy of a Word file, keeping its structure. Returns (bytes, items redacted)."""
    _check_zip(data)
    import docx

    doc = docx.Document(io.BytesIO(data))
    paragraphs, seen = [], set()
    for p in _paragraphs(doc):
        if id(p._p) not in seen and p.text.strip():
            seen.add(id(p._p))
            paragraphs.append(p)
    results = engine.run_many([p.text for p in paragraphs])
    found = 0
    for p, r in zip(paragraphs, results):
        if not r.spans:
            continue
        found += len(r.spans)
        runs = p.runs
        if runs and "".join(run.text for run in runs) == p.text:
            _redact_runs(runs, r.spans)
        elif runs:  # text also inside hyperlinks or fields: keep the first run's formatting
            runs[0].text = r.text
            for run in runs[1:]:
                run.text = ""
        else:
            p.text = r.text
    out = io.BytesIO()
    doc.core_properties.author = ""          # document metadata can name people too
    doc.core_properties.last_modified_by = ""
    doc.core_properties.comments = ""
    doc.save(out)
    return out.getvalue(), found


# ------------------------------------------------------------------------------------ PDF

def _read_pdf(name: str, data: bytes) -> Document:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise DocumentError("This PDF is password-protected. Open it, save an unprotected copy, then try again.")
        pages = [page.extract_text() or "" for page in reader.pages]
    except DocumentError:
        raise
    except (PdfReadError, Exception) as exc:  # noqa: BLE001
        raise DocumentError("This PDF could not be read.") from exc
    text = "\n\n".join(p.strip() for p in pages if p.strip())
    note = ""
    if not text.strip():
        note = "This PDF has no text layer (it is probably a scanned image), so there is nothing to redact."
    return Document(name, "pdf", text, b"", pages=len(pages), note=note)
