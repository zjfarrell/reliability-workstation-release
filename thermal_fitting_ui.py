"""Thermal observation entry and explicit fitting, with separate A/B model drafts."""

import io
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from mission_profiles_ui import settings
from projects import frame_rows
from thermal_fitting import COLUMNS, bank, example, fit, frame, key
from workflow_ui import section


def save_bank(s, prefix, b):
    banks = deepcopy(st.session_state.p_thermal_fits)
    banks[key(s, prefix)] = b
    st.session_state.p_thermal_fits = banks
    projects.sync_controls()
    projects.persist()


def replace(s, prefix, rows):
    b = deepcopy(bank(settings(), prefix))
    b["rows"] = rows
    save_bank(s, prefix, b)
    st.session_state.p_thermal_data_revision = (
        st.session_state.get("p_thermal_data_revision", 0) + 1
    )


def update(s, prefix, editor):
    f = frame(bank(s, prefix)["rows"], s["thermal_temp_unit"])
    payload = st.session_state.get(editor, {})
    for row, changes in payload.get("edited_rows", {}).items():
        for col, value in changes.items():
            f.loc[int(row), col] = value
    f = f.drop(index=payload.get("deleted_rows", []), errors="ignore")
    if payload.get("added_rows"):
        f = pd.concat([f, pd.DataFrame(payload["added_rows"])], ignore_index=True)
    replace(
        s, prefix, frame_rows(frame(f.to_dict(orient="records"), s["thermal_temp_unit"], False))
    )


def controls(prefix):
    s = settings()
    b = deepcopy(bank(s, prefix))
    widget = "p_thermal_source_" + s["mechanism"] + "_" + prefix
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
        key="p_thermal_fit_confidence",
    )
    s = settings()
    b = bank(s, prefix)
    with section("Thermal test data · " + ("Design A" if prefix == "a" else "Design B")):
        editor = (
            "p_thermal_tests_"
            + projects.active()["id"]
            + "_"
            + key(s, prefix)
            + "_"
            + s["thermal_temp_unit"]
            + "_"
            + str(st.session_state.get("p_thermal_data_revision", 0))
        )
        st.data_editor(
            frame(b["rows"], s["thermal_temp_unit"]),
            key=editor,
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            on_change=update,
            args=(s, prefix, editor),
            column_config={
                "Cycles": st.column_config.NumberColumn("Cycles", min_value=1e-12, required=True),
                "Status": st.column_config.SelectboxColumn(
                    "Outcome",
                    options=["Failed", "Censored"],
                    required=True,
                    help="Censored = runout at the recorded cycles.",
                ),
                "Minimum": st.column_config.NumberColumn(
                    "Minimum (" + s["thermal_temp_unit"] + ")", required=True
                ),
                "Maximum": st.column_config.NumberColumn(
                    "Maximum (" + s["thermal_temp_unit"] + ")", required=True
                ),
                "Frequency": st.column_config.NumberColumn(
                    "Frequency (cycles/hour)", min_value=1e-9, required=True
                ),
                "Count": st.column_config.NumberColumn(
                    "Count", min_value=1, max_value=10000, step=1, default=1, required=True
                ),
            },
        )
        a, bcol, c = st.columns(3)
        a.button(
            "Load synthetic thermal example",
            on_click=replace,
            args=(s, prefix, example(s["mechanism"], prefix)),
        )
        bcol.button("Clear thermal data", on_click=replace, args=(s, prefix, []))
        c.download_button(
            "Download thermal data",
            frame(b["rows"], s["thermal_temp_unit"]).to_csv(index=False),
            "thermal-tests.csv",
            "text/csv",
        )
        with section("Import thermal tests"):
            st.caption(
                "Columns: Cycles, Status, Minimum, Maximum, Frequency, Count. Temperatures use "
                + s["thermal_temp_unit"]
                + "."
            )
            upload = st.file_uploader(
                "Thermal tests CSV", type=["csv"], key="p_thermal_upload_" + prefix
            )
            text = st.text_area(
                "Paste thermal tests CSV", key="p_thermal_paste_" + prefix, max_chars=500000
            )
            if st.button("Use thermal tests"):
                try:
                    if upload is not None and upload.size > 5_000_000:
                        raise ValueError("Use a CSV smaller than 5 MB.")
                    incoming = pd.read_csv(
                        io.BytesIO(upload.getvalue()) if upload is not None else io.StringIO(text)
                    )
                    if not set(COLUMNS[:-1]).issubset(incoming):
                        raise ValueError("Include " + ", ".join(COLUMNS[:-1]) + ".")
                    if "Count" not in incoming:
                        incoming["Count"] = 1
                    if len(incoming) > 10000:
                        raise ValueError("Use at most 10,000 rows.")
                    replace(
                        s,
                        prefix,
                        frame_rows(
                            frame(incoming.to_dict(orient="records"), s["thermal_temp_unit"], False)
                        ),
                    )
                    st.rerun()
                except (ValueError, UnicodeDecodeError) as exc:
                    st.error(str(exc))
    if st.button("Fit thermal model", type="primary"):
        try:
            b = deepcopy(bank(settings(), prefix))
            with st.spinner("Fitting thermal model…"):
                b["fit"] = fit(b["rows"], s["mechanism"], st.session_state.p_thermal_fit_confidence)
            save_bank(s, prefix, b)
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))
    st.checkbox("Observed vs predicted plot", key="p_thermal_fit_diagnostics")
    st.checkbox("Observed points", key="p_thermal_fit_points")
    st.checkbox(
        "Fitted confidence interval",
        key="p_thermal_fit_ci",
        help="Pointwise cycle-AF bounds on range/frequency curves. Observed-vs-predicted plots show raw cycles; life intervals are in the prediction table.",
    )
    return True


def results(r, selected):
    for d in r.designs:
        if d["label"] != selected or not d.get("fit"):
            continue
        f = d["fit"]
        st.caption(
            f"Weibull MLE · {f['failures']} failures · {f['runouts']} runouts · log likelihood {f['loglik']:.3f} · BIC {f['bic']:.3f}"
        )
        st.dataframe(pd.DataFrame(f["parameters"]), hide_index=True, width="stretch")
        st.dataframe(pd.DataFrame(d["predictions"]), hide_index=True, width="stretch")
