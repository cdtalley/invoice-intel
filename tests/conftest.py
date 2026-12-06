from __future__ import annotations

from pathlib import Path

import pytest

from invoice_intel import GenConfig, analyze, extract_directory, generate

SMALL = GenConfig(
    seed=7,
    n_pos=40,
    n_overbilled=4,
    n_qty_mismatch=4,
    n_duplicates=4,
    n_missing_po=4,
    n_partial=4,
    n_within_tolerance=4,
    n_recurring_pairs=2,
    n_long_docs=2,
)


@pytest.fixture(scope="session")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    root = tmp_path_factory.mktemp("ap")
    return root, generate(root, SMALL)


@pytest.fixture(scope="session")
def docs(corpus):
    return extract_directory(corpus[0])


@pytest.fixture(scope="session")
def report(docs):
    return analyze(docs)
