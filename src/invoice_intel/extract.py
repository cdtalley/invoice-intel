"""Extractor selection: deterministic parser by default, LLM or hybrid on request."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .llm import LLMExtractor
from .models import ExtractedDoc
from .parser import parse_document
from .pdf_text import read_pages

Extractor = Callable[[str, list[str]], ExtractedDoc]


def deterministic_extractor(file: str, pages: list[str]) -> ExtractedDoc:
    return parse_document(file, pages)


def hybrid_extractor(llm: LLMExtractor) -> Extractor:
    """Try the LLM; fall back to the deterministic parser if the call or its JSON fails."""

    def run(file: str, pages: list[str]) -> ExtractedDoc:
        try:
            return llm.extract(file, pages)
        except (OSError, ValueError, KeyError):
            return parse_document(file, pages)

    return run


def make_extractor(mode: str = "deterministic") -> Extractor:
    if mode == "deterministic":
        return deterministic_extractor
    llm = LLMExtractor()
    if mode == "llm":
        return llm.extract
    if mode == "hybrid":
        return hybrid_extractor(llm)
    raise ValueError(f"unknown extractor mode: {mode!r}")


def extract_directory(root: str | Path, extractor: Extractor | None = None) -> list[ExtractedDoc]:
    """Extract every PDF under `root`. `file` is the path relative to `root`."""
    run = extractor or deterministic_extractor
    base = Path(root)
    return [
        run(path.relative_to(base).as_posix(), read_pages(path))
        for path in sorted(base.rglob("*.pdf"))
    ]
