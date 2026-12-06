"""Fuzzy duplicate-invoice detection.

Duplicates rarely repeat the invoice number exactly: a vendor re-sends INV-10042 as INV10042,
INV-10042-A or INV-10024. So the number is a similarity signal, not a key. Hard gates (same
vendor, same total, close dates) keep sequential numbers and monthly recurring bills from
matching; a weighted score then decides.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from rapidfuzz import fuzz

from .models import GOODS_RECEIPT, INVOICE, Citation, ExtractedDoc, Flag

_SUFFIXES = {"inc", "llc", "co", "corp", "ltd", "company", "incorporated"}


@dataclass(frozen=True)
class DuplicateConfig:
    vendor_min_similarity: float = 90.0
    total_tolerance_pct: float = 0.01
    max_date_gap_days: int = 21
    min_score: float = 0.6
    suppress_when_receipts_cover: bool = True
    w_number: float = 0.35
    w_lines: float = 0.25
    w_po: float = 0.20
    w_date: float = 0.20


def normalize_vendor(name: str) -> str:
    words = re.sub(r"[^a-z0-9& ]", " ", name.lower()).split()
    return " ".join(w for w in words if w not in _SUFFIXES)


def normalize_number(number: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", number.upper())


def _line_signature(doc: ExtractedDoc) -> set[tuple[str, float]]:
    return {(item.sku, item.qty) for item in doc.lines}


def _jaccard(a: set[tuple[str, float]], b: set[tuple[str, float]]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def _when(doc: ExtractedDoc) -> date | None:
    value = doc.value("date")
    return date.fromisoformat(value) if value else None


def pair_score(a: ExtractedDoc, b: ExtractedDoc, cfg: DuplicateConfig) -> float | None:
    """Score two invoices as a duplicate pair, or None if a hard gate rejects them."""
    va, vb = a.value("vendor"), b.value("vendor")
    ta, tb = a.value("total"), b.value("total")
    da, db = _when(a), _when(b)
    na, nb = a.value("number"), b.value("number")
    if None in (va, vb, ta, tb, da, db, na, nb):
        return None
    if (
        fuzz.token_sort_ratio(normalize_vendor(va), normalize_vendor(vb))
        < cfg.vendor_min_similarity
    ):
        return None
    if abs(ta - tb) > max(0.01, cfg.total_tolerance_pct * max(ta, tb)):
        return None
    gap = abs((da - db).days)
    if gap > cfg.max_date_gap_days:
        return None
    number_sim = fuzz.ratio(normalize_number(na), normalize_number(nb)) / 100
    same_po = float(
        a.value("po_number") is not None and a.value("po_number") == b.value("po_number")
    )
    return (
        cfg.w_number * number_sim
        + cfg.w_lines * _jaccard(_line_signature(a), _line_signature(b))
        + cfg.w_po * same_po
        + cfg.w_date * (1 - gap / max(cfg.max_date_gap_days, 1))
    )


def find_duplicates(docs: list[ExtractedDoc], cfg: DuplicateConfig | None = None) -> list[Flag]:
    """Flag each later invoice that looks like a re-send of an earlier one."""
    cfg = cfg or DuplicateConfig()
    invoices = sorted(
        (d for d in docs if d.doc_type == INVOICE and d.value("date")),
        key=lambda d: (d.value("date"), d.file),
    )
    flags: list[Flag] = []
    seen: set[str] = set()
    for j, copy in enumerate(invoices):
        best: tuple[float, ExtractedDoc] | None = None
        for original in invoices[:j]:
            if original.file in seen:
                continue
            score = pair_score(original, copy, cfg)
            if score is not None and score >= cfg.min_score and (best is None or score > best[0]):
                best = (score, original)
        if best is None:
            continue
        score, original = best
        if cfg.suppress_when_receipts_cover and _split_shipment(original, copy, docs):
            continue
        seen.add(copy.file)
        flags.append(_flag(original, copy, score))
    return flags


def _flag(original: ExtractedDoc, copy: ExtractedDoc, score: float) -> Flag:
    citations: list[Citation] = []
    for doc, role in ((copy, "suspected duplicate"), (original, "original")):
        for name in ("number", "total"):
            span = doc.span(name)
            if span is not None:
                citations.append(Citation.from_span(doc.file, span, f"{role} {name}"))
    return Flag(
        type="duplicate",
        invoice=copy.file,
        invoice_number=copy.value("number"),
        vendor=copy.value("vendor"),
        dollars=float(copy.value("total")),
        detail=(
            f"{copy.value('number')} looks like a re-send of {original.value('number')} "
            f"(match score {score:.2f}): same vendor, same total ${copy.value('total'):,.2f}, "
            "overlapping line items"
        ),
        citations=citations,
        related=[original.file],
    )


def _split_shipment(a: ExtractedDoc, b: ExtractedDoc, docs: list[ExtractedDoc]) -> bool:
    """True when two look-alike invoices on one PO are covered by the goods received.

    Two invoices with the same lines against one PO are a duplicate unless the PO was received
    in two shipments, in which case each invoice bills its own shipment. The receipts decide.
    """
    po = a.value("po_number")
    if po is None or po != b.value("po_number"):
        return False
    received: dict[str, float] = defaultdict(float)
    for doc in docs:
        if doc.doc_type == GOODS_RECEIPT and doc.value("po_number") == po:
            for item in doc.lines:
                received[item.sku] += item.qty
    if not received:
        return False
    billed: dict[str, float] = defaultdict(float)
    for doc in docs:
        if doc.doc_type == INVOICE and doc.value("po_number") == po:
            for item in doc.lines:
                billed[item.sku] += item.qty
    return all(billed[sku] <= received.get(sku, 0.0) for sku in billed)
