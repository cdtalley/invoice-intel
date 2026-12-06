"""Small review UI: a flag queue with the cited text highlighted in the source page.

pip install -e ".[ui]"
INVOICE_INTEL_DIR=/tmp/ap-demo uvicorn invoice_intel.ui:create_app --factory
"""

from __future__ import annotations

import html
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from .pipeline import Report, analyze_directory

_PAGE = """<!doctype html><meta charset="utf-8"><title>invoice-intel review</title>
<style>body{{font:14px system-ui;margin:2rem;max-width:1100px}}table{{border-collapse:collapse;
width:100%}}td,th{{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left;
vertical-align:top}}mark{{background:#ffe066}}pre{{background:#f6f6f6;padding:1rem;
overflow:auto}}.n{{text-align:right}}</style>{body}"""


def create_app(root: str | Path | None = None) -> FastAPI:
    directory = Path(root or os.environ.get("INVOICE_INTEL_DIR", "."))
    app = FastAPI(title="invoice-intel review")
    cache: dict[str, Report] = {}

    def report() -> Report:
        if "report" not in cache:
            cache["report"] = analyze_directory(directory)
        return cache["report"]

    @app.get("/api/report")
    def api_report() -> dict:
        return report().to_dict()

    @app.get("/", response_class=HTMLResponse)
    def queue() -> str:
        rows = []
        for flag in sorted(report().flags, key=lambda f: -f.dollars):
            links = " ".join(
                f'<a href="/doc?file={html.escape(c.document)}&page={c.page}'
                f'&start={c.start}&end={c.end}">{html.escape(c.role)}</a>'
                for c in flag.citations
            )
            rows.append(
                f"<tr><td>{html.escape(flag.invoice_number or flag.invoice)}</td>"
                f"<td>{html.escape(flag.type)}</td><td class=n>{flag.dollars:,.2f}</td>"
                f"<td>{html.escape(flag.detail)}</td><td>{links}</td></tr>"
            )
        total = sum(f.dollars for f in report().flags)
        body = (
            f"<h1>{len(report().flags)} flags, ${total:,.2f} at risk</h1><table>"
            "<tr><th>Invoice<th>Type<th class=n>Dollars<th>Why<th>Evidence</tr>"
            + "".join(rows)
            + "</table>"
        )
        return _PAGE.format(body=body)

    @app.get("/doc", response_class=HTMLResponse)
    def show(file: str, page: int, start: int, end: int) -> str:
        doc = next((d for d in report().docs if d.file == file), None)
        if doc is None or not 1 <= page <= len(doc.pages):
            raise HTTPException(404, "document or page not found")
        text = doc.pages[page - 1]
        shown = (
            html.escape(text[:start])
            + "<mark>"
            + html.escape(text[start:end])
            + "</mark>"
            + html.escape(text[end:])
        )
        body = (
            f'<p><a href="/">back</a></p><h2>{html.escape(file)} page {page}</h2><pre>{shown}</pre>'
        )
        return _PAGE.format(body=body)

    return app
