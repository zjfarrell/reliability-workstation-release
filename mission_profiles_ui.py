"""Mission-profile editing and results in the Mechanism models workspace."""

import io
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from mission_profiles import VIEWS, context, display_frame, example, get_rows
from projects import fingerprint, frame_rows
from workflow_ui import section


def settings():
    return {
        k: deepcopy(st.session_state.get("p_" + k, v))
        for k, v in projects.active()["settings"].items()
    }


def replace(s, prefix, rows):
    state = st.session_state
    banks = deepcopy(state.p_mission_profiles)
    bank = context(s)["bank"]
    banks.setdefault(bank, {})[prefix] = deepcopy(rows)
    state.p_mission_profiles = banks
    state.p_mission_revision = state.get("p_mission_revision", 0) + 1
    projects.sync_controls()
    projects.persist()


def update(s, prefix, key):
    frame = display_frame(s, get_rows(s, prefix))
    payload = st.session_state.get(key, {})
    for index, changes in payload.get("edited_rows", {}).items():
        for column, value in changes.items():
            frame.loc[int(index), column] = value
    frame = frame.drop(index=payload.get("deleted_rows", []), errors="ignore")
    if payload.get("added_rows"):
        frame = pd.concat([frame, pd.DataFrame(payload["added_rows"])], ignore_index=True)
    replace(
        s, prefix, frame_rows(display_frame(s, frame.to_dict(orient="records"), to_display=False))
    )


def controls(prefix):
    st.checkbox(
        "Mission profile",
        key="p_mission_enabled",
        help="Accumulate block exposures relative to Use conditions. Reference life, if enabled, is at Test conditions. Each design has its own ordered profile.",
    )
    if not st.session_state.p_mission_enabled:
        return
    s = settings()
    c = context(s)
    rows = get_rows(s, prefix)
    if prefix not in s["mission_profiles"].get(c["bank"], {}):
        banks = deepcopy(s["mission_profiles"])
        banks.setdefault(c["bank"], {})[prefix] = rows
        st.session_state.p_mission_profiles = banks
        s["mission_profiles"] = banks
    st.number_input(
        "Profile repetitions",
        min_value=1e-12,
        max_value=1e12,
        format="%.7g",
        key="p_mission_repetitions",
        help="Scales total exposure and damage. Life to D = 1 starts undamaged and repeats the profile in row order. Fractional repetitions scale each block proportionally.",
    )
    with section("Mission blocks · " + ("Design A" if prefix == "a" else "Design B")):
        configs = {
            "Block": st.column_config.TextColumn("Block", max_chars=100),
            "Exposure": st.column_config.NumberColumn(
                "Cycles" if c["thermal"] else "Duration (" + c["unit"] + ")",
                min_value=0.0,
                required=True,
                format="%.7g",
            ),
        }
        for key in ["Minimum", "Maximum"] if c["thermal"] else ["Temperature"]:
            configs[key] = st.column_config.NumberColumn(
                key + " (" + c["temp_unit"] + ")", required=True, format="%.7g"
            )
        if c["thermal"]:
            configs["Frequency"] = st.column_config.NumberColumn(
                "Frequency (cycles/hour)", min_value=1e-9, required=True, format="%.7g"
            )
        if c["kind"]:
            configs["Stress"] = st.column_config.NumberColumn(
                c["name"] + " (" + c["stress_unit"] + ")",
                min_value=1e-12,
                required=True,
                format="%.7g",
            )
        revision = st.session_state.get("p_mission_revision", 0)
        key = (
            "p_mission_editor_"
            + projects.active()["id"]
            + "_"
            + prefix
            + "_"
            + fingerprint([], c)[:12]
            + "_"
            + str(revision)
        )
        st.data_editor(
            display_frame(s, rows),
            key=key,
            on_change=update,
            args=(s, prefix, key),
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            column_config=configs,
        )
        a, b, d = st.columns(3)
        a.button("Load profile example", on_click=replace, args=(s, prefix, example(s, prefix)))
        b.button("Clear profile", on_click=replace, args=(s, prefix, []))
        d.download_button(
            "Download profile CSV",
            display_frame(s, rows).to_csv(index=False),
            "mission-profile.csv",
            "text/csv",
        )
        if prefix == "b":
            st.button("Copy Design A profile", on_click=replace, args=(s, prefix, get_rows(s, "a")))
        with section("Import profile CSV"):
            st.caption("CSV uses the displayed units and column names: " + ", ".join(c["columns"]))
            text = st.text_area("Paste profile CSV", key="p_mission_csv", max_chars=500000)
            if st.button("Use profile CSV"):
                try:
                    frame = pd.read_csv(io.StringIO(text))
                    missing = set(c["columns"]) - set(frame.columns)
                    if missing:
                        raise ValueError("Missing columns: " + ", ".join(sorted(missing)))
                    if len(frame) > 500:
                        raise ValueError("Use at most 500 blocks.")
                    replace(
                        s,
                        prefix,
                        frame_rows(display_frame(s, frame.to_dict(orient="records"), False)),
                    )
                    st.rerun()
                except (ValueError, pd.errors.ParserError) as exc:
                    st.error(str(exc))
    from mechanism_fitting import bank as mechanism_bank
    from thermal_fitting import bank as thermal_bank

    fitted_bank = thermal_bank if c["thermal"] else mechanism_bank
    reference = s["thermal_reference_enabled"] if c["thermal"] else s["reference_enabled"]
    has_reference = all(
        fitted_bank(s, p)["source"] == "Fit from data" or reference
        for p in (["a", "b"] if s["compare_enabled"] else ["a"])
    )
    views = VIEWS if has_reference else VIEWS[:1]
    if st.session_state.p_mission_plot not in views:
        st.session_state.p_mission_plot = views[0]
    st.selectbox("Profile chart", views, key="p_mission_plot")


def results(m, selected):
    d = next(d for d in m["designs"] if d["label"] == selected)
    a, b, c = st.columns(3)
    a.metric("Profile exposure (" + m["unit"] + ")", f"{d['profile_exposure']:,.6g}")
    b.metric(
        "Total equivalent use (" + m["unit"] + ")",
        f"{d['total_equivalent']:,.6g}",
        help="All requested repetitions, at the selected Use conditions.",
    )
    c.metric(
        "Total damage",
        f"{d['total_damage']:,.6g}" if "total_damage" in d else "—",
        help="Requires reference life at Test conditions. D = 1 is the assumed endpoint, not a failure probability.",
    )
    if "life_exposure" in d:
        a, b = st.columns(2)
        a.metric(
            "Repetitions to D = 1",
            f"{d['repetitions_to_limit']:,.6g}",
            help="Continuous damage-equivalent profiles: 1 / damage per profile.",
        )
        b.metric(
            "Life to D = 1 (" + m["unit"] + ")",
            f"{d['life_exposure']:,.6g}",
            help="From undamaged, repeating blocks in order; includes the fraction of the final block needed to reach D = 1.",
        )
    if m["thermal"]:
        with st.expander("Mission elapsed time"):
            st.metric("Total elapsed hours", f"{d['total_hours']:,.6g}")
            if "life_hours" in d:
                st.metric("Life to D = 1 (hours)", f"{d['life_hours']:,.6g}")
    st.dataframe(pd.DataFrame(d["rows"]), hide_index=True, width="stretch")
