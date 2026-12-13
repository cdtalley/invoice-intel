"""Build the static demo page for invoice-intel into site/.

Reads the committed output of `make eval` (docs/results.json). The example flag is the one
printed in the README from examples/sample_report.md. Standard library only.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from site_lib import (  # noqa: E402
    chart_card,
    code,
    fig_img,
    flow,
    hbar,
    page,
    section,
    stats,
    table,
    write_site,
)

ROOT = Path(__file__).resolve().parent.parent
R = json.loads((ROOT / "docs/results.json").read_text())
DET, DOL, AB, CIT = R["detection"], R["dollars"], R["ablations"], R["citations"]
PT = DET["per_type"]
usd = lambda v: f"${v:,.2f}"  # noqa: E731
pct = lambda v: "n/a" if v is None else f"{v:.1%}"  # noqa: E731
n_inj = sum(v["injected"] for v in PT.values())
n_tp = sum(v["true_positives"] for v in PT.values())
n_fp = sum(v["false_positives"] for v in PT.values())

hero = stats(
    [
        (
            f"{n_tp}/{n_inj}",
            f'injected issues found, {n_fp} false positives; {R["extraction"]["n_checks"]:,} field checks at {R["extraction"]["overall"]:.0%} extraction accuracy',
            "Synthetic set: the generator and the parser were written together.",
        ),
        (usd(DOL["flagged_on_true_issues"]), f'flagged, all on true issues; {usd(DOL["flagged_on_false_positives"])} on false positives'),
        (f'{CIT["flags_with_citation"]}/{CIT["flags"]}', f'flags carry a citation; all {CIT["citations"]} citations verified against the page text'),
        ("0 of 12", "duplicates caught by exact invoice-number matching, which is why the detector is fuzzy"),
    ]
)

arch = flow(
    nodes={
        "pdf": ("PO, receipt and invoice PDFs", "pdfplumber page text", 0, 0),
        "ext": ("Extractor", "deterministic parser, optional LLM", 1, 0),
        "ground": ("Grounding check", "value must appear in the text", 2, 0),
        "dup": ("Fuzzy duplicate detector", "receipts checked before flagging", 2, 1),
        "match": ("Three-way match", "invoice vs PO vs receipts", 1, 1),
        "flags": ("Flags with citations", "document, page, text span", 0, 1),
        "out": ("JSON, Markdown, review UI", "", 0, 2),
    },
    edges=[("pdf", "ext", None), ("ext", "ground", None), ("ground", "dup", None), ("dup", "match", None), ("match", "flags", None), ("flags", "out", None)],
    mobile_order=["pdf", "ext", "ground", "dup", "match", "flags", "out"],
)

det_tbl = table(
    ["Issue", "Injected", "Flagged", "TP", "FP", "FN", "Precision", "Recall"],
    [[f"<code>{k}</code>", v["injected"], v["flagged"], v["true_positives"], v["false_positives"], v["false_negatives"], pct(v["precision"]), pct(v["recall"])] for k, v in PT.items()]
    + [["<strong>overall</strong>", n_inj, sum(v["flagged"] for v in PT.values()), n_tp, n_fp, sum(v["false_negatives"] for v in PT.values()), f'<strong>{DET["overall_precision"]:.1%}</strong>', f'<strong>{DET["overall_recall"]:.1%}</strong>']],
    numeric=(1, 2, 3, 4, 5, 6, 7),
)
names = {
    ("duplicates", "full_pipeline"): "duplicates: full pipeline",
    ("duplicates", "exact_vendor_and_invoice_number"): "duplicates: exact vendor and invoice number",
    ("duplicates", "same_vendor_and_total"): "duplicates: same vendor and total",
    ("duplicates", "fuzzy_without_receipt_check"): "duplicates: fuzzy without receipt check",
    ("price_overbilling", "with_tolerance"): "price overbilling: with tolerance",
    ("price_overbilling", "zero_tolerance"): "price overbilling: zero tolerance",
}
ab_rows = [[names[(g, k)], v["flagged"], v["true_positives"], v["false_positives"], v["false_negatives"], pct(v["precision"]), pct(v["recall"])] for g, d in AB.items() for k, v in d.items()]
ab_tbl = table(["Rule", "Flagged", "TP", "FP", "FN", "Precision", "Recall"], ab_rows, numeric=(1, 2, 3, 4, 5, 6))
fp_svg = hbar(
    [(names[(g, k)].split(": ")[1] + " (" + g.split("_")[0] + ")", v["false_positives"], "#6d9bff" if v["false_positives"] == 0 else "#e0707a") for g, d in AB.items() for k, v in d.items() if k != "exact_vendor_and_invoice_number"],
    vmax=16, title="False positives by rule", fmt="{:.0f}", label_w=270,
)

example = table(
    ["Invoice", "Type", "Dollars", "Why"],
    [["13115-LUB", "<code>qty_mismatch</code>", "1,071.00", "LUB-1138: billed 40 to date on PO-20030 (this invoice 40, before it 0), received 31; 9 units over"]],
    numeric=(2,),
)
evidence = (
    "<pre><code>invoices/invoice_0019.pdf p1 [170:218]  invoice line: \"LUB-1138 Copy paper 20lb case 119.00 40 4,760.00\"\n"
    "purchase_orders/po_0011.pdf p1 [167:217]  PO line: \"LUB-1138 Copy paper 20lb case 40 $119.00 $4,760.00\"\n"
    "receipts/receipt_0002.pdf p1 [144:176]    receipt line: \"LUB-1138 Copy paper 20lb case 31\"</code></pre>"
)
review_ui = fig_img(
    "img/review_ui_citation.png",
    "Review UI showing invoices/invoice_0019.pdf page 1 with the cited LUB-1138 line highlighted",
    "FastAPI review UI on examples/sample_docs: open a citation and the source page text is shown with the cited span highlighted.",
)

body = ""
body += section("plain", "In plain language", "<p>Companies sometimes pay the same supplier invoice twice, or pay more than the order said, because nobody can check every invoice against the purchase order and the delivery receipt. This project reads those PDF documents, compares all three, and lists the invoices that look wrong, with the page and exact text behind each one. On 498 synthetic documents with 48 planted problems, it flagged all 48 and flagged no correct invoice, covering $57,861.18. Because every flag points to its source text, a reviewer can confirm it in seconds before any payment goes out.</p>")
body += section(
    "what",
    "What it does",
    "<p>Accounts-payable teams pay invoices they should not. A vendor re-sends an invoice with a slightly different number and it gets paid twice. A unit price drifts 12% above the purchase order. An invoice bills 40 units when the dock received 31. "
    "The checks that catch this are done by hand, one PDF at a time, and get skipped under month-end pressure.</p>"
    "<p><code>invoice-intel</code> reads the PDFs, runs the three-way match and returns a short list of flagged invoices. Every flag carries the document, the page and the exact text span it is based on, so a reviewer verifies it in seconds instead of re-deriving it. "
    "An optional LLM extractor is gated by a grounding check: a value is kept only if it can be found in the text, so a hallucinated invoice number never reaches the match engine.</p>",
)
body += section(
    "arch",
    "Architecture",
    arch
    + "<p>Two invoices with the same lines against one PO are also what a PO received in two shipments looks like, so receipts are checked before anything is called a duplicate. "
    "Price tolerance is the larger of 2% and $0.05 by default; quantity tolerance is 0.</p>"
    + "<h3>What a flag looks like</h3>"
    + example
    + evidence
    + "<h3>Review UI</h3>"
    + "<p>The architecture diagram ends in a review UI. Clicking a citation opens the page text with the cited span highlighted:</p>"
    + review_ui,
)
body += section(
    "results",
    "Results",
    hero
    + f'<p>All documents are generated by the repo; vendors, SKUs, prices and amounts are fictional. Seed {R["seed"]}: {R["documents"]} PDFs (152 purchase orders, 162 goods receipts, {R["invoices"]} invoices). '
    "Injected: 12 duplicates with altered numbers, 14 overbilled invoices, 12 quantity mismatches and 10 with a missing or unknown PO. "
    "Hard negatives that must not be flagged: price drift inside tolerance, POs received in two shipments, recurring bills with identical lines 28 to 35 days apart, and long multi-page invoices.</p>"
    + det_tbl
    + f'<p>{usd(DOL["injected"])} injected, {usd(DOL["flagged"])} flagged. All {DET["duplicates_pointing_at_correct_original"]["total"]} duplicate flags point at the correct original invoice. Seeds 1, 2 and 3 (same sizes, different random documents) also score 100% extraction, precision and recall.</p>'
    + "<h3>What each design choice buys</h3>"
    + "<p>The same documents with one rule changed at a time:</p>"
    + chart_card("False positives by rule", fp_svg, "Same recall in every row except exact matching, which finds none of the duplicates by construction.")
    + ab_tbl
    + "<h3>Read these numbers correctly</h3>"
    + '<ul class="tight">'
    "<li><strong>100% is a statement about synthetic data, not about your invoices.</strong> The generator and the parser were written together. Real vendor PDFs bring layouts and noise this set does not have, so expect real extraction accuracy to be lower; that is what the LLM extractor and the grounding check are for.</li>"
    "<li><strong>The exact-number baseline scoring 0 of 12 is by construction.</strong> Every injected duplicate has an altered number. The vendor-plus-total baseline is the fairer comparison: same recall, 15 false alarms.</li>"
    "<li><strong>Scanned PDFs are not covered.</strong> pdfplumber reads embedded text; a scan needs OCR in front of it.</li>"
    "<li><strong>The LLM extractor was tested against a mocked endpoint, not a live model,</strong> so there is no accuracy number for it.</li></ul>",
    "All documents are generated by the repo. Vendors, SKUs, prices and amounts are fictional.",
    synthetic=True,
)
body += section(
    "run",
    "Run it",
    code(
        "git clone https://github.com/cdtalley/invoice-intel.git\n"
        "cd invoice-intel\n"
        "python -m venv .venv && source .venv/bin/activate\n"
        'pip install -e ".[dev]"\n\n'
        "invoice-intel scan examples/sample_docs\n"
        "invoice-intel scan path/to/pdfs --fail-on-flags   # exits 1 if anything is flagged\n"
        "make eval    # regenerate docs/results.json (a few minutes, includes the seed sweep)"
    ),
)

html_text = page(
    repo="invoice-intel",
    title="invoice-intel: three-way invoice matching with a citation on every flag",
    tagline="Find the invoices that should not be paid, and show exactly where on the page you found them.",
    lede="Three-way matching and fuzzy duplicate detection on PDFs. Every flag cites the document, page and text span it rests on. Results are from a generated set of fictional vendors and documents.",
    sections=body,
    desc="Three-way invoice matching and duplicate detection on PDFs with page-level citations. Synthetic documents. By Drake Talley.",
    kicker="invoice-intel / live demo",
)
write_site(ROOT / "site", html_text, copy=[ROOT / "docs/img/review_ui_citation.png"])
print("wrote site/index.html", len(html_text), "bytes")
