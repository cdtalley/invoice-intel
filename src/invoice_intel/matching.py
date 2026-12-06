"""Three-way match: invoice vs purchase order vs goods receipt, with tolerances.

Rules, per invoice line, in date order:
  * price      invoice unit price above the PO price by more than max(pct * PO price, abs)
  * quantity   cumulative billed quantity for the PO line above the cumulative received quantity
  * missing PO invoice cites no PO, or a PO that is not in the document set
  * unordered  invoice bills a SKU that is not on the PO
Cumulative quantity matters: a PO can legitimately be received and invoiced in two shipments.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .models import (
    GOODS_RECEIPT,
    INVOICE,
    PURCHASE_ORDER,
    Citation,
    ExtractedDoc,
    Flag,
    LineItem,
)


@dataclass(frozen=True)
class MatchConfig:
    price_tolerance_pct: float = 0.02
    price_tolerance_abs: float = 0.05
    qty_tolerance: float = 0.0


def _norm_po(value: object) -> str | None:
    return None if not value else str(value).replace(" ", "").upper()


def _line_citation(doc: ExtractedDoc, item: LineItem, role: str) -> Citation:
    return Citation.from_span(doc.file, item.span, role)


def three_way_match(
    docs: list[ExtractedDoc],
    cfg: MatchConfig | None = None,
    exclude: set[str] | None = None,
) -> list[Flag]:
    """Match every invoice not in `exclude` (e.g. duplicates) against its PO and receipts."""
    cfg = cfg or MatchConfig()
    exclude = exclude or set()
    pos = {_norm_po(d.value("number")): d for d in docs if d.doc_type == PURCHASE_ORDER}
    receipts: dict[str | None, list[ExtractedDoc]] = defaultdict(list)
    for d in docs:
        if d.doc_type == GOODS_RECEIPT:
            receipts[_norm_po(d.value("po_number"))].append(d)
    invoices = sorted(
        (d for d in docs if d.doc_type == INVOICE and d.file not in exclude),
        key=lambda d: (d.value("date") or "", d.file),
    )
    billed: dict[tuple[str, str], float] = defaultdict(float)
    flags: list[Flag] = []
    for inv in invoices:
        po_key = _norm_po(inv.value("po_number"))
        po = pos.get(po_key) if po_key else None
        if po is None:
            flags.append(_missing_po(inv, po_key))
            continue
        flags.extend(_match_lines(inv, po, receipts.get(po_key, []), billed, cfg))
    return flags


def _missing_po(inv: ExtractedDoc, po_key: str | None) -> Flag:
    span = inv.span("po_number") or inv.span("number")
    citations = [Citation.from_span(inv.file, span, "PO reference")] if span else []
    why = (
        f"invoice cites {po_key}, which is not in the PO set"
        if po_key
        else "invoice has no PO number"
    )
    return Flag(
        type="missing_po",
        invoice=inv.file,
        invoice_number=inv.value("number"),
        vendor=inv.value("vendor"),
        dollars=float(inv.value("total") or 0.0),
        detail=f"no purchase order to match: {why}",
        citations=citations,
    )


def _match_lines(
    inv: ExtractedDoc,
    po: ExtractedDoc,
    po_receipts: list[ExtractedDoc],
    billed: dict[tuple[str, str], float],
    cfg: MatchConfig,
) -> list[Flag]:
    po_lines = {item.sku: item for item in po.lines}
    received: dict[str, float] = defaultdict(float)
    receipt_line: dict[str, tuple[ExtractedDoc, LineItem]] = {}
    for receipt in po_receipts:
        for item in receipt.lines:
            received[item.sku] += item.qty
            receipt_line[item.sku] = (receipt, item)
    flags: list[Flag] = []
    po_key = _norm_po(po.value("number")) or po.file
    for item in inv.lines:
        po_item = po_lines.get(item.sku)
        if po_item is None:
            flags.append(
                _flag(
                    inv,
                    "unordered_item",
                    item.amount or 0.0,
                    f"{item.sku} is billed but is not on {po.value('number')}",
                    [_line_citation(inv, item, "invoice line")],
                    po,
                )
            )
            continue
        flags.extend(_price_flag(inv, po, item, po_item, cfg))
        key = (po_key, item.sku)
        before = billed[key]
        billed[key] += item.qty
        excess = min(item.qty, billed[key] - received[item.sku] - cfg.qty_tolerance)
        if excess > 1e-9:
            price = item.unit_price if item.unit_price is not None else po_item.unit_price or 0.0
            citations = [
                _line_citation(inv, item, "invoice line"),
                _line_citation(po, po_item, "PO line"),
            ]
            if item.sku in receipt_line:
                receipt, r_item = receipt_line[item.sku]
                citations.append(_line_citation(receipt, r_item, "receipt line"))
                note = f"received {received[item.sku]:g}"
            else:
                note = "no goods receipt on file"
            flags.append(
                _flag(
                    inv,
                    "qty_mismatch",
                    excess * price,
                    f"{item.sku}: billed {billed[key]:g} to date on {po.value('number')} "
                    f"(this invoice {item.qty:g}, before it {before:g}), {note}; "
                    f"{excess:g} unit(s) over",
                    citations,
                    po,
                )
            )
    return flags


def _price_flag(
    inv: ExtractedDoc,
    po: ExtractedDoc,
    item: LineItem,
    po_item: LineItem,
    cfg: MatchConfig,
) -> list[Flag]:
    if item.unit_price is None or po_item.unit_price is None:
        return []
    delta = item.unit_price - po_item.unit_price
    if delta <= max(cfg.price_tolerance_pct * po_item.unit_price, cfg.price_tolerance_abs):
        return []
    return [
        _flag(
            inv,
            "price_overbilling",
            delta * item.qty,
            f"{item.sku}: billed ${item.unit_price:,.2f} vs PO ${po_item.unit_price:,.2f} "
            f"(+{delta / po_item.unit_price:.1%}) on {item.qty:g} unit(s)",
            [_line_citation(inv, item, "invoice line"), _line_citation(po, po_item, "PO line")],
            po,
        )
    ]


def _flag(
    inv: ExtractedDoc,
    kind: str,
    dollars: float,
    detail: str,
    citations: list[Citation],
    po: ExtractedDoc,
) -> Flag:
    return Flag(
        type=kind,
        invoice=inv.file,
        invoice_number=inv.value("number"),
        vendor=inv.value("vendor"),
        dollars=round(dollars, 2),
        detail=detail,
        citations=citations,
        related=[po.file],
    )
