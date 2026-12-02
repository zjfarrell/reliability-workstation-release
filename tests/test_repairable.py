import io
import json

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy.optimize import minimize
from scipy.stats import norm
from test_app import (
    analysis_app,
    by_label,
    navigate,
    new_analysis_page,
)

from projects import ProjectStore, import_project_archive
from repairable import (
    analyze,
    chart,
    example,
    fit_growth,
    predictions,
)
from reports import build_report
from snapshots import pack, unpack


def history(histories):
    return pd.DataFrame(
        [
            {"System": str(i), "Time": t, "Status": "End" if j == len(h) - 1 else "Failure"}
            for i, h in enumerate(histories)
            for j, t in enumerate(h)
        ]
    )


def test_published_mcf_example_and_central_confidence():
    result = analyze(example())
    assert result.mcf.MCF.iloc[-1] == pytest.approx(11 / 3)
    row = result.mcf.iloc[0]
    assert row["MCF"] == pytest.approx(0.2)
    assert row["Lower"] == pytest.approx(0.2 * np.exp(-norm.ppf(0.975) * np.sqrt(0.032) / 0.2))
    assert row["Upper"] == pytest.approx(0.2 * np.exp(norm.ppf(0.975) * np.sqrt(0.032) / 0.2))
    assert result.mcf.loc[result.mcf.Time == 17, "At risk"].iloc[0] == 5
    assert result.mcf.loc[result.mcf.Time == 20, "At risk"].iloc[0] == 3
    figure = chart(result, show_mcf_ci=True)
    assert all(len(t.x) == len(t.y) for t in figure.data)
    observed = next(t for t in figure.data if t.name == "Observed MCF")
    np.testing.assert_equal(observed.x[:4], [0, 5, 5, 6])
    np.testing.assert_equal(observed.y[:4], [0, 0, 0.2, 0.2])
    assert sum(t.fill == "tonexty" for t in figure.data) == 2


def test_crow_single_system_ordinary_mle_includes_observation_end():
    failures = np.array([5, 40, 43, 175, 389, 712, 747, 795, 1299, 1478])
    model = fit_growth(failures, np.array([1500.0]), 0.95)
    expected = len(failures) / np.log(1500 / failures).sum()
    assert model["beta"] == pytest.approx(expected)
    assert np.exp(model["log_mcf"]) == pytest.approx(10)
    rate = predictions(model, [1500], 0.95, True)[0][0]
    assert 1 / rate == pytest.approx(1500 / (10 * expected))
    # Distinguish ordinary MLE from the NIST small-sample corrected estimate.
    assert model["beta"] * 9 / 10 == pytest.approx(0.483544, rel=1e-4)


def test_heterogeneous_end_likelihood_and_covariance_against_independent_fit():
    data = example()
    times = data.loc[data.Status == "Failure", "Time"].to_numpy()
    ends = data.loc[data.Status == "End", "Time"].to_numpy()
    model = fit_growth(times, ends, 0.95)

    def nll(params):
        u, b = params
        return -(
            len(times) * (u + np.log(b))
            + (b - 1) * np.log(times / ends.max()).sum()
            - np.exp(u) * (ends / ends.max()) ** b @ np.ones(len(ends))
        )

    fitted = minimize(
        nll, [1.0, 1.0], method="Nelder-Mead", options={"xatol": 1e-10, "fatol": 1e-10}
    )
    np.testing.assert_allclose([model["log_mcf"], model["beta"]], fitted.x, rtol=1e-6)
    # Curvature checked by central finite differences of the full likelihood.
    p = np.array([model["log_mcf"], model["beta"]])
    h = 1e-4
    hessian = np.empty((2, 2))
    for i in range(2):
        for j in range(2):
            ei = np.eye(2)[i] * h
            ej = np.eye(2)[j] * h
            hessian[i, j] = (
                nll(p + ei + ej) - nll(p + ei - ej) - nll(p - ei + ej) + nll(p - ei - ej)
            ) / (4 * h * h)
    np.testing.assert_allclose(model["covariance"], np.linalg.inv(hessian), rtol=1e-5)


def test_unit_scaling_preserves_growth_and_rescales_intensity():
    original = analyze(example())
    scaled = example()
    scaled.Time *= 3600
    converted = analyze(scaled)
    assert converted.model["beta"] == pytest.approx(original.model["beta"])
    np.testing.assert_allclose(
        predictions(original.model, [10, 20], 0.95),
        predictions(converted.model, [36000, 72000], 0.95),
    )
    np.testing.assert_allclose(
        np.array(predictions(original.model, [10, 20], 0.95, True)) / 3600,
        predictions(converted.model, [36000, 72000], 0.95, True),
    )


def test_early_zero_failure_retirements_ties_and_event_at_end():
    data = history([[1], [2], [3, 5, 5], [3, 4, 8]])
    result = analyze(data)
    np.testing.assert_allclose(result.mcf.MCF, [0.5, 1, 1.5, 2])
    assert result.mcf["At risk"].tolist() == [2, 2, 2, 2]
    assert result.model is not None
    original = analyze(history([[3, 5, 5], [3, 4, 8]]))
    assert result.model["beta"] != pytest.approx(original.model["beta"])


@pytest.mark.parametrize("histories", [[[10], [20]], [[4, 10]], [[10, 10, 10]]])
def test_unestimable_growth_keeps_histories_and_mcf(histories):
    result = analyze(history(histories))
    assert result.model is None and result.notices
    if len(histories) == 1:
        assert result.mcf.Lower.isna().all()
    json.dumps(pack(result), allow_nan=False)
    for view in ["Cumulative failures", "Failure intensity"]:
        fig = chart(result, plot_view=view)
        assert all(len(t.x) == len(t.y) for t in fig.data)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.drop(columns="System"),
        lambda d: d.assign(Time=0),
        lambda d: d.assign(Time=np.inf),
        lambda d: d.assign(System=" "),
        lambda d: d.assign(Status="Censored"),
        lambda d: d[d.Status == "Failure"],
        lambda d: pd.concat([d, d[d.Status == "End"]]),
        lambda d: pd.concat(
            [d, pd.DataFrame([{"System": "S1", "Time": 100, "Status": "Failure"}])]
        ),
    ],
)
def test_invalid_histories_rejected(change):
    with pytest.raises(ValueError):
        analyze(change(example()))


def test_snapshot_reopens_all_results_without_refitting(monkeypatch):
    result = analyze(example())
    payload = json.loads(json.dumps(pack(result), allow_nan=False))
    monkeypatch.setattr("repairable.analyze", lambda *a, **k: pytest.fail("No refit"))
    restored = unpack(payload)
    assert restored.model == result.model
    np.testing.assert_allclose(restored.mcf.MCF, result.mcf.MCF)
    for trace, original in zip(chart(restored).data, chart(result).data, strict=False):
        np.testing.assert_allclose(trace.y, original.y)


def test_ui_autosave_report_export_switching_stale_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "repairable")
    assert not app.exception and not app.error
    assert app.metric[0].value == "5" and app.metric[1].value == "14"
    assert list(app.session_state.data) == ["System", "Time", "Status"]
    by_label(app.checkbox, "MCF confidence interval").check().run()
    by_label(app.selectbox, "Chart").set_value("Failure intensity").run()
    assert by_label(app.checkbox, "MCF confidence interval").disabled
    by_label(app.selectbox, "Chart").set_value("Cumulative failures").run()
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    run = store.get_run(doc["analyses"][-1]["last_run_id"])
    assert run["view"]["show_mcf_ci"]
    html, pdf = build_report(doc["name"], [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Crow–AMSAA" in text and "System histories" in text and "source data" in text
    assert b"pointwise" in html
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run["id"]) == run
    by_label(app.selectbox, "Confidence level").set_value(99).run()
    assert not app.metric
    by_label(app.button, "Run analysis →").click().run()
    assert app.session_state.result.confidence == 0.99
    navigate(app, "life")
    navigate(app, "repairable")
    assert not app.exception and len(app.metric) == 6
    monkeypatch.setattr("repairable_ui.analyze", lambda *a, **k: pytest.fail("No refit on reopen"))
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and len(reopened.metric) == 6
    by_label(reopened.button, "Clear data").click().run()
    assert not reopened.exception and not reopened.metric
    assert list(reopened.session_state.data) == ["System", "Time", "Status"]


def test_history_import_and_incomplete_editor_survive_navigation():
    app = analysis_app(timeout=90)
    navigate(app, "repairable")
    by_label(app.text_area, "History table").set_value(
        "System,Time,Status\n001,2,Failure\n001,7,Failure\n001,10,End\n002,5,End"
    ).run()
    by_label(app.button, "Use pasted history").click().run()
    assert not app.exception and not app.metric
    by_label(app.button, "Run analysis →").click().run()
    assert app.metric[0].value == "2" and app.metric[1].value == "2"
    assert app.session_state.result.systems.System.tolist() == ["001", "002"]
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    last = doc["analyses"][-1]["last_run_id"]
    revision = app.session_state.revision
    app.session_state[f"editor_{revision}"] = {
        "edited_rows": {0: {"System": None}},
        "added_rows": [],
        "deleted_rows": [],
    }
    app.run()
    assert not app.exception and not app.metric
    doc, _, _ = store.load()
    assert doc["datasets"][-1]["rows"][0]["System"] is None
    assert doc["analyses"][-1]["last_run_id"] == last
    # AppTest does not resend data-editor changes like the browser does.
    app.session_state[f"editor_{revision}"] = {
        "edited_rows": {0: {"System": None}},
        "added_rows": [],
        "deleted_rows": [],
    }
    navigate(app, "planning")
    navigate(app, "repairable")
    assert not app.exception and not app.metric and pd.isna(app.session_state.data.System.iloc[0])
    new_analysis_page(app)
    by_label(app.text_input, "New analysis name").set_value("Empty fleet")
    by_label(app.button, "Create analysis").click().run()
    assert not app.exception and list(app.session_state.data) == ["System", "Time", "Status"]
