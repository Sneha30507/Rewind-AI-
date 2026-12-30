"""Turn an uploaded file (PDF / TXT / DOCX) into plain text.

Every failure is raised as ExtractionError with a message that is safe to show the user.
"""

import io
import re
import zipfile

ALLOWED_TYPES = {"pdf", "txt", "docx"}


class ExtractionError(Exception):
    """The file could not be turned into text (empty, corrupted, scanned, encrypted...)."""


def file_type_from_name(filename: str) -> str | None:
    if "." not in filename:
        return None
    ext = filename.rsplit(".", 1)[1].lower()
    return ext if ext in ALLOWED_TYPES else None


def clean_filename(raw: str | None) -> str:
    """Keep only the base name; drop folders and control characters; limit the length."""
    name = (raw or "").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    if len(name) > 255:
        stem, _, ext = name.rpartition(".")
        name = stem[: 250 - len(ext)] + "." + ext if ext else name[:255]
    return name


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_txt(data: bytes) -> str:
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ExtractionError("This does not look like a text file (it contains binary data).")
    # UTF-16 is only trusted when the file starts with a byte-order mark. Without one,
    # "utf-16" happily decodes almost any even-length byte string into garbage, which
    # used to mangle short Latin-1 / Windows-1252 files such as "café".
    encodings = ["utf-8-sig"]
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings.append("utf-16")
    encodings.append("cp1252")
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise ExtractionError("The text file uses an unsupported character encoding.")


def _extract_pdf(data: bytes) -> str:
    if not data.lstrip().startswith(b"%PDF"):
        raise ExtractionError("This file is not a valid PDF (it does not start with a PDF header).")
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                ok = reader.decrypt("")
            except Exception:  # noqa: BLE001 - any decryption failure means we cannot read it
                ok = 0
            if not ok:
                raise ExtractionError("This PDF is password-protected. Remove the password and upload it again.")
        pages = [(page.extract_text() or "") for page in reader.pages]
    except ExtractionError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, OSError, RecursionError) as exc:
        raise ExtractionError("This PDF is corrupted or could not be read.") from exc
    return "\n\n".join(pages)


def _extract_docx(data: bytes) -> str:
    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError

    if not data.startswith(b"PK"):
        raise ExtractionError("This file is not a valid DOCX (Word) document.")
    try:
        doc = Document(io.BytesIO(data))
    except (zipfile.BadZipFile, PackageNotFoundError, KeyError, ValueError, OSError) as exc:
        raise ExtractionError("This DOCX file is corrupted or could not be read.") from exc
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n\n".join(parts)


def extract_text(file_type: str, data: bytes) -> str:
    """Return clean text, or raise ExtractionError."""
    if file_type == "txt":
        raw = _extract_txt(data)
    elif file_type == "pdf":
        raw = _extract_pdf(data)
    elif file_type == "docx":
        raw = _extract_docx(data)
    else:
        raise ExtractionError("Unsupported file type. Upload a PDF, TXT or DOCX file.")
    text = _normalize(raw)
    if not text:
        hint = " It may be a scanned PDF (image only); OCR is not supported yet." if file_type == "pdf" else ""
        raise ExtractionError(f"No readable text was found in this file.{hint}")
    return text
