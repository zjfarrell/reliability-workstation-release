"""Project → searchable Parts / Systems → work belonging to the selected item."""

from copy import deepcopy

import pandas as pd
import streamlit as st

from organization import (
    assign,
    create_system,
    owner_key,
    owner_label,
    owners,
    unassigned,
)


def go(page, key=None):
    import project_ui as p

    if not p.save_editor():
        st.error(st.session_state.save_error)
        return
    state = st.session_state
    p.activate(state.project_path)
    state.project_overview = page == "overview"
    state.organization_page = page if page in {"part", "system", "assignment"} else None
    state.creating_analysis = False
    state.dataset_editor = False
    state.parts_page = False
    state.creating_item = None
    if page == "overview":
        state.project_page = "Overview"
    if key:
        kind, identity = key.split(":", 1)
        state[kind + "_choice_" + state.project_doc["id"]] = identity
        state[kind + "_reveal_" + state.project_doc["id"]] = identity
    st.rerun()


def navigation():
    import project_ui as p

    state = st.session_state
    state.setdefault("project_overview", False)
    state.project_selector_rendered = False
    with st.sidebar:
        p.project_selector()
        route = (
            "overview"
            if state.project_overview
            else state.get("organization_page") or (owner_key(p.active() or {}) or "").split(":")[0]
        )
        for title, page in [
            ("Project overview", "overview"),
            ("Parts", "part"),
            ("Systems", "system"),
        ]:
            if st.button(
                title,
                key="nav_" + page,
                width="stretch",
                type="primary" if page == route else "secondary",
            ):
                go(page)
        pending = unassigned(state.project_doc)
        if pending and st.button(
            f"Needs assignment ({len(pending)})", key="nav_assignment", width="stretch"
        ):
            go("assignment")
        current = owner_key(p.active() or {})
        if current in owners(state.project_doc) and not (
            state.project_overview or state.get("organization_page")
        ):
            st.divider()
            item = owners(state.project_doc)[current]
            if st.button("← " + item["name"], key="back_to_owner", width="stretch"):
                go(current.split(":")[0], current)
            st.caption(owner_label(state.project_doc, current))


def new_item(kind):
    import project_ui as p
    from parts import create_part

    state = st.session_state

    def dismiss():
        state.creating_item = None

    @st.dialog("Create a " + kind, on_dismiss=dismiss)
    def dialog():
        with st.form("new_" + kind):
            name = st.text_input(kind.title() + " name")
            a, b = st.columns(2)
            number = a.text_input(kind.title() + " number")
            revision = b.text_input(kind.title() + " revision")
            if st.form_submit_button("Create " + kind, type="primary"):
                doc = deepcopy(state.project_doc)
                try:
                    item = (create_part if kind == "part" else create_system)(
                        doc, name, number, revision
                    )
                    old = state.project_doc
                    state.project_doc = doc
                    if p.persist():
                        state.creating_item = None
                        state[kind + "_choice_" + doc["id"]] = item["id"]
                        state[kind + "_reveal_" + doc["id"]] = item["id"]
                        st.rerun()
                    state.project_doc = old
                    st.error(state.save_error)
                except ValueError as exc:
                    st.error(str(exc))

    dialog()


def details(item, kind):
    import project_ui as p

    with st.form(kind + "_details_" + item["id"]):
        a, b, c = st.columns([2, 1, 1])
        name = a.text_input("Name", item["name"])
        number = b.text_input("Number", item.get("number", ""))
        revision = c.text_input("Revision", item.get("revision", ""))
        description = st.text_area("Description", item.get("description", ""), height=90)
        if st.form_submit_button("Save " + kind + " details"):
            if not name.strip():
                st.error("Enter a name.")
            else:
                item.update(
                    name=name.strip(),
                    number=number.strip(),
                    revision=revision.strip(),
                    description=description,
                )
                if p.persist():
                    st.rerun()

    if kind == "part":
        from system_reliability import walk

        doc = st.session_state.project_doc
        for system in doc.get("systems", []):
            analysis = next((a for a in doc["analyses"] if a["id"] == system["analysis_id"]), None)
            instances = (
                [n for n in walk(analysis["settings"]["tree"]) if n.get("part_id") == item["id"]]
                if analysis
                else []
            )
            if instances:
                st.caption("Installed instances: " + ", ".join(n["name"] for n in instances))
                if st.button("Open " + system["name"], key="part_system_" + system["id"]):
                    go("system", "system:" + system["id"])


def work_table(key, category):
    import project_ui as p
    from model_library import WORKSPACES, overview_rows
    from model_library_ui import open_analysis

    doc = st.session_state.project_doc
    choices = [
        a
        for a in doc["analyses"]
        if owner_key(a) == key
        and (
            a["workspace"] == category
            if category in {"planning", "mission"}
            else a["workspace"] not in {"planning", "mission", "system"}
        )
    ]
    names = {
        "planning": ("test plan", "planning"),
        "mission": ("mission profile", "mission"),
        "analysis": ("analysis", "life"),
    }
    name, workspace = names[category]
    if st.button("New " + name, key="new_owned_" + category, type="primary"):
        p.begin_analysis(owner=key, kind=workspace)
    if not choices:
        st.caption("No " + ("analyses" if name == "analysis" else name + "s") + " yet.")
    else:
        query = st.text_input(
            "Search " + ("analyses" if name == "analysis" else name + "s"),
            key="work_search_" + key + "_" + category,
        )
        visible = [
            a
            for a in choices
            if query.casefold() in (a["name"] + " " + WORKSPACES[a["workspace"]]).casefold()
        ]
        statuses = {
            a["id"]: row["Result"]
            for a, row in zip(doc["analyses"], overview_rows(doc, p.store().runs()), strict=False)
        }
        rows = [
            {
                "Name": a["name"],
                "Type": WORKSPACES[a["workspace"]],
                "Result": statuses[a["id"]],
                "Data": next(d["name"] for d in doc["datasets"] if d["id"] == a["dataset_id"]),
            }
            for a in visible
        ]
        if rows:
            event = st.dataframe(
                pd.DataFrame(rows),
                hide_index=True,
                width="stretch",
                on_select="rerun",
                selection_mode="single-row",
                key="owned_work_" + key + "_" + category + "_" + "_".join(a["id"] for a in visible),
            )
            selection = event.selection.rows
            selected = visible[selection[0]] if selection else None
            if st.button(
                "Open selected " + name, key="open_owned_" + category, disabled=selected is None
            ):
                open_analysis(selected["id"])
        else:
            st.caption("No matches.")
    if category == "mission":
        owned = [p for p in doc.get("profiles", []) if owner_key(p) == key]
        if owned:
            st.caption("Saved operating profiles")
            st.dataframe(
                [
                    {
                        "Profile": p["name"],
                        "Version": p["revision"],
                        "Blocks": len(p["rows"]),
                        "Unit": p["unit"],
                    }
                    for p in owned
                ],
                hide_index=True,
                width="stretch",
            )
    if category == "analysis":
        free = [a for a in doc["analyses"] if owner_key(a) is None and a["workspace"] != "system"]
        if free:
            with st.popover("Assign existing work"):
                selected = st.multiselect(
                    "Unassigned analyses",
                    [a["id"] for a in free],
                    format_func=lambda i: next(a["name"] for a in free if a["id"] == i),
                )
                if st.button("Assign to this " + key.split(":")[0], disabled=not selected):
                    for a in free:
                        if a["id"] in selected:
                            assign(doc, a, key)
                    if p.persist():
                        st.rerun()


def library(kind):
    from parts_ui import model_panel, part_table

    state = st.session_state
    doc = state.project_doc
    st.caption(doc["name"])
    st.title(kind.title() + "s")
    if st.button("New " + kind, type="primary"):
        state.creating_item = kind
    if state.get("creating_item") == kind:
        new_item(kind)
    if not doc.get(kind + "s"):
        st.info("Create a " + kind + " to organize its analyses, test plans, and mission profiles.")
        return
    identity = part_table(doc, kind)
    if not identity:
        st.caption("Select a row to open the " + kind + ".")
        return
    key = kind + ":" + identity
    item = owners(doc)[key]
    st.subheader(item["name"])
    st.caption(
        " · ".join(
            x
            for x in [
                item.get("number"),
                "Revision " + item["revision"] if item.get("revision") else None,
            ]
            if x
        )
    )
    if kind == "part":
        detail, analyses, plans, profiles, models = st.tabs(
            ["Part details", "Analyses & data", "Test plans", "Mission profiles", "System model"]
        )
        with detail:
            details(item, kind)
        with models:
            model_panel(doc, item)
    else:
        diagram, analyses, plans, profiles, detail = st.tabs(
            [
                "System & diagrams",
                "Analyses & data",
                "Test plans",
                "Mission profiles",
                "System details",
            ]
        )
        with detail:
            details(item, kind)
        with diagram:
            from model_library_ui import open_analysis
            from system_ui import diagram_editor

            a = next(a for a in doc["analyses"] if a["id"] == item["analysis_id"])
            if st.button("Open system analysis"):
                open_analysis(a["id"])
            diagram_editor(a["id"])
    with analyses:
        work_table(key, "analysis")
    with plans:
        work_table(key, "planning")
    with profiles:
        work_table(key, "mission")
    if state.get("save_error"):
        st.error(state.save_error)


def assignments():
    import project_ui as p
    from organization import migrate

    doc = st.session_state.project_doc
    st.title("Needs assignment")
    pending = unassigned(doc)
    st.caption("Existing work is preserved. Assign each item to its Part or System.")
    if not pending:
        st.success("All work has an owner.")
        return
    available = owners(doc)
    if not available:
        st.info("Create a Part or System first.")
        return
    choices = {kind + ":" + a["id"]: (kind, a) for kind, a in pending}
    record = st.selectbox(
        "Existing work",
        list(choices),
        format_func=lambda k: choices[k][1]["name"] + " · " + choices[k][0],
    )
    key = st.selectbox("Belongs to", list(available), format_func=lambda k: owner_label(doc, k))
    if st.button("Assign", type="primary"):
        _kind, item = choices[record]
        assign(doc, item, key)
        migrate(doc)
        if p.persist():
            p.activate(st.session_state.project_path)
            st.rerun()
