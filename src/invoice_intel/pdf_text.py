"""PDF to text with pdfplumber. Page text is the coordinate system every citation uses."""

from __future__ import annotations

from pathlib import Path

import pdfplumber


def read_pages(path: str | Path) -> list[str]:
    """Return the text of each page, in order. Offsets in citations index into these strings."""
    with pdfplumber.open(str(path)) as pdf:
        return [(page.extract_text() or "") for page in pdf.pages]
