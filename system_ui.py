"""System construction, linked diagrams, and a transparent calculation sheet."""

import json
from copy import deepcopy

import pandas as pd
import streamlit as st

import system_reliability as engine
from projects import identifier


def render():
    import project_ui as p

    state = st.session_state
    a = p.active()
    if a is None:
        st.info("Open a system analysis to calculate its reliability.")
        return
    aid = a["id"]
    with st.sidebar:
        p.sidebar()
    st.title("System Reliability")
    p.analysis_details()
    key = "sys_selected_" + aid
    ids = [n["id"] for n in engine.walk(a["settings"]["tree"])]
    if state.get(key) not in ids:
        state[key] = a["settings"]["tree"]["id"]
    requested = state.pop("system_tab_request", None)
    build, results, compare, allocate = st.tabs(
        ["System & diagrams", "Calculation sheet", "Compare designs", "Reliability allocation"],
        default=requested[1] if requested and requested[0] == aid else None,
    )
    with allocate:
        from system_allocation_ui import render as render_allocation

        render_allocation(a)
    with compare:
        from system_comparison_ui import render as render_comparison

        render_comparison(a)
    with build:
        diagram_editor(aid)
    with results:
        x, y, z = st.columns(3)
        x.selectbox(
            "System time unit", ["hours", "days", "months", "years", "cycles"], key="p_unit"
        )
        y.number_input("Operating life", min_value=0.000001, key="p_mission")
        z.number_input("Plot through", min_value=0.000001, key="p_horizon")
        st.number_input(
            "System confidence (%)",
            min_value=0.01,
            max_value=99.99,
            step=1.0,
            key="p_confidence",
            help="Approximate two-sided confidence level for uncertainty in the fitted part parameters.",
        )
        p.sync_controls()
        p.persist()
        if state.get("save_error"):
            st.error(state.save_error)
        if st.button("Calculate system", type="primary"):
            try:
                r = engine.calculate(a["settings"], a["view"])
                snapshot = p.capture_run(r, pd.DataFrame(), a["settings"], a["view"])
                old = a["last_run_id"]
                a["last_run_id"] = snapshot["id"]
                if p.persist(run=snapshot):
                    state.result = r
                    state.analysis_key = snapshot["fingerprint"]
                    st.rerun()
                else:
                    a["last_run_id"] = old
            except (ValueError, KeyError, OverflowError, ArithmeticError) as exc:
                st.error(str(exc))
        r = state.get("result")
        if r is None or getattr(r, "workspace", None) != "system":
            st.info("Build the system, then calculate its reliability.")
            return
        if (
            r.tree != a["settings"]["tree"]
            or r.unit != a["settings"]["unit"]
            or r.target != a["view"]["mission"]
            or r.horizon != a["view"]["horizon"]
            or r.confidence != a["settings"]["confidence"] / 100
        ):
            st.info("Inputs changed. Calculate again to update the saved result.")
            return
        x, y = st.columns(2)
        x.metric("Reliability", f"{r.reliability:.3%}")
        y.metric("Failure probability", f"{1 - r.reliability:.3%}")
        b10_column, z = st.columns(2)
        b10 = next(
            (v["Life"] for v in r.quantiles.to_dict("records") if v["Failed fraction"] == 0.1), None
        )
        b10_column.metric(
            f"B10 life · {r.unit}", f"{b10:,.2f}" if b10 is not None else "Not available"
        )
        median = next(
            (v["Life"] for v in r.quantiles.to_dict("records") if v["Failed fraction"] == 0.5), None
        )
        z.metric(
            f"Median life · {r.unit}", f"{median:,.2f}" if median is not None else "Not available"
        )
        uncertainty = getattr(r, "uncertainty", {"status": "legacy"})
        available = uncertainty["status"] == "available"
        if available:
            lower, upper = uncertainty.get("target_lower"), uncertainty.get("target_upper")
            if lower is not None and upper is not None:
                x.caption(f"{r.confidence:.0%} CI: {lower:.3%}–{upper:.3%}")
                y.caption(f"{r.confidence:.0%} CI: {1 - upper:.3%}–{1 - lower:.3%}")
            else:
                x.caption("Interval unavailable at this operating life.")
            for column, fraction in [(b10_column, 0.1), (z, 0.5)]:
                row = next(
                    (v for v in r.quantiles.to_dict("records") if v["Failed fraction"] == fraction),
                    {},
                )
                if pd.notna(row.get("Lower life")) and pd.notna(row.get("Upper life")):
                    column.caption(
                        f"{r.confidence:.0%} CI: {row['Lower life']:,.2f}–{row['Upper life']:,.2f} {r.unit}"
                    )
        elif uncertainty["status"] == "legacy":
            st.caption(
                "This saved result has point estimates. Calculate again to include available uncertainty."
            )
        else:
            st.caption("System confidence intervals unavailable. See Uncertainty details below.")
        views = list(engine.VIEWS)
        if r.unit == "cycles":
            views.remove("FIT")
        if state.p_plot_view not in views:
            state.p_plot_view = "Survival"
        view = st.segmented_control("Function", views, key="p_plot_view") or "Survival"
        st.toggle(
            "Show confidence band",
            key="p_show_ci",
            disabled=not available or engine.VIEWS[view] not in {"R", "F", "H"},
            help="Pointwise bounds for survival, failure probability and cumulative hazard.",
        )
        st.plotly_chart(engine.chart(r, view, state.p_show_ci), width="stretch")
        with st.expander("Uncertainty details", expanded=False):
            from system_uncertainty import NOTES, contribution_rows

            if available:
                st.caption(
                    f"{r.confidence:.0%} approximate confidence intervals · saved fit covariance"
                )
                st.dataframe(
                    pd.DataFrame(contribution_rows(uncertainty)), hide_index=True, width="stretch"
                )
                st.caption(
                    "Shares of estimation variance at the selected operating life; these are not shares of system failures."
                )
            for issue in uncertainty.get("issues", []):
                st.write(issue)
            for note in NOTES:
                st.write(note)
        eq = {
            "Survival": r"R(t)=P(T>t)",
            "Failure probability (CDF)": r"F(t)=1-R(t)",
            "Density (PDF)": r"f(t)=-\frac{dR(t)}{dt}",
            "Hazard / failure rate": r"h(t)=\frac{f(t)}{R(t)}",
            "Cumulative hazard": r"H(t)=-\ln R(t)",
            "FIT": r"\mathrm{FIT}(t)=10^9 h(t)\quad[h\text{ in hours}^{-1}]",
        }
        st.latex(eq[view])
        st.subheader("Show the calculation")
        nodes = list(engine.walk(r.tree))
        chosen = st.selectbox(
            "Inspect block",
            [n["id"] for n in nodes],
            index=[n["id"] for n in nodes].index(state[key]),
            format_func=lambda i: engine.find(r.tree, i)["name"],
        )
        n = engine.find(r.tree, chosen)
        row = r.comparison.iloc[[x["id"] for x in nodes].index(chosen)]
        st.latex(row["Equation"])
        st.caption(f"At {r.target:g} {r.unit}")
        st.code(engine.substitution(n, r), language=None)
        if n["kind"] == "part":
            source = n["source"]
            st.latex(engine.part_equation(source))
            dist = engine.distribution(source)
            st.dataframe(
                [
                    {"Parameter": k, "Value": float(getattr(dist, k))}
                    for k in [
                        "alpha",
                        "beta",
                        "mu",
                        "sigma",
                        "Lambda",
                        "gamma",
                        "alpha_1",
                        "beta_1",
                        "alpha_2",
                        "beta_2",
                        "proportion_1",
                    ]
                    if hasattr(dist, k)
                ],
                hide_index=True,
                width="stretch",
            )
            from mission_workspace import time_factor

            st.latex(
                rf"t_{{\mathrm{{part}}}}={r.target:g}\times {time_factor(r.unit, source['unit']):g}={r.target * time_factor(r.unit, source['unit']):g}"
            )
            st.caption(
                "Part model unit: "
                + source["unit"]
                + " · Source "
                + source["analysis_name"]
                + " · run "
                + source["run_id"]
            )
            if source["kind"] == "alt":
                st.write(
                    "Constant use conditions",
                    {
                        k: source["view"]["use_stress" + suffix]
                        for suffix in (["", "2"] if "use_stress2" in source["view"] else [""])
                        for k in [
                            source["settings"].get("stress_name" + suffix, "Stress")
                            + " ("
                            + source["settings"]["stress_unit" + suffix]
                            + ")"
                        ]
                    },
                )
                for equation in engine.alt_equations(source):
                    st.latex(equation)
                st.caption(
                    "Temperature is converted to kelvin in the stress-life equation; other stresses retain their fitted units."
                )
        else:
            if n["kind"] == "koon":
                st.caption(
                    "[zʲ] means the coefficient of zʲ: the probability that exactly j members work."
                )
            st.dataframe(
                r.comparison[
                    r.comparison.Symbol.isin(["R" + str(nodes.index(c) + 1) for c in n["children"]])
                ][["Block", "Symbol", "Reliability"]],
                hide_index=True,
                width="stretch",
            )
        numbers, assumptions = st.tabs(["Values & percentiles", "Assumptions"])
        with numbers:
            st.dataframe(r.quantiles, hide_index=True, width="stretch")
            if r.restricted_mean is not None:
                st.latex(
                    rf"\int_0^{{{r.horizon:g}}} R(t)\,dt = {r.restricted_mean:.6g}\;\mathrm{{{r.unit}}}"
                )
                st.caption("Restricted mean life through the plotted horizon.")
            st.dataframe(r.curves, hide_index=True, width="stretch")
        with assumptions:
            for notice in r.notices:
                st.write(notice)
        from snapshots import pack

        st.download_button(
            "Download system results",
            json.dumps(
                {"settings": a["settings"], "view": a["view"], "result": pack(r)},
                indent=2,
                allow_nan=False,
            ),
            "system-results.json",
            "application/json",
        )
        st.download_button(
            "Download curve data", r.curves.to_csv(index=False), "system-curves.csv", "text/csv"
        )
        # View selection changes are saved along with the exact computed result.
        p.sync_controls()
        last = p.store().get_run(a["last_run_id"]) if a["last_run_id"] else None
        if last and (
            last["view"] != a["view"]
            or last["analysis_name"] != a["name"]
            or last["notes"] != a["notes"]
        ):
            snapshot = p.capture_run(r, pd.DataFrame(), a["settings"], a["view"])
            old = a["last_run_id"]
            a["last_run_id"] = snapshot["id"]
            if not p.persist(run=snapshot):
                a["last_run_id"] = old
        p.report_shortcut()
    if state.get("save_error"):
        st.error(state.save_error)


@st.fragment
def diagram_editor(analysis_id):
    """One always-visible editor, with selection confined to this fragment."""
    import project_ui as p
    from snapshots import unpack
    from system_canvas import render as canvas
    from system_canvas import svg

    state = st.session_state
    doc = state.project_doc
    a = next(a for a in doc["analyses"] if a["id"] == analysis_id)
    tree = a["settings"]["tree"]
    aid = a["id"]
    ids = [n["id"] for n in engine.walk(tree)]
    key = "sys_selected_" + aid
    picker = "block_picker_" + aid
    if state.get(key) not in ids:
        state[key] = tree["id"]
    if state.get(picker) != state[key]:
        state[picker] = state[key]

    def select_node(identity):
        if identity in ids:
            state[key] = identity
            state[picker] = identity

    def commit(new_tree):
        previous = a["settings"]["tree"]
        a["settings"]["tree"] = deepcopy(new_tree)
        is_active = doc.get("active_analysis") == aid
        if is_active:
            state.p_tree = deepcopy(new_tree)
        if p.persist():
            # Structural edits invalidate the calculation and other summaries.
            st.rerun()
        a["settings"]["tree"] = previous
        if is_active:
            state.p_tree = deepcopy(previous)
        st.error(state.save_error)

    top = st.columns([2, 1])
    mode = top[0].segmented_control(
        "Diagram", ["RBD", "Fault tree"], default="RBD", key="sys_mode_" + aid
    )
    top[1].caption("Independent failures · active redundancy")
    drawing, inspector = st.columns([2.2, 1], gap="medium")
    with drawing:
        saved = state.get("result") if doc.get("active_analysis") == aid else None
        if saved is None and a.get("last_run_id"):
            run = p.store().get_run(a["last_run_id"])
            if run:
                saved = unpack(run["result"])
        values = {}
        if (
            getattr(saved, "workspace", None) == "system"
            and saved.tree == tree
            and saved.unit == a["settings"]["unit"]
            and saved.target == a["view"]["mission"]
            and saved.horizon == a["view"]["horizon"]
        ):
            values = {
                n["id"]: float(saved.comparison.iloc[i]["Reliability"])
                for i, n in enumerate(engine.walk(tree))
            }
            st.caption(f"At {saved.target:g} {saved.unit} · point estimates")
        canvas(
            tree, mode or "RBD", "system_canvas_" + aid, state[key], values, on_select=select_node
        )
        st.download_button(
            "Download diagram",
            svg(tree, mode or "RBD", values=values),
            "system-" + ("fault-tree" if mode == "Fault tree" else "rbd") + ".svg",
            "image/svg+xml",
        )
    with inspector:
        st.subheader("Block editor")
        labels = {n["id"]: n["name"] for n in engine.walk(tree)}
        selected = st.selectbox(
            "Selected block",
            ids,
            format_func=labels.get,
            key=picker,
            on_change=lambda: select_node(state[picker]),
        )
        node = engine.find(tree, selected)
        with st.form("node_details_" + aid + "_" + selected):
            name = st.text_input(
                "Instance name" if node["kind"] == "part" else "Group name",
                node["name"],
                max_chars=100,
            )
            changes = {"op": "update", "id": selected, "name": name}
            if node["kind"] != "part":
                kinds = {"series": "Series", "parallel": "Parallel", "koon": "K-of-N"}
                changes["kind"] = st.selectbox(
                    "Connection",
                    list(kinds),
                    index=list(kinds).index(node["kind"]),
                    format_func=kinds.get,
                )
                changes["k"] = int(
                    st.number_input(
                        "K required",
                        min_value=1,
                        max_value=80,
                        value=node.get("k", 1),
                        help="Used for K-of-N groups.",
                    )
                )
            if st.form_submit_button("Apply block changes"):
                try:
                    commit(engine.change_tree(tree, changes))
                except ValueError as exc:
                    st.error(str(exc))
        if node["kind"] == "part":
            source = node.get("source")
            st.caption(
                "Part: "
                + node.get("part_name", "")
                + " · revision "
                + (node.get("part_revision") or "—")
            )
            if source:
                st.write(source["model"])
                st.caption(source["analysis_name"] + " · " + source["run_id"][:8])
            part = next((x for x in doc.get("parts", []) if x["id"] == node.get("part_id")), None)
            if part and part.get("model") != source and part.get("model"):
                st.info("The part has a different selected model.")
                if st.button("Use current part model"):
                    commit(
                        engine.change_tree(
                            tree,
                            {
                                "op": "update",
                                "id": selected,
                                "source": part["model"],
                                "part_revision": part["revision"],
                                "part_name": part["name"],
                            },
                        )
                    )
            if source and st.button("Open part analysis"):
                from model_library_ui import open_analysis

                open_analysis(source["analysis_id"], remember=True, workspace=source["kind"])
        else:
            parts = {x["id"]: x for x in doc.get("parts", [])}
            if parts:
                labels = {
                    i: part["name"]
                    + (" · " + part["number"] if part.get("number") else "")
                    + " · "
                    + (part["model"]["model"] if part.get("model") else "No system model")
                    for i, part in parts.items()
                }
                choice = st.selectbox(
                    "Existing part",
                    list(parts),
                    format_func=labels.get,
                    key="add_part_" + aid + "_" + selected,
                )
                if st.button("Add instance", type="primary"):
                    try:
                        commit(
                            engine.install_part(
                                tree, selected, choice, doc["parts"], allow_unmodeled=True
                            )
                        )
                    except ValueError as exc:
                        st.error(str(exc))
                if not parts[choice].get("model"):
                    st.caption(
                        "This Part can receive an allocated target now. Select a saved model later to calculate achieved system reliability."
                    )
            else:
                st.info(
                    "Create a Part in Parts first. A saved model is optional for reliability allocation."
                )
            if st.button("Add connection group"):
                commit(
                    engine.change_tree(
                        tree,
                        {
                            "op": "add",
                            "id": selected,
                            "node": {
                                "id": identifier(),
                                "name": "New group",
                                "kind": "parallel",
                                "children": [],
                            },
                        },
                    )
                )
            st.caption("Groups connect instances in series, parallel, or K-of-N.")
        if selected != tree["id"]:
            left, right = st.columns(2)
            if left.button("Move earlier"):
                commit(engine.change_tree(tree, {"op": "move", "id": selected, "direction": -1}))
            if right.button("Move later"):
                commit(engine.change_tree(tree, {"op": "move", "id": selected, "direction": 1}))
            if st.button("Remove block", help="Recoverable from project autosave history."):
                commit(engine.change_tree(tree, {"op": "remove", "id": selected}))
    st.caption(
        "Each part block is a separate installed instance. K-of-N means at least K members must work."
    )
