"""The committed Power BI project must embed the committed processed tables.

The PBIP semantic model carries every table as a base64 CSV inside model.bim, so a
pipeline change leaves the dashboards showing the previous run until
``Tools/build_pbip.py`` is re-run. These tests rebuild each table's metadata from
``Data/Processed`` and compare it with the committed model and its zip copy.
"""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import re
import zipfile
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PBIP_DIR = PROJECT_ROOT / "PowerBI" / "Customer_Intelligence_PBIP"
MODEL_PATH = PBIP_DIR / "Customer_Intelligence_Analytics.SemanticModel" / "model.bim"
ZIP_PATH = PROJECT_ROOT / "PowerBI" / "Customer_Intelligence_PBIP.zip"


def _load_builder():
    spec = importlib.util.spec_from_file_location(
        "build_pbip", PROJECT_ROOT / "Tools" / "build_pbip.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def committed_tables() -> dict[str, dict]:
    model = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    return {table["name"]: table for table in model["model"]["tables"]}


@pytest.fixture(scope="module")
def expected_tables() -> dict[str, dict]:
    builder = _load_builder()
    return {
        name: builder.table_metadata(name, frame, measures)
        for name, (frame, measures) in builder.build_model_frames().items()
    }


def test_model_has_every_table(committed_tables, expected_tables) -> None:
    assert set(committed_tables) == set(expected_tables)


def _embedded_frame(table: dict) -> pd.DataFrame:
    expression = table["partitions"][0]["source"]["expression"]
    match = re.search(r'Binary\.FromText\("([A-Za-z0-9+/=]+)"', "\n".join(expression))
    assert match, table["name"]
    return pd.read_csv(io.StringIO(base64.b64decode(match.group(1)).decode("utf-8")))


def test_embedded_tables_match_processed_data(committed_tables, expected_tables) -> None:
    # Values are compared with the same relative tolerance CI uses for a pipeline rebuild
    # (scripts/compare_outputs.py), so last-digit float noise is not reported as stale.
    stale = []
    for name, expected in expected_tables.items():
        try:
            pd.testing.assert_frame_equal(
                _embedded_frame(committed_tables[name]),
                _embedded_frame(expected),
                check_exact=False,
                rtol=1e-9,
                atol=0,
            )
        except AssertionError:
            stale.append(name)
    assert not stale, f"model.bim embeds stale data for {stale}; run Tools/build_pbip.py"


def test_columns_and_measures_match_builder(committed_tables, expected_tables) -> None:
    for name, expected in expected_tables.items():
        committed = committed_tables[name]
        assert committed["columns"] == expected["columns"], name
        assert committed.get("measures") == expected.get("measures"), name


def test_zip_matches_project_folder() -> None:
    with zipfile.ZipFile(ZIP_PATH) as archive:
        embedded = archive.read("Customer_Intelligence_Analytics.SemanticModel/model.bim")
    assert embedded == MODEL_PATH.read_bytes(), "PBIP zip is out of date; run Tools/build_pbip.py"
