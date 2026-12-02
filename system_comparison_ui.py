"""Design alternatives, common comparison controls, and immutable saved results."""

import json
from copy import deepcopy
from typing import Any

import pandas as pd
import streamlit as st

import system_comparison as comparison
from snapshots import pack, unpack


def render(a: dict[str, Any]) -> None:
    import project_ui as p
    from model_library_ui import commit_navigation

    state = st.session_state
    doc = state.project_doc
    aid = a["id"]
    prefix = "compare_" + aid + "_"
    p.sync_controls()
    with st.expander("Create a design alternative", expanded=False):
        with st.form(prefix + "copy"):
            name = st.text_input("New design name", max_chars=100)
            if st.form_submit_button("Copy this design"):
                try:
                    commit_navigation(comparison.copy_design(doc, aid, name))
                except ValueError as exc:
                    st.error(str(exc))
        st.caption(
            "Copies this diagram and its pinned part models. Edit the new design in System & diagrams."
        )
    options = [x["id"] for x in doc["analyses"] if x["workspace"] == "system"]
    labels = {d["id"]: d["name"] for d in comparison.design_inputs(doc, options)}
    if len(options) < 2:
        st.info("Create a design alternative to compare two or more systems.")
        return
    draft = a.get("comparison_draft", {})

    def key(name: str, default: Any) -> str:
        k = prefix + name
        if k not in state:
            state[k] = deepcopy(draft.get(name, default))
        return k

    reference = a.get("copied_from_analysis", aid)
    if reference not in options:
        reference = aid
    initial = [reference, aid] if reference != aid else [aid, next(i for i in options if i != aid)]
    chosen_key = key("designs", initial)
    state[chosen_key] = [i for i in state[chosen_key] if i in options]
    chosen = st.multiselect(
        "Designs to compare",
        options,
        format_func=lambda i: (
            labels[i] + (" · " + i[:6] if list(labels.values()).count(labels[i]) > 1 else "")
        ),
        key=chosen_key,
        max_selections=4,
    )
    if not chosen:
        st.info("Choose at least two system designs.")
        return
    baseline_key = key("baseline", reference)
    if state[baseline_key] not in chosen:
        state[baseline_key] = chosen[0]
    baseline = st.selectbox(
        "Baseline design", chosen, format_func=lambda i: labels[i], key=baseline_key
    )
    left, middle, right = st.columns(3)
    unit = left.selectbox(
        "Comparison time unit",
        ["hours", "days", "months", "years", "cycles"],
        key=key("unit", a["settings"]["unit"]),
    )
    mission = middle.number_input(
        "Compare at operating life",
        min_value=0.000001,
        key=key("mission", float(a["view"]["mission"])),
    )
    horizon = right.number_input(
        "Compare through", min_value=0.000001, key=key("horizon", float(a["view"]["horizon"]))
    )
    confidence = st.number_input(
        "Comparison confidence (%)",
        min_value=0.01,
        max_value=99.99,
        key=key("confidence", float(a["settings"]["confidence"])),
    )
    settings = dict(
        baseline=baseline, unit=unit, mission=mission, horizon=horizon, confidence=confidence
    )
    designs = comparison.design_inputs(doc, chosen)
    a["comparison_draft"] = {**settings, "designs": chosen}
    p.persist()
    if st.button("Compare designs", type="primary", disabled=len(chosen) < 2):
        try:
            with st.spinner("Comparing designs…"):
                result = comparison.calculate(designs, settings)
            run = p.capture_run(
                result,
                pd.DataFrame(),
                {**settings, "designs": designs},
                {"selected": "System design comparison", "plot_view": "Survival"},
            )
            run["analysis_name"] = a["name"] + " · design comparison"
            old = a.get("comparison_run_id")
            a["comparison_run_id"] = run["id"]
            if not p.persist(run=run):
                a["comparison_run_id"] = old
            else:
                st.rerun()
        except (ValueError, KeyError, ArithmeticError) as exc:
            st.error(str(exc))
    run = p.store().get_run(a["comparison_run_id"]) if a.get("comparison_run_id") else None
    if not run:
        return
    r = unpack(run["result"])
    saved_designs = [{k: v for k, v in d.items() if k != "result"} for d in r.designs]
    if settings != r.settings or designs != saved_designs:
        st.info(
            "Designs or comparison inputs changed. Showing the saved comparison below; compare again to update it."
        )
    st.subheader("Saved design comparison")
    st.caption(
        f"At {r.settings['mission']:g} {r.unit} · {r.confidence:.0%} confidence · saved {run['created_at'][:19]}"
    )
    columns = st.columns(len(r.designs))
    for col, d, row in zip(columns, r.designs, r.comparison.to_dict("records"), strict=True):
        result = d["result"]
        col.metric(
            d["name"],
            f"{result.reliability:.2%}",
            None if d["id"] == r.settings["baseline"] else f"{row['Change (pp)']:+.2f} pp",
        )
        if d["id"] == r.settings["baseline"]:
            col.caption("Baseline")
        meta = result.uncertainty
        if meta.get("target_lower") is not None:
            col.caption(f"CI: {meta['target_lower']:.2%}–{meta['target_upper']:.2%}")
        else:
            col.caption("Confidence interval unavailable")
    plot = (
        st.segmented_control(
            "Comparison plot",
            ["Survival", "Failure probability (CDF)"],
            key=key("plot", run["view"].get("plot_view", "Survival")),
        )
        or "Survival"
    )
    bands = st.toggle(
        "Show design confidence bands", key=key("bands", run["view"].get("show_ci", True))
    )
    st.plotly_chart(comparison.chart(r, plot, bands), width="stretch")
    st.subheader("Change from baseline")
    st.dataframe(
        r.comparison[
            ["Design", "Change (pp)", "Change lower (pp)", "Change upper (pp)"]
        ].style.format(precision=3, na_rep="—"),
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "Percentage points at the saved operating life. Difference intervals account for shared part fits."
    )
    with st.expander("Life, part counts and all values", expanded=False):
        st.caption("Life values in " + r.unit + "; restricted mean covers the saved plot horizon.")
        st.dataframe(
            r.comparison.style.format(
                precision=3, na_rep="—", subset=r.comparison.select_dtypes("number").columns
            ),
            hide_index=True,
            width="stretch",
        )
    with st.expander("How to read this comparison", expanded=False):
        for note in r.notices:
            st.write(note)
        for d in r.designs:
            for issue in d["result"].uncertainty.get("issues", []) + r.differences[d["id"]].get(
                "issues", []
            ):
                st.write(d["name"] + ": " + issue)
    left, middle, right = st.columns(3)
    left.download_button(
        "Download comparison",
        json.dumps(pack(r), indent=2, allow_nan=False),
        "system-comparison.json",
        "application/json",
    )
    middle.download_button(
        "Download comparison table",
        r.comparison.to_csv(index=False),
        "system-comparison.csv",
        "text/csv",
    )
    right.download_button(
        "Download comparison curves",
        comparison.curve_data(r).to_csv(index=False),
        "system-comparison-curves.csv",
        "text/csv",
    )
    saved_view = {"selected": "System design comparison", "plot_view": plot, "show_ci": bands}
    if run["view"] != saved_view:
        from projects import identifier, now

        updated = {**deepcopy(run), "id": identifier(), "created_at": now(), "view": saved_view}
        a["comparison_run_id"] = updated["id"]
        if p.persist(run=updated):
            run = updated
        else:
            a["comparison_run_id"] = run["id"]
    if st.button("Create comparison report"):
        p.open_overview(report_run=run["id"])
    if state.get("save_error"):
        st.error(state.save_error)
