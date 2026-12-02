"""Searchable Part library with a selected-record detail panel."""

import pandas as pd
import streamlit as st

from parts import models_for, pin_model


def part_table(doc, kind="part"):
    from st_aggrid import AgGrid, JsCode

    state = st.session_state
    choice_key = kind + "_choice_" + doc["id"]
    search_key = kind + "_search_" + doc["id"]
    table_key = kind + "s_table_" + doc["id"]
    items = {item["id"]: item for item in doc.get(kind + "s", [])}
    # Keep the selection by Part identity, independent of row position or name.
    state[choice_key] = state.get(choice_key) if state.get(choice_key) in items else None
    if state.pop(kind + "_reveal_" + doc["id"], None) in items:
        state[search_key] = ""
        state[table_key + "_generation"] = state.get(table_key + "_generation", 0) + 1
    query = st.text_input(
        "Search " + kind + "s",
        key=search_key,
        placeholder="Name, " + kind + " number, revision, or model",
    )
    records = [
        {
            "Part ID": item["id"],
            "Name": item["name"],
            "Number": item.get("number", ""),
            "Revision": item.get("revision", ""),
            "Work items": sum(a.get(kind + "_id") == item["id"] for a in doc["analyses"]),
            "Model / diagram": (item.get("model") or {}).get("model", "Not selected")
            if kind == "part"
            else "RBD / Fault tree",
        }
        for item in items.values()
    ]

    def select(response):
        rows = response.selected_rows
        selected = None if rows is None or len(rows) == 0 else rows.iloc[0]["Part ID"]
        visible = response.rows_id_after_filter
        if visible is not None and selected not in visible:
            selected = None
        # A delayed browser event must not select a Part from another project.
        if state.project_doc["id"] == doc["id"]:
            state[choice_key] = (
                selected
                if selected in {p["id"] for p in state.project_doc.get(kind + "s", [])}
                else None
            )

    AgGrid(
        pd.DataFrame(records),
        gridOptions={
            "columnDefs": [
                {"field": "Part ID", "hide": True},
                {"field": "Name", "minWidth": 190, "flex": 2},
                {"field": "Number", "minWidth": 130},
                {"field": "Revision", "minWidth": 100},
                {"field": "Work items", "filter": "agNumberColumnFilter", "minWidth": 105},
                {"field": "Model / diagram", "minWidth": 185, "flex": 2},
            ],
            "defaultColDef": {
                "editable": False,
                "sortable": True,
                "filter": True,
                "floatingFilter": True,
                "resizable": True,
                "flex": 1,
            },
            # Trusted, fixed code only; Part text remains ordinary JSON data.
            "getRowId": JsCode("function(params) { return params.data['Part ID']; }"),
            "rowSelection": {
                "mode": "singleRow",
                "checkboxes": False,
                "enableClickSelection": True,
            },
            "initialState": {"rowSelection": [state[choice_key]] if state[choice_key] else []},
            "quickFilterText": query,
            "animateRows": False,
            # All records are already available; avoid the grid's automatic loading state.
            "loading": False,
            "overlayNoRowsTemplate": "<span>No " + kind + "s yet</span>",
        },
        key=table_key + "_" + str(state.get(table_key + "_generation", 0)),
        data_return_mode="AS_INPUT",
        update_on=["selectionChanged", "filterChanged"],
        callback=select,
        server_sync_strategy="server_wins",
        allow_unsafe_jscode=True,
        enable_enterprise_modules=False,
        theme="streamlit",
        height=min(360, 105 + 38 * max(len(records), 3)),
    )
    return state[choice_key]


def model_panel(doc, part):
    import project_ui as p

    sources = models_for(doc, part, p.store().runs())
    pinned = part.get("model")
    if pinned:
        st.markdown("**Selected: " + pinned["model"] + "**")
        st.caption(
            pinned["analysis_name"] + " · " + pinned["unit"] + " · saved " + pinned["saved_at"][:19]
        )
        from source_tracking import source_status

        st.caption(source_status(pinned, p.store().runs(), doc, "mission")["message"])
    if sources:
        key = st.selectbox(
            "Saved model",
            list(sources),
            format_func=lambda i: (
                sources[i]["analysis_name"]
                + " · "
                + sources[i]["model"]
                + " · "
                + sources[i]["unit"]
            ),
        )
        if st.button("Use as part model", type="primary"):
            pin_model(part, sources[key])
            p.persist()
            st.rerun()
        source = sources[key]
        from system_reliability import distribution, part_equation

        st.latex(part_equation(source))
        dist = distribution(source)
        st.dataframe(
            [
                {"Parameter": k, "Value": float(getattr(dist, k))}
                for k in ["alpha", "beta", "mu", "sigma", "Lambda", "gamma"]
                if hasattr(dist, k)
            ],
            hide_index=True,
            width="stretch",
        )
        if source["kind"] == "alt":
            st.write(
                "Use conditions",
                {k: v for k, v in source["view"].items() if k.startswith("use_stress")},
            )
    else:
        st.info(
            "Attach and run a Life Data or ALT analysis to select a positive-lifetime model for systems."
        )
    st.caption(
        "System instances keep the model version selected when they are added. Updating a part model does not change existing systems."
    )


def render():
    from organization_ui import library

    library("part")
