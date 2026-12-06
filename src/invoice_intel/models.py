"""Shared data model: spans, extracted documents, citations and flags."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

INVOICE = "invoice"
PURCHASE_ORDER = "purchase_order"
GOODS_RECEIPT = "goods_receipt"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Span:
    """A character range inside the text of one PDF page (page is 1-based)."""

    page: int
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class Field:
    """One extracted scalar. `value` is None when the document prints a blank or N/A."""

    value: str | float | None
    span: Span


@dataclass(frozen=True)
class LineItem:
    sku: str
    description: str
    qty: float
    unit_price: float | None
    amount: float | None
    span: Span


@dataclass
class ExtractedDoc:
    file: str
    doc_type: str
    pages: list[str]
    fields: dict[str, Field] = field(default_factory=dict)
    lines: list[LineItem] = field(default_factory=list)
    ungrounded: list[str] = field(default_factory=list)

    def value(self, name: str) -> Any:
        f = self.fields.get(name)
        return None if f is None else f.value

    def span(self, name: str) -> Span | None:
        f = self.fields.get(name)
        return None if f is None else f.span


@dataclass(frozen=True)
class Citation:
    """Points at the exact text a flag is based on."""

    document: str
    page: int
    start: int
    end: int
    text: str
    role: str

    @classmethod
    def from_span(cls, document: str, span: Span, role: str) -> Citation:
        return cls(document, span.page, span.start, span.end, span.text, role)


@dataclass
class Flag:
    type: str
    invoice: str
    invoice_number: str | None
    vendor: str | None
    dollars: float
    detail: str
    citations: list[Citation]
    related: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def verify_citation(citation: Citation, docs: dict[str, ExtractedDoc]) -> bool:
    """True when the cited characters really are in the cited page of the cited document."""
    doc = docs.get(citation.document)
    if doc is None or not 1 <= citation.page <= len(doc.pages):
        return False
    return doc.pages[citation.page - 1][citation.start : citation.end] == citation.text
