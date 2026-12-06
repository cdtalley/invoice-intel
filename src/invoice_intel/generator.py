"""Synthetic AP document generator: PO, goods receipt and invoice PDFs with injected issues.

Everything is fictional (vendors, SKUs, prices). The generator writes PDFs with reportlab and a
`labels.json` that holds the exact printed fields of every document and every injected issue,
which is what the evaluation scores against.

Injected issues (one per invoice): duplicate (same invoice re-sent with an altered number),
price_overbilling, qty_mismatch (short receipt or inflated invoice), missing_po.
Hard negatives that must NOT be flagged: price drift inside tolerance, partial shipments
invoiced in two parts, and recurring identical bills 28+ days apart.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

BUYER = "Westfield Distribution Co."

VENDORS: list[tuple[str, str, float]] = [
    ("Tidewater Fastener Co.", "FST", 0.07),
    ("Brightline Packaging LLC", "PKG", 0.0825),
    ("Ridgeview Pallet & Crate, Inc.", "PLT", 0.0),
    ("Cobalt Logistics Services", "LOG", 0.07),
    ("Summit Hydraulic Parts Corp.", "HYD", 0.0825),
    ("Lakeshore Cold Chain Supply", "CLD", 0.0),
    ("Ironbridge Steel Supply Inc.", "STL", 0.07),
    ("Pinecrest Office Products", "OFC", 0.0825),
    ("Aldersgate Safety Equipment, LLC", "SAF", 0.07),
    ("Redwood Janitorial Supply", "JAN", 0.0),
    ("Meridian Lubricants Ltd.", "LUB", 0.0825),
    ("Keystone Corrugated Co.", "COR", 0.07),
]

_PARTS = [
    "Hex bolt M10 x 40mm (box of 100)",
    "Stretch wrap 18in x 1500ft",
    "Pallet 48 x 40 grade B",
    "Corrugated box 12x12x12",
    "Hydraulic hose 1/2in x 10ft",
    "Safety gloves nitrile (case of 100)",
    "Thermal label roll 4in x 6in",
    "Steel strapping 3/4in coil",
    "Packing tape 2in clear",
    "Gel ice pack 16oz",
    "Gear oil ISO 220 5gal",
    "Floor cleaner concentrate 1gal",
    "Copy paper 20lb case",
    "Safety vest class 2",
    "Washer flat M10 (box of 500)",
    "Foam void fill 12in roll",
    "Cable tie 14in (bag of 100)",
    "Dock bumper 4in x 18in",
]


@dataclass(frozen=True)
class GenConfig:
    seed: int = 42
    n_pos: int = 140
    n_overbilled: int = 14
    n_qty_mismatch: int = 12
    n_duplicates: int = 12
    n_missing_po: int = 10
    n_partial: int = 10
    n_within_tolerance: int = 10
    n_recurring_pairs: int = 6
    n_long_docs: int = 8


@dataclass
class GenLine:
    sku: str
    description: str
    qty: int
    unit_price: float

    @property
    def amount(self) -> float:
        return round(self.qty * self.unit_price, 2)


@dataclass
class GenDoc:
    doc_type: str
    number: str
    vendor: str
    when: date
    lines: list[GenLine]
    po_number: str | None = None
    template: str = "A"
    tax_rate: float = 0.0
    file: str = ""

    @property
    def subtotal(self) -> float:
        return round(sum(line.amount for line in self.lines), 2)

    @property
    def tax(self) -> float:
        return round(self.subtotal * self.tax_rate, 2)

    @property
    def total(self) -> float:
        return round(self.subtotal + self.tax, 2)


@dataclass
class Issue:
    invoice: str
    type: str
    dollars: float
    detail: str
    original: str | None = None


@dataclass
class _World:
    cfg: GenConfig
    rng: random.Random
    pos: list[GenDoc] = field(default_factory=list)
    receipts: list[GenDoc] = field(default_factory=list)
    invoices: list[GenDoc] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    counters: dict[str, int] = field(default_factory=dict)
    next_po: int = 20000
    next_gr: int = 5000
    used_numbers: set[str] = field(default_factory=set)


def _catalog(rng: random.Random) -> dict[str, list[GenLine]]:
    """Each vendor stocks 8 SKUs with a fixed unit price."""
    catalog: dict[str, list[GenLine]] = {}
    for name, prefix, _ in VENDORS:
        parts = rng.sample(_PARTS, 8)
        catalog[name] = [
            GenLine(
                f"{prefix}-{1000 + i * 37 + rng.randint(0, 30)}",
                part,
                1,
                round(rng.choice([3.4, 5.85, 9.5, 14.2, 22.75, 38.0, 64.9, 119.0, 245.5]), 2),
            )
            for i, part in enumerate(parts)
        ]
    return catalog


def _invoice_number(world: _World, vendor_index: int) -> str:
    prefix = VENDORS[vendor_index][1]
    style = vendor_index % 3
    while True:
        n = world.counters.get(prefix, 10000 + vendor_index * 311) + world.rng.randint(1, 9)
        world.counters[prefix] = n
        number = (f"INV-{n}", f"{n}-{prefix}", f"{prefix}/{n}")[style]
        if number not in world.used_numbers:
            world.used_numbers.add(number)
            return number


def _make_po(
    world: _World,
    catalog: dict,
    vendor_index: int,
    lines: list[GenLine] | None = None,
    when: date | None = None,
    min_qty: int = 1,
) -> GenDoc:
    rng = world.rng
    name, _, tax = VENDORS[vendor_index]
    if lines is None:
        n_lines = rng.choice([1, 2, 2, 3, 3, 4, 5])
        picked = rng.sample(catalog[name], n_lines)
        lines = [
            GenLine(
                p.sku, p.description, rng.choice([2, 4, 6, 10, 12, 20, 25, 40, 60]), p.unit_price
            )
            for p in picked
        ]
    lines = [GenLine(x.sku, x.description, max(x.qty, min_qty), x.unit_price) for x in lines]
    when = when or date(2026, 1, 5) + timedelta(days=rng.randint(0, 270))
    world.next_po += rng.randint(1, 7)
    po = GenDoc(
        "purchase_order", f"PO-{world.next_po}", name, when, lines, tax_rate=tax, template="PO"
    )
    world.pos.append(po)
    return po


def _make_receipt(
    world: _World, po: GenDoc, qtys: dict[str, int] | None = None, when: date | None = None
) -> GenDoc:
    world.next_gr += world.rng.randint(1, 5)
    lines = [
        GenLine(x.sku, x.description, (qtys or {}).get(x.sku, x.qty), x.unit_price)
        for x in po.lines
    ]
    lines = [x for x in lines if x.qty > 0]
    gr = GenDoc(
        "goods_receipt",
        f"GR-{world.next_gr}",
        po.vendor,
        when or po.when + timedelta(days=world.rng.randint(3, 14)),
        lines,
        po_number=po.number,
        template="GR",
    )
    world.receipts.append(gr)
    return gr


def _make_invoice(
    world: _World, po: GenDoc, vendor_index: int, lines: list[GenLine], when: date
) -> GenDoc:
    inv = GenDoc(
        "invoice",
        _invoice_number(world, vendor_index),
        po.vendor,
        when,
        [GenLine(x.sku, x.description, x.qty, x.unit_price) for x in lines],
        po_number=po.number,
        template="ABC"[vendor_index % 3],
        tax_rate=po.tax_rate,
    )
    world.invoices.append(inv)
    return inv


def _alter_number(rng: random.Random, number: str) -> str:
    """How re-sent invoices really drift: punctuation, suffixes, transposed digits."""
    mode = rng.choice(["strip", "suffix", "swap", "prefix"])
    digits = [i for i, ch in enumerate(number) if ch.isdigit()]
    if mode == "strip":
        stripped = "".join(ch for ch in number if ch.isalnum())
        if stripped != number:
            return stripped
        mode = "suffix"
    if mode == "swap" and len(digits) >= 2 and digits[-1] - digits[-2] == 1:
        i, j = digits[-2], digits[-1]
        swapped = list(number)
        swapped[i], swapped[j] = swapped[j], swapped[i]
        if "".join(swapped) != number:
            return "".join(swapped)
        mode = "suffix"
    if mode == "prefix":
        return "R" + number
    return number + rng.choice(["-A", "R", "-1"])


def _alter_vendor(rng: random.Random, name: str) -> str:
    return rng.choice([name, name.upper(), name.replace(".", "").replace(",", "")])


def build_world(cfg: GenConfig) -> _World:
    rng = random.Random(cfg.seed)
    world = _World(cfg, rng)
    catalog = _catalog(rng)
    n_vendors = len(VENDORS)

    def new_po(**kw: Any) -> tuple[GenDoc, int]:
        vi = rng.randrange(n_vendors)
        return _make_po(world, catalog, vi, **kw), vi

    scenarios = (
        ["overbilled"] * cfg.n_overbilled
        + ["short_receipt"] * (cfg.n_qty_mismatch // 2)
        + ["inflated_invoice"] * (cfg.n_qty_mismatch - cfg.n_qty_mismatch // 2)
        + ["tolerance"] * cfg.n_within_tolerance
        + ["partial"] * cfg.n_partial
        + ["duplicate_source"] * cfg.n_duplicates
    )
    scenarios += ["clean"] * max(0, cfg.n_pos - len(scenarios))
    rng.shuffle(scenarios)

    long_left = cfg.n_long_docs
    for scenario in scenarios:
        wants_long = long_left > 0 and scenario in ("clean", "duplicate_source", "overbilled")
        lines = None
        if wants_long:
            vi0 = rng.randrange(n_vendors)
            long_left -= 1
            n = rng.randint(48, 70)
            base = catalog[VENDORS[vi0][0]]
            lines = [
                GenLine(
                    f"{VENDORS[vi0][1]}-{3000 + k}",
                    f"{rng.choice(base).description} v{k}",
                    1,
                    round(rng.uniform(2.5, 90.0), 2),
                )
                for k in range(n)
            ]
            po = _make_po(world, catalog, vi0, lines=lines)
            vi = vi0
        else:
            po, vi = new_po(min_qty=2 if scenario in ("partial", "short_receipt") else 1)
        _apply_scenario(world, po, vi, scenario)

    for _ in range(cfg.n_recurring_pairs):
        vi = rng.randrange(n_vendors)
        first = _make_po(world, catalog, vi)
        shared = [GenLine(x.sku, x.description, x.qty, x.unit_price) for x in first.lines]
        second = _make_po(
            world, catalog, vi, lines=shared, when=first.when + timedelta(days=rng.randint(28, 35))
        )
        for po in (first, second):
            gr = _make_receipt(world, po)
            _make_invoice(world, po, vi, po.lines, gr.when + timedelta(days=rng.randint(1, 4)))

    for k in range(cfg.n_missing_po):
        vi = rng.randrange(n_vendors)
        name, _, tax = VENDORS[vi]
        picked = rng.sample(catalog[name], rng.choice([1, 2, 3]))
        lines = [
            GenLine(p.sku, p.description, rng.choice([2, 5, 10, 24]), p.unit_price) for p in picked
        ]
        when = date(2026, 2, 1) + timedelta(days=rng.randint(0, 260))
        bogus = f"PO-{rng.randint(90000, 99999)}" if k % 2 == 0 else None
        inv = GenDoc(
            "invoice",
            _invoice_number(world, vi),
            name,
            when,
            lines,
            po_number=bogus,
            template="ABC"[vi % 3],
            tax_rate=tax,
        )
        world.invoices.append(inv)
        world.issues.append(
            Issue(
                "",
                "missing_po",
                inv.total,
                "invoice cites an unknown PO" if bogus else "invoice has no PO number",
            )
        )
        world.issues[-1].invoice = inv.number  # replaced by the file name when files are assigned
    return world


def _apply_scenario(world: _World, po: GenDoc, vi: int, scenario: str) -> None:
    rng = world.rng
    if scenario == "partial":
        first_q = {x.sku: max(1, x.qty // 2) for x in po.lines}
        second_q = {x.sku: x.qty - first_q[x.sku] for x in po.lines}
        gr1 = _make_receipt(world, po, first_q)
        gr2 = _make_receipt(world, po, second_q, when=gr1.when + timedelta(days=rng.randint(5, 12)))
        for gr in (gr1, gr2):
            part = [x for x in gr.lines if x.qty > 0]
            _make_invoice(world, po, vi, part, gr.when + timedelta(days=rng.randint(1, 5)))
        return
    qtys: dict[str, int] | None = None
    inv_lines = [GenLine(x.sku, x.description, x.qty, x.unit_price) for x in po.lines]
    issue: Issue | None = None
    if scenario == "short_receipt":
        target = max(range(len(po.lines)), key=lambda i: po.lines[i].qty)
        line = po.lines[target]
        short = max(1, math.ceil(line.qty * rng.uniform(0.2, 0.6)))
        qtys = {line.sku: line.qty - short}
        issue = Issue(
            "",
            "qty_mismatch",
            round(short * line.unit_price, 2),
            f"{line.sku}: {short} unit(s) billed but not received",
        )
    elif scenario == "inflated_invoice":
        target = rng.randrange(len(inv_lines))
        extra = max(1, math.ceil(inv_lines[target].qty * rng.uniform(0.2, 0.5)))
        inv_lines[target].qty += extra
        issue = Issue(
            "",
            "qty_mismatch",
            round(extra * inv_lines[target].unit_price, 2),
            f"{inv_lines[target].sku}: invoice bills {extra} more than ordered/received",
        )
    elif scenario == "overbilled":
        idx = rng.sample(range(len(inv_lines)), min(len(inv_lines), rng.choice([1, 1, 2])))
        total = 0.0
        for i in idx:
            line = inv_lines[i]
            bumped = round(line.unit_price * (1 + rng.uniform(0.04, 0.18)), 2)
            total += (bumped - line.unit_price) * line.qty
            line.unit_price = bumped
        issue = Issue(
            "", "price_overbilling", round(total, 2), f"{len(idx)} line(s) billed above PO price"
        )
    elif scenario == "tolerance":
        for line in rng.sample(inv_lines, min(len(inv_lines), 2)):
            limit = max(0.02 * line.unit_price, 0.05)
            drift = min(round(line.unit_price * rng.uniform(0.002, 0.012), 2), limit - 0.01)
            line.unit_price = round(line.unit_price + max(drift, 0.0), 2)
    gr = _make_receipt(world, po, qtys)
    inv = _make_invoice(world, po, vi, inv_lines, gr.when + timedelta(days=rng.randint(1, 10)))
    if issue is not None:
        issue.invoice = inv.number
        world.issues.append(issue)
    if scenario == "duplicate_source":
        altered = _alter_number(rng, inv.number)
        while altered in world.used_numbers:
            altered = _alter_number(rng, inv.number) + "X"
        world.used_numbers.add(altered)
        copy = GenDoc(
            "invoice",
            altered,
            _alter_vendor(rng, inv.vendor),
            inv.when + timedelta(days=rng.randint(2, 12)),
            [GenLine(x.sku, x.description, x.qty, x.unit_price) for x in inv.lines],
            po_number=inv.po_number,
            template=inv.template,
            tax_rate=inv.tax_rate,
        )
        world.invoices.append(copy)
        world.issues.append(
            Issue(
                copy.number,
                "duplicate",
                copy.total,
                f"re-send of {inv.number}",
                original=inv.number,
            )
        )


# --------------------------------------------------------------------------- rendering

_styles = getSampleStyleSheet()
_BODY = ParagraphStyle(
    "body", parent=_styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=13
)
_TITLE = ParagraphStyle(
    "title",
    parent=_styles["Normal"],
    fontName="Helvetica-Bold",
    fontSize=16,
    leading=20,
    spaceAfter=6,
)
_BRAND = ParagraphStyle("brand", parent=_TITLE, fontSize=13, textColor=colors.HexColor("#1b3a5c"))


def _money(v: float, symbol: str = "$") -> str:
    return f"{symbol}{v:,.2f}"


def _table(rows: list[list[str]], widths: list[float], right_from: int) -> Table:
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("FONT", (0, 0), (-1, -1), "Helvetica", 9),
                ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9),
                ("ALIGN", (right_from, 0), (-1, -1), "RIGHT"),
                ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table


def _totals(rows: list[list[str]]) -> Table:
    table = Table(rows, colWidths=[380, 120])
    table.setStyle(
        TableStyle(
            [("FONT", (0, 0), (-1, -1), "Helvetica", 9), ("ALIGN", (0, 0), (-1, -1), "RIGHT")]
        )
    )
    return table


def _story(doc: GenDoc) -> list[Any]:
    p = lambda text, style=_BODY: Paragraph(text.replace("&", "&amp;"), style)  # noqa: E731
    if doc.doc_type == "purchase_order":
        story = [
            p("PURCHASE ORDER", _TITLE),
            p(f"PO Number: {doc.number}"),
            p(f"Order Date: {doc.when.isoformat()}"),
            p(f"Supplier: {doc.vendor}"),
            p(f"Ship To: {BUYER}"),
            Spacer(1, 10),
        ]
        rows = [["SKU", "Description", "Qty", "Unit Price", "Amount"]]
        rows += [
            [x.sku, x.description, f"{x.qty}", _money(x.unit_price), _money(x.amount)]
            for x in doc.lines
        ]
        story += [
            _table(rows, [60, 250, 40, 70, 80], 2),
            Spacer(1, 8),
            _totals([["Order Total", _money(doc.subtotal)]]),
        ]
        return story
    if doc.doc_type == "goods_receipt":
        story = [
            p("GOODS RECEIPT", _TITLE),
            p(f"Receipt No: {doc.number}"),
            p(f"PO Number: {doc.po_number}"),
            p(f"Date Received: {doc.when.isoformat()}"),
            p(f"Supplier: {doc.vendor}"),
            Spacer(1, 10),
        ]
        rows = [["SKU", "Description", "Qty Received"]]
        rows += [[x.sku, x.description, f"{x.qty}"] for x in doc.lines]
        story.append(_table(rows, [60, 330, 110], 2))
        return story
    return _invoice_story(doc, p)


def _invoice_story(doc: GenDoc, p: Any) -> list[Any]:
    po = doc.po_number
    if doc.template == "A":
        story = [
            p(doc.vendor, _BRAND),
            p("INVOICE", _TITLE),
            p(f"Invoice No: {doc.number}"),
            p(f"Invoice Date: {doc.when.isoformat()}"),
            p(f"PO Number: {po or 'N/A'}"),
            p(f"Bill To: {BUYER}"),
            p("Terms: Net 30"),
            Spacer(1, 10),
        ]
        rows = [["SKU", "Description", "Qty", "Unit Price", "Amount"]]
        rows += [
            [x.sku, x.description, f"{x.qty}", _money(x.unit_price), _money(x.amount)]
            for x in doc.lines
        ]
        story += [
            _table(rows, [60, 250, 40, 70, 80], 2),
            Spacer(1, 8),
            _totals(
                [
                    ["Subtotal", _money(doc.subtotal)],
                    ["Tax", _money(doc.tax)],
                    ["Total Due", _money(doc.total)],
                ]
            ),
        ]
    elif doc.template == "B":
        story = [
            p("TAX INVOICE", _TITLE),
            p(f"Vendor: {doc.vendor}"),
            p(f"Bill No.: {doc.number}"),
            p(f"Dated: {doc.when.strftime('%d %b %Y')}"),
            p(f"Ref PO: {po or '-'}"),
            p(f"Customer: {BUYER}"),
            Spacer(1, 10),
        ]
        rows = [["Item", "Description", "Rate", "Qty", "Total"]]
        rows += [
            [x.sku, x.description, f"{x.unit_price:,.2f}", f"{x.qty}", f"{x.amount:,.2f}"]
            for x in doc.lines
        ]
        story += [
            _table(rows, [60, 250, 60, 50, 80], 2),
            Spacer(1, 8),
            _totals(
                [
                    ["Subtotal", f"{doc.subtotal:,.2f}"],
                    ["Sales Tax", f"{doc.tax:,.2f}"],
                    ["Total Payable", f"USD {doc.total:,.2f}"],
                ]
            ),
        ]
    else:
        story = [
            p("INVOICE", _TITLE),
            p(f"Remit to: {doc.vendor}"),
            p(f"Invoice Number: {doc.number}"),
            p(f"Date: {doc.when.strftime('%m/%d/%Y')}"),
            p(f"Customer PO: {po or 'none'}"),
            p(f"Sold to: {BUYER}"),
            Spacer(1, 10),
        ]
        story += [
            p(f"{x.qty} x {x.sku} {x.description} @ {_money(x.unit_price)} = {_money(x.amount)}")
            for x in doc.lines
        ]
        story += [
            Spacer(1, 8),
            _totals(
                [
                    ["Subtotal", _money(doc.subtotal)],
                    ["Tax", _money(doc.tax)],
                    ["Amount Due", _money(doc.total)],
                ]
            ),
        ]
    return story


def render_pdf(doc: GenDoc, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    def footer(canvas: Any, pdf: Any) -> None:
        canvas.setFont("Helvetica", 8)
        canvas.drawString(36, 24, f"Page {pdf.page}")

    SimpleDocTemplate(
        str(path),
        pagesize=letter,
        leftMargin=48,
        rightMargin=48,
        topMargin=48,
        bottomMargin=48,
        title=f"{doc.doc_type} {doc.number}",
        author="synthetic",
    ).build(_story(doc), onFirstPage=footer, onLaterPages=footer)


# --------------------------------------------------------------------------- output


def _doc_label(doc: GenDoc) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "number": doc.number,
        "vendor": doc.vendor,
        "date": doc.when.isoformat(),
        "po_number": doc.po_number,
    }
    if doc.doc_type == "invoice":
        fields["total"] = doc.total
    lines = [
        {"sku": x.sku, "qty": x.qty, "unit_price": x.unit_price, "amount": x.amount}
        for x in doc.lines
    ]
    if doc.doc_type == "goods_receipt":
        lines = [{"sku": x.sku, "qty": x.qty} for x in doc.lines]
    return {
        "file": doc.file,
        "doc_type": doc.doc_type,
        "fields": fields,
        "lines": lines,
        "template": doc.template,
    }


def generate(out_dir: str | Path, cfg: GenConfig | None = None) -> dict[str, Any]:
    """Write PDFs under `out_dir` (purchase_orders/, receipts/, invoices/) plus labels.json."""
    cfg = cfg or GenConfig()
    world = build_world(cfg)
    root = Path(out_dir)
    rng = random.Random(cfg.seed + 1)
    for folder, docs, stem in (
        ("purchase_orders", world.pos, "po"),
        ("receipts", world.receipts, "receipt"),
        ("invoices", world.invoices, "invoice"),
    ):
        order = list(range(len(docs)))
        rng.shuffle(order)  # neutral file names: the name must not leak the label
        for rank, index in enumerate(order, start=1):
            docs[index].file = f"{folder}/{stem}_{rank:04d}.pdf"
    by_number = {d.number: d.file for d in world.invoices}
    if len(by_number) != len(world.invoices):
        raise RuntimeError("generated invoice numbers must be unique")
    issues = []
    for issue in world.issues:
        record = asdict(issue)
        record["invoice"] = by_number[issue.invoice]
        record["original"] = by_number[issue.original] if issue.original else None
        issues.append(record)
    for doc in (*world.pos, *world.receipts, *world.invoices):
        render_pdf(doc, root / doc.file)
    labels = {
        "config": asdict(cfg),
        "docs": [_doc_label(d) for d in (*world.pos, *world.receipts, *world.invoices)],
        "issues": sorted(issues, key=lambda r: (r["invoice"], r["type"])),
    }
    (root / "labels.json").write_text(json.dumps(labels, indent=2))
    return labels
