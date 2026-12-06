Synthetic set, seed 42: 498 PDFs (184 invoices).

### Field-level extraction accuracy (deterministic parser)

| Field | Correct | Total | Accuracy |
|---|---:|---:|---:|
| `date` | 498 | 498 | 100.0% |
| `doc_type` | 498 | 498 | 100.0% |
| `line.amount` | 1813 | 1813 | 100.0% |
| `line.qty` | 2712 | 2712 | 100.0% |
| `line.sku` | 2712 | 2712 | 100.0% |
| `line.unit_price` | 1813 | 1813 | 100.0% |
| `line_count` | 498 | 498 | 100.0% |
| `number` | 498 | 498 | 100.0% |
| `po_number` | 498 | 498 | 100.0% |
| `total` | 184 | 184 | 100.0% |
| `vendor` | 498 | 498 | 100.0% |
| **all fields** | | 12222 | **100.0%** |

### Issue detection per type

| Issue | Injected | Flagged | TP | FP | FN | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|---:|
| `duplicate` | 12 | 12 | 12 | 0 | 0 | 100.0% | 100.0% |
| `missing_po` | 10 | 10 | 10 | 0 | 0 | 100.0% | 100.0% |
| `price_overbilling` | 14 | 14 | 14 | 0 | 0 | 100.0% | 100.0% |
| `qty_mismatch` | 12 | 12 | 12 | 0 | 0 | 100.0% | 100.0% |
| **overall** | | | | | | **100.0%** | **100.0%** |

### Dollars

| Injected | Flagged | Flagged on true issues | Flagged on false positives |
|---:|---:|---:|---:|
| $57,861.18 | $57,861.18 | $57,861.18 | $0.00 |

### What each design choice buys (same documents, one change at a time)

| Rule | Flagged | TP | FP | FN | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| duplicates: full pipeline | 12 | 12 | 0 | 0 | 100.0% | 100.0% |
| duplicates: exact vendor and invoice number | 0 | 0 | 0 | 12 | n/a | 0.0% |
| duplicates: same vendor and total | 27 | 12 | 15 | 0 | 44.4% | 100.0% |
| duplicates: fuzzy without receipt check | 21 | 12 | 9 | 0 | 57.1% | 100.0% |
| price overbilling: with tolerance | 14 | 14 | 0 | 0 | 100.0% | 100.0% |
| price overbilling: zero tolerance | 24 | 14 | 10 | 0 | 58.3% | 100.0% |

### Seed sweep

| Seed | Extraction | Precision | Recall |
|---:|---:|---:|---:|
| 1 | 100.0% | 100.0% | 100.0% |
| 2 | 100.0% | 100.0% | 100.0% |
| 3 | 100.0% | 100.0% | 100.0% |
