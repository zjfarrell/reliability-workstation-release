"""Exercise the real AgGrid and diagram JavaScript, including persisted edits."""

import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser


def select_grid_row(page, text):
    grid = page.frame_locator("iframe")
    row = grid.get_by_role("gridcell", name=text, exact=True)
    expect(row).to_be_visible()
    # A loaded table must not keep announcing that it is still loading.
    expect(grid.get_by_text("Loading...", exact=True)).to_have_count(0)
    row.click()


def test_diagram_selection_zoom_and_download(page, app_url, tmp_path):
    page.goto(app_url)
    page.get_by_role("button", name="Systems", exact=True).click()
    expect(page.get_by_text("Local mode · sign-in is off", exact=True)).to_be_visible()
    select_grid_row(page, "Cooling unit")
    diagram = page.locator('svg[aria-label="RBD"]')
    expect(diagram).to_be_visible()
    original = diagram.get_attribute("viewBox")
    page.get_by_role("button", name="Zoom in diagram", exact=True).click()
    expect(diagram).not_to_have_attribute("viewBox", original)
    page.get_by_role("button", name="Controller", exact=True).click()
    expect(page.get_by_role("textbox", name="Instance name", exact=True)).to_have_value(
        "Controller"
    )
    with page.expect_download() as pending:
        page.get_by_role("button", name="Download diagram", exact=True).click()
    download = pending.value
    target = tmp_path / download.suggested_filename
    download.save_as(target)
    assert "<svg" in target.read_text()
    assert "Controller" in target.read_text()


def test_part_edit_survives_reload_without_executing_html(page, app_url):
    page.goto(app_url)
    page.get_by_role("button", name="Parts", exact=True).click()
    select_grid_row(page, "Controller")
    name = "Controller <img src=x onerror=window.injected=1>"
    page.get_by_role("textbox", name="Name", exact=True).fill(name)
    page.get_by_role("button", name="Save part details", exact=True).click()
    expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()
    assert page.evaluate("window.injected") is None
    page.reload()
    page.get_by_role("button", name="Parts", exact=True).click()
    select_grid_row(page, name)
    expect(page.get_by_role("textbox", name="Name", exact=True)).to_have_value(name)
    assert page.evaluate("window.injected") is None


def test_system_uncertainty_calculate_download_and_reopen(page, app_url, tmp_path, streamlit_run):
    page.goto(app_url)
    page.get_by_role("button", name="Systems", exact=True).click()
    select_grid_row(page, "Cooling unit")
    page.get_by_role("button", name="Open system analysis", exact=True).click()
    page.get_by_role("tab", name="Calculation sheet", exact=True).click()
    # The example's saved result is already on screen, so wait for the new calculation to be saved.
    with streamlit_run():
        page.get_by_role("button", name="Calculate system", exact=True).click()
    expect(page.get_by_text("95% pointwise CI", exact=True)).to_be_visible()
    expect(page.get_by_text("Uncertainty details", exact=True)).to_be_visible()
    with page.expect_download() as pending:
        page.get_by_role("button", name="Download system results", exact=True).click()
    target = tmp_path / "system-result.json"
    pending.value.save_as(target)
    saved = json.loads(target.read_text())["result"]
    assert saved["uncertainty"]["status"] == "available"
    assert len(saved["uncertainty"]["groups"]) == 3
    assert any(len(group["node_ids"]) == 2 for group in saved["uncertainty"]["groups"])
    assert "R_lower" in saved["curves"]["columns"]
    page.reload()
    page.get_by_role("button", name="Systems", exact=True).click()
    select_grid_row(page, "Cooling unit")
    page.get_by_role("button", name="Open system analysis", exact=True).click()
    page.get_by_role("tab", name="Calculation sheet", exact=True).click()
    with page.expect_download() as pending:
        page.get_by_role("button", name="Download system results", exact=True).click()
    after = tmp_path / "reopened.json"
    pending.value.save_as(after)
    assert json.loads(after.read_text())["result"] == saved


def test_system_design_copy_compare_download_and_reopen(page, app_url, tmp_path):
    page.goto(app_url)
    page.get_by_role("button", name="Systems", exact=True).click()
    select_grid_row(page, "Cooling unit")
    page.get_by_role("button", name="Open system analysis", exact=True).click()
    page.get_by_role("tab", name="Compare designs", exact=True).click()
    page.get_by_text("Create a design alternative", exact=True).click()
    page.get_by_role("textbox", name="New design name", exact=True).fill("Alternative cooling")
    page.get_by_role("button", name="Copy this design", exact=True).click()
    page.get_by_role("tab", name="Compare designs", exact=True).click()
    page.get_by_role("button", name="Compare designs", exact=True).click()
    expect(page.get_by_role("heading", name="Saved design comparison", exact=True)).to_be_visible()
    expect(
        page.get_by_text("Difference intervals account for shared part fits.", exact=False)
    ).to_be_visible()
    with page.expect_download() as pending:
        page.get_by_role("button", name="Download comparison", exact=True).click()
    target = tmp_path / "comparison.json"
    pending.value.save_as(target)
    saved = json.loads(target.read_text())
    assert saved["workspace"] == "system_comparison"
    assert len(saved["designs"]) == 2
    delta = next(v for v in saved["differences"].values() if v["status"] != "baseline")
    assert delta["difference"] == delta["standard_error"] == 0
    page.reload()
    page.get_by_role("button", name="Systems", exact=True).click()
    select_grid_row(page, "Alternative cooling")
    page.get_by_role("button", name="Open system analysis", exact=True).click()
    page.get_by_role("tab", name="Compare designs", exact=True).click()
    expect(page.get_by_role("heading", name="Saved design comparison", exact=True)).to_be_visible()
    with page.expect_download() as pending:
        page.get_by_role("button", name="Download comparison", exact=True).click()
    after = tmp_path / "comparison-reopened.json"
    pending.value.save_as(after)
    assert json.loads(after.read_text()) == saved


def test_allocate_system_then_create_part_plan_and_reopen(page, app_url, tmp_path):
    page.goto(app_url)
    page.get_by_role("button", name="Systems", exact=True).click()
    select_grid_row(page, "Cooling unit")
    page.get_by_role("button", name="Open system analysis", exact=True).click()
    page.get_by_role("tab", name="Reliability allocation", exact=True).click()
    page.get_by_role("button", name="Allocate part targets", exact=True).click()
    expect(page.get_by_role("heading", name="Allocated part targets", exact=True)).to_be_visible()
    with page.expect_download() as pending:
        page.get_by_role("button", name="Download allocation", exact=True).click()
    target = tmp_path / "allocation.json"
    pending.value.save_as(target)
    saved = json.loads(target.read_text())
    assert saved["workspace"] == "system_allocation"
    assert saved["reliability"] == pytest.approx(0.95)
    assert len(saved["groups"]) == 3
    assert sorted(len(g["node_ids"]) for g in saved["groups"]) == [1, 1, 2]
    assert all(g["confidence"] == pytest.approx(1 - 0.1 / 3) for g in saved["groups"])
    page.get_by_role("button", name="Create part test plan", exact=True).click()
    expect(page.get_by_role("heading", name="Test Planning", exact=True)).to_be_visible()
    expect(page.get_by_text("Plan only · no test outcomes", exact=True)).to_be_visible()
    value = float(
        page.get_by_role("spinbutton", name="Target reliability (%)", exact=True).input_value()
    )
    assert value == pytest.approx(saved["groups"][0]["reliability"] * 100)
    page.get_by_text("Allocated requirement", exact=True).click()
    page.get_by_role("button", name="Open system allocation", exact=True).click()
    # Reopening reruns the saved allocation, which can take longer on CI runners.
    expect(page.get_by_role("heading", name="Allocated part targets", exact=True)).to_be_visible(
        timeout=20_000
    )
    expect(page.get_by_role("heading", name="Linked part work", exact=True)).to_be_visible()
    expect(
        page.get_by_role("spinbutton", name="System reliability target (%)", exact=True)
    ).to_have_value("95")
    expect(
        page.get_by_role("spinbutton", name="Allocation operating life", exact=True)
    ).to_have_value("1000")
    expect(
        page.get_by_role("spinbutton", name="Overall demonstration confidence (%)", exact=True)
    ).to_have_value("90.00")
    expect(
        page.get_by_role("textbox", name="Allocation operating conditions", exact=True)
    ).to_have_value("Normal use")
    expect(page.get_by_role("textbox", name="Part pass criterion", exact=True)).to_have_value(
        "Operates throughout the specified mission."
    )
    page.reload()
    page.get_by_role("button", name="Systems", exact=True).click()
    select_grid_row(page, "Cooling unit")
    page.get_by_role("button", name="Open system analysis", exact=True).click()
    page.get_by_role("tab", name="Reliability allocation", exact=True).click()
    with page.expect_download() as pending:
        page.get_by_role("button", name="Download allocation", exact=True).click()
    after = tmp_path / "allocation-reopened.json"
    pending.value.save_as(after)
    assert json.loads(after.read_text()) == saved


def test_named_allocation_methods_require_inputs_and_preserve_saved_equal_targets(page, app_url):
    page.goto(app_url)
    page.get_by_role("button", name="Systems", exact=True).click()
    select_grid_row(page, "Cooling unit")
    page.get_by_role("button", name="Open system analysis", exact=True).click()
    page.get_by_role("tab", name="Reliability allocation", exact=True).click()
    page.get_by_role("button", name="Allocate part targets", exact=True).click()
    expect(
        page.get_by_text("Equal allocation · Architecture-adjusted extension", exact=True)
    ).to_be_visible()
    for label, error in [
        ("Proportional allocation (ARINC)", "positive historical mission failure probability"),
        ("Feasibility-of-objectives (FOO)", "rate complexity"),
    ]:
        page.get_by_role("combobox", name="Allocation method", exact=True).click()
        page.get_by_role("option", name=label, exact=True).click()
        page.get_by_role("button", name="Allocate part targets", exact=True).click()
        expect(page.get_by_text(error, exact=False)).to_be_visible()
        expect(
            page.get_by_role("button", name="Create part test plan", exact=True)
        ).to_be_disabled()
    page.get_by_text("What do these allocation methods mean?", exact=True).click()
    expect(
        page.get_by_text(
            "1: mature, well-established design; 10: least developed design.", exact=False
        )
    ).to_be_visible()
    expect(
        page.get_by_role("link", name="Handbook formulas and examples", exact=True)
    ).to_have_attribute(
        "href",
        "https://handbook.reliability.space/en/latest/methodologies/handbook/reliability_prediction_during_project_life_cycle.html#allocation-of-reliability-requirements",
    )
    page.get_by_role("combobox", name="Allocation method", exact=True).click()
    page.get_by_role("option", name="Equal allocation", exact=True).click()
    # Switching back reruns the page; the previous run's disabled button can linger beside the
    # new enabled one, so wait for the enabled one itself.
    expect(
        page.get_by_role("button", name="Create part test plan", exact=True, disabled=False)
    ).to_be_visible(timeout=20_000)
    expect(
        page.get_by_text("Equal allocation · Architecture-adjusted extension", exact=True)
    ).to_be_visible()
