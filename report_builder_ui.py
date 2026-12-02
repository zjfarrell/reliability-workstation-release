"""Project report composition and preview, separate from analysis editing."""

import hashlib
import json
import sqlite3
from copy import deepcopy

import streamlit as st

from report_builder import EXECUTIVE_FIELDS, move_run, report_context
from reports import build_report, report_sections


@st.cache_data(show_spinner=False, max_entries=64)
def table_names(run):
    return [name for name, _ in report_sections(run)[2]]


def reorder(selection_key, run_id, direction):
    st.session_state[selection_key] = move_run(st.session_state[selection_key], run_id, direction)


def render(runs):
    import project_ui as projects
    from projects import now

    state = st.session_state
    doc = state.project_doc
    pid = doc["id"]
    prefix = "compose_" + pid + "_"
    draft = deepcopy(doc.get("report_draft", {}))
    by_id = {r["id"]: r for r in runs}
    defaults = [
        a[field]
        for a in doc["analyses"]
        for field in ("last_run_id", "comparison_run_id", "allocation_run_id")
        if a.get(field) in by_id
    ]

    def widget_value(name, default):
        key = prefix + name
        if key not in state:
            state[key] = draft.get(name, default)
        return key

    all_versions = st.checkbox(
        "Show all saved result versions", key=widget_value("all_versions", False)
    )
    options = list(by_id) if all_versions else defaults
    selection_key = prefix + "runs"
    if selection_key not in state:
        state[selection_key] = draft.get("runs", defaults)
    request = state.pop("report_requested_runs", None)
    if request and request[0] == pid:
        state[selection_key] = request[1]
    state[selection_key] = [r for r in state[selection_key] if r in options]
    selected = st.multiselect(
        "Saved analyses",
        options,
        key=selection_key,
        format_func=lambda i: (
            f"{(by_id[i].get('owner') or {}).get('name', 'Unassigned')} · {by_id[i]['analysis_name']} · {by_id[i]['created_at'][:19]} · {i[:6]}"
        ),
    )
    title = st.text_input(
        "Report title", key=widget_value("title", "Reliability report"), max_chars=150
    )
    st.subheader("Executive summary")
    executive = {}
    cols = st.columns(2)
    for index, field in enumerate(EXECUTIVE_FIELDS):
        key = prefix + field
        if key not in state:
            state[key] = draft.get("executive", {}).get(field, "")
        executive[field] = cols[index % 2].text_area(field, key=key, max_chars=10000, height=100)
    notes = st.text_area("Report notes", key=widget_value("notes", ""), max_chars=10000)
    include_data = st.checkbox("Include source data", key=widget_value("include_data", False))
    section_options = deepcopy(draft.get("sections", {}))
    context = report_context(doc, [by_id[r] for r in selected], runs)
    if selected:
        st.subheader("Report sections")
        st.dataframe(
            [
                {
                    "Order": i + 1,
                    "Analysis": by_id[r]["analysis_name"],
                    "Status": " · ".join(context[r]["notices"]) or "No changes detected",
                }
                for i, r in enumerate(selected)
            ],
            hide_index=True,
            width="stretch",
        )
        key = prefix + "configure"
        if state.get(key) not in selected:
            state[key] = selected[0]
        choice = st.selectbox(
            "Configure analysis",
            selected,
            format_func=lambda i: by_id[i]["analysis_name"] + " · " + i[:6],
            key=key,
        )
        left, right = st.columns(2)
        index = selected.index(choice)
        left.button(
            "Move up",
            key=prefix + "up",
            disabled=index == 0,
            on_click=reorder,
            args=(selection_key, choice, -1),
        )
        right.button(
            "Move down",
            key=prefix + "down",
            disabled=index == len(selected) - 1,
            on_click=reorder,
            args=(selection_key, choice, 1),
        )
        spec = section_options.setdefault(choice, {})
        chart_key = prefix + choice + "_chart"
        table_key = prefix + choice + "_tables"
        state.setdefault(chart_key, spec.get("chart", True))
        spec["chart"] = st.checkbox("Include chart", key=chart_key)
        names = table_names(by_id[choice])
        state.setdefault(table_key, spec.get("tables", names))
        state[table_key] = [x for x in state[table_key] if x in names]
        spec["tables"] = st.multiselect("Included tables", names, key=table_key)
        st.caption(
            "The analysis summary, assumptions, and source traceability are always included."
        )
    updated = {
        "runs": selected,
        "all_versions": all_versions,
        "title": title,
        "executive": executive,
        "notes": notes,
        "include_data": include_data,
        "sections": section_options,
    }
    if updated != doc.get("report_draft"):
        doc["report_draft"] = deepcopy(updated)
        projects.persist()
    signature = hashlib.sha256(
        json.dumps(
            {"draft": updated, "context": context, "project": doc["name"]}, sort_keys=True
        ).encode()
    ).hexdigest()
    preview_key = prefix + "preview"
    a, b = st.columns(2)
    preview = a.button("Preview report", type="primary", disabled=not selected)
    generate = b.button(
        "Generate report", disabled=not selected, help="Generate and save a report immediately."
    )
    if preview or generate:
        try:
            with st.spinner("Preparing report…"):
                html, pdf = build_report(
                    doc["name"],
                    [by_id[r] for r in selected],
                    title,
                    notes,
                    include_data,
                    executive=executive,
                    section_options=section_options,
                    context=context,
                    checked_at=now(),
                )
                state[preview_key] = {
                    "signature": signature,
                    "html": html,
                    "pdf": pdf,
                    "saved": False,
                }
                if generate:
                    state.report_id = projects.store().save_report(title, selected, html, pdf)
                    state[preview_key]["saved"] = True
                    state.pop("project_export", None)
        except (ValueError, OSError, sqlite3.Error) as exc:
            st.error("Report could not be prepared: " + str(exc))
    prepared = state.get(preview_key)
    if prepared and prepared["signature"] == signature:
        st.subheader("Report preview")
        st.iframe(prepared["html"].decode("utf-8"), height=750)
        if st.button("Save preview", disabled=prepared["saved"]):
            try:
                state.report_id = projects.store().save_report(
                    title, selected, prepared["html"], prepared["pdf"]
                )
                prepared["saved"] = True
                state.pop("project_export", None)
                st.rerun()
            except (ValueError, OSError, sqlite3.Error) as exc:
                st.error("Report could not be saved: " + str(exc))
    elif prepared:
        st.info("Report settings or source status changed. Preview again before saving.")
