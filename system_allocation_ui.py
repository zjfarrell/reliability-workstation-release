"""Allocate system requirements, then create traceable part evidence work."""

import json
from copy import deepcopy
from typing import Any

import pandas as pd
import streamlit as st

import system_allocation as allocation
from allocation_methods import (
    GRADES,
    HISTORY_COLUMN,
    METHODS,
    REFERENCE,
    comparable_settings,
    is_series,
)
from allocation_workflow import attach_analysis, create_work, linked_work
from snapshots import pack, unpack


def render(a: dict[str, Any]) -> None:
    import project_ui as p
    from model_library_ui import commit_navigation, open_analysis
    from projects import fingerprint

    state = st.session_state
    p.sync_controls()
    tree = a["settings"]["tree"]
    try:
        groups = allocation.groups(tree)
    except ValueError as exc:
        st.info(str(exc))
        return
    prefix = "allocation_" + a["id"] + "_"
    draft = a.get(
        "allocation_draft",
        {**allocation.DEFAULTS, "unit": a["settings"]["unit"], "mission": a["view"]["mission"]},
    )

    def key(name: str) -> str:
        value = prefix + name
        # Re-send retained values when navigation remounts a previously used widget.
        # Otherwise the browser can display the widget default while Python retains
        # the saved requirement, leaving the displayed and calculated inputs apart.
        state[value] = deepcopy(state.get(value, draft.get(name)))
        return value

    left, middle, right = st.columns(3)
    target = left.number_input(
        "System reliability target (%)",
        min_value=0.01,
        max_value=99.9999,
        format="%.6g",
        key=key("target"),
    )
    mission = middle.number_input(
        "Allocation operating life", min_value=0.000001, format="%.6g", key=key("mission")
    )
    unit = right.selectbox(
        "Allocation time unit", ["hours", "days", "months", "years", "cycles"], key=key("unit")
    )
    left, right = st.columns(2)
    confidence = left.number_input(
        "Overall demonstration confidence (%)",
        min_value=50.0,
        max_value=99.9,
        key=key("confidence"),
        help="Part test confidence is increased so the predeclared set of part bounds has at least this joint confidence, using Bonferroni.",
    )
    method_key = key("method")
    legacy = draft.get("method") == "Weighted"
    if state[method_key] not in METHODS:
        state[method_key] = None
    method = right.selectbox(
        "Allocation method",
        list(METHODS),
        format_func=lambda value: METHODS[value],
        key=method_key,
        placeholder="Choose an allocation method",
    )
    if legacy:
        st.caption(
            "The saved custom-weight allocation is retained below. Choose one of the three methods to create a new allocation."
        )
    if not is_series(tree):
        st.caption(
            "Parallel / K-of-N diagram: architecture-adjusted extension of the handbook's series methods."
        )
    conditions = st.text_input(
        "Allocation operating conditions", max_chars=200, key=key("conditions")
    )
    criterion = st.text_input("Part pass criterion", max_chars=1000, key=key("criterion"))
    with st.expander("What do these allocation methods mean?", expanded=False):
        st.write("Equal gives every free installed instance the same allocation score.")
        st.write(
            "ARINC uses historical failure probability per instance at this operating life and comparable conditions. Scores are normalized by their sum across free instances (the rare-failure series approximation). Zero observed failures do not mean zero risk."
        )
        st.write(
            "FOO multiplies four engineering ratings from 1 to 10. Higher scores allow a lower part target."
        )
        for label, help_text in GRADES.values():
            st.caption(label + ": " + help_text)
        st.caption(
            "Fixed targets override the method; remaining scores allocate the residual requirement. Repeated instances share a target, but each instance counts in the weight normalization."
        )
        st.markdown("[Handbook formulas and examples](" + REFERENCE + ")")
        basis = st.text_input("Allocation basis / reference", max_chars=1000, key=key("basis"))
    rules = {
        g["id"]: deepcopy(draft.get("rules", {}).get(g["id"], {"weight": 1.0, "fixed": None}))
        for g in groups
    }
    settings = dict(
        target=target,
        mission=mission,
        unit=unit,
        confidence=confidence,
        method=method,
        conditions=conditions,
        criterion=criterion,
        rules=rules,
    )
    if basis:
        settings["basis"] = basis
    method_fields = (
        {"historical_failure": HISTORY_COLUMN}
        if method == "ARINC"
        else {field: label for field, (label, _) in GRADES.items()}
        if method == "FOO"
        else {}
    )
    with st.form(prefix + "rules"):
        frame = pd.DataFrame(
            [
                {
                    "id": g["id"],
                    "Part": g["part"],
                    "Revision": g["revision"],
                    "Instances": ", ".join(g["instances"]),
                    "Conditions": g["condition_label"],
                    **{label: rules[g["id"]].get(field) for field, label in method_fields.items()},
                    "Fixed target (%)": rules[g["id"]]["fixed"],
                }
                for g in groups
            ]
        )
        frame["Fixed target (%)"] = pd.to_numeric(frame["Fixed target (%)"], errors="coerce")
        for label in method_fields.values():
            frame[label] = pd.to_numeric(frame[label], errors="coerce")
        edited = st.data_editor(
            frame,
            hide_index=True,
            width="stretch",
            key=prefix + fingerprint([], {"tree": tree, "method": method}),
            disabled=["id", "Part", "Revision", "Instances", "Conditions"],
            column_config={
                "id": None,
                HISTORY_COLUMN: st.column_config.NumberColumn(
                    min_value=0.0,
                    max_value=100.0,
                    format="%.6g",
                    help="Per installed instance at the allocation operating life and comparable conditions. Enter a positive historical estimate, not FIT. Leave blank only for fixed targets.",
                ),
                **{
                    label: st.column_config.NumberColumn(
                        min_value=1,
                        max_value=10,
                        step=1,
                        format="%d",
                        help=help_text + " Leave blank only for fixed targets.",
                    )
                    for label, help_text in GRADES.values()
                },
                "Fixed target (%)": st.column_config.NumberColumn(
                    min_value=0.000001,
                    max_value=99.999999,
                    help="Leave blank to allocate this target automatically.",
                ),
            },
        )
        allocate = st.form_submit_button(
            "Allocate part targets", type="primary", disabled=method is None
        )
    a["allocation_draft"] = deepcopy(settings)
    p.persist()
    if allocate:
        settings["rules"] = {
            row["id"]: {
                **rules[row["id"]],
                **{
                    field: None if pd.isna(row[label]) else float(row[label])
                    for field, label in method_fields.items()
                },
                "fixed": None
                if pd.isna(row["Fixed target (%)"])
                else float(row["Fixed target (%)"]),
            }
            for row in edited.to_dict("records")
        }
        a["allocation_draft"] = deepcopy(settings)
        try:
            result = allocation.calculate(tree, settings)
            run = p.capture_run(
                result,
                pd.DataFrame(),
                {**settings, "tree": deepcopy(tree)},
                {"selected": "Reliability allocation", "plot_view": "Allocated targets"},
            )
            run["analysis_name"] = a["name"] + " · reliability allocation"
            previous = a.get("allocation_run_id")
            a["allocation_run_id"] = run["id"]
            if p.persist(run=run):
                st.rerun()
            a["allocation_run_id"] = previous
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            p.persist()
            st.error(str(exc))
    run = p.store().get_run(a["allocation_run_id"]) if a.get("allocation_run_id") else None
    if not run:
        st.caption("Allocate targets first, then create part analyses or demonstration test plans.")
        return
    result = unpack(run["result"])
    stale = tree != result.tree or comparable_settings(settings) != comparable_settings(
        result.settings
    )
    if stale:
        st.info(
            "Inputs changed. The saved allocation is shown below. Allocate again before creating linked work."
        )
    st.subheader("Allocated part targets")
    st.caption(
        f"At {result.mission:g} {result.unit} · {len(result.groups)} part requirements · targets, not demonstrated results"
    )
    if hasattr(result, "method_detail"):
        st.caption(result.method_detail["name"] + " · " + result.method_detail["scope"])
    left, right = st.columns(2)
    left.metric("System target", f"{result.target:.4%}")
    right.metric("Allocated system reliability", f"{result.reliability:.4%}")
    st.dataframe(
        result.comparison.style.format(
            precision=5, subset=result.comparison.select_dtypes("number").columns
        ),
        hide_index=True,
        width="stretch",
        column_config={
            "Weight per instance (%)": st.column_config.NumberColumn(
                help="Normalized score for one physical instance. Multiply by the instance count for this Part's combined share. Fixed targets have no free weight. For redundant diagrams these are solver weights, not failure contributions."
            )
        },
    )
    with st.expander("Allocation calculation and assumptions", expanded=False):
        if hasattr(result, "method_inputs") and not result.method_inputs.empty:
            st.dataframe(result.method_inputs, hide_index=True, width="stretch")
        st.dataframe(result.trail, hide_index=True, width="stretch")
        st.latex(
            r"R_i(t_*)=\exp(-q_i s),\quad w_i=\frac{q_i}{\sum_{j\,\mathrm{free}} n_j q_j},\quad C_i=1-\frac{1-C_{\mathrm{overall}}}{m}"
        )
        for note in result.notices:
            st.write(note)
    st.subheader("Demonstrate the part requirements")
    choices = {g["id"]: g for g in result.groups}
    chosen = st.selectbox(
        "Allocated part",
        list(choices),
        format_func=lambda i: choices[i]["part"] + " · " + ", ".join(choices[i]["instances"]),
        key=prefix + "part_" + run["id"],
    )
    if chosen is None:
        return
    left, middle, right = st.columns(3)
    action: tuple[str, list[str]] | None = None
    if left.button("Create part test plan", disabled=stale):
        action = ("planning", [chosen])
    if middle.button("Create part data analysis", disabled=stale):
        action = ("life", [chosen])
    if right.button("Create test plans for all parts", disabled=stale):
        action = ("planning", list(choices))
    if action:
        try:
            commit_navigation(create_work(state.project_doc, run, action[1], action[0]))
        except ValueError as exc:
            st.error(str(exc))
    existing = {
        x["id"]: x
        for x in state.project_doc["analyses"]
        if x["workspace"] == "life" and x.get("part_id") == choices[chosen]["part_id"]
    }
    if existing:
        with st.expander("Use an existing part analysis", expanded=False):
            selected = st.selectbox(
                "Part Life Data analysis",
                list(existing),
                format_func=lambda i: existing[i]["name"],
                key=prefix + "existing_" + chosen,
            )
            if (
                st.button("Attach target and open analysis", disabled=stale)
                and selected is not None
            ):
                try:
                    commit_navigation(attach_analysis(state.project_doc, run, chosen, selected))
                except ValueError as exc:
                    st.error(str(exc))
    work = linked_work(state.project_doc, run, p.store().runs())
    if work:
        st.subheader("Linked part work")
        st.dataframe(
            pd.DataFrame(work).drop(columns="analysis_id"), hide_index=True, width="stretch"
        )
        selected_work = st.selectbox(
            "Open linked work",
            [row["analysis_id"] for row in work],
            format_func=lambda i: next(row["Work"] for row in work if row["analysis_id"] == i),
            key=prefix + "work_" + run["id"],
        )
        if st.button("Open part work"):
            open_analysis(selected_work, remember=True)
    st.caption(
        "A generated plan has no test outcomes. Existing linked work keeps its original saved allocation when targets change."
    )
    left, right = st.columns(2)
    left.download_button(
        "Download allocation",
        json.dumps(pack(result), indent=2, allow_nan=False),
        "system-allocation.json",
        "application/json",
    )
    right.download_button(
        "Download part targets",
        result.comparison.to_csv(index=False),
        "allocated-part-targets.csv",
        "text/csv",
    )
    if st.button("Create allocation report"):
        p.open_overview(report_run=run["id"])
    if state.get("save_error"):
        st.error(state.save_error)
