from __future__ import annotations

import json
from collections import Counter

from invoice_intel import GenConfig, generate
from invoice_intel.pdf_text import read_pages
from tests.conftest import SMALL


def test_labels_cover_every_pdf_and_every_injected_issue(corpus):
    root, labels = corpus
    pdfs = {p.relative_to(root).as_posix() for p in root.rglob("*.pdf")}
    assert pdfs == {d["file"] for d in labels["docs"]}
    counts = Counter(i["type"] for i in labels["issues"])
    assert counts == {
        "duplicate": SMALL.n_duplicates,
        "price_overbilling": SMALL.n_overbilled,
        "qty_mismatch": SMALL.n_qty_mismatch,
        "missing_po": SMALL.n_missing_po,
    }


def test_file_names_do_not_leak_labels(corpus):
    _, labels = corpus
    flagged = {i["invoice"] for i in labels["issues"]}
    assert all("dup" not in f and "over" not in f for f in flagged)


def test_generation_is_deterministic(tmp_path):
    a = generate(tmp_path / "a", GenConfig(seed=3, n_pos=12))
    b = generate(tmp_path / "b", GenConfig(seed=3, n_pos=12))
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_long_documents_span_multiple_pages(corpus):
    root, labels = corpus
    page_counts = [
        len(read_pages(root / d["file"])) for d in labels["docs"] if len(d["lines"]) > 40
    ]
    assert page_counts and all(n >= 2 for n in page_counts)


def test_duplicates_have_altered_numbers(corpus):
    _, labels = corpus
    numbers = {d["file"]: d["fields"]["number"] for d in labels["docs"]}
    for issue in labels["issues"]:
        if issue["type"] == "duplicate":
            assert numbers[issue["invoice"]] != numbers[issue["original"]]
