"""Mission Profiles: reusable project assets applied to pinned fitted models."""

import io
import json
import zipfile
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from mission_workspace import (
    NOTES,
    REFERENCES,
    block_frame,
    calculate,
    catalog,
    channel_label,
    chart,
    create_analysis,
    create_test_plan,
    new_profile,
    profile_chart,
    profile_frame,
    source_key,
)
from profile_columns import COLUMN_TYPES, add_column, import_frame, remove_column
from projects import fingerprint, identifier
from snapshots import pack
from workflow_ui import section


def save_profile(profile):
    state = st.session_state
    previous = state.p_profile
    assets = state.project_doc.setdefault("profiles", [])
    current = next((p for p in assets if p["id"] == profile["id"]), None)
    from organization import owner_key

    if current and owner_key(current) != owner_key(projects.active()):
        raise ValueError("Edit a shared profile from its owning item, or duplicate it first.")
    if current and current["revision"] != previous["revision"]:
        raise ValueError(
            "This profile has a newer version. Use the latest version or duplicate this copy before editing."
        )
    profile = deepcopy(profile)
    profile["revision"] = (current["revision"] if current else profile["revision"]) + 1
    state.project_doc["profiles"] = [profile if p["id"] == profile["id"] else p for p in assets]
    if current is None:
        state.project_doc["profiles"].append(profile)
    state.p_profile = profile
    state.p_unit = profile["unit"]
    projects.sync_controls()
    projects.persist()


def update_editor(key):
    profile = deepcopy(st.session_state.p_profile)
    data = pd.DataFrame(profile["rows"])
    payload = st.session_state.get(key, {})
    for row, changes in payload.get("edited_rows", {}).items():
        for column, value in changes.items():
            data.loc[int(row), column] = value
    data = data.drop(index=payload.get("deleted_rows", []), errors="ignore")
    if payload.get("added_rows"):
        data = pd.concat([data, pd.DataFrame(payload["added_rows"])], ignore_index=True)
    profile["rows"] = projects.frame_rows(data)
    save_profile(profile)


def add_profile(profile):
    state = st.session_state
    from organization import inherit

    inherit(state.project_doc, profile)
    state.project_doc.setdefault("profiles", []).append(deepcopy(profile))
    state.p_profile = deepcopy(profile)
    state.p_unit = profile["unit"]
    state.pending_mission_profile = profile["id"]
    projects.sync_controls()
    projects.persist()
    st.rerun()


def column_controls(profile, stale, widget_key, save=None):
    save = save or save_profile
    with section("Columns"):
        a, b, c = st.columns(3)
        kind = a.selectbox(
            "Column type", list(COLUMN_TYPES), key=widget_key + "_type", disabled=stale
        )
        unit = b.selectbox(
            "New column unit", COLUMN_TYPES[kind], key=widget_key + "_unit_" + kind, disabled=stale
        )
        name = c.text_input(
            "Column name", value=kind, key=widget_key + "_name_" + kind, disabled=stale
        )
        role = "stress"
        custom_unit = ""
        if kind == "Temperature":
            role = st.selectbox(
                "Temperature role",
                ["stress", "minimum", "maximum"],
                format_func={
                    "stress": "Operating temperature",
                    "minimum": "Cycle minimum",
                    "maximum": "Cycle maximum",
                }.get,
                key=widget_key + "_role",
                disabled=stale,
            )
        elif kind == "Custom":
            custom_unit = st.text_input(
                "Custom column unit", key=widget_key + "_custom", disabled=stale
            )
        if st.button("Add column", disabled=stale):
            try:
                save(add_column(profile, kind, unit, name, role, custom_unit))
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        if profile["channels"]:
            a, b = st.columns([3, 1], vertical_alignment="bottom")
            index = a.selectbox(
                "Column to remove",
                list(range(len(profile["channels"]))),
                format_func=lambda i: channel_label(profile["channels"][i]),
                key=widget_key + "_remove",
                disabled=stale,
            )
            if b.button(
                "Remove column",
                disabled=stale,
                help="Removes this column and its values from this profile version. Earlier saved versions remain available.",
            ):
                save(remove_column(profile, index))
                st.rerun()


def handoff(run, model=None, key="mission_handoff"):
    from mission_workspace import source_from_run

    try:
        source = source_from_run(run, model)
    except ValueError:
        return
    if st.button(
        "Apply a mission profile",
        key=key,
        help="Create a mission prediction using this saved model. Existing physics profiles are copied when present.",
    ):
        if projects.save_editor():
            from model_library_ui import commit_navigation

            commit_navigation(create_analysis(st.session_state.project_doc, source))
        else:
            st.error(st.session_state.save_error)


def render():
    state = st.session_state
    with st.sidebar:
        saved = projects.sidebar()
    st.title("Mission Profiles")
    projects.analysis_details()
    prediction_tab, profile_tab, source_tab = st.tabs(
        ["Prediction", "Profile", "Model"],
        default="Prediction" if state.p_mission_source else "Profile",
    )
    sources = catalog(projects.store().runs())
    pinned = state.p_mission_source
    if pinned:
        sources[source_key(pinned)] = pinned
    with prediction_tab, section("Model & profile"):
        from model_library_ui import model_picker

        st.caption(
            "Compatible: positive-lifetime fits, ALT scale models, repairable power-law fits, and mechanism models."
        )
        empty = "Choose a saved model"
        selected = source_key(pinned) if pinned else empty
        choice = model_picker(
            "Model source",
            sources,
            selected,
            "choose_mission_model_" + projects.active()["id"],
            empty=empty,
        )
        if choice != selected:
            state.p_mission_source = deepcopy(sources.get(choice))
            pinned = state.p_mission_source
        assets = state.project_doc.get("profiles", [])
        selected_profile = state.p_profile
        options = {p["id"]: p for p in assets}
        if selected_profile:
            options.setdefault(selected_profile["id"], selected_profile)
        if options:
            profile_id = selected_profile["id"] if selected_profile else next(iter(options))
            key = "choose_mission_profile_" + projects.active()["id"]
            if state.get("pending_mission_profile"):
                state[key] = state.pop("pending_mission_profile")
            if state.get(key) not in options:
                state[key] = profile_id
            from organization import owner_key, owner_label

            profile_labels = {
                k: p["name"] + " · " + owner_label(state.project_doc, owner_key(p))
                for k, p in options.items()
            }
            chosen = st.selectbox(
                "Mission profile", list(options), format_func=profile_labels.get, key=key
            )
            if not selected_profile or chosen != selected_profile["id"]:
                state.p_profile = deepcopy(options[chosen])
                state.p_unit = state.p_profile["unit"]
            latest = options[chosen]
            if latest["revision"] != state.p_profile["revision"]:
                st.caption(
                    f"Newer profile available: version {latest['revision']}. This analysis uses version {state.p_profile['revision']}."
                )
                if st.button("Use latest profile"):
                    state.p_profile = deepcopy(latest)
                    state.p_unit = latest["unit"]
                    projects.sync_controls()
                    projects.persist()
                    st.rerun()
        a, b = st.columns(2)
        if a.button("New profile for this model", disabled=pinned is None):
            add_profile(new_profile(pinned, f"Mission profile {len(assets) + 1}"))
        if b.button("Duplicate profile", disabled=state.p_profile is None):
            p = deepcopy(state.p_profile)
            p.update(id=identifier(), revision=1, name=p["name"] + " copy")
            add_profile(p)
        a, b = st.columns(2)
        a.number_input(
            "Profile repetitions",
            min_value=1e-9,
            max_value=1000.0,
            format="%.6g",
            key="p_repetitions",
            help="Repeats blocks in order. 1.5 runs one full profile, then the first half of its elapsed duration.",
        )
        b.number_input("Confidence level (%)", min_value=0.01, max_value=99.99, key="p_confidence")
        if pinned:
            st.caption(
                "Pinned model · "
                + pinned["analysis_name"]
                + " · "
                + pinned["model"]
                + " · "
                + pinned["unit"]
                + " · run "
                + pinned["run_id"][:8]
            )
            from model_library_ui import source_actions

            source_actions(pinned, "mission", widget_key="mission_source")
        elif not sources:
            st.info(
                "Save a Life Data, ALT, Repairable Systems, or mechanism model to predict a mission."
            )
    with profile_tab:
        p = state.p_profile
        if p is None:
            if st.button("Create operating-time profile"):
                add_profile(new_profile())
        else:
            newest = next(
                (x for x in state.project_doc.get("profiles", []) if x["id"] == p["id"]), p
            )
            from organization import owner_key, owner_label

            shared = owner_key(newest) != owner_key(projects.active())
            stale = newest["revision"] != p["revision"] or shared
            st.caption("Profile owner: " + owner_label(state.project_doc, owner_key(newest)))
            if shared:
                st.info(
                    "This profile belongs to another item. Use its saved version here, or duplicate it to edit a copy for this item."
                )
            st.caption(
                f"Profile version {p['revision']} · {p['unit']} · saved separately from the model"
            )
            users = [
                a["name"]
                for a in state.project_doc["analyses"]
                if a["id"] != projects.active()["id"]
                and (a["settings"].get("profile") or {}).get("id") == p["id"]
            ]
            if users:
                st.caption(
                    "Also used by: "
                    + ", ".join(users)
                    + ". Other analyses retain their saved version until updated."
                )
            name_key = (
                "mission_profile_name_"
                + projects.active()["id"]
                + "_"
                + p["id"]
                + "_"
                + str(p["revision"])
            )
            name = st.text_input("Profile name", value=p["name"], key=name_key, disabled=stale)
            if name.strip() and name != p["name"]:
                q = deepcopy(p)
                q["name"] = name.strip()
                save_profile(q)
                st.rerun()
            from mission_workspace import HOURS, time_factor
            from stress_units import STRESS_TYPES, convert_stress

            time_units = list(HOURS) if p["unit"] in HOURS else [p["unit"]]
            unit = st.selectbox(
                "Profile time unit",
                time_units,
                index=time_units.index(p["unit"]),
                key=name_key + "_time_unit",
                disabled=stale,
            )
            if unit != p["unit"]:
                q = deepcopy(p)
                try:
                    for row in q["rows"]:
                        row["Duration"] = float(row["Duration"]) * time_factor(p["unit"], unit)
                    q["unit"] = unit
                    save_profile(q)
                    st.rerun()
                except (ValueError, TypeError):
                    st.error("Correct block durations before converting units.")
            for i, c in enumerate(p["channels"]):
                if i % 3 == 0:
                    unit_columns = st.columns(min(3, len(p["channels"]) - i))
                units = STRESS_TYPES.get(c["type"], [c["unit"]])
                unit = unit_columns[i % 3].selectbox(
                    c["name"] + " unit",
                    units,
                    index=units.index(c["unit"]),
                    key=name_key + "_unit_" + str(i),
                    disabled=stale,
                    format_func=lambda u, custom=c.get("custom_unit"): custom or u,  # noqa: B008 - bind this column's label now
                )
                if unit != c["unit"]:
                    q = deepcopy(p)
                    try:
                        for row in q["rows"]:
                            row["Stress" + str(i + 1)] = float(
                                convert_stress(row["Stress" + str(i + 1)], c["unit"], unit)
                            )
                        q["channels"][i]["unit"] = unit
                        save_profile(q)
                        st.rerun()
                    except (ValueError, TypeError):
                        st.error("Correct channel values before converting units.")
            column_controls(p, stale, name_key + "_columns")
            config = {
                "Block": st.column_config.TextColumn("Block", required=True),
                "Duration": st.column_config.NumberColumn(
                    "Duration (" + p["unit"] + ")", min_value=1e-12, required=True
                ),
                "Duty": st.column_config.NumberColumn(
                    "Duty fraction",
                    min_value=0.0,
                    max_value=1.0,
                    default=1.0,
                    required=True,
                    help="0 = idle; 1 = continuously operating. Aging is assumed to pause during idle time.",
                ),
            }
            for i, c in enumerate(p["channels"]):
                config["Stress" + str(i + 1)] = st.column_config.NumberColumn(
                    channel_label(c), required=True
                )
            key = (
                "mission_blocks_"
                + projects.active()["id"]
                + "_"
                + p["id"]
                + "_"
                + str(p["revision"])
            )
            columns = ["Block", "Duration", "Duty"] + [
                "Stress" + str(i + 1) for i in range(len(p["channels"]))
            ]
            st.data_editor(
                pd.DataFrame(p["rows"], columns=columns),
                hide_index=True,
                num_rows="dynamic",
                width="stretch",
                column_config=config,
                key=key,
                on_change=update_editor,
                args=(key,),
                disabled=stale,
            )
            st.download_button(
                "Download profile CSV",
                profile_frame(p).to_csv(index=False),
                "mission-profile.csv",
                "text/csv",
            )
            with section("Import profile"):
                st.caption(
                    "Columns: "
                    + ", ".join(profile_frame(p).columns)
                    + ". Plain column names and legacy Stress1/Stress2 headers also work."
                )
                uploaded = st.file_uploader("Profile CSV", type=["csv"])
                text = st.text_area("Paste profile CSV", key="mission_csv_" + p["id"])
                if st.button("Use profile CSV", disabled=stale):
                    try:
                        if uploaded is not None and uploaded.size > 5_000_000:
                            raise ValueError("Use a CSV smaller than 5 MB.")
                        frame = pd.read_csv(
                            io.BytesIO(uploaded.getvalue()) if uploaded else io.StringIO(text)
                        )
                        if len(frame) > 500:
                            raise ValueError("Use at most 500 blocks.")
                        frame = import_frame(p, frame)
                        q = deepcopy(p)
                        q["rows"] = projects.frame_rows(frame)
                        save_profile(q)
                        st.rerun()
                    except (ValueError, UnicodeError) as exc:
                        st.error(str(exc))
    with source_tab:
        if pinned:
            st.write(pinned["analysis_name"] + " · " + pinned["model"])
            st.caption("Saved " + pinned["saved_at"] + " · " + pinned["run_id"])
            payload = pinned["payload"]
            from snapshots import restore_table

            if pinned["kind"] in {"life", "alt"}:
                st.dataframe(
                    restore_table(payload["fits"][pinned["model"]]["results"]),
                    hide_index=True,
                    width="stretch",
                )
            else:
                parameters = restore_table(payload["parameters"])
                if pinned["kind"] == "physics_mechanism":
                    parameters = parameters[parameters.Design == pinned["model"]]
                    design = next(d for d in payload["designs"] if d["label"] == pinned["model"])
                    if design.get("fit"):
                        st.dataframe(
                            pd.DataFrame(design["fit"]["parameters"]),
                            hide_index=True,
                            width="stretch",
                        )
                st.dataframe(parameters, hide_index=True, width="stretch")
            st.caption(
                "The source analysis keeps its fitted curves, observations, and diagnostics. Profile edits do not refit it."
            )
        else:
            st.info("Select a saved model on the Prediction tab.")
    projects.sync_controls()
    projects.persist()
    current = projects.active()
    settings = deepcopy(current["settings"])
    key = fingerprint([], settings)
    with prediction_tab:
        try:
            if (
                state.get("analysis_key") != key
                or getattr(state.get("result"), "workspace", None) != "mission"
            ):
                state.result = calculate(settings)
                state.analysis_key = key
            r = state.result
            a, b, c = st.columns(3)
            a.metric(
                r.metric + " at mission end",
                f"{r.timeline[r.metric].iloc[-1]:.2%}"
                if r.metric == "Reliability"
                else f"{r.timeline[r.metric].iloc[-1]:,.6g}",
            )
            b.metric("Elapsed time (" + r.unit + ")", f"{r.timeline.Elapsed.iloc[-1]:,.6g}")
            c.metric(
                "Operating exposure (" + r.unit + ")",
                f"{r.timeline['Operating exposure'].iloc[-1]:,.6g}",
            )
            curve_tab, schedule_tab, table_tab = st.tabs(
                ["Prediction curve", "Conditions over time", "Block results"]
            )
            with curve_tab:
                st.toggle(
                    "Confidence interval", key="p_show_ci", disabled="Lower CI" not in r.timeline
                )
                figure = chart(r, state.p_show_ci)
                st.plotly_chart(figure, width="stretch", config={"displaylogo": False})
            with schedule_tab:
                st.plotly_chart(profile_chart(r), width="stretch", config={"displaylogo": False})
            with table_tab:
                st.dataframe(block_frame(r), hide_index=True, width="stretch")
            for notice in r.notices:
                st.caption(notice)
            with st.expander("Model assumptions"):
                for note in NOTES:
                    st.write(note)
                for url in REFERENCES:
                    st.markdown("[Calculation reference](" + url + ")")
            projects.sync_controls()
            last = (
                projects.store().get_run(current["last_run_id"]) if current["last_run_id"] else None
            )
            if (
                last is None
                or last["fingerprint"] != key
                or last["view"] != current["view"]
                or last["notes"] != current["notes"]
                or last["analysis_name"] != current["name"]
            ):
                snapshot = projects.capture_run(r, pd.DataFrame(), settings, current["view"])
                previous = current["last_run_id"]
                current["last_run_id"] = snapshot["id"]
                if not projects.persist(run=snapshot):
                    current["last_run_id"] = previous
            if r.metric == "Reliability" and st.button(
                "Create test plan for this mission", disabled=bool(state.get("save_error"))
            ):
                from model_library_ui import commit_navigation

                if projects.save_editor():
                    commit_navigation(
                        create_test_plan(
                            state.project_doc, projects.store().get_run(current["last_run_id"])
                        )
                    )
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr(
                    "mission.json",
                    json.dumps(
                        {"settings": settings, "result": pack(r)}, indent=2, allow_nan=False
                    ),
                )
                bundle.writestr("timeline.csv", r.timeline.to_csv(index=False))
                bundle.writestr("blocks.csv", block_frame(r).to_csv(index=False))
                bundle.writestr("prediction.html", figure.to_html(include_plotlyjs=True))
            st.download_button(
                "Download mission analysis",
                output.getvalue(),
                "mission-analysis.zip",
                "application/zip",
            )
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            st.info(str(exc)) if not settings["profile"] or not settings[
                "mission_source"
            ] else st.error(str(exc))
    projects.report_shortcut()
    if state.get("save_error"):
        saved.error("Not saved")
        st.error(state.save_error)
        st.download_button(
            "Download unsaved draft",
            json.dumps(state.project_doc, indent=2),
            "unsaved-project.json",
            "application/json",
        )
        if st.button("Reload saved project"):
            projects.activate(state.project_path)
            st.rerun()
    else:
        saved.caption("✓ Saved · " + state.saved_at[11:19] + " UTC")
