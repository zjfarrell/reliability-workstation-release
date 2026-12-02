"""Project controls shared by analysis workspaces."""

import hashlib
import sqlite3
import zipfile
from copy import deepcopy

import pandas as pd
import streamlit as st

from life_data import rows_frame, with_counts
from projects import (
    DEFAULT_SETTINGS,
    DEFAULT_VIEW,
    SaveConflict,
    change_alt_mode,
    change_physics_mode,
    change_repairable_mode,
    encode,
    fingerprint,
    frame_rows,
    identifier,
    new_analysis,
    now,
    project_root,
    workspace_group,
)
from server_access import server_mode
from server_ui import accessible_projects as list_projects
from server_ui import create_project, render_access_settings
from server_ui import import_archive as import_project_archive
from server_ui import project_store as ProjectStore
from snapshots import pack, unpack
from workflow_ui import section


def store():
    return ProjectStore(st.session_state.project_path)


def active():
    return next(
        (
            a
            for a in st.session_state.project_doc["analyses"]
            if a["id"] == st.session_state.project_doc["active_analysis"]
        ),
        None,
    )


def dataset():
    return next(
        d for d in st.session_state.project_doc["datasets"] if d["id"] == active()["dataset_id"]
    )


def workspace():
    return (active() or {}).get("workspace", "life")


def apply_defaults(analysis):
    if workspace_group(analysis.get("workspace")) == "alt":
        from stress_units import infer_type

        for suffix in ("", "2") if analysis.get("workspace") == "alt_dual" else ("",):
            values = analysis["settings"]
            if "stress_type" + suffix not in values:
                values["stress_type" + suffix] = infer_type(
                    values.get("stress_unit" + suffix, "°C")
                )
    if analysis.get("workspace") == "system":
        from system_reliability import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif analysis.get("workspace") == "mission":
        from mission_workspace import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif analysis.get("workspace") == "physics_mechanism":
        from mechanism_models import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif analysis.get("workspace") == "physics_crack":
        from crack_growth import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif analysis.get("workspace") == "physics_strain":
        from strain_life import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif analysis.get("workspace") == "physics":
        from fatigue import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif analysis.get("workspace") == "stress_strength":
        from stress_strength import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif analysis.get("workspace") == "explorer":
        from explorer import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif analysis.get("workspace") == "maintenance":
        from maintenance import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif analysis.get("workspace") == "repairable":
        from repairable import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif analysis.get("workspace") == "planning":
        from planning import PLAN_SETTINGS, PLAN_VIEW

        settings, view = PLAN_SETTINGS, PLAN_VIEW
    elif analysis.get("workspace") == "alt_dual":
        from alt import DUAL_SETTINGS, DUAL_VIEW

        settings, view = DUAL_SETTINGS, DUAL_VIEW
    elif analysis.get("workspace") == "alt":
        from alt import ALT_SETTINGS, ALT_VIEW

        settings, view = ALT_SETTINGS, ALT_VIEW
    else:
        settings, view = DEFAULT_SETTINGS, DEFAULT_VIEW
    analysis["settings"] = {**settings, **analysis["settings"]}
    analysis["view"] = {**view, **analysis["view"]}


def workspace_switcher():
    from organization import owner_key

    labels = {
        "life": "Life data",
        "system": "System reliability",
        "alt": "Accelerated life testing",
        "mission": "Mission profiles",
        "planning": "Test planning",
        "repairable": "Repairable systems",
        "explorer": "Distribution explorer",
        "stress_strength": "Stress–Strength",
        "physics": "Physics of Failure",
    }
    current = workspace_group(workspace())
    matching = [
        a for a in st.session_state.project_doc["analyses"] if owner_key(a) == owner_key(active())
    ]
    groups = {workspace_group(a.get("workspace", "life")) for a in matching}
    options = [k for k in labels if k in groups]
    choice = st.sidebar.selectbox(
        "Workspace",
        options,
        index=options.index(current),
        format_func=labels.get,
        key=navigation_key("workspace"),
    )
    if choice != current:
        from model_library_ui import open_analysis

        open_analysis(
            next(
                a["id"]
                for a in reversed(matching)
                if workspace_group(a.get("workspace", "life")) == choice
            )
        )


def repairable_method_selector():
    labels = {"repairable": "Failure histories & growth", "maintenance": "Maintenance planning"}
    choice = st.sidebar.selectbox(
        "Analysis type",
        list(labels),
        index=list(labels).index(workspace()),
        format_func=labels.get,
        key=navigation_key("repairable_method"),
    )
    if choice != workspace():
        if not save_editor():
            st.error(st.session_state.save_error)
            st.stop()
        previous = deepcopy(st.session_state.project_doc)
        change_repairable_mode(st.session_state.project_doc, active(), choice)
        if persist():
            activate(st.session_state.project_path)
            st.rerun()
        st.session_state.project_doc = previous
        st.error(st.session_state.save_error)
        st.stop()


def physics_method_selector():
    labels = {
        "physics": "Stress-life (S–N)",
        "physics_strain": "Strain-life (ε–N)",
        "physics_crack": "Crack growth",
        "physics_mechanism": "Mechanism models",
    }
    choice = st.sidebar.selectbox(
        "Analysis type",
        list(labels),
        index=list(labels).index(workspace()),
        format_func=labels.get,
        key=navigation_key("physics_method"),
    )
    if choice != workspace():
        if not save_editor():
            st.error(st.session_state.save_error)
            st.stop()
        previous = deepcopy(st.session_state.project_doc)
        change_physics_mode(st.session_state.project_doc, active(), choice)
        if persist():
            activate(st.session_state.project_path)
            st.rerun()
        st.session_state.project_doc = previous
        st.error(st.session_state.save_error)
        st.stop()


def alt_stress_selector():
    kinds = {1: "alt", 2: "alt_dual"}
    count = st.selectbox(
        "Number of stresses",
        [1, 2],
        index=1 if workspace() == "alt_dual" else 0,
        format_func=lambda n: "One stress" if n == 1 else "Two stresses",
        key=navigation_key("stress_count"),
    )
    if kinds[count] != workspace():
        if not save_editor():
            st.error(st.session_state.save_error)
            st.stop()
        previous_doc = deepcopy(st.session_state.project_doc)
        change_alt_mode(st.session_state.project_doc, active(), kinds[count])
        if persist():
            activate(st.session_state.project_path)
            st.rerun()
        st.session_state.project_doc = previous_doc
        st.error(st.session_state.save_error)
        st.stop()


def activate(path, version=None, document=None):
    saved_doc, saved_version, timestamp = ProjectStore(path).load()
    doc = document if document is not None else saved_doc
    from organization import migrate

    migrate(doc)
    for analysis in doc["analyses"]:
        apply_defaults(analysis)
        from data_assets import apply_metadata

        source = next(d for d in doc["datasets"] if d["id"] == analysis["dataset_id"])
        apply_metadata(analysis, source)
    # A browser may retain the outgoing widgets through st.rerun(). Revisiting
    # an analysis must never reuse those widgets' old navigation commands.
    st.session_state.navigation_revision = st.session_state.get("navigation_revision", 0) + 1
    st.session_state.project_path = str(path)
    st.session_state.project_doc = doc
    st.session_state.project_version = saved_version if version is None else version
    st.session_state.saved_at = timestamp
    st.session_state.pop("save_error", None)
    st.session_state.pop("result", None)
    st.session_state.pop("analysis_key", None)
    st.session_state.pop("report_id", None)
    st.session_state.pop("project_export", None)
    st.session_state.pop("history_version", None)
    st.session_state.pop("choose_workspace", None)
    st.session_state.pop("choose_stress_count", None)
    st.session_state.pop("choose_physics_method", None)
    st.session_state.pop("choose_repairable_method", None)
    st.session_state.pop("choose_maintenance_source", None)
    st.session_state.pop("choose_minimal_source", None)
    st.session_state.pop("choose_duration_source", None)
    for key in list(st.session_state):
        if key.startswith(("choose_analysis_", "explorer_source_", "stress_source_", "compose_")):
            st.session_state.pop(key, None)
    for key in (
        "choose_stress_type",
        "choose_stress_type2",
        "choose_stress_unit",
        "choose_stress_unit2",
    ):
        st.session_state.pop(key, None)
    st.session_state.pop("auto_initial_fit", None)
    for key in list(st.session_state):
        if key.startswith("p_"):
            del st.session_state[key]
    st.session_state.p_project_name = doc["name"]
    if active() is None:
        st.session_state.data = pd.DataFrame(
            {"Time": pd.Series(dtype=float), "Status": pd.Series(dtype=str)}
        )
        st.session_state.revision = st.session_state.get("revision", -1) + 1
        return
    analysis, data = active(), dataset()
    if analysis.get("workspace") == "repairable":
        from repairable import data_frame

        st.session_state.data = data_frame(data["rows"])
    else:
        st.session_state.data = rows_frame(data["rows"])
    if analysis.get("workspace") in {"alt", "alt_dual"} and "Stress" not in st.session_state.data:
        st.session_state.data["Stress"] = pd.Series(index=st.session_state.data.index, dtype=float)
    if analysis.get("workspace") == "alt_dual" and "Stress2" not in st.session_state.data:
        st.session_state.data["Stress2"] = pd.Series(index=st.session_state.data.index, dtype=float)
    if st.session_state.data.empty:
        st.session_state.data = st.session_state.data.astype({"Time": float, "Status": str})
    st.session_state.source = data["name"]
    st.session_state.revision = st.session_state.get("revision", -1) + 1
    for key, value in {**analysis["settings"], **analysis["view"]}.items():
        st.session_state["p_" + key] = value
    st.session_state.p_project_name = doc["name"]
    st.session_state.p_dataset_name = data["name"]
    st.session_state.p_analysis_name = analysis["name"]
    st.session_state.p_notes = analysis["notes"]
    if analysis["last_run_id"]:
        run = store().get_run(analysis["last_run_id"])
        st.session_state.result = unpack(run["result"])
        st.session_state.analysis_key = run["fingerprint"]


def initialize():
    if "project_doc" in st.session_state:
        if active() is None:
            return
        if workspace() != "repairable":
            st.session_state.data = with_counts(st.session_state.data)
        for analysis in st.session_state.project_doc["analyses"]:
            apply_defaults(analysis)
        for key, value in {**active()["settings"], **active()["view"]}.items():
            control = "p_" + key
            # Keep analysis controls independent of widget cleanup. Results may
            # temporarily hide them after fitting inputs change; explicitly
            # resend their values when the browser mounts the controls again.
            st.session_state[control] = st.session_state.get(control, value)
        # Metadata remains available even when its input lives on another page,
        # including sessions already open when the navigation layout changes.
        for control, value in {
            "p_project_name": st.session_state.project_doc["name"],
            "p_dataset_name": dataset()["name"],
            "p_analysis_name": active()["name"],
        }.items():
            st.session_state[control] = st.session_state.get(control) or value
        st.session_state.p_notes = st.session_state.get("p_notes", active()["notes"])
        return
    available, errors = list_projects()
    for error in errors:
        st.warning(f"Could not read project: {error}")
    if available:
        activate(available[0]["path"])
    elif server_mode():
        from organization import empty_project

        activate(create_project(empty_project("My first project")))
    else:
        from example_project import build_example

        path = build_example(project_root())
        activate(path)
    st.session_state.project_overview = True
    st.session_state.project_page = "Overview"


def persist(run=None):
    try:
        version, timestamp = store().save(
            st.session_state.project_doc, st.session_state.project_version, run=run
        )
        if version != st.session_state.project_version:
            st.session_state.pop("project_export", None)
        st.session_state.project_version = version
        st.session_state.saved_at = timestamp
        st.session_state.pop("save_error", None)
        return True
    except (SaveConflict, sqlite3.Error, OSError, ValueError) as exc:
        st.session_state.save_error = str(exc)
        return False


def sync_controls():
    if active() is None:
        st.session_state.project_doc["name"] = (
            st.session_state.get("p_project_name", st.session_state.project_doc["name"]).strip()
            or "Untitled project"
        )
        return
    analysis, doc = active(), st.session_state.project_doc
    for key in analysis["settings"]:
        analysis["settings"][key] = st.session_state.get("p_" + key, analysis["settings"][key])
    for key in analysis["view"]:
        analysis["view"][key] = st.session_state.get("p_" + key, analysis["view"][key])
    from data_assets import apply_metadata

    apply_metadata(analysis, dataset())
    doc["name"] = st.session_state.get("p_project_name", doc["name"]).strip() or "Untitled project"
    dataset()["name"] = (
        st.session_state.get("p_dataset_name", dataset()["name"]).strip() or "Untitled dataset"
    )
    analysis["name"] = (
        st.session_state.get("p_analysis_name", analysis["name"]).strip() or "Untitled analysis"
    )
    analysis["notes"] = st.session_state.get("p_notes", analysis["notes"])
    st.session_state.source = dataset()["name"]


def save_editor():
    if active() is None:
        sync_controls()
        return persist()
    # Capture the last visible editor payload before switching projects/analyses.
    payload = st.session_state.get(f"editor_{st.session_state.revision}", {})
    frame = st.session_state.data.copy()
    for row, changes in payload.get("edited_rows", {}).items():
        for column, value in changes.items():
            frame.loc[int(row), column] = value
    frame = frame.drop(index=payload.get("deleted_rows", []), errors="ignore")
    if payload.get("added_rows"):
        frame = pd.concat([frame, pd.DataFrame(payload["added_rows"])], ignore_index=True)
    dataset()["rows"] = frame_rows(frame)
    sync_controls()
    return persist()


def navigation_key(control):
    # Stable during ordinary reruns, fresh on every activation (including a
    # return to the same analysis). Analysis identity alone replays stale choices.
    return (
        "navigate_"
        + control
        + "_"
        + st.session_state.project_doc["id"]
        + "_"
        + (active() or {}).get("id", "home")
        + "_"
        + workspace()
        + "_"
        + str(st.session_state.get("navigation_revision", 0))
    )


def project_selector():
    if st.session_state.get("project_selector_rendered"):
        return
    st.session_state.project_selector_rendered = True
    available, _errors = list_projects()
    paths = [p["path"] for p in available]
    labels = {p["path"]: p["name"] for p in available}
    for item in available:
        if sum(p["name"] == item["name"] for p in available) > 1:
            labels[item["path"]] += " · " + item["path"].rsplit("/", 1)[-1][:6]
    current = st.session_state.project_path
    if current not in paths:
        paths.append(current)
        labels[current] = st.session_state.project_doc["name"]
    choice = st.selectbox(
        "Project",
        paths,
        index=paths.index(current),
        format_func=lambda p: labels[p],
        key=navigation_key("project"),
    )
    if choice != current and save_editor():
        activate(choice)
        st.session_state.organization_page = None
        st.session_state.project_overview = True
        st.session_state.project_page = "Overview"
        st.session_state.creating_analysis = False
        st.session_state.dataset_editor = False
        st.session_state.pop("choose_analysis", None)
        st.rerun()


def sidebar():
    st.session_state.visited_analysis = True
    from organization import owner_key

    project_selector()
    current = st.session_state.project_path
    analyses = [
        a
        for a in st.session_state.project_doc["analyses"]
        if workspace_group(a.get("workspace", "life")) == workspace_group(workspace())
        and owner_key(a) == owner_key(active())
    ]
    ids = [a["id"] for a in analyses]
    names = {a["id"]: a["name"] for a in analyses}
    for aid, name in list(names.items()):
        if sum(a["name"] == name for a in analyses) > 1:
            names[aid] = name + " · " + aid[:6]
    choice = st.selectbox(
        "Analysis",
        ids,
        index=ids.index(active()["id"]),
        format_func=lambda i: names[i],
        key=navigation_key("analysis"),
    )
    if choice != active()["id"] and save_editor():
        st.session_state.project_doc["active_analysis"] = choice
        if persist():
            activate(current)
            st.rerun()
    if st.button("New analysis", key="workspace_new_analysis"):
        begin_analysis()
    return st.empty()


def data_source():
    """Reuse compatible project data without discarding the current dataset."""
    doc = st.session_state.project_doc
    current = active()["dataset_id"]
    sources = {d["id"]: d for d in doc["datasets"] if d.get("workspace", "life") == workspace()}
    sources.setdefault(current, dataset())
    with section("Dataset"):
        if dataset().get("metadata"):
            st.caption("Edit shared units and column meanings in Dataset settings.")
        if st.button("Dataset settings") and save_editor():
            activate(st.session_state.project_path)
            st.session_state["pending_managed_dataset_" + doc["id"]] = current
            st.session_state.dataset_editor = True
            st.rerun()
        choice = st.selectbox(
            "Project dataset",
            list(sources),
            index=list(sources).index(current),
            format_func=lambda k: sources[k]["name"],
            key=navigation_key("dataset"),
            help="Uses the stored values without conversion. Match the analysis time and stress units to the selected data.",
        )
        users = [
            a["name"]
            for a in doc["analyses"]
            if a["dataset_id"] == current and a["id"] != active()["id"]
        ]
        if users:
            st.caption("Shared with: " + ", ".join(users) + ". Edits apply to those analyses too.")
        if choice != current and st.button("Use selected dataset"):
            if not save_editor():
                st.error(st.session_state.save_error)
                return
            previous = deepcopy(st.session_state.project_doc)
            active()["dataset_id"] = choice
            if persist():
                activate(st.session_state.project_path)
                st.rerun()
            st.session_state.project_doc = previous


def save_details():
    sync_controls()
    persist()


def save_dataset_name(widget_key):
    st.session_state.p_dataset_name = st.session_state[widget_key]
    save_details()


def analysis_details():
    """Only analysis-local metadata belongs in an analysis workspace."""
    from organization import owner_key, owner_label, owners

    st.caption(
        st.session_state.project_doc["name"]
        + " / "
        + owner_label(st.session_state.project_doc, owner_key(active()))
    )
    if owner_key(active()) not in owners(st.session_state.project_doc):
        st.warning(
            "This existing analysis needs a Part or System. Use Needs assignment to give it a home."
        )
        st.stop()
    a, b = st.columns(2)
    a.text_input("Analysis name", key="p_analysis_name", max_chars=150, on_change=save_details)
    # Imports may rename the dataset later in this render. Keep their mutable
    # value separate from the mounted input, then refresh it on the next run.
    dataset_key = "detail_dataset_" + active()["id"]
    st.session_state[dataset_key] = st.session_state.p_dataset_name
    b.text_input(
        "Specification name"
        if workspace() in {"planning", "mission", "system"}
        else "Dataset name",
        key=dataset_key,
        max_chars=150,
        on_change=save_dataset_name,
        args=(dataset_key,),
    )
    st.text_area(
        "Analysis notes", key="p_notes", max_chars=10000, height=68, on_change=save_details
    )

    from allocation_requirement_ui import banner

    banner(active())


def open_overview(report_run=None):
    if not save_editor():
        st.error(st.session_state.save_error)
        return
    # Rebase the editor before it is unmounted. Otherwise a later overview save
    # can replay an old base frame after Streamlit cleans up the widget payload.
    activate(st.session_state.project_path)
    st.session_state.project_overview = True
    st.session_state.project_page = "Reports" if report_run else "Overview"
    if report_run:
        st.session_state.report_requested_runs = (st.session_state.project_doc["id"], [report_run])
    st.rerun()


def report_shortcut():
    run_id = active().get("last_run_id")
    if st.button(
        "Create report from this analysis",
        disabled=not run_id,
        help="Opens project reporting with this analysis’s latest saved result selected.",
    ):
        open_overview(run_id)


def project_management():
    st.subheader("Project Settings")
    render_access_settings()
    st.text_input("Project name", key="p_project_name", max_chars=150, on_change=save_details)
    with section("New project"):
        with st.form("new_project_form", clear_on_submit=True):
            name = st.text_input("New project name", max_chars=150)
            if st.form_submit_button("Create project") and name.strip() and save_editor():
                from organization import empty_project

                doc = empty_project(name)
                path = create_project(doc)
                activate(path)
                st.session_state.pop("choose_project", None)
                st.session_state.pop("choose_analysis", None)
                st.rerun()
    with st.expander("Autosave history"):
        versions = store().history()
        version = st.selectbox(
            "Saved version",
            [v[0] for v in versions],
            key="history_version",
            format_func=lambda v: f"Version {v} · {dict(versions)[v]}",
        )
        st.caption(
            "Restoring creates a new version. Previous versions and completed runs remain available."
        )
        if st.button("Restore version"):
            historical, _, _ = store().load(version)
            old = st.session_state.project_doc
            st.session_state.project_doc = historical
            if persist():
                activate(st.session_state.project_path)
                st.session_state.pop("choose_analysis", None)
                st.session_state.project_overview = True
                st.rerun()
            else:
                st.session_state.project_doc = old
    with section("Import project ZIP"):
        uploaded = st.file_uploader("Project ZIP", type=["zip"], key="project_zip")
        if st.button("Open imported project", disabled=uploaded is None) and save_editor():
            try:
                path = import_project_archive(uploaded.getvalue())
                activate(path)
                st.session_state.pop("choose_project", None)
                st.session_state.pop("choose_analysis", None)
                st.rerun()
            except (
                ValueError,
                OSError,
                sqlite3.Error,
                zipfile.BadZipFile,
                KeyError,
                TypeError,
            ) as exc:
                st.error(f"Could not open project: {exc}")
    st.caption(f"Saved locally: {store().directory}")
    # Export bytes are generated on click so a download never includes a stale draft.
    if st.button("Prepare project ZIP") and save_editor():
        st.session_state.project_export = store().export()
    if "project_export" in st.session_state:
        st.download_button(
            "Download project ZIP",
            st.session_state.project_export,
            "reliability-project.zip",
            "application/zip",
        )


def result_record(result):
    from result_records import evidence_record, provenance

    linked = (active() or {}).get("allocation_requirement")
    allocation_record = {"allocation_requirement": deepcopy(linked)} if linked else {}
    build = provenance(result)
    if getattr(result, "fit_evidence", None) is not None:
        return {"build_provenance": build, **result.fit_evidence, **allocation_record}
    analysis = active()
    previous = (
        store().get_run(analysis["last_run_id"])
        if analysis is not None and analysis.get("last_run_id")
        else None
    )
    same_result = (
        previous
        and previous["fingerprint"] == st.session_state.get("analysis_key")
        and previous["result"].get("build_provenance", {"status": "Unspecified"}) == build
    )
    return {
        **allocation_record,
        "build_provenance": build,
        **evidence_record(
            previous
            if same_result
            else {**dataset(), "evidence_recorded_at": build.get("recorded_at", "Unspecified")}
        ),
    }


def capture_run(result, valid_data, settings, view):
    analysis = active()
    rows = frame_rows(valid_data)
    from organization import owner_snapshot

    record = result_record(result)

    return {
        "id": identifier(),
        "created_at": now(),
        "analysis_id": analysis["id"],
        "owner": owner_snapshot(st.session_state.project_doc, analysis),
        "workspace": workspace(),
        "analysis_name": analysis["name"],
        "dataset_id": dataset()["id"],
        "dataset_name": dataset()["name"],
        **{k: v for k, v in record.items() if k != "build_provenance"},
        "data": rows,
        "data_hash": hashlib.sha256(encode(rows).encode()).hexdigest(),
        "settings": deepcopy(settings),
        "view": deepcopy(view),
        "notes": analysis["notes"],
        "fingerprint": fingerprint(rows, settings),
        "result": pack(result),
    }


def reports_tab():
    runs = store().runs()
    if not runs:
        st.info("Run an analysis to create a report.")
        return
    by_id = {run["id"]: run for run in runs}
    from report_builder_ui import render

    render(runs)
    reports = store().reports()
    if reports:
        report_ids = [r[0] for r in reports]
        labels = {r[0]: f"{r[2]} · {r[1][:19]}" for r in reports}
        chosen = st.selectbox(
            "Saved reports",
            report_ids,
            index=report_ids.index(st.session_state.report_id)
            if st.session_state.get("report_id") in report_ids
            else 0,
            format_func=lambda i: labels[i],
        )
        html, pdf = store().get_report(chosen)
        a, b = st.columns(2)
        a.download_button("Download PDF", pdf, "reliability-report.pdf", "application/pdf")
        b.download_button("Download printable HTML", html, "reliability-report.html", "text/html")
    with st.expander("Saved analysis history"):
        run_id = st.selectbox(
            "Completed run",
            list(by_id),
            format_func=lambda i: (
                f"{by_id[i]['analysis_name']} · {by_id[i]['created_at'][:19]} · {i[:6]}"
            ),
        )
        run = by_id[run_id]
        mean_life = run["result"].get("kind") == "mean_life"
        if run["result"].get("workspace") in {
            "system",
            "maintenance",
            "explorer",
            "stress_strength",
            "physics_strain",
            "physics_crack",
            "physics_mechanism",
        }:
            st.json(
                {
                    "model": run["view"]["selected"],
                    "unit": run["result"].get("unit", run["settings"]["unit"]),
                    "uncertainty": "Point estimates only",
                    "saved": run["created_at"],
                }
            )
        elif run["result"].get("kind") == "sequential":
            st.json(
                {
                    "model": run["view"]["selected"],
                    "time_unit": run["settings"]["seq_unit"],
                    "false_rejection_target_percent": run["result"]["alpha"] * 100,
                    "false_acceptance_target_percent": run["result"]["beta"] * 100,
                    "saved": run["created_at"],
                }
            )
        else:
            st.json(
                {
                    "model": run["view"]["selected"],
                    "time_unit": run["result"]["unit"] if mean_life else run["settings"]["unit"],
                    "confidence": run["result"]["confidence"] * 100
                    if mean_life
                    else run["settings"]["confidence"],
                    "dataset_version": run["data_hash"][:12],
                    "saved": run["created_at"],
                }
            )
        st.dataframe(unpack(run["result"]).comparison, hide_index=True, width="stretch")
        if run["result"].get("workspace") in {"system_comparison", "system_allocation"}:
            st.caption(
                "System allocation and comparison snapshots retain the exact inputs. Open the corresponding system tab to work with current designs."
            )
            return
        if st.button("Restore run inputs") and save_editor():
            original = next(
                (
                    a
                    for a in st.session_state.project_doc["analyses"]
                    if a["id"] == run["analysis_id"]
                ),
                None,
            )
            if original is None:
                # A project-history restore may predate this analysis or dataset.
                source = identifier()
                original = new_analysis(source, run["analysis_name"], run.get("workspace", "life"))
                from organization import assign, owners

                saved_owner = run.get("owner")
                owner = saved_owner["kind"] + ":" + saved_owner["id"] if saved_owner else None
                if owner in owners(st.session_state.project_doc):
                    assign(st.session_state.project_doc, original, owner)
                st.session_state.project_doc["analyses"].append(original)
            st.session_state.project_doc["active_analysis"] = original["id"]
            kind = run.get("workspace", "life")
            if workspace_group(kind) == "alt" and original.get("workspace") != kind:
                change_alt_mode(st.session_state.project_doc, original, kind)
            if workspace_group(kind) == "physics" and original.get("workspace") != kind:
                change_physics_mode(st.session_state.project_doc, original, kind)
            if workspace_group(kind) == "repairable" and original.get("workspace") != kind:
                change_repairable_mode(st.session_state.project_doc, original, kind)
            # Restoring a saved run must not relabel converted rows or overwrite
            # other analyses sharing the current dataset.
            from data_assets import KINDS, metadata_from_settings
            from result_records import evidence

            target = {
                "id": identifier(),
                "name": run["dataset_name"] + " · restored",
                "workspace": kind,
                "rows": deepcopy(run["data"]),
                "engineering_evidence": evidence(run),
                "restored_from_run": run["id"],
            }
            if kind in KINDS:
                target["metadata"] = metadata_from_settings(kind, run["settings"])
            st.session_state.project_doc["datasets"].append(target)
            original.update(
                dataset_id=target["id"],
                workspace=run.get("workspace", "life"),
                settings=deepcopy(run["settings"]),
                view=deepcopy(run["view"]),
                notes=run["notes"],
                last_run_id=run_id,
            )
            original.pop("allocation_requirement", None)
            if run.get("allocation_requirement"):
                original["allocation_requirement"] = deepcopy(run["allocation_requirement"])
            target["workspace"] = original["workspace"]
            if persist():
                activate(st.session_state.project_path)
                st.session_state.pop("choose_analysis", None)
                st.session_state.project_overview = False
                st.rerun()


def begin_analysis(owner=None, kind=None):
    from organization import owner_key

    if save_editor():
        selected = owner or owner_key(active() or {})
        activate(st.session_state.project_path)
        st.session_state.new_analysis_owner = selected
        st.session_state.new_analysis_kind = kind or workspace()
        st.session_state.project_overview = False
        st.session_state.organization_page = None
        st.session_state.creating_analysis = True
        st.rerun()


def analysis_creation():
    from model_library import WORKSPACES
    from organization import create_owned_analysis, owner_label, owners

    doc = st.session_state.project_doc
    st.title("New work")
    available = owners(doc)
    if not available:
        st.info("Create a Part or System first using the sidebar.")
        return
    selected = st.session_state.get("new_analysis_owner")
    key = st.selectbox(
        "Belongs to",
        list(available),
        index=list(available).index(selected) if selected in available else 0,
        format_func=lambda k: owner_label(doc, k),
        key=navigation_key("new_owner"),
    )
    kinds = {k: v for k, v in WORKSPACES.items() if k != "system"}
    preferred = st.session_state.get("new_analysis_kind", "life")
    kind = st.selectbox(
        "Analysis workspace",
        list(kinds),
        index=list(kinds).index(preferred) if preferred in kinds else 0,
        format_func=kinds.get,
        key=navigation_key("new_analysis_workspace"),
    )
    with st.form("new_analysis_form"):
        name = st.text_input("New analysis name", max_chars=150)
        sources = {
            d["id"]: d["name"] for d in doc["datasets"] if d.get("workspace", "life") == kind
        }
        source = (
            "new"
            if kind not in {"life", "alt", "alt_dual", "repairable"}
            else st.selectbox(
                "Dataset",
                ["new"] + list(sources),
                format_func=lambda i: "New empty dataset" if i == "new" else sources[i],
            )
        )
        if st.form_submit_button("Create analysis", type="primary") and save_editor():
            previous = deepcopy(doc)
            try:
                analysis = create_owned_analysis(
                    doc, key, name, kind, None if source == "new" else source
                )
                doc["active_analysis"] = analysis["id"]
                if persist():
                    activate(st.session_state.project_path)
                    st.session_state.creating_analysis = False
                    st.session_state.project_overview = False
                    st.rerun()
                st.session_state.project_doc = previous
                st.error(st.session_state.save_error)
            except ValueError as exc:
                st.session_state.project_doc = previous
                st.error(str(exc))
