from __future__ import annotations

from invoice_intel import parse_document
from invoice_intel.models import GOODS_RECEIPT, INVOICE, PURCHASE_ORDER
from invoice_intel.parser import classify, parse_date

TEMPLATE_A = """Tidewater Fastener Co.
INVOICE
Invoice No: INV-10042
Invoice Date: 2026-03-04
PO Number: PO-20017
Bill To: Westfield Distribution Co.
SKU Description Qty Unit Price Amount
FST-1042 Hex bolt M10 x 40mm (box of 100) 10 $5.85 $58.50
FST-1099 Pallet 48 x 40 grade B 4 $22.75 $91.00
Subtotal $149.50
Tax $10.47
Total Due $159.97"""

TEMPLATE_B = """TAX INVOICE
Vendor: Summit Hydraulic Parts Corp.
Bill No.: 11268-H
Dated: 04 Feb 2026
Ref PO: -
Item Description Rate Qty Total
HYD-1028 Steel strapping 3/4in coil 38.00 4 152.00
Total Payable USD 164.54"""

TEMPLATE_C = """INVOICE
Remit to: Redwood Janitorial Supply
Invoice Number: 7731
Date: 12/05/2026
Customer PO: PO-20999
12 x JAN-1007 Label roll 4000 @ $5.85 = $70.20
Amount Due $70.20"""


def test_template_a_fields_and_lines():
    doc = parse_document("a.pdf", [TEMPLATE_A])
    assert doc.doc_type == INVOICE
    assert doc.value("number") == "INV-10042"
    assert doc.value("po_number") == "PO-20017"
    assert doc.value("date") == "2026-03-04"
    assert doc.value("vendor") == "Tidewater Fastener Co."
    assert doc.value("total") == 159.97
    assert [(x.sku, x.qty, x.unit_price, x.amount) for x in doc.lines] == [
        ("FST-1042", 10, 5.85, 58.5),
        ("FST-1099", 4, 22.75, 91.0),
    ]


def test_template_b_reorders_columns_from_header_and_reads_blank_po():
    doc = parse_document("b.pdf", [TEMPLATE_B])
    (item,) = doc.lines
    assert (item.qty, item.unit_price, item.amount) == (4, 38.0, 152.0)
    assert doc.value("date") == "2026-02-04"
    assert doc.value("total") == 164.54
    assert "po_number" in doc.fields and doc.value("po_number") is None


def test_template_c_free_text_line_with_numbers_in_description():
    doc = parse_document("c.pdf", [TEMPLATE_C])
    (item,) = doc.lines
    assert item.description == "Label roll 4000"
    assert (item.qty, item.unit_price, item.amount) == (12, 5.85, 70.2)
    assert doc.value("date") == "2026-12-05"


def test_purchase_order_number_is_the_document_number():
    text = (
        "PURCHASE ORDER\nPO Number: PO-20534\nOrder Date: 2026-01-10\nSupplier: Keystone Co.\n"
        "SKU Description Qty Unit Price Amount\nCOR-1051 Washer 2 $245.50 $491.00"
    )
    doc = parse_document("po.pdf", [text])
    assert doc.doc_type == PURCHASE_ORDER
    assert doc.value("number") == "PO-20534"
    assert doc.value("po_number") is None


def test_receipt_single_quantity_column():
    text = (
        "GOODS RECEIPT\nReceipt No: GR-5027\nPO Number: PO-20029\nDate Received: 2026-04-11\n"
        "Supplier: Ridgeview Pallet & Crate, Inc.\nSKU Description Qty Received\n"
        "PLT-3000 Hose 1/2in x 10ft v0 1\nPLT-3001 Tape 2in 12"
    )
    doc = parse_document("gr.pdf", [text])
    assert doc.doc_type == GOODS_RECEIPT
    assert doc.value("po_number") == "PO-20029"
    assert [(x.sku, x.qty) for x in doc.lines] == [("PLT-3000", 1), ("PLT-3001", 12)]


def test_spans_index_into_page_text():
    doc = parse_document("a.pdf", [TEMPLATE_A])
    for name in ("number", "po_number", "date", "total"):
        span = doc.span(name)
        assert doc.pages[0][span.start : span.end] == span.text
    for item in doc.lines:
        assert doc.pages[0][item.span.start : item.span.end] == item.span.text


def test_classify_ignores_labels_that_mention_other_documents():
    assert classify(["INVOICE\nPurchase Order: PO-1\nInvoice No: 1"]) == INVOICE


def test_parse_date_layouts():
    assert parse_date("Dated: 04 Feb 2026") == "2026-02-04"
    assert parse_date("Date: 12/05/2026") == "2026-12-05"
    assert parse_date("2026-02-30") is None
