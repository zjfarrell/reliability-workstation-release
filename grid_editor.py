"""AgGrid adapter: filters/sorts never remove or reorder stored observations."""

from copy import deepcopy

import pandas as pd
import streamlit as st

from projects import fingerprint, frame_rows

ROW_ID = "__workstation_row_id"


def original_rows(returned, baseline):
    """Require every row identity, then restore input order and preserve drafts."""
    frame = pd.DataFrame(returned).copy()
    if ROW_ID not in frame or list(sorted(frame[ROW_ID].tolist())) != list(range(len(baseline))):
        raise ValueError("The table returned an incomplete set of rows; no changes were saved.")
    columns = list(baseline.columns)
    if not set(columns).issubset(frame.columns):
        raise ValueError("The table returned incomplete columns; no changes were saved.")
    frame = frame.sort_values(ROW_ID)[columns].reset_index(drop=True)
    for col in set(columns) - {"Status", "System"}:

        def number(value):
            if value is None or (isinstance(value, str) and not value.strip()):
                return None
            try:
                return float(value)
            except (TypeError, ValueError):
                return value

        frame[col] = frame[col].map(number)
    return frame_rows(frame)


def render_dataset(dataset, frame, labels):
    from st_aggrid import AgGrid

    from data_manager_ui import commit

    state = st.session_state
    prefix = "grid_" + state.project_doc["id"] + "_" + dataset["id"]
    stamp = fingerprint(frame_rows(frame), {})
    # Only external changes reset the browser grid. Cell edits keep filters,
    # column widths, and selection; project switching uses a different key.
    if state.get(prefix + "_stamp") != stamp:
        state[prefix + "_generation"] = state.get(prefix + "_generation", 0) + 1
        state[prefix + "_stamp"] = stamp
    baseline = frame.copy()
    table = frame.astype(object).where(frame.notna(), None)
    table[ROW_ID] = range(len(table))

    def save(response):
        try:
            rows = original_rows(response.data, baseline)
            if fingerprint(rows, {}) == fingerprint(frame_rows(baseline), {}):
                return
            doc = deepcopy(state.project_doc)
            next(d for d in doc["datasets"] if d["id"] == dataset["id"])["rows"] = rows
            state[prefix + "_stamp"] = fingerprint(rows, {})
            commit(doc, callback=True)
        except ValueError as exc:
            state.save_error = str(exc)

    columns = [{"field": ROW_ID, "hide": True, "editable": False}]
    columns += [
        {"field": c, "headerName": labels.get(c, c), "cellDataType": False} for c in frame.columns
    ]
    response = AgGrid(
        table,
        gridOptions={
            "columnDefs": columns,
            "defaultColDef": {
                "editable": True,
                "sortable": True,
                "filter": True,
                "floatingFilter": True,
                "resizable": True,
                "minWidth": 125,
                "flex": 1,
            },
            "rowSelection": {"mode": "multiRow", "headerCheckbox": True},
            "stopEditingWhenCellsLoseFocus": True,
            "singleClickEdit": True,
            "animateRows": False,
        },
        key=prefix + "_" + str(state[prefix + "_generation"]),
        data_return_mode="AS_INPUT",
        conversion_errors="ignore",
        update_on=["cellValueChanged", "selectionChanged"],
        callback=save,
        height=390,
        enable_enterprise_modules=False,
        allow_unsafe_jscode=False,
        show_toolbar=True,
        theme="streamlit",
    )
    a, b = st.columns(2)
    if a.button("Add observation", key=prefix + "_add"):
        doc = deepcopy(state.project_doc)
        d = next(x for x in doc["datasets"] if x["id"] == dataset["id"])
        d["rows"].append({c: 1 if c == "Count" else None for c in frame.columns})
        commit(doc)
    selected = response.selected_rows
    chosen = [] if selected is None else pd.DataFrame(selected)[ROW_ID].tolist()
    if b.button("Remove selected observations", key=prefix + "_remove", disabled=not chosen):
        doc = deepcopy(state.project_doc)
        d = next(x for x in doc["datasets"] if x["id"] == dataset["id"])
        d["rows"] = [row for i, row in enumerate(d["rows"]) if i not in chosen]
        commit(doc)
    st.caption(
        "Click a cell to edit. Search and column filters only change the view. Cell edits autosave when committed with Enter, Tab, or by leaving the cell."
    )
