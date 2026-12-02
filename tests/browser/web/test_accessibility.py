"""Automated accessibility checks (axe-core, WCAG 2.1 A and AA) on the workstation's main screens."""

import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect
from test_workstation_workflows import open_tab, select_item, start_method

pytestmark = pytest.mark.browser

AXE = Path(__file__).resolve().parents[3] / "node_modules" / "axe-core" / "axe.min.js"


def violations(page: Page) -> list[dict]:
    if not AXE.exists():
        pytest.skip("axe-core is not installed; run npm ci.")
    page.add_script_tag(path=str(AXE))
    result = page.evaluate(
        "() => axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']}})"
    )
    return [
        {
            "id": v["id"],
            "impact": v["impact"],
            "help": v["help"],
            "nodes": [n["target"] for n in v["nodes"]][:5],
        }
        for v in result["violations"]
    ]


def screens(page: Page):
    """Each main screen in turn; every step checks it arrived, so none is skipped silently."""
    yield "project home"
    select_item(page, "Coolant pump")
    yield "part overview"
    open_tab(page, "FMEA")
    yield "part FMEA"
    for view in ["Technical analysis", "Criticality", "All fields"]:
        page.get_by_role("button", name=view, exact=True).click()
        expect(page).to_have_url(re.compile("columns="))
        yield "FMEA " + view
    for view in ["Traceability", "History"]:
        page.get_by_role("navigation", name="FMEA views").get_by_role("button", name=view).click()
        yield "FMEA " + view
    page.get_by_role("button", name="Project settings").click()
    expect(page.get_by_label("Project name")).to_be_visible()
    yield "project settings"
    select_item(page, "Thermal management module")
    yield "system overview"
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    yield "method catalog"
    start_method(page, "System Reliability")
    expect(page.get_by_role("region", name="System diagram editor")).to_be_visible()
    yield "system designer"
    select_item(page, "Coolant pump")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "Life Data")
    page.get_by_role("button", name="Load example").click()
    page.get_by_role("button", name="Run analysis").click()
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()
    yield "life data result"


def test_main_screens_have_no_serious_accessibility_violations(page: Page, workstation_url: str):
    page.on("dialog", lambda dialog: dialog.accept())  # leaving an unsaved draft asks first
    page.goto(workstation_url)
    found = {}
    for name in screens(page):
        page.wait_for_load_state("networkidle")
        serious = [v for v in violations(page) if v["impact"] in {"serious", "critical"}]
        if serious:
            found[name] = serious
    assert not found, json.dumps(found, indent=1)
