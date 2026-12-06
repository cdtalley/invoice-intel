"""End to end: duplicates first, then three-way match on the invoices that survive."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .duplicates import DuplicateConfig, find_duplicates
from .extract import Extractor, extract_directory
from .matching import MatchConfig, three_way_match
from .models import INVOICE, ExtractedDoc, Flag, verify_citation


@dataclass
class Report:
    docs: list[ExtractedDoc]
    flags: list[Flag] = field(default_factory=list)

    @property
    def n_invoices(self) -> int:
        return sum(d.doc_type == INVOICE for d in self.docs)

    def dollars_by_type(self) -> dict[str, float]:
        totals: dict[str, float] = defaultdict(float)
        for f in self.flags:
            totals[f.type] += f.dollars
        return {k: round(v, 2) for k, v in sorted(totals.items())}

    def citations_valid(self) -> bool:
        by_file = {d.file: d for d in self.docs}
        return all(verify_citation(c, by_file) for f in self.flags for c in f.citations)

    def to_dict(self) -> dict[str, Any]:
        return {
            "documents": len(self.docs),
            "invoices": self.n_invoices,
            "flags": [f.to_dict() for f in self.flags],
            "dollars_by_type": self.dollars_by_type(),
            "dollars_flagged": round(sum(f.dollars for f in self.flags), 2),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_markdown(self, limit: int | None = None) -> str:
        shown = self.flags if limit is None else self.flags[:limit]
        out = [
            f"# Invoice review: {len(self.flags)} flags on {self.n_invoices} invoices",
            "",
            f"Dollars flagged: **${sum(f.dollars for f in self.flags):,.2f}**",
            "",
            "| Invoice | Type | Dollars | Why | Evidence |",
            "|---|---|---:|---|---|",
        ]
        for f in shown:
            evidence = "<br>".join(
                f'`{c.document}` p{c.page} [{c.start}:{c.end}] {c.role}: "{c.text}"'
                for c in f.citations
            )
            out.append(
                f"| {f.invoice_number or f.invoice} | {f.type} | {f.dollars:,.2f} | "
                f"{f.detail} | {evidence} |"
            )
        return "\n".join(out) + "\n"


def analyze(
    docs: list[ExtractedDoc],
    match: MatchConfig | None = None,
    dup: DuplicateConfig | None = None,
) -> Report:
    duplicate_flags = find_duplicates(docs, dup)
    skipped = {f.invoice for f in duplicate_flags}
    match_flags = three_way_match(docs, match, exclude=skipped)
    flags = sorted(
        duplicate_flags + match_flags,
        key=lambda f: (f.invoice, f.type, f.detail),
    )
    return Report(docs=docs, flags=flags)


def analyze_directory(
    root: str | Path,
    extractor: Extractor | None = None,
    match: MatchConfig | None = None,
    dup: DuplicateConfig | None = None,
) -> Report:
    return analyze(extract_directory(root, extractor), match, dup)
