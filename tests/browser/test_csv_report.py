"""Real CSV mapping, grid edits, saved-result replay and report downloads."""

import csv
import io
import json
import math
import sqlite3
import zipfile
from contextlib import closing

import pytest
from playwright.sync_api import expect
from pypdf import PdfReader

pytestmark = pytest.mark.browser


def download(page, label, destination):
    with page.expect_download() as pending:
        page.get_by_role("button", name=label, exact=True).click()
    pending.value.save_as(destination)
    return destination.read_bytes()


def saved_runs(root):
    database = next((root / "projects").glob("*/project.sqlite3"))
    # A sqlite3 connection used as a context manager ends the transaction but stays open.
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        return [
            json.loads(row[0])
            for row in connection.execute("SELECT snapshot FROM runs ORDER BY id")
        ]


def assert_bundle(content):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        metadata = json.loads(archive.read("analysis.json"))
        data = list(csv.DictReader(io.StringIO(archive.read("data.csv").decode())))
    assert metadata["selected_model"] == "Exponential"
    assert metadata["candidate_models"] == ["Exponential"]
    assert metadata["unit"] == "hours"
    assert (
        metadata["input_rows"],
        metadata["observations"],
        metadata["failures"],
        metadata["censored"],
    ) == (4, 6, 4, 2)
    # Edited exposure = 2*12 + 20 + 30 + 2*40 = 154 hours, with four failures.
    mean = 154 / 4
    assert metadata["B10"] == pytest.approx(-math.log(0.9) * mean, rel=1e-6)
    assert metadata["median"] == pytest.approx(math.log(2) * mean, rel=1e-6)
    assert [float(row["Time"]) for row in data] == [12, 20, 30, 40]
    assert [int(row["Count"]) for row in data] == [2, 1, 1, 2]
    assert [row["Status"] for row in data] == ["Failed", "Failed", "Failed", "Censored"]
    metadata.pop("created_utc")  # Export creation changes; the saved result must not.
    return metadata


def test_csv_edit_fit_reopen_and_report(page, app_url, tmp_path, streamlit_run):
    page.goto(app_url)
    page.get_by_role("button", name="Parts", exact=True).click()
    page.frame_locator("iframe").get_by_role("gridcell", name="Controller", exact=True).click()
    page.get_by_role("tab", name="Analyses & data", exact=True).click()
    page.get_by_role("button", name="New analysis", exact=True).click()
    page.get_by_role("textbox", name="New analysis name", exact=True).fill("CSV acceptance")
    page.get_by_role("button", name="Create analysis", exact=True).click()
    page.get_by_role("tab", name="Your data", exact=True).click()

    source = tmp_path / "observations.csv"
    source.write_text("Elapsed,Outcome,Quantity\n10,F,2\n20,F,1\n30,F,1\n40,C,2\n")
    # Streamlit streams widgets before the upload rerun has finished.
    with streamlit_run():
        page.get_by_role("region", name="CSV file", exact=True).locator(
            'input[type="file"]'
        ).set_input_files(source)
    page.get_by_role("button", name="Use this CSV", exact=True).wait_for(state="visible")
    status_column = page.get_by_role("combobox", name="Status column", exact=True)
    # Bring the field into view before opening its scroll-dismissed popover.
    status_column.scroll_into_view_if_needed()
    status_column.click()
    status_column.fill("Outcome")
    page.get_by_role("option", name="Outcome", exact=True).click()
    expect(page.get_by_role("combobox", name="Time column", exact=True)).to_have_value("Elapsed")
    expect(page.get_by_role("combobox", name="Count column", exact=True)).to_have_value("Quantity")
    page.get_by_role("button", name="Use this CSV", exact=True).click()
    expect(page.get_by_role("textbox", name="Dataset name", exact=True)).to_have_value(source.name)
    original = download(page, "Download data CSV", tmp_path / "original.csv")

    invalid = tmp_path / "invalid.csv"
    invalid.write_text(source.read_text().replace("20,F,1", "20,unknown,1"))
    with streamlit_run():
        page.get_by_role("region", name="CSV file", exact=True).locator(
            'input[type="file"]'
        ).set_input_files(invalid)
    expect(page.get_by_text("invalid.csv", exact=True)).to_be_visible()
    page.get_by_role("button", name="Use this CSV", exact=True).click()
    expect(page.get_by_role("alert")).to_contain_text("status", ignore_case=True)
    assert download(page, "Download data CSV", tmp_path / "after-invalid.csv") == original

    page.get_by_role("button", name="Dataset settings", exact=True).click()
    page.get_by_role("radio", name="AgGrid", exact=True).press("Space")
    grid = page.frame_locator("iframe")
    grid.get_by_role("gridcell", name="10", exact=True).dblclick()
    editor = grid.get_by_role("textbox", name="Input Editor", exact=True)
    editor.fill("12")
    editor.press("Enter")
    expect(grid.get_by_role("gridcell", name="12", exact=True)).to_be_visible()
    page.get_by_role("button", name="Return to analysis", exact=True).click()
    for model in ["Weibull", "Lognormal", "Gamma"]:
        remove = page.get_by_role("button", name="Remove " + model, exact=True)
        with streamlit_run():
            remove.click()
        expect(remove).to_have_count(0)
    page.get_by_role("button", name="Run analysis →", exact=True).click()
    before = assert_bundle(download(page, "Download analysis bundle ↓", tmp_path / "before.zip"))
    expect(page.get_by_text("What do these fit metrics mean?", exact=True)).not_to_be_visible()
    page.get_by_role("tab", name="Estimates & models", exact=True).click()
    expect(page.get_by_text("What do these fit metrics mean?", exact=True)).to_be_visible()
    expect(page.get_by_text("Fit quality", exact=True)).to_have_count(0)
    expect(page.get_by_text("fit percentage or a pass mark", exact=False)).not_to_be_visible()
    runs = saved_runs(tmp_path)
    matching = [run for run in runs if run["analysis_name"] == "CSV acceptance"]
    assert len(matching) == 1

    page.reload()
    search = page.get_by_role("textbox", name="Search project work", exact=True)
    search.fill("CSV acceptance")
    search.press("Enter")
    table = page.get_by_test_id("data-grid-canvas").first
    # Streamlit's canvas exposes a fallback table but not clickable DOM cells.
    expect(table.locator("table")).to_have_attribute("aria-rowcount", "2")
    expect(table).to_contain_text("CSV acceptance")
    table.press("Enter")
    table.press("Shift+Space")
    page.get_by_role("button", name="Open selected analysis", exact=True).click()
    expect(page.get_by_role("textbox", name="Analysis name", exact=True)).to_have_value(
        "CSV acceptance"
    )
    assert (
        assert_bundle(download(page, "Download analysis bundle ↓", tmp_path / "after.zip"))
        == before
    )
    assert saved_runs(tmp_path) == runs  # Reopening must not silently fit/save a new result.

    page.get_by_role("button", name="Create report from this analysis", exact=True).click()
    for label, value in [
        ("Report title", "Acceptance report"),
        ("Report notes", "CSV workflow verified"),
    ]:
        field = page.get_by_role("textbox", name=label, exact=True)
        field.fill(value)
        with streamlit_run():
            field.press("Tab")  # Commit Streamlit text fields before the next rerun.
    source_data = page.get_by_role("checkbox", name="Include source data", exact=True)
    with streamlit_run():
        source_data.press("Space")  # Its visible label covers the native checkbox input.
    expect(source_data).to_be_checked()
    page.get_by_role("button", name="Generate report", exact=True).click()
    pdf = download(page, "Download PDF", tmp_path / "report.pdf")
    html = download(page, "Download printable HTML", tmp_path / "report.html").decode()
    reader = PdfReader(io.BytesIO(pdf))
    text = "\n".join(sheet.extract_text() for sheet in reader.pages)
    for expected in [
        "Acceptance report",
        "CSV acceptance",
        "CSV workflow verified",
        "Exponential",
        "hours",
        "6 / 4 / 2",
        "38.5",
    ]:
        assert expected in text and expected in html
    assert matching[0]["id"] in html
    assert "Censored" in html and "Failed" in html

    page.reload()
    page.get_by_role("radio", name="Reports", exact=True).press("Space")
    assert download(page, "Download PDF", tmp_path / "saved-report.pdf") == pdf
    assert (
        download(page, "Download printable HTML", tmp_path / "saved-report.html").decode() == html
    )
