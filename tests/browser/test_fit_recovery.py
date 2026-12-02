"""Real browser/server acceptance for background fit lifecycle and recovery."""

import json
import time

import pytest
from browser.test_csv_report import saved_runs
from playwright.sync_api import expect

pytestmark = pytest.mark.browser


def open_controller(page):
    search = page.get_by_role("textbox", name="Search project work", exact=True)
    search.fill("Controller · life data")
    search.press("Enter")
    table = page.get_by_test_id("data-grid-canvas").first
    expect(table.locator("table")).to_have_attribute("aria-rowcount", "2")
    expect(page.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning")
    open_button = page.get_by_role("button", name="Open selected analysis", exact=True)
    if not open_button.is_enabled():
        table.press("Enter")
        table.press("Shift+Space")
    open_button.click()
    expect(page.get_by_role("textbox", name="Analysis name", exact=True)).to_have_value(
        "Controller · life data"
    )
    expect(
        page.get_by_role("button", name="Download analysis bundle ↓", exact=True)
    ).to_be_visible()


def confidence(page, value):
    selector = page.get_by_role("combobox", name="Confidence level", exact=True)
    selector.scroll_into_view_if_needed()
    selector.click()
    page.get_by_role("option", name=str(value), exact=True).click()
    expect(selector).to_have_value(str(value))


def test_cancel_after_refresh_and_preserve_saved_result(page, analysis_server):
    page.goto(analysis_server.url)
    open_controller(page)
    before = saved_runs(analysis_server.root)
    page.get_by_role("button", name="Run analysis →", exact=True).click()
    expect(page.get_by_role("button", name="Cancel analysis", exact=True)).to_be_visible()
    expect(page.get_by_role("progressbar")).to_be_visible()
    expect(page.get_by_text("models checked", exact=False)).to_be_visible()
    page.reload()
    open_controller(page)
    page.get_by_role("button", name="Cancel analysis", exact=True).click()
    expect(
        page.get_by_text("Analysis cancelled. Your saved results are unchanged.", exact=True)
    ).to_be_visible()
    assert saved_runs(analysis_server.root) == before
    expect(
        page.get_by_role("button", name="Download analysis bundle ↓", exact=True)
    ).to_be_visible()
    page.screenshot(path=str(analysis_server.root / "cancelled.png"))


def test_application_death_marks_run_interrupted(page, analysis_server):
    page.goto(analysis_server.url)
    open_controller(page)
    before = saved_runs(analysis_server.root)
    page.get_by_role("button", name="Run analysis →", exact=True).click()
    expect(page.get_by_role("button", name="Cancel analysis", exact=True)).to_be_visible()
    analysis_server.stop(abrupt=True)
    analysis_server.start()
    page.reload()
    open_controller(page)
    expect(
        page.get_by_text(
            "The application restarted before this run finished. Run it again.", exact=True
        )
    ).to_be_visible()
    assert saved_runs(analysis_server.root) == before
    page.screenshot(path=str(analysis_server.root / "interrupted.png"))


def test_finished_run_recovers_after_leaving_page(page, analysis_server):
    page.goto(analysis_server.url)
    open_controller(page)
    before = saved_runs(analysis_server.root)
    page.get_by_role("button", name="Run analysis →", exact=True).click()
    expect(page.get_by_role("button", name="Cancel analysis", exact=True)).to_be_visible()
    page.get_by_role("button", name="Project overview", exact=True).click()
    expect(page.get_by_role("textbox", name="Search project work", exact=True)).to_be_visible()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        paths = list((analysis_server.root / "projects/.fit-jobs").glob("*/status.json"))
        if paths and json.loads(paths[0].read_text())["state"] == "succeeded":
            break
        time.sleep(0.1)
    else:
        pytest.fail("The worker did not finish while the analysis page was closed.")
    assert saved_runs(analysis_server.root) == before
    open_controller(page)
    expect(page.get_by_role("button", name="Cancel analysis", exact=True)).to_have_count(0)
    expect(page.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning")
    assert len(saved_runs(analysis_server.root)) == len(before) + 1
    page.screenshot(path=str(analysis_server.root / "recovered.png"))


def test_changed_inputs_do_not_accept_an_old_completion(page, analysis_server):
    page.goto(analysis_server.url)
    open_controller(page)
    before = saved_runs(analysis_server.root)
    confidence(page, 90)
    page.get_by_role("button", name="Run analysis →", exact=True).click()
    expect(page.get_by_role("button", name="Cancel analysis", exact=True)).to_be_visible()
    confidence(page, 99)
    expect(
        page.get_by_text("The completed run used earlier data or settings.", exact=False)
    ).to_be_visible(timeout=30000)
    expect(page.get_by_role("button", name="Download analysis bundle ↓", exact=True)).to_have_count(
        0
    )
    assert saved_runs(analysis_server.root) == before
    confidence(page, 90)
    expect(
        page.get_by_role("button", name="Download analysis bundle ↓", exact=True)
    ).to_be_visible()
    expect(page.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning")
    assert len(saved_runs(analysis_server.root)) == len(before) + 1
