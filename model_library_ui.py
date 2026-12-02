"""Shared model selection and deliberate source navigation."""

from copy import deepcopy

import pandas as pd
import streamlit as st

from model_library import (
    create_duration,
    create_maintenance,
    duration_source,
    label,
    maintenance_source,
    overview_rows,
)
from workflow_ui import section


def model_picker(title, sources, selected, widget_key, manual=None, empty=None):
    options = ([empty] if empty else []) + ([manual] if manual else []) + list(sources)
    if st.session_state.get(widget_key) not in options:
        st.session_state[widget_key] = selected if selected in options else options[0]
    from organization import owner_key, owner_label

    doc = st.session_state.project_doc
    analyses = {a["id"]: a for a in doc["analyses"]}
    labels = {
        k: owner_label(doc, owner_key(analyses.get(sources[k].get("analysis_id"), {})))
        + " · "
        + label(sources[k])
        for k in sources
    }
    return st.selectbox(
        title,
        options,
        key=widget_key,
        format_func=lambda k: k if k in {manual, empty} else labels[k],
    )


def commit_navigation(doc):
    import project_ui as projects

    state = st.session_state
    previous = state.project_doc
    state.project_doc = doc
    if projects.persist():
        projects.activate(state.project_path)
        state.project_overview = False
        state.organization_page = None
        state.creating_analysis = False
        st.rerun()
    state.project_doc = previous
    st.error(state.save_error)


def open_analysis(analysis_id, *, remember=False, workspace=None):
    import project_ui as projects

    if not projects.save_editor():
        st.error(st.session_state.save_error)
        return
    doc = deepcopy(st.session_state.project_doc)
    if not any(a["id"] == analysis_id for a in doc["analyses"]):
        st.error(
            "The source analysis is unavailable in this project. The pinned result is retained."
        )
        return
    if remember and (analysis_id != doc["active_analysis"] or workspace != projects.workspace()):
        state = st.session_state
        previous = state.get("source_return_stack", [])
        stack = [x for x in previous if x["project_id"] == doc["id"]]
        stack.append(
            {
                "project_id": doc["id"],
                "analysis_id": doc["active_analysis"],
                "source_id": analysis_id,
                "workspace": projects.workspace(),
                "source_workspace": workspace,
            }
        )
        state.source_return_stack = stack
    doc["active_analysis"] = analysis_id
    target = next(a for a in doc["analyses"] if a["id"] == analysis_id)
    if workspace and workspace != target.get("workspace", "life"):
        from projects import change_alt_mode, change_physics_mode, change_repairable_mode

        for group, change in [
            ("alt_modes", change_alt_mode),
            ("physics_modes", change_physics_mode),
            ("repairable_modes", change_repairable_mode),
        ]:
            if workspace in target.get(group, {}):
                change(doc, target, workspace)
                break
    commit_navigation(doc)


def use_model(ref, widget_key):
    import project_ui as projects
    from mission_workspace_ui import handoff

    run = projects.store().get_run(ref["run_id"])
    if run:
        from result_records import record_tables

        with st.expander("Saved evidence and software"):
            for title, rows in record_tables(run):
                st.caption(title)
                st.dataframe(
                    pd.DataFrame(rows, columns=["Record", "Value"]),
                    hide_index=True,
                    width="stretch",
                )
        handoff(run, ref["model"], widget_key + "_mission")
    destinations = []
    for name, adapter, create, description in [
        (
            "maintenance",
            maintenance_source,
            create_maintenance,
            "Age replacement · pinned fit · point estimates only",
        ),
        (
            "duration",
            duration_source,
            create_duration,
            "Zero-failure test · fixed Weibull shape"
            + (" and acceleration" if ref["workspace"] == "alt" else "")
            + " · enter the operating life",
        ),
    ]:
        try:
            adapter(ref)
        except ValueError:
            continue
        destinations.append((name, create, description))
    if not destinations:
        return
    with section("Use this model"):
        for col, (name, create, description) in zip(
            st.columns(len(destinations)), destinations, strict=False
        ):
            with col:
                st.caption(description + " · " + ref["unit"])
                if st.button(
                    "Create " + name + " plan",
                    key=widget_key + "_" + name,
                    disabled=bool(st.session_state.get("save_error")),
                ):
                    if projects.save_editor():
                        try:
                            commit_navigation(create(st.session_state.project_doc, ref))
                        except ValueError as exc:
                            st.error(str(exc))
                    else:
                        st.error(st.session_state.save_error)


def return_to_destination():
    import project_ui as projects

    state = st.session_state
    stack = state.get("source_return_stack", [])
    if not stack:
        return
    entry = stack[-1]
    doc = state.project_doc
    if (
        entry["project_id"] != doc["id"]
        or entry["source_id"] != doc["active_analysis"]
        or (entry.get("source_workspace") and entry["source_workspace"] != projects.workspace())
    ):
        return
    target = next((a for a in doc["analyses"] if a["id"] == entry["analysis_id"]), None)
    if target and st.sidebar.button("Return to " + target["name"], key="return_to_destination"):
        if projects.save_editor():
            state.source_return_stack = stack[:-1]
            open_analysis(target["id"], workspace=entry["workspace"])
        else:
            st.error(state.save_error)


def copied_source(source, widget_key, *, modified=False, prefix=None):
    import project_ui as projects

    source_actions(
        source,
        destination=projects.workspace(),
        widget_key=widget_key,
        prefix=prefix,
        modified=modified,
    )


def source_actions(
    source, destination="maintenance", widget_key="source", prefix=None, modified=False
):
    import project_ui as projects
    from source_tracking import parameter_rows, source_status, updated_settings

    state = st.session_state
    status = source_status(source, projects.store().runs(), state.project_doc, destination)
    st.caption(("Modified copy · " if modified else "") + status["message"] + " · " + label(source))
    if st.button("Open source analysis", key=widget_key + "_open", disabled=not status["can_open"]):
        open_analysis(status["analysis_id"], remember=True, workspace=status["workspace"])
    candidate = status["candidate"]
    if not candidate:
        return
    settings = {k: state.get("p_" + k, v) for k, v in projects.active()["settings"].items()}
    try:
        _, notes = updated_settings(settings, candidate, destination, prefix)
        blocked = None
    except ValueError as exc:
        notes = []
        blocked = str(exc)
    with st.expander("Review source update"):
        before, after = parameter_rows(source), parameter_rows(candidate)
        current = (
            settings[prefix + "_parameters"][settings[prefix + "_model"]]
            if modified and prefix
            else None
        )
        rows = [
            {
                "Parameter": k,
                "Pinned": str(before.get(k, "—")),
                **({"Your copy": str(current.get(k, "—"))} if current is not None else {}),
                "New": str(after.get(k, "—")),
            }
            for k in dict.fromkeys([*before, *(current or {}), *after])
        ]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption(
            source["unit"] + " → " + candidate["unit"] + " · New run " + candidate["run_id"][:8]
        )
        for note in notes:
            st.caption(note)
        if blocked:
            st.caption(blocked)
        if st.button(
            "Update to newer fit", key=widget_key + "_update", disabled=blocked is not None
        ):
            if not projects.save_editor():
                st.error(state.save_error)
                return
            doc = deepcopy(state.project_doc)
            analysis = next(a for a in doc["analyses"] if a["id"] == doc["active_analysis"])
            analysis["settings"], _ = updated_settings(
                analysis["settings"], candidate, destination, prefix
            )
            # Selectors must remount at the newly pinned version, not reapply the old one.
            for name in list(state):
                if name.startswith(("choose_mission_model_", "explorer_source_", "stress_source_")):
                    state.pop(name, None)
            commit_navigation(doc)


def render_overview():
    import project_ui as projects

    state = st.session_state
    with st.sidebar:
        projects.project_selector()
        if (
            state.get("visited_analysis")
            and st.button("Return to analysis", disabled=projects.active() is None)
            and projects.save_editor()
        ):
            projects.activate(state.project_path)
            state.project_overview = False
            st.rerun()
    page = st.sidebar.radio(
        "Project page", ["Overview", "Project Settings", "Reports"], key="project_page"
    )
    st.title(state.project_doc["name"])
    if page == "Project Settings":
        projects.project_management()
    elif page == "Reports":
        st.subheader("Project reports")
        projects.reports_tab()
    else:
        render_summary()
    if state.get("save_error"):
        st.error(state.save_error)
        import json

        st.download_button(
            "Download unsaved draft",
            json.dumps(state.project_doc, indent=2),
            "unsaved-project.json",
            "application/json",
        )
        if st.button("Reload saved project"):
            projects.activate(state.project_path)
            st.rerun()


def render_summary():
    import project_ui as projects
    from organization import owner_key, owner_label, unassigned
    from organization_ui import go

    doc = st.session_state.project_doc
    st.caption("Project overview")
    a, b, c, d = st.columns(4)
    a.metric("Parts", len(doc.get("parts", [])))
    b.metric("Systems", len(doc.get("systems", [])))
    c.metric(
        "Analyses",
        len([a for a in doc["analyses"] if a["workspace"] not in {"planning", "mission"}]),
    )
    d.metric("Test plans", len([a for a in doc["analyses"] if a["workspace"] == "planning"]))
    a, b = st.columns(2)
    if a.button("Browse parts", width="stretch"):
        go("part")
    if b.button("Browse systems", width="stretch"):
        go("system")
    pending = unassigned(doc)
    if pending:
        st.info(
            str(len(pending))
            + " existing items need a Part or System. Their data and saved results are preserved."
        )
        if st.button("Assign existing work"):
            go("assignment")
    if doc.get("example_note"):
        st.caption(doc["example_note"])
    st.subheader("Project work")
    search, types = st.columns([2, 1])
    query = search.text_input("Search project work", placeholder="Part, system, or analysis name")
    rows = [
        dict({"Belongs to": owner_label(doc, owner_key(a))}, **row)
        for a, row in zip(
            doc["analyses"], overview_rows(doc, projects.store().runs()), strict=False
        )
    ]
    chosen_type = types.selectbox(
        "Filter by type", ["All types"] + sorted({r["Type"] for r in rows})
    )
    pairs = [
        (a, r)
        for a, r in zip(doc["analyses"], rows, strict=False)
        if query.casefold() in " ".join(r.values()).casefold()
        and (chosen_type == "All types" or r["Type"] == chosen_type)
    ]
    if pairs:
        event = st.dataframe(
            pd.DataFrame([r for a, r in pairs]),
            hide_index=True,
            width="stretch",
            on_select="rerun",
            selection_mode="single-row",
            column_order=["Belongs to", "Analysis", "Type", "Result", "Source status"],
            key="project_work_" + doc["id"] + "_" + "_".join(a["id"] for a, r in pairs),
        )
        selected = pairs[event.selection.rows[0]][0] if event.selection.rows else None
        if st.button("Open selected analysis", disabled=selected is None, type="primary"):
            open_analysis(selected["id"])
    else:
        st.caption("No matching work." if query else "Create a Part or System to begin.")

    if doc.get("profiles"):
        st.subheader("Mission profiles")
        st.dataframe(
            [
                {
                    "Belongs to": owner_label(doc, owner_key(p)),
                    "Profile": p["name"],
                    "Version": p["revision"],
                    "Blocks": len(p["rows"]),
                    "Unit": p["unit"],
                }
                for p in doc["profiles"]
            ],
            hide_index=True,
            width="stretch",
        )
