"""Regenerate the small committed sample: PDFs, a flag report and its JSON."""

from __future__ import annotations

from pathlib import Path

from invoice_intel import GenConfig, analyze_directory, generate

HERE = Path(__file__).parent
SAMPLE = GenConfig(
    seed=11,
    n_pos=14,
    n_overbilled=2,
    n_qty_mismatch=2,
    n_duplicates=2,
    n_missing_po=2,
    n_partial=1,
    n_within_tolerance=1,
    n_recurring_pairs=1,
    n_long_docs=0,
)


def main() -> None:
    docs_dir = HERE / "sample_docs"
    generate(docs_dir, SAMPLE)
    report = analyze_directory(docs_dir)
    (HERE / "sample_report.md").write_text(report.to_markdown())
    (HERE / "sample_flags.json").write_text(report.to_json())
    print(f"{len(report.flags)} flags on {report.n_invoices} invoices")


if __name__ == "__main__":
    main()
