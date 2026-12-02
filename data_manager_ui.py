"""Dataset editing opened from an analysis workspace."""

import io
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from data_assets import (
    KINDS,
    TIME_UNITS,
    columns,
    declare_metadata,
    dependencies,
    duplicate_dataset,
    edit_rows,
    mapped_import,
    metadata,
    new_dataset,
    start_analysis,
    table,
    validation,
)
from projects import frame_rows
from workflow_ui import section


def commit(doc, *, dataset_id=None, open_analysis=False, callback=False, run=None):
    state = st.session_state
    state.project_doc = doc
    if not projects.persist(run=run):
        error, version = state.save_error, state.project_version
        projects.activate(state.project_path, version=version, document=doc)
        state.save_error = error
        return False
    # Rebase the analysis editor as well: analysis navigation must never replay
    # the previously loaded rows over a dataset just edited here.
    projects.activate(state.project_path)
    if dataset_id:
        state["pending_managed_dataset_" + doc["id"]] = dataset_id
    if open_analysis:
        state.project_overview = False
        state.dataset_editor = False
    if not callback:
        st.rerun()
    return True


def update_dataset_editor(dataset_id, rows, key):
    doc = deepcopy(st.session_state.project_doc)
    d = next(d for d in doc["datasets"] if d["id"] == dataset_id)
    d["rows"] = edit_rows(rows, st.session_state.get(key, {}))
    commit(doc, callback=True)


def render_datasets():
    state = st.session_state
    doc = state.project_doc
    supported = [d for d in doc["datasets"] if d.get("workspace", "life") in KINDS]
    with section("Create dataset"):
        with st.form("create_managed_dataset"):
            a, b = st.columns(2)
            name = a.text_input("New dataset name", max_chars=150)
            kind = b.selectbox("Data type", list(KINDS), format_func=KINDS.get)
            if st.form_submit_button("Create dataset"):
                try:
                    d = new_dataset(name, kind)
                    out = deepcopy(doc)
                    out["datasets"].append(d)
                    commit(out, dataset_id=d["id"])
                except ValueError as exc:
                    st.error(str(exc))
    if not supported:
        st.info("Create a dataset to enter or import observations.")
        return
    options = {d["id"]: d for d in supported}
    key = "managed_dataset_" + doc["id"]
    pending = state.pop("pending_" + key, None)
    if pending in options:
        state[key] = pending
    if state.get(key) not in options:
        state[key] = next(iter(options))
    selected = st.selectbox(
        "Manage dataset",
        list(options),
        format_func=lambda k: (
            options[k]["name"] + " · " + KINDS[options[k].get("workspace", "life")] + " · " + k[:6]
        ),
        key=key,
    )
    d = options[selected]
    kind = d.get("workspace", "life")
    values, conflict = metadata(doc, d)
    prefix = "dataset_" + doc["id"] + "_" + selected + "_" + str(state.project_version)
    if conflict:
        st.warning(
            "Analyses currently declare different units for this dataset. Save dataset details to establish one shared interpretation before creating another analysis."
        )
    operation = st.radio(
        "Unit change",
        ["Correct labels (keep numbers)", "Convert values"],
        horizontal=True,
        key=prefix + "_operation",
    )
    with st.form(prefix + "_details"):
        a, b = st.columns(2)
        name = a.text_input("Dataset name", value=d["name"], max_chars=150)
        units = TIME_UNITS + (["fraction"] if kind == "life" else [])
        values["unit"] = b.selectbox("Dataset time unit", units, index=units.index(values["unit"]))
        # Each stress uses a single unit selector so changing a type inside this
        # form cannot leave a stale dependent unit selector.
        from stress_units import STRESS_TYPES, infer_type

        choices = [(t, u) for t, us in STRESS_TYPES.items() for u in us]
        for suffix in ["", "2"] if kind == "alt_dual" else [""] if kind == "alt" else []:
            label = "Stress 2" if suffix else "Stress 1"
            a, b, c = st.columns(3)
            values["stress_name" + suffix] = a.text_input(
                label + " meaning", value=values["stress_name" + suffix], max_chars=80
            )
            current = (
                values.get("stress_type" + suffix, infer_type(values["stress_unit" + suffix])),
                values["stress_unit" + suffix],
            )
            stress_type, unit = b.selectbox(
                label + " units",
                choices,
                index=choices.index(current),
                format_func=lambda x: x[0] + " · " + x[1],
            )
            values["stress_type" + suffix] = stress_type
            values["stress_unit" + suffix] = unit
            values["stress_custom_unit" + suffix] = c.text_input(
                label + " custom unit label",
                value=values.get("stress_custom_unit" + suffix, ""),
                max_chars=30,
            )
        converting = operation == "Convert values"
        st.caption(
            "Conversion updates observations, mission times, fixed Normal spread and use stresses in every linked analysis. Saved results remain unchanged. Years use 365.25 days; months use one twelfth of a year."
            if converting
            else "Correct labels only when the numbers already use the selected units. Numbers and targets stay unchanged. Shared analyses use these declarations."
        )
        if st.form_submit_button("Preview conversion" if converting else "Save dataset details"):
            try:
                if converting:
                    from dataset_units import convert_dataset

                    convert_dataset(doc, selected, name, values)
                    state[prefix + "_conversion"] = (name, deepcopy(values))
                else:
                    commit(declare_metadata(doc, selected, name, values))
            except ValueError as exc:
                state.pop(prefix + "_conversion", None)
                st.error(str(exc))
    if converting and prefix + "_conversion" in state:
        from dataset_units import convert_dataset

        proposed_name, proposed_values = state[prefix + "_conversion"]
        converted_doc = convert_dataset(doc, selected, proposed_name, proposed_values)
        converted_data = next(x for x in converted_doc["datasets"] if x["id"] == selected)
        st.caption(
            "Preview of the submitted conversion. Submit Preview conversion again after changing the choices."
        )
        before = metadata(doc, d)[0]
        st.caption("Time: " + before["unit"] + " → " + proposed_values["unit"])
        from stress_units import stress_label

        labels = {"Time": "Time (" + proposed_values["unit"] + ")"}
        for suffix in ("", "2"):
            if "stress_unit" + suffix in before:
                st.caption(
                    stress_label(before, bool(suffix))
                    + " → "
                    + stress_label(proposed_values, bool(suffix))
                )
                labels["Stress" + suffix] = stress_label(proposed_values, bool(suffix))
        st.dataframe(
            table(converted_data).head().rename(columns=labels), hide_index=True, width="stretch"
        )
        if st.button("Apply unit conversion", key=prefix + "_apply"):
            commit(converted_doc)
    # Form edits only take effect on submission.
    values, _ = metadata(doc, d)
    users = dependencies(doc, d, projects.store().runs())
    if users:
        st.caption(
            "Edits apply to every analysis below. Duplicate the dataset for an independent comparison."
        )
        st.dataframe(pd.DataFrame(users), hide_index=True, width="stretch")
    else:
        st.caption("No analyses use this dataset yet.")
    if kind in {"life", "alt", "alt_dual"}:
        render_evidence(doc, d, prefix)
    a, b = st.columns(2)
    if a.button("Duplicate dataset"):
        try:
            out, new_id = duplicate_dataset(doc, selected)
            commit(out, dataset_id=new_id)
        except ValueError as exc:
            st.error(str(exc))
    b.download_button(
        "Download dataset CSV", table(d).to_csv(index=False), "dataset.csv", "text/csv"
    )
    st.markdown("**Observations**")
    st.caption("Table edits autosave, including incomplete rows.")
    frame = table(d)
    config = {
        "Time": st.column_config.NumberColumn("Time (" + values["unit"] + ")"),
        "Status": st.column_config.TextColumn(
            "Status",
            help="Failure / End"
            if kind == "repairable"
            else "Failed / Censored (1 = failed, 0 = censored)",
        ),
        "System": st.column_config.TextColumn("System"),
        "Count": st.column_config.NumberColumn("Count", step=1, default=1),
    }
    from stress_units import stress_label

    for c, suffix in [("Stress", ""), ("Stress2", "2")]:
        if c in frame:
            config[c] = st.column_config.NumberColumn(stress_label(values, bool(suffix)))
    # Mixed invalid imported values remain editable instead of being coerced away.
    for c in frame:
        if c not in {"System", "Status"} and not pd.api.types.is_numeric_dtype(frame[c]):
            config[c] = st.column_config.TextColumn(c)
    editor_key = prefix + "_rows"
    editor = st.segmented_control(
        "Table editor", ["Standard", "AgGrid"], default="Standard", key="dataset_editor_mode"
    )
    if editor == "AgGrid":
        from grid_editor import render_dataset

        labels = {"Time": "Time (" + values["unit"] + ")"}
        for c, suffix in [("Stress", ""), ("Stress2", "2")]:
            if c in frame:
                labels[c] = stress_label(values, bool(suffix))
        render_dataset(d, frame, labels)
    else:
        st.data_editor(
            frame,
            hide_index=True,
            num_rows="dynamic",
            width="stretch",
            column_config=config,
            key=editor_key,
            on_change=update_dataset_editor,
            args=(selected, frame_rows(frame), editor_key),
        )
    issue = validation(d, values)
    if issue:
        st.info("Saved draft · " + issue)
    else:
        st.caption(
            "Data checks passed. Model-specific requirements are checked when you run the analysis."
        )
    with section("Import observations"):
        upload = st.file_uploader("Dataset CSV", type=["csv"], key="dataset_upload_" + selected)
        pasted = st.text_area("Paste dataset CSV", key="dataset_csv_" + selected)
        if upload or pasted.strip():
            try:
                raw = upload.getvalue() if upload else pasted.encode()
                if len(raw) > 5_000_000:
                    raise ValueError("Use a CSV smaller than 5 MB.")
                incoming = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False)
                if len(incoming.columns) == 0 or len(incoming) > 10000:
                    raise ValueError("Include column headers and at most 10,000 rows.")
                st.dataframe(incoming.head(), hide_index=True, width="stretch")
                mapping = {}
                for c in columns(kind):
                    optional = c in {"Count", "Status"} and kind != "repairable"
                    choices = ([None] if optional else []) + list(incoming.columns)
                    guess = next(
                        (x for x in incoming.columns if x.casefold() == c.casefold()), choices[0]
                    )
                    mapping[c] = st.selectbox(
                        c + " column",
                        choices,
                        index=choices.index(guess),
                        format_func=lambda x, role=c: (
                            ("One per row" if role == "Count" else "All failures")
                            if x is None
                            else x
                        ),
                        key="map_" + selected + "_" + c + "_" + "_".join(incoming.columns),
                    )
                st.caption(
                    "Only mapped columns are imported. Import replaces this dataset’s observations; previous versions remain in autosave history."
                )
                if st.button("Import into dataset"):
                    imported = mapped_import(incoming, kind, mapping)
                    out = deepcopy(doc)
                    target = next(x for x in out["datasets"] if x["id"] == selected)
                    target.update(
                        engineering_evidence={"origin": "Unspecified"},
                        rows=frame_rows(imported),
                        column_roles={
                            c: mapping[c] or ("1" if c == "Count" else "Failed") for c in mapping
                        },
                    )
                    commit(out)
            except (ValueError, UnicodeError, pd.errors.ParserError) as exc:
                st.error(str(exc))
    if d.get("column_roles"):
        st.caption(
            "Column meanings: "
            + " · ".join(str(source) + " → " + role for role, source in d["column_roles"].items())
        )
    with st.form(prefix + "_start"):
        name = st.text_input(
            "Analysis name for dataset", value=d["name"] + " analysis", max_chars=150
        )
        if st.form_submit_button("Start " + KINDS[kind] + " analysis", disabled=conflict):
            try:
                commit(start_analysis(doc, selected, name), open_analysis=True)
            except ValueError as exc:
                st.error(str(exc))


def render_evidence(doc, dataset, prefix):
    from data_assets import analysis_fingerprint, consumers
    from result_records import EVIDENCE_FIELDS, ORIGINS, attach_evidence, evidence, save_evidence

    with section("Engineering evidence"):
        current = evidence(dataset)
        with st.form(prefix + "_evidence"):
            values = {
                "origin": st.selectbox(
                    "Evidence origin", ORIGINS, index=ORIGINS.index(current["origin"])
                )
            }
            fields = list(EVIDENCE_FIELDS.items())
            for i in range(0, len(fields), 2):
                for column, (key, label) in zip(st.columns(2), fields[i : i + 2], strict=False):
                    values[key] = column.text_area(
                        label, value=current[key], max_chars=2000, height=90
                    )
            st.caption(
                "Describe what the observations represent. Saving evidence does not run a fit or change earlier results."
            )
            if st.form_submit_button("Save dataset evidence"):
                commit(save_evidence(doc, dataset["id"], values))
        for analysis, kind, mode in consumers(doc, dataset["id"]):
            run = projects.store().get_run(mode["last_run_id"]) if mode.get("last_run_id") else None
            if run and evidence(run) != current:
                changed = analysis_fingerprint(dataset, mode["settings"]) != run["fingerprint"]
                st.caption(
                    analysis["name"]
                    + (
                        ": calculation inputs changed; run the analysis to save new results."
                        if changed
                        else ": evidence changed. Attach it as a new saved version of the existing result, without refitting."
                    )
                )
                if st.button(
                    "Attach evidence · " + analysis["name"],
                    key=prefix + analysis["id"] + kind,
                    disabled=changed,
                ):
                    out, annotated = attach_evidence(doc, dataset["id"], analysis["id"], kind, run)
                    commit(out, run=annotated)
