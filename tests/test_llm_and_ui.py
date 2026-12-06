from __future__ import annotations

import json

import pytest

from invoice_intel import LLMConfig, LLMExtractor, make_extractor
from invoice_intel.extract import hybrid_extractor

PAGE = (
    "INVOICE\nInvoice No: INV-10042\nInvoice Date: 2026-03-04\nPO Number: PO-20017\n"
    "Supplier: Tidewater Fastener Co.\nSKU Description Qty Unit Price Amount\n"
    "FST-1042 Hex bolt 10 $5.85 $58.50\nTotal Due $58.50"
)


def _openai_reply(payload: dict):
    def post(url, headers, body):
        assert url.endswith("/chat/completions") and body["temperature"] == 0
        return {"choices": [{"message": {"content": json.dumps(payload)}}]}

    return post


GOOD = {
    "doc_type": "invoice",
    "number": "INV-10042",
    "po_number": "PO-20017",
    "vendor": "Tidewater Fastener Co.",
    "date": "2026-03-04",
    "total": 58.5,
    "lines": [
        {
            "sku": "FST-1042",
            "description": "Hex bolt",
            "qty": 10,
            "unit_price": 5.85,
            "amount": 58.5,
        }
    ],
}


def test_llm_values_are_kept_when_they_appear_in_the_text():
    doc = LLMExtractor(LLMConfig(), post=_openai_reply(GOOD)).extract("a.pdf", [PAGE])
    assert doc.value("number") == "INV-10042" and doc.value("total") == 58.5
    assert doc.ungrounded == []
    span = doc.span("number")
    assert PAGE[span.start : span.end] == "Invoice No: INV-10042"
    assert doc.lines[0].sku == "FST-1042"


def test_hallucinated_values_are_dropped_not_cited():
    wrong = {**GOOD, "number": "INV-99999", "total": 61.0, "date": "2026-04-01"}
    doc = LLMExtractor(LLMConfig(), post=_openai_reply(wrong)).extract("a.pdf", [PAGE])
    assert doc.value("number") is None and doc.value("total") is None and doc.value("date") is None
    assert len(doc.ungrounded) == 3


def test_ollama_request_shape():
    seen = {}

    def post(url, headers, body):
        seen.update(url=url, body=body)
        return {"message": {"content": json.dumps(GOOD)}}

    cfg = LLMConfig(provider="ollama", base_url="http://localhost:11434", model="llama3.1")
    LLMExtractor(cfg, post=post).extract("a.pdf", [PAGE])
    assert seen["url"] == "http://localhost:11434/api/chat"
    assert seen["body"]["format"] == "json" and seen["body"]["stream"] is False


def test_hybrid_falls_back_to_the_parser_when_the_model_is_down():
    def down(url, headers, body):
        raise OSError("connection refused")

    extractor = hybrid_extractor(LLMExtractor(LLMConfig(), post=down))
    doc = extractor("a.pdf", [PAGE])
    assert doc.value("number") == "INV-10042"


def test_unknown_extractor_mode():
    with pytest.raises(ValueError):
        make_extractor("magic")
    assert make_extractor("deterministic")


def test_review_ui(corpus):
    from fastapi.testclient import TestClient

    from invoice_intel.ui import create_app

    client = TestClient(create_app(corpus[0]))
    page = client.get("/")
    assert page.status_code == 200 and "flags" in page.text
    assert client.get("/api/report").json()["flags"]
    cite = client.get("/api/report").json()["flags"][0]["citations"][0]
    shown = client.get(
        "/doc",
        params={k: cite[k] for k in ("page", "start", "end")} | {"file": cite["document"]},
    )
    assert shown.status_code == 200 and "<mark>" in shown.text
    assert (
        client.get("/doc", params={"file": "x.pdf", "page": 1, "start": 0, "end": 1}).status_code
        == 404
    )
