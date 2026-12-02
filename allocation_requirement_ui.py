"""Small requirement context and assessment beside linked part work."""

from typing import Any

import streamlit as st

from allocation_workflow import assessment, requirement_rows


def banner(analysis: dict[str, Any] | None) -> None:
    if not analysis or not analysis.get("allocation_requirement"):
        return
    req = analysis["allocation_requirement"]
    st.caption(
        f"Allocated target: {req['reliability']:.6%} at {req['mission']:g} {req['unit']} · {req['confidence']:.4%} one-sided confidence · {req['system_name']}"
    )
    with st.expander("Allocated requirement", expanded=False):
        st.dataframe(
            requirement_rows(req),
            column_config={"0": "Requirement", "1": "Value"},
            hide_index=True,
            width="stretch",
        )
        st.caption(
            "Targets are pinned to the saved allocation. Changes to the system do not silently change this requirement."
        )
        if st.button("Open system allocation"):
            import project_ui as p
            from model_library_ui import open_analysis

            if any(
                a["id"] == req["system_analysis_id"]
                for a in st.session_state.project_doc["analyses"]
            ):
                st.session_state.system_tab_request = (
                    req["system_analysis_id"],
                    "Reliability allocation",
                )
                open_analysis(req["system_analysis_id"], remember=True, workspace="system")
            else:
                st.info("The source system is unavailable; the pinned requirement is retained.")
            p.persist()


def show_assessment(result: Any, settings: dict[str, Any], view: dict[str, Any]) -> None:
    import project_ui as p
    from snapshots import pack

    a = p.active()
    if not a or not a.get("allocation_requirement"):
        return
    run = {
        "id": "current",
        "analysis_id": a["id"],
        "analysis_name": a["name"],
        "created_at": "current",
        "settings": settings,
        "view": view,
        "result": pack(result),
        "allocation_requirement": a["allocation_requirement"],
    }
    evaluated = assessment(run)
    with st.expander("Check against allocated target", expanded=True):
        st.write(evaluated["status"])
        if evaluated.get("lower") is not None:
            st.caption(
                f"One-sided reliability lower bound: {evaluated['lower']:.6%} · target {evaluated['target']:.6%} · confidence {evaluated['confidence']:.4%}"
            )
        if evaluated.get("method"):
            st.caption(evaluated["method"])
        if evaluated.get("detail"):
            st.caption(evaluated["detail"])
        if getattr(result, "workspace", "life") == "life":
            st.caption(
                "Conditional on the selected model and on these data representing the allocated revision, operating conditions and failure criterion."
            )
