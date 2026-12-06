"""Command line: generate a synthetic set, scan a folder of PDFs, run the evaluation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .evaluation import to_markdown, write_results
from .extract import make_extractor
from .generator import GenConfig, generate
from .pipeline import analyze_directory


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="invoice-intel", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="write synthetic PO, receipt and invoice PDFs")
    gen.add_argument("--out", required=True, type=Path)
    gen.add_argument("--seed", type=int, default=42)
    gen.add_argument("--pos", type=int, default=GenConfig.n_pos, help="number of base POs")

    scan = sub.add_parser("scan", help="flag problem invoices in a folder of PDFs")
    scan.add_argument("path", type=Path)
    scan.add_argument(
        "--extractor", choices=["deterministic", "llm", "hybrid"], default="deterministic"
    )
    scan.add_argument("--json", type=Path, dest="json_out", help="also write the report as JSON")
    scan.add_argument("--limit", type=int, help="max rows in the printed table")
    scan.add_argument("--fail-on-flags", action="store_true", help="exit 1 if anything is flagged")

    ev = sub.add_parser("eval", help="score the pipeline on the labeled synthetic set")
    ev.add_argument("--out", type=Path, default=Path("docs"))
    ev.add_argument("--seed", type=int, default=42)
    ev.add_argument(
        "--sweep",
        type=int,
        nargs="*",
        default=[],
        metavar="SEED",
        help="extra seeds for a robustness table",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "generate":
        labels = generate(args.out, GenConfig(seed=args.seed, n_pos=args.pos))
        print(f"wrote {len(labels['docs'])} PDFs and labels.json to {args.out}")
        return 0
    if args.command == "scan":
        report = analyze_directory(args.path, make_extractor(args.extractor))
        print(report.to_markdown(args.limit))
        if args.json_out:
            args.json_out.write_text(report.to_json())
        return 1 if args.fail_on_flags and report.flags else 0
    result = write_results(args.out, GenConfig(seed=args.seed), args.sweep or None)
    print(to_markdown(result, result.get("seed_sweep")))
    print(json.dumps({"written": str(args.out / "results.json")}))
    return 0
