from __future__ import annotations

from invoice_intel import DuplicateConfig, MatchConfig, analyze, verify_citation
from invoice_intel.evaluation import detection, field_accuracy
from invoice_intel.models import Citation


def test_extraction_matches_labels_on_synthetic_set(corpus, docs):
    result = field_accuracy(corpus[1], docs)
    assert result["overall"] >= 0.99


def test_every_injected_issue_is_found_with_no_false_alarms(corpus, report):
    result = detection(corpus[1], report)
    assert result["false_negative_keys"] == []
    assert result["false_positive_keys"] == []


def test_every_flag_has_a_citation_that_matches_the_page_text(docs, report):
    by_file = {d.file: d for d in docs}
    assert report.flags
    for flag in report.flags:
        assert flag.citations, flag
        for citation in flag.citations:
            assert verify_citation(citation, by_file)
            assert citation.page >= 1


def test_citation_check_rejects_wrong_text(docs):
    by_file = {d.file: d for d in docs}
    doc = docs[0]
    good = Citation(doc.file, 1, 0, 5, doc.pages[0][:5], "x")
    bad = Citation(doc.file, 1, 0, 5, "WRONG", "x")
    assert verify_citation(good, by_file)
    assert not verify_citation(bad, by_file)
    assert not verify_citation(Citation("nope.pdf", 1, 0, 1, "a", "x"), by_file)


def test_flagged_dollars_equal_injected_dollars(corpus, report):
    injected = sum(i["dollars"] for i in corpus[1]["issues"])
    assert abs(sum(f.dollars for f in report.flags) - injected) < 0.05


def test_duplicate_flags_point_at_the_original(corpus, report):
    truth = {i["invoice"]: i["original"] for i in corpus[1]["issues"] if i["type"] == "duplicate"}
    got = {f.invoice: f.related[0] for f in report.flags if f.type == "duplicate"}
    assert got == truth


def test_zero_tolerance_flags_in_tolerance_drift(docs):
    strict = analyze(docs, match=MatchConfig(price_tolerance_pct=0.0, price_tolerance_abs=0.0))
    default = analyze(docs)
    count = lambda r: sum(f.type == "price_overbilling" for f in r.flags)  # noqa: E731
    assert count(strict) > count(default)


def test_without_receipt_check_split_shipments_look_like_duplicates(docs):
    loose = analyze(docs, dup=DuplicateConfig(suppress_when_receipts_cover=False))
    default = analyze(docs)
    count = lambda r: sum(f.type == "duplicate" for f in r.flags)  # noqa: E731
    assert count(loose) > count(default)


def test_report_serializes(report):
    payload = report.to_dict()
    assert payload["flags"] and "citations" in payload["flags"][0]
    assert "| Invoice |" in report.to_markdown(limit=3)
    assert report.citations_valid()
