# invoice-intel

**[Live demo: https://invoice-intel-five.vercel.app](https://invoice-intel-five.vercel.app)** (results from this repo's committed synthetic-data run)

[![Live demo page: top of the page, desktop](docs/demo-screenshot.png)](https://invoice-intel-five.vercel.app)

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**Three-way invoice matching and duplicate detection on PDFs, with a citation on every flag.**

Accounts-payable teams pay invoices they should not. A vendor re-sends an invoice with a slightly different number and it gets paid twice. A unit price drifts 12% above the purchase order. An invoice bills 40 units when the dock received 31. A bill arrives with no PO at all. The checks that catch this (matching the invoice to the PO and the goods receipt) are done by hand, one PDF at a time, which is slow and gets skipped under month-end pressure.

`invoice-intel` reads the PDFs, runs the match, and returns a short list of flagged invoices. Every flag carries the document, the page and the exact text span it is based on, so a reviewer verifies it in seconds instead of re-deriving it.

It builds on the citation-first approach of Drake Talley's [DocuMind](https://github.com/cdtalley/DocuMind): an answer is only worth showing if you can point at the text that supports it. In DocuMind that is a retrieved chunk. Here it is a character range on a PDF page, and the test suite checks that every citation really is in the page it names.

## In plain language

Companies sometimes pay the same supplier invoice twice, or pay more than the order said, because nobody can check every invoice against the purchase order and the delivery receipt. This project reads those PDF documents, compares all three, and lists the invoices that look wrong, with the page and exact text behind each one. On 498 synthetic documents with 48 planted problems, it flagged all 48 and flagged no correct invoice, covering $57,861.18. Because every flag points to its source text, a reviewer can confirm it in seconds before any payment goes out.

## Who it is for

| Buyer | Their version of the problem |
|---|---|
| Finance and AP teams | Duplicate payments and invoices that never matched a PO, found after the money has left. |
| Freight brokers | Carrier invoices that bill accessorials and quantities that the delivery receipt does not support. |
| Distributors | Hundreds of supplier invoices a week, each needing a PO and receiving match before payment. |

## Production context

This is an independent open-source build with no client deployment behind it. It reuses the citation-first design from [DocuMind](https://github.com/cdtalley/DocuMind). Everything in [Results](#results-synthetic-data) below comes from synthetic invoices, purchase orders and receipts.


## How it works

```mermaid
flowchart LR
    A[PO, receipt and<br/>invoice PDFs] --> B[pdfplumber<br/>page text]
    B --> C{Extractor}
    C -->|default, offline| D[Deterministic<br/>field parser]
    C -->|optional| E[LLM extractor<br/>OpenAI-compatible or Ollama]
    E --> F[Grounding check:<br/>value must appear in the text]
    D --> G[Fields + line items<br/>with page spans]
    F --> G
    G --> H[Fuzzy duplicate<br/>detector]
    H -->|re-sends removed| I[Three-way match<br/>invoice vs PO vs receipts]
    G --> I
    I --> J[Flags with citations:<br/>document, page, text span]
    H --> J
    J --> K[JSON, Markdown<br/>and review UI]
```

1. **Extract.** `pdfplumber` gives the text of each page. The default parser finds header fields by label (`Invoice No`, `Bill No.`, `Invoice Number`), reads the line-item columns from the table header so a template that puts *Rate* before *Qty* still parses, and has a second pattern for free-text line items. Each value keeps the span of the line it came from.
2. **Optional LLM extraction.** `LLMExtractor` sends the page text to an OpenAI-compatible endpoint or to Ollama and asks for JSON. A value is kept only if it can be found in the text, and the place it is found becomes its citation. A hallucinated invoice number is dropped and listed in `ungrounded`; it never reaches the match engine. `--extractor hybrid` falls back to the parser if the model is unreachable.
3. **Find duplicates.** Re-sent invoices rarely repeat the number exactly (`INV-10042` becomes `INV10042`, `INV-10042-A`, `INV-10024`), so the number is a similarity signal. Hard gates (same vendor after normalizing `Inc`/`LLC`/case, same total within 1%, dates within 21 days) feed a weighted score over number similarity, line-item overlap, same PO and date proximity.
4. **Check receipts before calling it a duplicate.** Two invoices with the same lines against one PO are also what a PO received in two shipments looks like. If the goods received cover everything billed on that PO, it is a split shipment, not a duplicate.
5. **Three-way match.** Each remaining invoice is matched to its PO and goods receipts, in date order, with cumulative billed quantity per PO line against cumulative received quantity. Tolerances are config: price tolerance is the larger of 2% and $0.05 by default, quantity tolerance is 0.

## What a flag looks like

From [`examples/sample_report.md`](examples/sample_report.md), produced by running the scanner on the PDFs in [`examples/sample_docs`](examples/sample_docs):

| Invoice | Type | Dollars | Why | Evidence |
|---|---|---:|---|---|
| 13115-LUB | qty_mismatch | 1,071.00 | LUB-1138: billed 40 to date on PO-20030 (this invoice 40, before it 0), received 31; 9 unit(s) over | `invoices/invoice_0019.pdf` p1 [170:218] invoice line: "LUB-1138 Copy paper 20lb case 119.00 40 4,760.00"<br>`purchase_orders/po_0011.pdf` p1 [167:217] PO line: "LUB-1138 Copy paper 20lb case 40 $119.00 $4,760.00"<br>`receipts/receipt_0002.pdf` p1 [144:176] receipt line: "LUB-1138 Copy paper 20lb case 31" |

Flag types: `duplicate`, `price_overbilling`, `qty_mismatch`, `missing_po`, `unordered_item` (an invoiced SKU that is not on the PO). Dollars are the money at risk: the invoice total for duplicates and missing POs, the price difference times quantity for overbilling, and the excess units times price for quantity mismatches.

## Results (synthetic data)

All documents are generated by this repository. Vendors, SKUs, prices and amounts are fictional. The run below uses seed 42: **498 PDFs: 152 purchase orders, 162 goods receipts and 184 invoices**. Everything is reproduced by `make eval` and saved to [`docs/results.json`](docs/results.json) and [`docs/results.md`](docs/results.md).

**Injected issues:** 12 duplicate invoices with altered numbers (some with a changed vendor-name format), 14 overbilled invoices (4% to 18% above PO price), 12 quantity mismatches (6 short receipts, 6 inflated invoices), 10 invoices with a missing or unknown PO.
**Hard negatives that must not be flagged:** 10 invoices with price drift inside tolerance, 10 POs received and invoiced in two shipments, 6 pairs of recurring bills with identical lines and totals 28 to 35 days apart, and 8 long invoices that span several pages.

**Field-level extraction accuracy** (deterministic parser, 12,222 field checks across header fields, totals and every line-item field): **100.0%**. Per-field counts are in [`docs/results.md`](docs/results.md).

**Issue detection:**

| Issue | Injected | Flagged | TP | FP | FN | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|---:|
| `duplicate` | 12 | 12 | 12 | 0 | 0 | 100.0% | 100.0% |
| `price_overbilling` | 14 | 14 | 14 | 0 | 0 | 100.0% | 100.0% |
| `qty_mismatch` | 12 | 12 | 12 | 0 | 0 | 100.0% | 100.0% |
| `missing_po` | 10 | 10 | 10 | 0 | 0 | 100.0% | 100.0% |
| **overall** | 48 | 48 | 48 | 0 | 0 | **100.0%** | **100.0%** |

**Dollars:** $57,861.18 injected, **$57,861.18 flagged**, all of it on true issues and $0.00 on false positives. All 12 duplicate flags point at the correct original invoice, and all 53 flags (132 citations) were verified against the page text.

**What each design choice buys.** The same 498 documents, with one rule changed at a time:

| Rule | Flagged | TP | FP | FN | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| duplicates: full pipeline | 12 | 12 | 0 | 0 | 100.0% | 100.0% |
| duplicates: exact vendor and invoice number | 0 | 0 | 0 | 12 | n/a | 0.0% |
| duplicates: same vendor and total | 27 | 12 | 15 | 0 | 44.4% | 100.0% |
| duplicates: fuzzy without receipt check | 21 | 12 | 9 | 0 | 57.1% | 100.0% |
| price overbilling: with tolerance | 14 | 14 | 0 | 0 | 100.0% | 100.0% |
| price overbilling: zero tolerance | 24 | 14 | 10 | 0 | 58.3% | 100.0% |

Seeds 1, 2 and 3 (same sizes, different random documents) also score 100% extraction, precision and recall.

### Read these numbers correctly

- **100% is a statement about synthetic data, not about your invoices.** The generator and the parser were written together. The three invoice templates differ in labels, column order, date formats and line layout, which exercises the parser, but real vendor PDFs bring layouts and noise this set does not have. Expect real extraction accuracy to be lower, which is what the LLM extractor and the grounding check are for.
- **The exact-number baseline scoring 0 of 12 is by construction.** Every injected duplicate has an altered invoice number. An ERP that blocks identical numbers already catches the easy re-sends; the fuzzy detector targets the rest. The vendor-plus-total baseline is the fairer comparison: same recall, 15 false alarms.
- **Scanned PDFs are not covered.** `pdfplumber` reads embedded text. A scan needs OCR in front of it.
- **The LLM extractor has been tested against a mocked endpoint** (request shape for both providers, grounding, hallucination rejection, fallback), **not evaluated against a live model**, so there is no accuracy number for it.

## Design tradeoffs

| Decision | Why | Cost |
|---|---|---|
| Deterministic parser is the default | Runs offline, is free, and gives the same answer twice, which an audit trail needs. | Brittle on layouts it has not seen. Each new vendor template may need a pattern. |
| LLM output must be grounded in the page text | Money decisions cannot rest on a model's recollection. An ungrounded value is dropped, not trusted. | A correct value the model reformats (a date written differently from how it prints) can be rejected. |
| Number similarity is a signal, not a key | Real re-sends alter the number. | A weighted score needs thresholds, which are config on `DuplicateConfig`. |
| Receipts decide split shipments | Without them, a PO received in halves looks like a duplicate: 9 false alarms on this set. | If no receipt is on file the check cannot suppress anything, so it errs toward flagging. |
| Cumulative quantity matching | Handles legitimate partial invoicing and catches a second invoice that tips a PO over what was received. | Order matters, so invoices are processed by date. |
| Citations are character offsets into extracted text | Verifiable by a test and by the review UI. | Offsets are tied to the extractor's text. A different PDF library would produce different offsets. |
| Tolerances are explicit config | Zero tolerance flags 10 harmless rounding differences on this set. | Someone has to choose the numbers, and they should be tuned to the vendor mix. |

## Quickstart

```bash
git clone https://github.com/cdtalley/invoice-intel.git
cd invoice-intel
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

make test    # pytest
make eval    # regenerate docs/results.json and docs/results.md (a few minutes, includes the seed sweep)
```

Generate a synthetic accounts-payable folder and scan it:

```bash
invoice-intel generate --out /tmp/ap-demo
invoice-intel scan /tmp/ap-demo --limit 10 --json /tmp/ap-flags.json
```

Scan the committed sample, or your own folder of PDFs (purchase orders, receipts and invoices together):

```bash
invoice-intel scan examples/sample_docs
invoice-intel scan path/to/pdfs --fail-on-flags   # exits 1 if anything is flagged, for a pipeline gate
```

Use an LLM extractor instead of the parser (any OpenAI-compatible server, or Ollama):

```bash
export INVOICE_INTEL_LLM_PROVIDER=ollama           # or openai
export INVOICE_INTEL_LLM_BASE_URL=http://localhost:11434
export INVOICE_INTEL_LLM_MODEL=llama3.1
invoice-intel scan path/to/pdfs --extractor hybrid # LLM first, parser as fallback
```

Review UI (a flag queue, with the cited text highlighted in the source page):

```bash
pip install -e ".[ui]"
INVOICE_INTEL_DIR=/tmp/ap-demo uvicorn invoice_intel.ui:create_app --factory
```

From Python:

```python
from invoice_intel import MatchConfig, analyze_directory

report = analyze_directory("/tmp/ap-demo", match=MatchConfig(price_tolerance_pct=0.03))
for flag in report.flags:
    print(flag.type, flag.invoice_number, flag.dollars, flag.citations[0].text)
```

## Project structure

```
invoice-intel/
├── src/invoice_intel/
│   ├── generator.py    # reportlab PDFs for POs, receipts and invoices, with injected issues
│   ├── pdf_text.py     # pdfplumber page text
│   ├── parser.py       # deterministic field and line-item parser
│   ├── llm.py          # optional LLM extractor with grounding
│   ├── extract.py      # extractor selection and folder extraction
│   ├── duplicates.py   # fuzzy duplicate detector and split-shipment check
│   ├── matching.py     # three-way match with tolerances
│   ├── pipeline.py     # analyze(): duplicates, then match; report rendering
│   ├── evaluation.py   # extraction accuracy, precision and recall, dollars, ablations
│   ├── ui.py           # FastAPI review UI
│   └── cli.py          # generate, scan, eval
├── tests/              # pytest suite
├── examples/           # sample PDFs, flag report and the script that regenerates them
├── docs/               # results.json and results.md from `make eval`
└── pyproject.toml
```

## Development

```bash
make test    # pytest
make lint    # ruff check + ruff format --check
```

Developed and tested on Python 3.13. The test suite has 39 tests: the parser on three invoice templates, generator determinism and labeling, every match rule and tolerance, duplicate gates, the LLM extractor against a mocked endpoint, citation verification against page text, the evaluation numbers on a small synthetic set, and the review UI.

## Limitations

- Text PDFs only. Scans need OCR first.
- One currency and one buyer. Tax is read as printed and not recomputed.
- Line items are matched by SKU. Invoices that carry no SKU need a description matcher.
- The match flags a difference; a person decides if it is an error. Tolerances and the duplicate threshold should be tuned on a vendor's real history before anything blocks a payment automatically.

## License

MIT. Built by [Drake Talley](https://github.com/cdtalley).
