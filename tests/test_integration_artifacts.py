"""Reports and export bundles use frozen engine results, including legacy web runs."""

import base64
import io
import json
import zipfile
from copy import deepcopy

import pytest
from test_integration_bridge import request as life_request
from test_integration_tools import request as tool_request

from integration_artifacts import artifact
from integration_bridge import calculate_life, calculate_tool
from integration_tools import tool_catalog


@pytest.mark.parametrize(
    "kind", ["life", *[t["id"] for t in tool_catalog() if not t.get("comparison")]]
)
def test_existing_snapshots_can_generate_original_html_and_pdf_reports(kind):
    life = calculate_life(life_request())["run"]
    run = life if kind == "life" else calculate_tool(tool_request(kind, life))["run"]
    original = deepcopy(run)
    result = artifact({"runs": [run], "format": "pdf"})
    assert base64.b64decode(result["content"]).startswith(b"%PDF-")
    assert run == original


def test_explorer_bundle_contains_every_chart_and_table_without_recalculating(monkeypatch):
    import explorer

    run = calculate_tool(tool_request("explorer", calculate_life(life_request())["run"]))["run"]
    monkeypatch.setattr(
        explorer, "calculate", lambda *a, **k: pytest.fail("Export must not recalculate")
    )
    result = artifact({"runs": [run], "format": "zip"})
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(result["content"]))) as bundle:
        names = bundle.namelist()
        assert "report.pdf" in names and "report.html" in names
        assert "tables/sample.csv" in names
        assert all(name.replace(" ", "_") + ".html" in names for name in explorer.PLOTS)
        assert json.loads(bundle.read("scenario.json"))["result"] == run["result"]
        assert b"plotly.js" in bundle.read("Density.html")
