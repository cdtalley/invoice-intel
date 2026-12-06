"""Score the pipeline against the labeled synthetic set.

Reports field-level extraction accuracy, issue-detection precision and recall per issue type,
and dollars flagged against dollars actually injected.
"""

from __future__ import annotations

import json
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from .duplicates import DuplicateConfig, normalize_vendor
from .extract import Extractor, extract_directory
from .generator import GenConfig, generate
from .matching import MatchConfig
from .models import ExtractedDoc
from .pipeline import Report, analyze

ISSUE_TYPES = ("duplicate", "price_overbilling", "qty_mismatch", "missing_po")


def _same(expected: Any, got: Any) -> bool:
    if isinstance(expected, float) or isinstance(got, float):
        return (
            expected is not None and got is not None and abs(float(expected) - float(got)) < 0.005
        )
    return expected == got


def field_accuracy(labels: dict[str, Any], docs: list[ExtractedDoc]) -> dict[str, Any]:
    by_file = {d.file: d for d in docs}
    hits: dict[str, int] = defaultdict(int)
    totals: dict[str, int] = defaultdict(int)

    def score(name: str, ok: bool) -> None:
        totals[name] += 1
        hits[name] += ok

    for label in labels["docs"]:
        doc = by_file.get(label["file"])
        score("doc_type", doc is not None and doc.doc_type == label["doc_type"])
        for name, expected in label["fields"].items():
            score(name, doc is not None and _same(expected, doc.value(name)))
        extracted = doc.lines if doc else []
        for i, expected_line in enumerate(label["lines"]):
            got = extracted[i] if i < len(extracted) else None
            for key, expected in expected_line.items():
                actual = None if got is None else getattr(got, key)
                score(f"line.{key}", got is not None and _same(expected, actual))
        score("line_count", len(extracted) == len(label["lines"]))
    per_field = {
        name: {"correct": hits[name], "total": totals[name], "accuracy": hits[name] / totals[name]}
        for name in sorted(totals)
    }
    all_hits, all_total = sum(hits.values()), sum(totals.values())
    return {"fields": per_field, "overall": all_hits / all_total, "n_checks": all_total}


def detection(labels: dict[str, Any], report: Report) -> dict[str, Any]:
    truth = {(i["invoice"], i["type"]): i for i in labels["issues"]}
    predicted: dict[tuple[str, str], dict[str, Any]] = {}
    for flag in report.flags:
        entry = predicted.setdefault(
            (flag.invoice, flag.type), {"dollars": 0.0, "related": flag.related}
        )
        entry["dollars"] += flag.dollars
    types = sorted({t for _, t in truth} | {t for _, t in predicted} | set(ISSUE_TYPES))
    per_type: dict[str, Any] = {}
    for kind in types:
        t_keys = {k for k in truth if k[1] == kind}
        p_keys = {k for k in predicted if k[1] == kind}
        tp = t_keys & p_keys
        injected = round(sum(truth[k]["dollars"] for k in t_keys), 2)
        flagged = round(sum(predicted[k]["dollars"] for k in p_keys), 2)
        on_true = round(sum(predicted[k]["dollars"] for k in tp), 2)
        per_type[kind] = {
            "injected": len(t_keys),
            "flagged": len(p_keys),
            "true_positives": len(tp),
            "false_positives": len(p_keys - tp),
            "false_negatives": len(t_keys - tp),
            "precision": len(tp) / len(p_keys) if p_keys else None,
            "recall": len(tp) / len(t_keys) if t_keys else None,
            "dollars_injected": injected,
            "dollars_flagged": flagged,
            "dollars_flagged_on_true_issues": on_true,
            "dollars_true_issues_by_label": round(sum(truth[k]["dollars"] for k in tp), 2),
        }
    tp_all = sum(v["true_positives"] for v in per_type.values())
    fp_all = sum(v["false_positives"] for v in per_type.values())
    fn_all = sum(v["false_negatives"] for v in per_type.values())
    dup_keys = [k for k in truth if k[1] == "duplicate" and k in predicted]
    pointing = sum(1 for k in dup_keys if truth[k]["original"] in predicted[k]["related"])
    return {
        "per_type": per_type,
        "overall_precision": tp_all / (tp_all + fp_all) if tp_all + fp_all else None,
        "overall_recall": tp_all / (tp_all + fn_all) if tp_all + fn_all else None,
        "duplicates_pointing_at_correct_original": {"correct": pointing, "total": len(dup_keys)},
        "false_positive_keys": sorted(
            f"{inv}:{kind}" for (inv, kind) in predicted if (inv, kind) not in truth
        ),
        "false_negative_keys": sorted(
            f"{inv}:{kind}" for (inv, kind) in truth if (inv, kind) not in predicted
        ),
    }


def _prf(truth: set[str], predicted: set[str]) -> dict[str, Any]:
    tp = len(truth & predicted)
    return {
        "flagged": len(predicted),
        "true_positives": tp,
        "false_positives": len(predicted - truth),
        "false_negatives": len(truth - predicted),
        "precision": tp / len(predicted) if predicted else None,
        "recall": tp / len(truth) if truth else None,
    }


def _baseline_duplicates(docs: list[ExtractedDoc], key: str) -> set[str]:
    """Naive duplicate rules: flag every later invoice that shares a key with an earlier one."""
    seen: set[tuple[Any, ...]] = set()
    flagged: set[str] = set()
    invoices = sorted(
        (d for d in docs if d.doc_type == "invoice"),
        key=lambda d: (d.value("date") or "", d.file),
    )
    for doc in invoices:
        vendor = normalize_vendor(doc.value("vendor") or "")
        if key == "vendor+number":
            k: tuple[Any, ...] = (vendor, doc.value("number"))
        else:
            k = (vendor, doc.value("total"))
        if k in seen:
            flagged.add(doc.file)
        seen.add(k)
    return flagged


def ablations(labels: dict[str, Any], docs: list[ExtractedDoc]) -> dict[str, Any]:
    """Re-run with one design choice removed, to show what each one buys."""
    dup_truth = {i["invoice"] for i in labels["issues"] if i["type"] == "duplicate"}
    price_truth = {i["invoice"] for i in labels["issues"] if i["type"] == "price_overbilling"}

    def keys(report: Report, kind: str) -> set[str]:
        return {f.invoice for f in report.flags if f.type == kind}

    no_suppress = analyze(docs, dup=DuplicateConfig(suppress_when_receipts_cover=False))
    strict = analyze(docs, match=MatchConfig(price_tolerance_pct=0.0, price_tolerance_abs=0.0))
    return {
        "duplicates": {
            "full_pipeline": _prf(dup_truth, keys(analyze(docs), "duplicate")),
            "exact_vendor_and_invoice_number": _prf(
                dup_truth, _baseline_duplicates(docs, "vendor+number")
            ),
            "same_vendor_and_total": _prf(dup_truth, _baseline_duplicates(docs, "vendor+total")),
            "fuzzy_without_receipt_check": _prf(dup_truth, keys(no_suppress, "duplicate")),
        },
        "price_overbilling": {
            "with_tolerance": _prf(price_truth, keys(analyze(docs), "price_overbilling")),
            "zero_tolerance": _prf(price_truth, keys(strict, "price_overbilling")),
        },
    }


def evaluate(
    cfg: GenConfig | None = None,
    extractor: Extractor | None = None,
    match: MatchConfig | None = None,
    dup: DuplicateConfig | None = None,
    workdir: str | Path | None = None,
) -> dict[str, Any]:
    cfg = cfg or GenConfig()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(workdir) if workdir else Path(tmp)
        labels = generate(root, cfg)
        docs = extract_directory(root, extractor)
        report = analyze(docs, match, dup)
    n_citations = sum(len(f.citations) for f in report.flags)
    detect = detection(labels, report)
    dollars_flagged = round(sum(f.dollars for f in report.flags), 2)
    dollars_injected = round(sum(i["dollars"] for i in labels["issues"]), 2)
    on_true = round(
        sum(v["dollars_flagged_on_true_issues"] for v in detect["per_type"].values()), 2
    )
    return {
        "seed": cfg.seed,
        "documents": len(labels["docs"]),
        "invoices": sum(d["doc_type"] == "invoice" for d in labels["docs"]),
        "extraction": field_accuracy(labels, docs),
        "detection": detect,
        "dollars": {
            "injected": dollars_injected,
            "flagged": dollars_flagged,
            "flagged_on_true_issues": on_true,
            "flagged_on_false_positives": round(dollars_flagged - on_true, 2),
        },
        "ablations": ablations(labels, docs),
        "citations": {
            "flags": len(report.flags),
            "citations": n_citations,
            "all_verified_against_page_text": report.citations_valid(),
            "flags_with_citation": sum(bool(f.citations) for f in report.flags),
        },
    }


def seed_sweep(seeds: list[int], cfg: GenConfig | None = None) -> list[dict[str, Any]]:
    base = cfg or GenConfig()
    rows = []
    for seed in seeds:
        result = evaluate(GenConfig(**{**base.__dict__, "seed": seed}))
        rows.append(
            {
                "seed": seed,
                "extraction_accuracy": result["extraction"]["overall"],
                "precision": result["detection"]["overall_precision"],
                "recall": result["detection"]["overall_recall"],
                "dollars_injected": result["dollars"]["injected"],
                "dollars_flagged_on_true_issues": result["dollars"]["flagged_on_true_issues"],
            }
        )
    return rows


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.1%}"


def to_markdown(result: dict[str, Any], sweep: list[dict[str, Any]] | None = None) -> str:
    ex, det, dol = result["extraction"], result["detection"], result["dollars"]
    out = [
        f"Synthetic set, seed {result['seed']}: {result['documents']} PDFs "
        f"({result['invoices']} invoices).",
        "",
        "### Field-level extraction accuracy (deterministic parser)",
        "",
        "| Field | Correct | Total | Accuracy |",
        "|---|---:|---:|---:|",
    ]
    for name, v in ex["fields"].items():
        out.append(f"| `{name}` | {v['correct']} | {v['total']} | {_pct(v['accuracy'])} |")
    out += [f"| **all fields** | | {ex['n_checks']} | **{_pct(ex['overall'])}** |", ""]
    out += [
        "### Issue detection per type",
        "",
        "| Issue | Injected | Flagged | TP | FP | FN | Precision | Recall |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for kind, v in det["per_type"].items():
        if v["injected"] or v["flagged"]:
            out.append(
                f"| `{kind}` | {v['injected']} | {v['flagged']} | {v['true_positives']} | "
                f"{v['false_positives']} | {v['false_negatives']} | {_pct(v['precision'])} | "
                f"{_pct(v['recall'])} |"
            )
    out += [
        f"| **overall** | | | | | | **{_pct(det['overall_precision'])}** | "
        f"**{_pct(det['overall_recall'])}** |",
        "",
        "### Dollars",
        "",
        "| Injected | Flagged | Flagged on true issues | Flagged on false positives |",
        "|---:|---:|---:|---:|",
        f"| ${dol['injected']:,.2f} | ${dol['flagged']:,.2f} | "
        f"${dol['flagged_on_true_issues']:,.2f} | ${dol['flagged_on_false_positives']:,.2f} |",
    ]
    out += [
        "",
        "### What each design choice buys (same documents, one change at a time)",
        "",
        "| Rule | Flagged | TP | FP | FN | Precision | Recall |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for group_name, group in result["ablations"].items():
        for name, v in group.items():
            label = f"{group_name}: {name}".replace("_", " ")
            out.append(
                f"| {label} | {v['flagged']} | {v['true_positives']} | "
                f"{v['false_positives']} | {v['false_negatives']} | {_pct(v['precision'])} | "
                f"{_pct(v['recall'])} |"
            )
    if sweep:
        out += [
            "",
            "### Seed sweep",
            "",
            "| Seed | Extraction | Precision | Recall |",
            "|---:|---:|---:|---:|",
        ]
        for r in sweep:
            out.append(
                f"| {r['seed']} | {_pct(r['extraction_accuracy'])} | {_pct(r['precision'])} | "
                f"{_pct(r['recall'])} |"
            )
    return "\n".join(out) + "\n"


def write_results(
    out_dir: str | Path, cfg: GenConfig | None = None, sweep_seeds: list[int] | None = None
) -> dict[str, Any]:
    result = evaluate(cfg)
    sweep = seed_sweep(sweep_seeds, cfg) if sweep_seeds else None
    if sweep:
        result["seed_sweep"] = sweep
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(result, indent=2))
    (out / "results.md").write_text(to_markdown(result, sweep))
    return result
