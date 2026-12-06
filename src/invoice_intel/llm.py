"""Optional LLM extractor (OpenAI-compatible or Ollama), grounded against the page text.

The model only proposes values. A value is kept only if it can be located in the document text,
and the span it is located at becomes the citation. A hallucinated invoice number or total
therefore never reaches the match engine: it is dropped and listed in `ExtractedDoc.ungrounded`.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .models import UNKNOWN, ExtractedDoc, Field, LineItem, Span
from .parser import SKU_RE, iter_lines, parse_date

PostFn = Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]]

SCHEMA_PROMPT = """You extract data from one accounts-payable document. Reply with JSON only:
{"doc_type": "invoice" | "purchase_order" | "goods_receipt",
 "number": string, "po_number": string | null, "vendor": string,
 "date": "YYYY-MM-DD", "total": number | null,
 "lines": [{"sku": string, "description": string, "qty": number,
            "unit_price": number | null, "amount": number | null}]}
Copy values exactly as printed. For a purchase order, "number" is the PO number.
Use null when a value is not printed. Do not infer or calculate anything."""


@dataclass(frozen=True)
class LLMConfig:
    provider: str = "openai"  # "openai" (any OpenAI-compatible server) or "ollama"
    base_url: str = "http://localhost:11434/v1"
    model: str = "llama3.1"
    api_key: str | None = None
    timeout: float = 60.0

    @classmethod
    def from_env(cls) -> LLMConfig:
        provider = os.environ.get("INVOICE_INTEL_LLM_PROVIDER", "openai")
        default_url = (
            "http://localhost:11434" if provider == "ollama" else "https://api.openai.com/v1"
        )
        return cls(
            provider=provider,
            base_url=os.environ.get("INVOICE_INTEL_LLM_BASE_URL", default_url),
            model=os.environ.get("INVOICE_INTEL_LLM_MODEL", "llama3.1"),
            api_key=os.environ.get("INVOICE_INTEL_LLM_API_KEY"),
        )


def _http_post(url: str, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())


class LLMExtractor:
    """Extract fields with a chat model, then ground every value in the page text."""

    def __init__(self, config: LLMConfig | None = None, post: PostFn | None = None) -> None:
        self.config = config or LLMConfig.from_env()
        self._post = post or _http_post

    def _complete(self, text: str) -> dict[str, Any]:
        cfg = self.config
        messages = [
            {"role": "system", "content": SCHEMA_PROMPT},
            {"role": "user", "content": text},
        ]
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        base = cfg.base_url.rstrip("/")
        if cfg.provider == "ollama":
            payload = {
                "model": cfg.model,
                "messages": messages,
                "stream": False,
                "format": "json",
                "options": {"temperature": 0},
            }
            reply = self._post(f"{base}/api/chat", headers, payload)
            content = reply["message"]["content"]
        else:
            payload = {
                "model": cfg.model,
                "messages": messages,
                "temperature": 0,
                "response_format": {"type": "json_object"},
            }
            reply = self._post(f"{base}/chat/completions", headers, payload)
            content = reply["choices"][0]["message"]["content"]
        return json.loads(content)

    def extract(self, file: str, pages: list[str]) -> ExtractedDoc:
        proposal = self._complete(
            "\n\n".join(f"--- page {i} ---\n{t}" for i, t in enumerate(pages, 1))
        )
        doc_type = str(proposal.get("doc_type") or UNKNOWN)
        doc = ExtractedDoc(file=file, doc_type=doc_type, pages=pages)
        lines = list(iter_lines(pages))
        for name in ("number", "po_number", "vendor", "date", "total"):
            value = proposal.get(name)
            if value in (None, ""):
                continue
            span = _ground_field(name, value, lines)
            if span is None:
                doc.ungrounded.append(f"{name}={value!r}")
                continue
            doc.fields[name] = Field(value, span)
        used: set[int] = set()
        for raw in proposal.get("lines") or []:
            item = _ground_line(raw, lines, used)
            if item is None:
                doc.ungrounded.append(f"line={raw!r}")
            else:
                doc.lines.append(item)
        return doc


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _money_tokens(line: str) -> list[float]:
    return [float(t.replace(",", "")) for t in re.findall(r"(?<![\w.])\d[\d,]*\.\d{2}\b", line)]


def _ground_field(name: str, value: Any, lines: list[tuple[Span, str]]) -> Span | None:
    for span, line in lines:
        if name == "total":
            try:
                target = round(float(value), 2)
            except (TypeError, ValueError):
                return None
            if line.lower().startswith(("total", "grand", "amount due")) and target in [
                round(v, 2) for v in _money_tokens(line)
            ]:
                return span
        elif name == "date":
            if parse_date(line) == str(value):
                return span
        elif _squash(str(value)) and _squash(str(value)) in _squash(line):
            return span
    return None


def _ground_line(raw: Any, lines: list[tuple[Span, str]], used: set[int]) -> LineItem | None:
    if not isinstance(raw, dict) or not raw.get("sku"):
        return None
    sku = str(raw["sku"]).upper()
    if not re.fullmatch(SKU_RE, sku):
        return None
    for index, (span, line) in enumerate(lines):
        if index in used or sku not in line.upper():
            continue
        try:
            qty = float(raw["qty"])
        except (KeyError, TypeError, ValueError):
            return None
        used.add(index)
        price = _optional_float(raw.get("unit_price"))
        amount = _optional_float(raw.get("amount"))
        return LineItem(sku, str(raw.get("description") or ""), qty, price, amount, span)
    return None


def _optional_float(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None
