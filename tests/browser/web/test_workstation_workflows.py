"""Core React workstation workflows. These lock in behaviour before the UI is rebuilt."""

import re

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.browser


def tree(page: Page):
    return page.get_by_role("navigation", name="Product tree")


def select_item(page: Page, name: str) -> None:
    tree(page).get_by_role("button", name=name).last.click()
    expect(page.get_by_role("heading", level=1, name=name, exact=True)).to_be_visible()


def open_tab(page: Page, name: str) -> None:
    page.get_by_role("navigation", name=re.compile(r" views$")).get_by_role(
        "button", name=name, exact=True
    ).click()


def expect_tab(page: Page, name: str) -> None:
    tabs = page.get_by_role("navigation", name=re.compile(r" views$"))
    expect(tabs.get_by_role("button", name=name, exact=True)).to_have_attribute(
        "aria-current", "page"
    )


def fit_life_data(page: Page) -> None:
    """From an open Life Data analysis: load the example observations, fit and save."""
    page.get_by_role("button", name="Load example").click()
    page.get_by_role("button", name="Run analysis").click()
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()
    page.get_by_role("button", name="Save current result").click()
    expect(page.get_by_role("button", name="Saved", exact=True)).to_be_visible()


def palette(page: Page):
    return page.get_by_role("complementary", name="Parts")


def designer(page: Page):
    return page.get_by_role("region", name="System diagram editor")


def start_method(page: Page, method: str) -> None:
    page.get_by_role("region", name="Analysis method catalog").get_by_role(
        "button", name=re.compile("^" + method)
    ).click()


def test_item_and_tab_selection_are_independent(page: Page, workstation_url: str):
    page.goto(workstation_url)
    expect(page.get_by_role("heading", level=1, name="Thermal management")).to_be_visible()

    select_item(page, "Coolant pump")
    expect_tab(page, "Overview")
    open_tab(page, "FMEA")
    expect(page.get_by_role("heading", name="Design FMEA")).to_be_visible()
    fmea_views = page.get_by_role("navigation", name="FMEA views")
    expect(fmea_views.get_by_role("button", name="Design", exact=True)).to_have_text(
        re.compile(r"Design\s*1$")
    )

    # Changing the item keeps the tab.
    select_item(page, "Flow sensor")
    expect_tab(page, "FMEA")
    expect(page.get_by_text("Low flow not detected").first).to_be_visible()

    # The system rolls up every installed part's rows.
    select_item(page, "Thermal management module")
    expect_tab(page, "FMEA")
    expect(fmea_views.get_by_role("button", name="Design", exact=True)).to_have_text(
        re.compile(r"Design\s*1[0-9]$")
    )

    # Changing the tab keeps the item.
    open_tab(page, "Analyses")
    expect(page.get_by_role("heading", level=1, name="Thermal management module")).to_be_visible()

    # Browser history restores both.
    page.go_back()
    expect_tab(page, "FMEA")
    expect(page.get_by_role("heading", level=1, name="Thermal management module")).to_be_visible()
    page.go_back()
    expect(page.get_by_role("heading", level=1, name="Flow sensor")).to_be_visible()
    expect_tab(page, "FMEA")


def test_life_data_fit_is_saved_to_the_part(page: Page, workstation_url: str):
    page.goto(workstation_url)
    select_item(page, "Coolant pump")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()

    # Inside a part, system-only methods are not offered and no owner is asked for.
    catalog = page.get_by_role("region", name="Analysis method catalog")
    expect(catalog.get_by_role("button", name=re.compile("^System Reliability"))).to_have_count(0)
    start_method(page, "Life Data")
    expect(page.get_by_role("heading", name="Life Data Analysis")).to_be_visible()
    expect(page.get_by_label("Part / System")).to_have_count(0)

    fit_life_data(page)

    open_tab(page, "Analyses")
    studies = page.get_by_role("table")
    expect(studies.get_by_text("1 saved result")).to_be_visible()
    open_tab(page, "Overview")
    expect(
        page.get_by_role("button", name=re.compile(r"Saved results\s*1\s*1 study"))
    ).to_be_visible()


def test_fmea_entry_to_analysis_and_back_with_evidence(page: Page, workstation_url: str):
    page.goto(workstation_url)
    select_item(page, "Coolant pump")
    open_tab(page, "FMEA")
    page.get_by_role("button", name="Run analysis", exact=True).click()
    expect(page.get_by_role("heading", name="Run analysis for DF-001")).to_be_visible()
    start_method(page, "Life Data")

    # The analysis keeps the FMEA entry it started from.
    expect(page.get_by_role("heading", name="Life Data Analysis")).to_be_visible()
    expect(page.get_by_role("button", name="Return to DF-001").first).to_be_visible()

    page.get_by_role("button", name="Load example").click()
    page.get_by_role("button", name="Run analysis").click()
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()
    evidence = page.locator(".evidence-link-form")
    expect(evidence.get_by_label("FMEA entry")).to_have_value("DF-001")
    evidence.get_by_label("Applicability to this entry").fill(
        "Endurance failures share the loss-of-flow criterion."
    )
    evidence.get_by_role("button", name="Save result and attach to DF-001").click()
    expect(evidence.get_by_role("button", name="Attached")).to_be_visible()

    evidence.get_by_role("button", name="Return to DF-001").click()
    expect_tab(page, "FMEA")
    expect(page.get_by_text("Evidence attached").first).to_be_visible()


def test_dataset_version_is_saved_for_the_part(page: Page, workstation_url: str):
    page.goto(workstation_url)
    select_item(page, "Coolant pump")
    open_tab(page, "Data")
    page.get_by_role("button", name="New dataset").click()
    page.get_by_role("menuitem", name="Life data").click()

    page.get_by_label("Dataset name").fill("Endurance batch A")
    page.get_by_label("Paste Dataset observations").fill(
        "Time,Status\n230,Failed\n410,Failed\n560,Failed\n900,Censored"
    )
    page.get_by_role("button", name="Read pasted table").click()
    page.get_by_role("button", name="Use imported data").click()
    page.get_by_role("button", name="Validate and preview").click()
    expect(page.get_by_text("4 rows · hours")).to_be_visible()
    page.get_by_role("button", name="Save dataset version").click()

    expect(page.locator(".library-toolbar").get_by_role("combobox").first).to_contain_text(
        "Endurance batch A · v1"
    )
    open_tab(page, "Overview")
    expect(page.get_by_role("button", name=re.compile(r"Datasets\s*1"))).to_be_visible()


def test_saved_result_goes_into_a_saved_report(page: Page, workstation_url: str):
    page.goto(workstation_url)
    select_item(page, "Coolant pump")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "Life Data")
    fit_life_data(page)

    open_tab(page, "Reports")
    page.get_by_role("checkbox", name=re.compile("Life Data")).first.check()
    page.get_by_label("Format").select_option("html")
    with page.expect_download() as download:
        page.get_by_role("button", name="Save and download").click()
    assert download.value.suggested_filename.endswith(".html")
    expect(page.get_by_role("link", name="Download saved report")).to_be_visible()


def test_renaming_a_part_updates_the_tree(page: Page, workstation_url: str):
    page.goto(workstation_url)
    select_item(page, "Reservoir")
    page.get_by_role("button", name="Edit details").click()
    page.get_by_label("Name", exact=True).fill("Expansion reservoir")
    page.get_by_role("button", name="Save", exact=True).click()

    expect(page.get_by_role("heading", level=1, name="Expansion reservoir")).to_be_visible()
    expect(tree(page).get_by_role("button", name="Expansion reservoir")).to_be_visible()
    expect(tree(page).get_by_role("button", name=re.compile("^Reservoir"))).to_have_count(0)


def test_project_rename_from_settings(page: Page, workstation_url: str):
    page.goto(workstation_url)
    page.get_by_role("button", name="Project settings").click()
    page.get_by_label("Project name").fill("Cooling programme")
    page.get_by_role("button", name="Save project name").click()
    expect(page.get_by_role("combobox", name="Project")).to_contain_text("Cooling programme")
    expect(tree(page).get_by_role("button", name=re.compile("^Cooling programme"))).to_be_visible()


def test_system_calculation_uses_the_part_model(page: Page, workstation_url: str):
    page.goto(workstation_url)
    select_item(page, "Coolant pump")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "Life Data")
    fit_life_data(page)

    open_tab(page, "Overview")
    page.get_by_role("button", name="Use as Part model").first.click()
    expect(page.get_by_role("cell", name="Selected", exact=True).first).to_be_visible()

    select_item(page, "Thermal management module")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    # Choose the part in the palette, then the place it goes.
    palette(page).get_by_role("button", name=re.compile("^Coolant pump")).click()
    page.get_by_role("button", name="Place Coolant pump in series here").first.click()
    expect(designer(page).get_by_role("button", name=re.compile("^Coolant pump"))).to_be_visible()
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()
    expect(designer(page).get_by_text(re.compile(r"R = \d+\.\d{2} %")).first).to_be_visible()
    page.get_by_role("button", name="Save current result").click()
    expect(page.get_by_role("button", name="Saved", exact=True)).to_be_visible()

    # The saved design now appears under the system in the product tree.
    expect(tree(page).get_by_role("button", name=re.compile("^Coolant pump")).first).to_be_visible()
    expect(tree(page).get_by_text("No saved design yet")).to_have_count(0)


def test_system_diagram_is_built_by_drag_and_drop(page: Page, workstation_url: str):
    page.goto(workstation_url)
    select_item(page, "Thermal management module")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    canvas = designer(page)

    # A gap puts a part in series.
    palette(page).get_by_role("button", name=re.compile("^Coolant pump")).drag_to(
        canvas.get_by_role("button", name=re.compile("^Add in series to System")).first
    )
    palette(page).get_by_role("button", name=re.compile("^Flow sensor")).drag_to(
        canvas.get_by_role("button", name=re.compile("^Add in series to System")).last
    )
    expect(
        canvas.get_by_role("button", name=re.compile("^(Coolant pump|Flow sensor)"))
    ).to_have_count(2)

    # Dropping onto a block puts the part in parallel with it.
    palette(page).get_by_role("button", name=re.compile("^Coolant pump")).drag_to(
        canvas.get_by_role("button", name=re.compile("^Coolant pump"))
    )
    expect(canvas.get_by_text("Redundancy group · Any 1 of 2")).to_be_visible()

    # The group's logic and K are edited from the selection bar.
    canvas.get_by_role("button", name=re.compile("^Redundancy group")).click()
    page.get_by_label("Logic").select_option("koon")
    expect(canvas.get_by_text("Redundancy group · 1 of 2 required")).to_be_visible()

    # Undo restores the previous diagram; Delete removes the selected block.
    page.get_by_role("button", name="Undo").click()
    expect(canvas.get_by_text("Redundancy group · Any 1 of 2")).to_be_visible()
    canvas.get_by_role("button", name=re.compile("^Flow sensor")).click()
    page.keyboard.press("Delete")
    expect(canvas.get_by_role("button", name=re.compile("^Flow sensor"))).to_have_count(0)
    expect(canvas.get_by_role("button", name=re.compile("^Coolant pump"))).to_have_count(2)


def test_groups_are_created_from_the_palette_and_from_a_selection(page: Page, workstation_url: str):
    page.goto(workstation_url)
    select_item(page, "Thermal management module")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    canvas = designer(page)

    # A new group from the palette starts empty and is filled one block at a time.
    palette(page).get_by_role("button", name=re.compile("^Parallel group")).click()
    page.get_by_role("button", name="Place parallel group in series here").first.click()
    expect(canvas.get_by_text("Empty group · drop parts or groups here")).to_be_visible()
    for _ in range(2):
        palette(page).get_by_role("button", name=re.compile("^Coolant pump")).drag_to(
            canvas.get_by_role(
                "button", name=re.compile("^Add a parallel branch to Parallel group")
            ).last
        )
    expect(canvas.get_by_text("Parallel group · Any 1 of 2")).to_be_visible()

    # Blocks side by side can be selected together and grouped.
    for part in ("Heat exchanger", "Filter assembly"):
        palette(page).get_by_role("button", name=re.compile("^" + part)).drag_to(
            canvas.get_by_role("button", name=re.compile("^Add in series to System")).last
        )
    canvas.get_by_role("button", name=re.compile("^Heat exchanger")).click()
    canvas.get_by_role("button", name=re.compile("^Filter assembly")).click(modifiers=["Shift"])
    expect(page.get_by_text("2 selected")).to_be_visible()
    page.get_by_role("button", name="Group as K of N").click()
    expect(canvas.get_by_text("K of N group · 1 of 2 required")).to_be_visible()

    # Dropping a new group onto a block puts that block inside it.
    palette(page).get_by_role("button", name=re.compile("^Series group")).drag_to(
        canvas.get_by_role("button", name=re.compile("^Filter assembly"))
    )
    expect(canvas.get_by_text("Series group · All required")).to_be_visible()


def test_parallel_branches_take_blocks_in_series_and_groups_accept_drops(
    page: Page, workstation_url: str
):
    page.goto(workstation_url)
    select_item(page, "Thermal management module")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    canvas = designer(page)

    # Two pumps in parallel.
    palette(page).get_by_role("button", name=re.compile("^Parallel group")).click()
    page.get_by_role("button", name="Place parallel group in series here").first.click()
    for _ in range(2):
        palette(page).get_by_role("button", name=re.compile("^Coolant pump")).click()
        page.get_by_role("button", name="Place Coolant pump as a new parallel branch").click()
    expect(canvas.get_by_text("Parallel group · Any 1 of 2")).to_be_visible()

    # The + beside a branch member puts a block in series within that branch.
    palette(page).get_by_role("button", name=re.compile("^Power connector")).click()
    page.get_by_role(
        "button", name="Place Power connector in series after Coolant pump"
    ).first.click()
    expect(canvas.get_by_text("Series group · All required")).to_be_visible()
    expect(canvas.get_by_text("Parallel group · Any 1 of 2")).to_be_visible()

    # Dropping on a group's background adds to the end of that group.
    palette(page).get_by_role("button", name=re.compile("^Filter assembly")).drag_to(
        canvas.get_by_text("Series group · All required")
    )
    series_group = canvas.locator(".sd-series:not(.sd-root)")
    expect(series_group.get_by_role("button", name=re.compile("^Filter assembly"))).to_be_visible()
    expect(
        series_group.get_by_role(
            "button", name=re.compile("^(Coolant pump|Power connector|Filter assembly)")
        )
    ).to_have_count(3)


def test_a_saved_system_is_placed_as_a_subsystem_and_opened(page: Page, workstation_url: str):
    page.goto(workstation_url)
    select_item(page, "Coolant pump")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "Life Data")
    fit_life_data(page)
    open_tab(page, "Overview")
    page.get_by_role("button", name="Use as Part model").first.click()
    expect(page.get_by_role("cell", name="Selected", exact=True).first).to_be_visible()

    # A second System with its own saved design: two pumps in parallel.
    tree(page).get_by_role("button", name=re.compile("^Thermal management")).first.click()
    page.get_by_role("button", name="New System").click()
    form = page.get_by_role("form", name="New System")
    form.get_by_label("Name").fill("Coolant loop")
    form.get_by_label("Number").fill("CL-1")
    form.get_by_role("button", name="Create system").click()
    select_item(page, "Coolant loop")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    palette(page).get_by_role("button", name=re.compile("^Parallel group")).click()
    page.get_by_role("button", name="Place parallel group in series here").first.click()
    for _ in range(2):
        palette(page).get_by_role("button", name=re.compile("^Coolant pump")).click()
        page.get_by_role("button", name="Place Coolant pump as a new parallel branch").click()
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()
    page.get_by_role("button", name="Save current result").click()
    expect(page.get_by_role("button", name="Saved", exact=True)).to_be_visible()

    # The module places the loop as a subsystem pinned to that design.
    select_item(page, "Thermal management module")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    loop = palette(page).get_by_role("button", name=re.compile("^Coolant loop"))
    expect(loop).to_contain_text("Design")
    loop.click()
    page.get_by_role("button", name="Place Coolant loop in series here").first.click()
    block = designer(page).get_by_role("button", name=re.compile("^Subsystem · CL-1"))
    expect(block).to_contain_text("Design · ")
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()
    expect(block.get_by_text(re.compile(r"R = \d+\.\d{2} %"))).to_be_visible()
    page.get_by_role("button", name="Save current result").click()
    expect(page.get_by_role("button", name="Saved", exact=True)).to_be_visible()

    # The loop now sits under the module in the product tree, not beside it.
    module = tree(page).get_by_role("group", name="Thermal management module")
    expect(module.get_by_role("group", name="Coolant loop subsystem")).to_be_visible()

    # The block opens the pinned design, with a path back to the module.
    block.click()
    page.get_by_role("button", name="Open subsystem").click()
    trail = page.get_by_role("navigation", name="Subsystem path")
    expect(trail.get_by_role("link", name="Thermal management module")).to_be_visible()
    expect(trail.get_by_text("Coolant loop")).to_be_visible()
    expect(designer(page).get_by_text(re.compile("^Parallel group · Any 1 of 2"))).to_be_visible()


def test_system_tabs_share_one_design_and_allocations_start_from_it(
    page: Page, workstation_url: str
):
    page.goto(workstation_url)
    select_item(page, "Coolant pump")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "Life Data")
    fit_life_data(page)
    open_tab(page, "Overview")
    page.get_by_role("button", name="Use as Part model").first.click()
    expect(page.get_by_role("cell", name="Selected", exact=True).first).to_be_visible()

    # The diagram, its modes and its reliability are tabs of the System, sharing one draft.
    select_item(page, "Thermal management module")
    open_tab(page, "Block diagram")
    palette(page).get_by_role("button", name=re.compile("^Parallel group")).click()
    page.get_by_role("button", name="Place parallel group in series here").first.click()
    for _ in range(2):
        palette(page).get_by_role("button", name=re.compile("^Coolant pump")).click()
        page.get_by_role("button", name="Place Coolant pump as a new parallel branch").click()
    page.get_by_role("button", name="Add mode").click()
    page.get_by_label("Mode name").fill("Spare")
    open_tab(page, "System reliability")
    open_tab(page, "Block diagram")
    expect(designer(page).get_by_text("Parallel group · Any 1 of 2")).to_be_visible()
    expect(modes_bar(page).get_by_role("button", name="Spare")).to_be_visible()
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()
    page.get_by_role("button", name="Save current result").click()
    expect(page.get_by_role("button", name="Saved", exact=True)).to_be_visible()
    open_tab(page, "System reliability")
    expect(page.get_by_label("Confidence (%)")).to_be_visible()
    open_tab(page, "Overview")
    expect(page.get_by_role("button", name="Open system reliability")).to_have_count(0)

    # A new allocation starts from the saved diagram.
    open_tab(page, "Tests & requirements")
    page.get_by_role("button", name="New allocation").click()
    start_method(page, "Reliability Allocation")
    expect(designer(page).get_by_text("Parallel group · Any 1 of 2")).to_be_visible()


def new_mission(page: Page, phases: list[str]) -> None:
    """Creates a mission from the sidebar with phases of these names, one year each."""
    tree(page).get_by_role("button", name="New mission").click()
    expect(page.get_by_role("heading", level=1, name="New mission")).to_be_visible()
    open_tab(page, "Phases")
    for i, name in enumerate(phases):
        if i:
            page.get_by_role("button", name="Add phase").click()
        page.get_by_label(f"Phase {i + 1} name").fill(name)
    page.get_by_role("button", name="Save phases").click()
    expect(page.get_by_role("button", name="Save phases")).to_be_disabled()


def pinned_pump_model(page: Page, warm: str) -> None:
    """Fits the coolant pump, pins the fit as its model and sets a warm spare estimate."""
    select_item(page, "Coolant pump")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "Life Data")
    fit_life_data(page)
    open_tab(page, "Overview")
    page.get_by_role("button", name="Use as Part model").first.click()
    expect(page.get_by_role("cell", name="Selected", exact=True).first).to_be_visible()
    form = page.get_by_role("form", name="Warm model")
    form.get_by_role("combobox").first.select_option("estimate")
    form.get_by_label("Multiplier on the operating rate").fill(warm)
    form.get_by_label("Basis").fill("Engineering judgment")
    form.get_by_role("button", name="Save warm model").click()
    expect(form.get_by_role("button", name="Save warm model")).to_be_disabled()


def pump_pair(page: Page) -> None:
    palette(page).get_by_role("button", name=re.compile("^Parallel group")).click()
    page.get_by_role("button", name="Place parallel group in series here").first.click()
    for _ in range(2):
        palette(page).get_by_role("button", name=re.compile("^Coolant pump")).click()
        page.get_by_role("button", name="Place Coolant pump as a new parallel branch").click()


def standby_pair(page: Page) -> None:
    """Two coolant pumps in a standby group with a perfect switch."""
    palette(page).get_by_role("button", name=re.compile("^Standby group")).click()
    page.get_by_role("button", name="Place standby group in series here").first.click()
    for _ in range(2):
        palette(page).get_by_role("button", name=re.compile("^Coolant pump")).click()
        page.get_by_role("button", name="Place Coolant pump as a new parallel branch").click()
    designer(page).get_by_role("button", name=re.compile("^Standby group · 1 active")).click()
    page.get_by_label("Switch probability").fill("1")
    page.get_by_label("Switch basis").fill("Perfect switching")


def modes_bar(page: Page):
    return page.get_by_role("navigation", name="Modes")


def block(page: Page, name: str, index: int = 0):
    return designer(page).get_by_role("button", name=re.compile("^" + name)).nth(index)


def test_a_mission_phase_puts_a_spare_in_warm_standby(page: Page, workstation_url: str):
    page.goto(workstation_url)
    pinned_pump_model(page, "0.5")
    # A mission's phases each run in a mode of their own name.
    new_mission(page, ["Launch", "Standby cruise"])

    select_item(page, "Thermal management module")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    standby_pair(page)
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()

    # The diagram lists the phase modes; it runs them as Nominal until they are changed.
    modes_bar(page).get_by_role("button", name="Standby cruise").click()
    expect(page.get_by_text(re.compile("^As Nominal until changed"))).to_be_visible()
    block(page, "Coolant pump", 1).click()
    page.get_by_label("Coolant pump in Standby cruise: state").select_option("warm")
    expect(page.get_by_text(re.compile("^As Nominal until changed"))).to_have_count(0)
    expect(block(page, "Coolant pump", 1)).to_contain_text("Waits warm")
    # During launch the pumps are not needed, so the group is dimmed there.
    modes_bar(page).get_by_role("button", name="Launch").click()
    expect(block(page, "Coolant pump", 1)).to_contain_text("Waits hot")
    designer(page).get_by_role("button", name=re.compile("^Standby group · 1 active")).click()
    page.get_by_label("Standby group requirement in Launch").select_option("none")
    expect(designer(page).locator(".sd-dim")).to_have_count(1)

    open_tab(page, "System reliability")
    page.get_by_label("Mission", exact=True).select_option(label="New mission")
    results = page.get_by_role("region", name="Mission phase results")
    expect(results.get_by_role("cell", name="Standby cruise").first).to_be_visible()
    expect(results.get_by_role("cell", name="Launch", exact=True).first).to_be_visible()
    expect(results.get_by_role("cell", name=re.compile("^On · not required"))).to_be_visible()
    # The standby group is one element: its failure is the only cut set once it is needed.
    ranked = page.get_by_role("table", name="Element importance")
    expect(ranked.get_by_role("rowheader", name="Standby group")).to_be_visible()
    cuts = page.get_by_role("table", name="Minimal cut sets")
    expect(
        cuts.get_by_role("row", name=re.compile("^Standby cruise 1 Standby group"))
    ).to_be_visible()
    page.get_by_role("button", name="Save current result").click()
    expect(page.get_by_role("button", name="Saved", exact=True)).to_be_visible()

    # The mission lists the result; editing its phases makes the result's version older.
    tree(page).get_by_role("button", name="New mission").last.click()
    page.get_by_role("button", name=re.compile("^Results")).click()
    expect(page.get_by_role("cell", name="Thermal management module")).to_be_visible()
    expect(page.get_by_role("cell", name="Current")).to_be_visible()
    page.get_by_role("button", name=re.compile("^Phases")).click()
    page.get_by_label("Launch duration").fill("2")
    page.get_by_role("button", name="Save phases").click()
    page.get_by_role("button", name=re.compile("^Results")).click()
    expect(page.get_by_role("cell", name="v2")).to_be_visible()


def test_a_standby_group_switches_in_a_warm_spare(page: Page, workstation_url: str):
    page.goto(workstation_url)
    pinned_pump_model(page, "0.5")
    select_item(page, "Thermal management module")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    palette(page).get_by_role("button", name=re.compile("^Standby group")).click()
    page.get_by_role("button", name="Place standby group in series here").first.click()
    for _ in range(2):
        palette(page).get_by_role("button", name=re.compile("^Coolant pump")).click()
        page.get_by_role("button", name="Place Coolant pump as a new parallel branch").click()
    group = designer(page).get_by_role("button", name=re.compile("^Standby group · 1 active"))
    expect(group).to_have_text(re.compile("1 active \\+ 1 spare"))
    group.click()
    expect(page.get_by_text("enter the switch's probability of success.")).to_be_visible()
    page.get_by_label("Switch probability").fill("0.9")
    page.get_by_label("Switch basis").fill("Vendor data")
    expect(group).to_have_text(re.compile("switch 0.9 stated"))

    # The first member is the active unit; the spare waits hot until it is set to wait warm.
    expect(block(page, "Coolant pump", 1)).to_contain_text("Waits hot")
    expect(
        page.get_by_label("Standby group requirement in Nominal").locator("option")
    ).to_have_count(2)
    block(page, "Coolant pump", 1).click()
    spare = page.get_by_label("Coolant pump in Nominal: state")
    expect(spare.locator("option")).to_have_text(
        ["Hot spare", "Warm spare", "Cold spare", "Off spare"]
    )
    spare.select_option("warm")
    expect(block(page, "Coolant pump", 1)).to_contain_text("Waits warm")
    # As a parallel group the dormant spare would never be switched in, so the mode is refused.
    group.click()
    page.get_by_label("Logic").select_option("parallel")
    expect(page.get_by_text(re.compile("does not switch spares in"))).to_be_visible()
    page.get_by_role("button", name="Undo").click()

    open_tab(page, "System reliability")
    expect(page.get_by_role("cell", name="Switch 0.9 stated")).to_be_visible()
    expect(page.get_by_role("cell", name="1 active + 1 spare", exact=True)).to_be_visible()
    ranked = page.get_by_role("table", name="Element importance")
    expect(ranked.get_by_role("rowheader", name="Standby group")).to_be_visible()


def test_a_subsystem_follows_its_parents_mode_by_name(page: Page, workstation_url: str):
    page.goto(workstation_url)
    pinned_pump_model(page, "0.25")
    new_mission(page, ["Cruise"])

    # The loop's design defines a Cruise mode with its spare pump waiting warm.
    tree(page).get_by_role("button", name=re.compile("^Thermal management")).first.click()
    page.get_by_role("button", name="New System").click()
    form = page.get_by_role("form", name="New System")
    form.get_by_label("Name").fill("Coolant loop")
    form.get_by_label("Number").fill("CL-1")
    form.get_by_role("button", name="Create system").click()
    select_item(page, "Coolant loop")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    standby_pair(page)
    modes_bar(page).get_by_role("button", name="Cruise").click()
    block(page, "Coolant pump", 1).click()
    page.get_by_label("Coolant pump in Cruise: state").select_option("warm")
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()
    page.get_by_role("button", name="Save current result").click()
    expect(page.get_by_role("button", name="Saved", exact=True)).to_be_visible()

    # In the module's Cruise phase the loop runs its own Cruise mode, unless the module chooses another.
    select_item(page, "Thermal management module")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    palette(page).get_by_role("button", name=re.compile("^Coolant loop")).click()
    page.get_by_role("button", name="Place Coolant loop in series here").first.click()
    open_tab(page, "System reliability")
    page.get_by_label("Mission", exact=True).select_option(label="New mission")
    results = page.get_by_role("region", name="Mission phase results")
    expect(results.get_by_text("On · spare waits warm · switch 1").first).to_be_visible()
    open_tab(page, "Block diagram")
    modes_bar(page).get_by_role("button", name="Cruise").click()
    designer(page).get_by_role("button", name=re.compile("^Subsystem · CL-1")).click()
    subsystem = page.get_by_label("Coolant loop in Cruise: subsystem mode")
    expect(subsystem).to_have_value("")
    expect(subsystem.locator("option:checked")).to_have_text("Same name · Cruise")
    subsystem.select_option(label="On")
    open_tab(page, "System reliability")
    expect(results.get_by_text("On · spare waits warm · switch 1")).to_have_count(0)
    expect(results.get_by_text("On · spare waits hot · switch 1").first).to_be_visible()


def test_a_part_runs_its_own_version_of_a_mission_profile(page: Page, workstation_url: str):
    page.goto(workstation_url)
    pinned_pump_model(page, "0.5")
    # A library profile at half duty, repeated through a one-phase mission.
    tree(page).get_by_role("button", name=re.compile("^Profile library")).click()
    page.get_by_role("button", name="New profile").click()
    page.get_by_label("Profile name").fill("Orbit")
    page.get_by_label("Profile blocks row 1 Duty").fill("0.5")
    page.get_by_role("button", name="Save profile").click()
    expect(page.get_by_role("button", name="Save new version")).to_be_disabled()
    new_mission(page, ["Orbit operations"])
    page.get_by_label("Orbit operations profile").select_option(label="Orbit · v1")
    page.get_by_role("button", name="Save phases").click()
    expect(page.get_by_role("button", name="Save phases")).to_be_disabled()

    # The pump runs the orbit at twice the duty.
    select_item(page, "Coolant pump")
    open_tab(page, "Profiles")
    page.get_by_label("Orbit for this part").select_option("adjust")
    page.get_by_label("Orbit Duty scale").fill("2")
    blocks = page.get_by_role("table", name="Orbit blocks for this part")
    expect(blocks.get_by_role("cell", name="0.5 → 1")).to_be_visible()
    page.get_by_role("button", name="Save profiles").click()
    expect(page.get_by_role("button", name="Save profiles")).to_be_disabled()
    expect(page.get_by_label("Orbit for this part")).to_have_value("adjust")

    # Placed pumps carry the change; results name the profile each one ran.
    select_item(page, "Thermal management module")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    pump_pair(page)
    expect(page.get_by_text("Orbit: Adjusted · Duty × 2").first).to_be_visible()
    open_tab(page, "System reliability")
    page.get_by_label("Mission", exact=True).select_option(label="New mission")
    results = page.get_by_role("region", name="Mission phase results")
    expect(results.get_by_text("Orbit · adjusted").first).to_be_visible()


def test_a_mission_requirement_reaches_search_and_test_plans(page: Page, workstation_url: str):
    page.goto(workstation_url)
    new_mission(page, ["Orbit operations"])
    open_tab(page, "Overview")
    page.get_by_label("Required reliability (%)").fill("99")
    page.get_by_role("button", name="Save requirement").click()
    expect(page.get_by_role("button", name="Save requirement")).to_be_disabled()
    expect(page.get_by_text("99.00%")).to_be_visible()

    # Search finds the mission by its phases.
    select_item(page, "Coolant pump")
    page.get_by_role("searchbox", name=re.compile("Search this project")).fill("operations")
    page.get_by_role("button", name=re.compile("^Mission")).click()
    expect(page.get_by_role("heading", level=1, name="New mission")).to_be_visible()

    # A test plan cites the mission: its length is the operating life and its requirement the target.
    select_item(page, "Coolant pump")
    open_tab(page, "Tests & requirements")
    page.get_by_role("button", name="New test plan").click()
    start_method(page, "Test Planning")
    page.get_by_label("Mission", exact=True).select_option(label="New mission · R 99%")
    expect(page.get_by_label("Target reliability (%)")).to_have_value("99")
    expect(page.get_by_label("Operating life")).to_be_disabled()
    expect(page.get_by_label("Test conditions")).to_have_value("Mission: New mission")


def test_an_allocation_flows_down_to_a_subsystem(page: Page, workstation_url: str):
    page.goto(workstation_url)
    pinned_pump_model(page, "0.5")
    tree(page).get_by_role("button", name=re.compile("^Thermal management")).first.click()
    page.get_by_role("button", name="New System").click()
    form = page.get_by_role("form", name="New System")
    form.get_by_label("Name").fill("Coolant loop")
    form.get_by_label("Number").fill("CL-1")
    form.get_by_role("button", name="Create system").click()
    select_item(page, "Coolant loop")
    open_tab(page, "Analyses")
    page.get_by_role("button", name="New analysis", exact=True).click()
    start_method(page, "System Reliability")
    pump_pair(page)
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()
    page.get_by_role("button", name="Save current result").click()
    expect(page.get_by_role("button", name="Saved", exact=True)).to_be_visible()

    select_item(page, "Thermal management module")
    open_tab(page, "Block diagram")
    palette(page).get_by_role("button", name=re.compile("^Coolant loop")).click()
    page.get_by_role("button", name="Place Coolant loop in series here").first.click()
    expect(page.get_by_text("Live preview · not saved")).to_be_visible()
    page.get_by_role("button", name="Save current result").click()
    expect(page.get_by_role("button", name="Saved", exact=True)).to_be_visible()

    # The module's allocation treats the loop as one element and lists its target.
    open_tab(page, "Tests & requirements")
    page.get_by_role("button", name="New allocation").click()
    start_method(page, "Reliability Allocation")
    page.get_by_label("System target reliability (%)").fill("90")
    expect(page.get_by_role("cell", name="Subsystem", exact=True)).to_be_visible()
    page.get_by_role("button", name="Save current result").click()
    expect(page.get_by_role("button", name="Saved", exact=True)).to_be_visible()
    page.get_by_role("button", name="Open Coolant loop").click()

    # The loop's own prediction is assessed against the allocated target.
    expect(page.get_by_role("heading", level=1, name="Coolant loop", exact=True)).to_be_visible()
    open_tab(page, "System reliability")
    target = page.get_by_label("Allocated System target")
    target.select_option(index=1)
    expect(page.get_by_text("System revision:", exact=False)).to_be_visible()
    expect(page.get_by_text(re.compile("^Predicted lower bound"))).to_be_visible()
