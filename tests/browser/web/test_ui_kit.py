"""Behaviour of the shared UI components, exercised on the component gallery (?view=kit)."""

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.browser


def last_action(page: Page):
    return page.get_by_role("status").filter(has_text="Last action")


def test_menus_work_by_mouse_and_keyboard(page: Page, workstation_url: str):
    page.goto(workstation_url + "/?view=kit")
    trigger = page.get_by_role("button", name="New dataset", exact=True).first
    expect(trigger).to_have_attribute("aria-expanded", "false")
    trigger.click()
    menu = page.get_by_role("menu", name="New dataset")
    expect(menu.get_by_role("menuitem", name="Life data")).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(menu.get_by_role("menuitem", name="ALT · one stress")).to_be_focused()
    page.keyboard.press("End")
    page.keyboard.press("Enter")
    expect(menu).to_have_count(0)
    expect(last_action(page)).to_contain_text("New repairable")

    trigger.click()
    page.keyboard.press("Escape")
    expect(page.get_by_role("menu")).to_have_count(0)


def test_table_rows_open_and_row_menus_do_not(page: Page, workstation_url: str):
    page.goto(workstation_url + "/?view=kit")
    table = page.get_by_role("table", name="FMEA rows for Coolant pump")
    table.get_by_role("row").filter(has_text="SUP-001").get_by_role("cell").nth(1).click()
    expect(last_action(page)).to_contain_text("Open SUP-001")

    table.get_by_role("button", name="More actions for DF-001").click()
    page.get_by_role("menuitem", name="Attach existing result").click()
    expect(last_action(page)).to_contain_text("Attach to DF-001")

    # The first cell is a real button, so rows are reachable by keyboard.
    table.get_by_role("button", name="PF-002", exact=True).focus()
    page.keyboard.press("Enter")
    expect(last_action(page)).to_contain_text("Open PF-002")


def test_controls_are_named_and_disabled_states_hold(page: Page, workstation_url: str):
    page.goto(workstation_url + "/?view=kit")
    expect(page.get_by_role("button", name="Project settings")).to_be_visible()
    expect(page.get_by_role("button", name="Save result").nth(1)).to_be_disabled()
    expect(page.get_by_label("Confidence (%)")).to_have_value("120")
    expect(page.get_by_text("Use a value between 0.01 and 99.99.")).to_be_visible()
    page.get_by_role("navigation", name="Coolant pump views").get_by_role(
        "button", name="Analyses"
    ).click()
    expect(
        page.get_by_role("navigation", name="Coolant pump views").get_by_role(
            "button", name="Analyses"
        )
    ).to_have_attribute("aria-current", "page")
