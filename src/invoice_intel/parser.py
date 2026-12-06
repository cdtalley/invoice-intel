"""Deterministic field parser: label matching plus header-driven line-item columns.

It runs offline and is the default extractor. Every value it returns carries the span of the
text line it was read from.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime

from .models import (
    GOODS_RECEIPT,
    INVOICE,
    PURCHASE_ORDER,
    UNKNOWN,
    ExtractedDoc,
    Field,
    LineItem,
    Span,
)

SKU_RE = r"[A-Z]{2,5}-\d{3,5}"
_TOK = r"\$?[\d,]*\.?\d+"

_TITLES = {
    "INVOICE": INVOICE,
    "TAX INVOICE": INVOICE,
    "PURCHASE ORDER": PURCHASE_ORDER,
    "GOODS RECEIPT": GOODS_RECEIPT,
    "GOODS RECEIPT NOTE": GOODS_RECEIPT,
}

_LABELS = {
    "invoice no": "number",
    "invoice number": "number",
    "invoice #": "number",
    "bill no": "number",
    "receipt no": "number",
    "po number": "po_number",
    "ref po": "po_number",
    "customer po": "po_number",
    "your ref": "po_number",
    "invoice date": "date",
    "date": "date",
    "dated": "date",
    "order date": "date",
    "date received": "date",
    "vendor": "vendor",
    "supplier": "vendor",
    "from": "vendor",
    "remit to": "vendor",
}

_BLANK = {"", "n/a", "na", "none", "-", "—", "tbd", "pending"}
_DATE_PATTERNS = (
    (re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"), "%Y-%m-%d"),
    (re.compile(r"\b(\d{1,2} [A-Z][a-z]{2} \d{4})\b"), "%d %b %Y"),
    (re.compile(r"\b(\d{2}/\d{2}/\d{4})\b"), "%m/%d/%Y"),
)
_TOTAL_RE = re.compile(
    r"^(?:Grand Total|Total Due|Total Payable|Amount Due|Total)\s*:?\s*"
    r"(?:USD\s*)?\$?(?P<v>[\d,]+\.\d{2})$"
)
_FREE_LINE_RE = re.compile(
    rf"^(?P<qty>\d+(?:\.\d+)?)\s*x\s+(?P<sku>{SKU_RE})\s+(?P<desc>.+?)\s+@\s+"
    r"\$?(?P<price>[\d,]+\.\d{2})\s+=\s+\$?(?P<amount>[\d,]+\.\d{2})$"
)
_ROLE_RE = re.compile(r"unit price|qty received|quantity|qty|rate|amount|total|price", re.I)
_ROLE_MAP = {
    "unit price": "price",
    "price": "price",
    "rate": "price",
    "qty received": "qty",
    "quantity": "qty",
    "qty": "qty",
    "amount": "amount",
    "total": "amount",
}
_DEFAULT_ROLES = {1: ["qty"], 2: ["qty", "price"], 3: ["qty", "price", "amount"]}


def money(token: str) -> float:
    return float(token.replace("$", "").replace(",", ""))


def parse_date(text: str) -> str | None:
    """Find the first date in `text` in any supported layout and return it as YYYY-MM-DD."""
    for pattern, fmt in _DATE_PATTERNS:
        m = pattern.search(text)
        if m:
            try:
                return datetime.strptime(m.group(1), fmt).date().isoformat()
            except ValueError:
                continue
    return None


def iter_lines(pages: list[str]) -> Iterator[tuple[Span, str]]:
    for page_no, text in enumerate(pages, start=1):
        offset = 0
        for line in text.split("\n"):
            stripped = line.strip()
            if stripped:
                start = offset + (len(line) - len(line.lstrip()))
                yield Span(page_no, start, start + len(stripped), stripped), stripped
            offset += len(line) + 1


def classify(pages: list[str]) -> str:
    """The document type is the first standalone line that is an exact title."""
    for _, line in list(iter_lines(pages))[:8]:
        kind = _TITLES.get(line.upper())
        if kind:
            return kind
    return UNKNOWN


def _normalize_label(label: str) -> str:
    return re.sub(r"\s+", " ", label.lower().replace(".", "")).strip()


def _roles_from_header(line: str) -> list[str] | None:
    if not re.search(r"\b(sku|item)\b", line, re.I):
        return None
    roles = [_ROLE_MAP[m.group(0).lower()] for m in _ROLE_RE.finditer(line)]
    return roles if "qty" in roles else None


def _table_regex(n_numbers: int) -> re.Pattern[str]:
    numbers = "".join(rf"\s+(?P<t{i}>{_TOK})" for i in range(n_numbers))
    return re.compile(rf"^(?P<sku>{SKU_RE})\s+(?P<desc>.+?){numbers}$")


def _parse_line_item(line: str, span: Span, roles: list[str] | None) -> LineItem | None:
    free = _FREE_LINE_RE.match(line)
    if free:
        return LineItem(
            free["sku"],
            free["desc"],
            float(free["qty"]),
            money(free["price"]),
            money(free["amount"]),
            span,
        )
    tokens_at_end = 0
    for tok in reversed(line.split()):
        if re.fullmatch(_TOK, tok):
            tokens_at_end += 1
        else:
            break
    for n in (len(roles) if roles else 3, 3, 2, 1):
        if n > tokens_at_end:
            continue
        m = _table_regex(n).match(line)
        if m:
            use = roles if roles and len(roles) == n else _DEFAULT_ROLES[n]
            values = {role: money(m[f"t{i}"]) for i, role in enumerate(use)}
            return LineItem(
                m["sku"],
                m["desc"],
                values["qty"],
                values.get("price"),
                values.get("amount"),
                span,
            )
    return None


def parse_document(file: str, pages: list[str]) -> ExtractedDoc:
    """Extract header fields, totals and line items from the text of one document."""
    doc_type = classify(pages)
    doc = ExtractedDoc(file=file, doc_type=doc_type, pages=pages)
    roles: list[str] | None = None
    first_line: tuple[Span, str] | None = None
    for span, line in iter_lines(pages):
        if first_line is None:
            first_line = (span, line)
        label_match = re.match(r"^(?P<label>[A-Za-z #.]+?)\s*:\s*(?P<val>.*)$", line)
        if label_match:
            name = _LABELS.get(_normalize_label(label_match["label"]))
            if name:
                _store_field(doc, name, label_match["val"].strip(), span)
                continue
        header_roles = _roles_from_header(line)
        if header_roles:
            roles = header_roles
            continue
        total = _TOTAL_RE.match(line)
        if total:
            doc.fields["total"] = Field(money(total["v"]), span)
            continue
        item = _parse_line_item(line, span, roles)
        if item:
            doc.lines.append(item)
    if "vendor" not in doc.fields:
        _vendor_from_header(doc, pages)
    if doc_type == PURCHASE_ORDER and "po_number" in doc.fields:
        # On a purchase order, the "PO Number" label is the document's own number.
        doc.fields["number"] = doc.fields.pop("po_number")
    return doc


def _store_field(doc: ExtractedDoc, name: str, raw: str, span: Span) -> None:
    if name in doc.fields:
        return
    value: str | None = None if raw.lower() in _BLANK else raw
    if name == "date":
        value = parse_date(raw)
    doc.fields[name] = Field(value, span)


def _vendor_from_header(doc: ExtractedDoc, pages: list[str]) -> None:
    for span, line in iter_lines(pages):
        if line.upper() in _TITLES:
            continue
        doc.fields["vendor"] = Field(line, span)
        return
