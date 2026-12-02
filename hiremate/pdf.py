"""Extract plain text from an uploaded resume PDF.

Uploaded files are untrusted, so size and page count are capped, and every parsing
failure becomes a short, user-facing `ResumePDFError`.
"""

import io
import re

from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_PAGES = 10
MIN_TEXT_CHARS = 50
MAX_TEXT_CHARS = 20_000


class ResumePDFError(ValueError):
    """The PDF can't be used as a resume; the message is safe to show to the user."""


def extract_resume_text(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise ResumePDFError("PDF is larger than 5 MB.")
    if not data.startswith(b"%PDF-"):
        raise ResumePDFError("File is not a PDF.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ResumePDFError("PDF is password-protected. Please upload an unlocked copy.")
        if len(reader.pages) > MAX_PAGES:
            raise ResumePDFError(f"PDF has more than {MAX_PAGES} pages.")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except ResumePDFError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise ResumePDFError("Could not read this PDF. It may be damaged.") from exc

    # Normalise whitespace from PDF layout (keep line breaks, collapse runs of spaces).
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    if len(text) < MIN_TEXT_CHARS:
        raise ResumePDFError(
            "No readable text found. Scanned/image-only PDFs aren't supported; "
            "please upload a PDF exported from Word or Google Docs."
        )
    return text[:MAX_TEXT_CHARS]
