"""Observation entry and fitting for static-stress mechanism models."""

import io
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from mechanism_fitting import bank, columns, context, example, fit, frame, key
from mission_profiles_ui import settings
from projects import fingerprint, frame_rows
from workflow_ui import section


def save_bank(s, prefix, b):
    banks = deepcopy(st.session_state.p_mechanism_fits)
    banks[key(s, prefix)] = b
    st.session_state.p_mechanism_fits = banks
    projects.sync_controls()
    projects.persist()


def display(s, prefix, rows, to_display=True):
    c, spec = context(s, prefix)
    return frame(rows, spec, s["temp_unit"], s["unit"], c["stress_unit"], to_display)


def replace(s, prefix, rows):
    b = deepcopy(bank(s, prefix))
    b["rows"] = rows
    save_bank(s, prefix, b)
    st.session_state.p_mechanism_data_revision = (
        st.session_state.get("p_mechanism_data_revision", 0) + 1
    )


def update(s, prefix, editor):
    f = display(s, prefix, bank(s, prefix)["rows"])
    payload = st.session_state.get(editor, {})
    for row, changes in payload.get("edited_rows", {}).items():
        for col, value in changes.items():
            f.loc[int(row), col] = value
    f = f.drop(index=payload.get("deleted_rows", []), errors="ignore")
    if payload.get("added_rows"):
        f = pd.concat([f, pd.DataFrame(payload["added_rows"])], ignore_index=True)
    replace(s, prefix, frame_rows(display(s, prefix, f.to_dict(orient="records"), False)))


def controls(prefix):
    s = settings()
    b = deepcopy(bank(s, prefix))
    widget = "p_mechanism_source_" + projects.active()["id"] + "_" + key(s, prefix)
    source = st.selectbox(
        "Coefficient source",
        ["Specified coefficients", "Fit from data"],
        index=0 if b["source"] == "Specified coefficients" else 1,
        key=widget,
    )
    if source != b["source"]:
        b["source"] = source
        save_bank(s, prefix, b)
    if source == "Specified coefficients":
        return False
    st.number_input(
        "Fit confidence (%)",
        min_value=50.0,
        max_value=99.9,
        step=1.0,
        key="p_mechanism_fit_confidence",
    )
    s = settings()
    b = bank(s, prefix)
    c, spec = context(s, prefix)
    with section("Mechanism test data · " + ("Design A" if prefix == "a" else "Design B")):
        revision = str(st.session_state.get("p_mechanism_data_revision", 0))
        editor = (
            "p_mechanism_tests_"
            + projects.active()["id"]
            + "_"
            + key(s, prefix)
            + "_"
            + fingerprint([], c)[:12]
            + "_"
            + revision
        )
        configs = {
            "Time": st.column_config.NumberColumn(
                "Time (" + s["unit"] + ")", min_value=1e-12, required=True
            ),
            "Status": st.column_config.SelectboxColumn(
                "Outcome",
                options=["Failed", "Censored"],
                required=True,
                help="Censored = runout at the recorded time.",
            ),
            "Temperature": st.column_config.NumberColumn(
                "Temperature (" + s["temp_unit"] + ")", required=True
            ),
            "Count": st.column_config.NumberColumn(
                "Count", min_value=1, max_value=10000, step=1, default=1, required=True
            ),
        }
        if c["kind"]:
            configs["Stress"] = st.column_config.NumberColumn(
                c["name"] + " (" + c["stress_unit"] + ")", min_value=1e-12, required=True
            )
        st.data_editor(
            display(s, prefix, b["rows"]),
            key=editor,
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            on_change=update,
            args=(s, prefix, editor),
            column_config=configs,
        )
        a, bcol, d = st.columns(3)
        a.button(
            "Load synthetic mechanism example",
            on_click=replace,
            args=(s, prefix, example(spec, prefix)),
        )
        bcol.button("Clear mechanism data", on_click=replace, args=(s, prefix, []))
        d.download_button(
            "Download mechanism data",
            display(s, prefix, b["rows"]).to_csv(index=False),
            "mechanism-tests.csv",
            "text/csv",
        )
        with section("Import mechanism tests"):
            st.caption(
                "Columns: "
                + ", ".join(columns(spec))
                + ". Units: "
                + s["unit"]
                + ", "
                + s["temp_unit"]
                + (", " + c["stress_unit"] if c["kind"] else "")
                + ". Count is optional."
            )
            upload = st.file_uploader(
                "Mechanism tests CSV", type=["csv"], key="p_mechanism_upload_" + key(s, prefix)
            )
            text = st.text_area(
                "Paste mechanism tests CSV",
                key="p_mechanism_paste_" + key(s, prefix),
                max_chars=500000,
            )
            if st.button("Use mechanism tests"):
                try:
                    if upload is not None and upload.size > 5_000_000:
                        raise ValueError("Use a CSV smaller than 5 MB.")
                    incoming = pd.read_csv(
                        io.BytesIO(upload.getvalue()) if upload is not None else io.StringIO(text)
                    )
                    if not set(columns(spec)[:-1]).issubset(incoming):
                        raise ValueError("Include " + ", ".join(columns(spec)[:-1]) + ".")
                    if "Count" not in incoming:
                        incoming["Count"] = 1
                    if len(incoming) > 10000:
                        raise ValueError("Use at most 10,000 rows.")
                    replace(
                        s,
                        prefix,
                        frame_rows(display(s, prefix, incoming.to_dict(orient="records"), False)),
                    )
                    st.rerun()
                except (ValueError, UnicodeDecodeError) as exc:
                    st.error(str(exc))
    if st.button("Fit mechanism model", type="primary"):
        try:
            s = settings()
            b = deepcopy(bank(s, prefix))
            spec = context(s, prefix)[1]
            with st.spinner("Fitting mechanism model…"):
                b["fit"] = fit(b["rows"], spec, s["mechanism_fit_confidence"])
            save_bank(s, prefix, b)
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))
    st.checkbox("Observed vs predicted plot", key="p_mechanism_fit_diagnostics")
    st.checkbox("Observed points", key="p_mechanism_fit_points")
    st.checkbox(
        "Fitted confidence interval",
        key="p_mechanism_fit_ci",
        help="Pointwise fitted bounds on acceleration/exposure curves. Raw observations appear in the diagnostic plot; life intervals are in the prediction table.",
    )
    return True
