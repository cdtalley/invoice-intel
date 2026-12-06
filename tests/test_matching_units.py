from __future__ import annotations

from invoice_intel import MatchConfig, parse_document, three_way_match
from invoice_intel.duplicates import DuplicateConfig, find_duplicates, normalize_number


def _doc(file: str, text: str):
    return parse_document(file, [text])


PO = _doc(
    "po.pdf",
    "PURCHASE ORDER\nPO Number: PO-1\nOrder Date: 2026-01-01\nSupplier: Acme Test Co.\n"
    "SKU Description Qty Unit Price Amount\nABC-1001 Widget 10 $10.00 $100.00",
)
GR = _doc(
    "gr.pdf",
    "GOODS RECEIPT\nReceipt No: GR-1\nPO Number: PO-1\nDate Received: 2026-01-05\n"
    "Supplier: Acme Test Co.\nSKU Description Qty Received\nABC-1001 Widget 8",
)


def _invoice(number: str, qty: int, price: str, day: int = 10, po: str = "PO-1"):
    return _doc(
        f"inv_{number}.pdf",
        f"INVOICE\nInvoice No: {number}\nInvoice Date: 2026-01-{day:02d}\nPO Number: {po}\n"
        f"Supplier: Acme Test Co.\nSKU Description Qty Unit Price Amount\n"
        f"ABC-1001 Widget {qty} ${price} $0.00\nTotal Due $0.00",
    )


def test_clean_invoice_matches():
    assert three_way_match([PO, GR, _invoice("A1", 8, "10.00")]) == []


def test_price_within_tolerance_passes_and_above_fails():
    assert three_way_match([PO, GR, _invoice("A1", 8, "10.19")]) == []
    (flag,) = three_way_match([PO, GR, _invoice("A1", 8, "10.30")])
    assert flag.type == "price_overbilling"
    assert round(flag.dollars, 2) == 2.40


def test_quantity_above_received_is_flagged_with_receipt_citation():
    (flag,) = three_way_match([PO, GR, _invoice("A1", 10, "10.00")])
    assert flag.type == "qty_mismatch" and flag.dollars == 20.0
    assert {c.role for c in flag.citations} == {"invoice line", "PO line", "receipt line"}


def test_quantity_tolerance_is_configurable():
    flags = three_way_match([PO, GR, _invoice("A1", 9, "10.00")], MatchConfig(qty_tolerance=1))
    assert flags == []


def test_cumulative_billing_across_two_invoices_is_caught():
    first, second = _invoice("A1", 8, "10.00", day=10), _invoice("A2", 3, "10.00", day=12)
    (flag,) = three_way_match([PO, GR, first, second])
    assert flag.invoice == second.file and flag.dollars == 30.0


def test_missing_and_unknown_po():
    unknown = three_way_match([PO, GR, _invoice("A1", 8, "10.00", po="PO-9")])
    blank = three_way_match([PO, GR, _invoice("A2", 8, "10.00", po="N/A")])
    assert [f.type for f in unknown + blank] == ["missing_po", "missing_po"]
    assert "PO-9" in unknown[0].detail and blank[0].citations


def test_unordered_item_is_flagged():
    other = _doc(
        "inv.pdf",
        "INVOICE\nInvoice No: Z\nInvoice Date: 2026-01-10\nPO Number: PO-1\n"
        "Supplier: Acme Test Co.\n"
        "SKU Description Qty Unit Price Amount\nXYZ-9999 Gadget 1 $5.00 $5.00\nTotal Due $5.00",
    )
    (flag,) = three_way_match([PO, GR, other])
    assert flag.type == "unordered_item"


def _dup_invoice(number: str, day: int, total: str = "100.00"):
    return _doc(
        f"{number}.pdf",
        f"INVOICE\nInvoice No: {number}\nInvoice Date: 2026-01-{day:02d}\nPO Number: PO-1\n"
        f"Supplier: Acme Test Co.\nSKU Description Qty Unit Price Amount\n"
        f"ABC-1001 Widget 10 $10.00 $100.00\nTotal Due ${total}",
    )


def test_duplicate_with_altered_number_is_flagged_once_and_cites_both():
    a, b = _dup_invoice("INV-10042", 10), _dup_invoice("INV10042-A", 14)
    (flag,) = find_duplicates([a, b])
    assert flag.invoice == b.file and flag.related == [a.file]
    assert {c.document for c in flag.citations} == {a.file, b.file}


def test_sequential_numbers_with_different_totals_are_not_duplicates():
    a, b = _dup_invoice("INV-10042", 10), _dup_invoice("INV-10043", 11, total="250.00")
    assert find_duplicates([a, b]) == []


def test_same_total_a_month_apart_is_not_a_duplicate():
    a, b = _dup_invoice("INV-10042", 1), _dup_invoice("INV-10043", 31)
    assert find_duplicates([a, b], DuplicateConfig(max_date_gap_days=21)) == []


def test_normalize_number():
    assert normalize_number("inv-10042/a") == "INV10042A"
