import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, navigate

from explorer import (
    MODEL_SPECS,
    SETTINGS,
    STANDARD_MODELS,
    VIEW,
    calculate,
    chart,
    distribution,
    remaining_life,
    saved_sources,
    source_from_run,
    transfer_to_life,
)
from projects import ProjectStore, import_project_archive, new_project, now
from reports import build_report
from snapshots import pack, unpack


def settings(**changes):
    return {**deepcopy(SETTINGS), **changes}


@pytest.mark.parametrize("name", STANDARD_MODELS)
def test_distribution_conventions_match_reliability(name):
    s = settings(
        e_model=name,
        unit="fraction" if name == "Beta" else "hours",
        age=0.2 if name == "Beta" else 500.0,
    )
    p = s["e_parameters"][name]
    if "gamma" in p:
        p["gamma"] = 150.0
    ours = distribution(name, p)
    native = MODEL_SPECS[name].distribution(**p)
    x = ours.ppf([0.01, 0.1, 0.5, 0.9, 0.99])
    np.testing.assert_allclose(ours.sf(x), native.SF(xvals=x, show_plot=False), rtol=1e-9)
    np.testing.assert_allclose(ours.pdf(x), native.PDF(xvals=x, show_plot=False), rtol=1e-9)
    result = calculate(s)
    assert len(result.sample) == 100
    assert not result.sample.Time.isna().any()
    for view in ["Survival", "Failure probability", "Density", "Failure rate", "Cumulative hazard"]:
        figure = chart(result, s["unit"], plot_view=view)
        assert len(figure.data) == 1 and not np.isinf(figure.data[0].y).any()


def test_mean_remaining_life_analytic_and_bounded_endpoints():
    s = settings(e_model="Exponential", age=1e5)
    result = calculate(s)
    assert float(result.comparison["Mean remaining life"].iloc[0]) == pytest.approx(1000.0)
    p = {"alpha": 1000.0, "beta": 2.0}
    from scipy.special import erfcx

    assert remaining_life(distribution("Weibull", p), "Weibull", p, 500) == pytest.approx(
        1000 * np.sqrt(np.pi) / 2 * erfcx(0.5)
    )
    p = {"alpha": 1.0, "beta": 1.0}
    assert remaining_life(distribution("Beta", p), "Beta", p, 0.4) == pytest.approx(0.3)
    assert np.isnan(remaining_life(distribution("Beta", p), "Beta", p, 1.0))
    p = {"alpha": 1000.0, "beta": 0.8}
    assert np.isinf(remaining_life(distribution("Loglogistic", p), "Loglogistic", p, 500))
    s = settings(e_model="Loglogistic")
    s["e_parameters"]["Loglogistic"] = p
    result = calculate(s)
    assert result.comparison.Mean.iloc[0] == "Infinite"
    assert result.comparison["Std. deviation"].iloc[0] == "Infinite"
    json.dumps(pack(result), allow_nan=False)


def test_local_seed_reproducibility_and_right_censoring():
    # The global generator must be left untouched by the explorer.
    np.random.seed(123)  # noqa: NPY002
    before = np.random.get_state()  # noqa: NPY002
    uncensored = calculate(settings())
    after = np.random.get_state()  # noqa: NPY002
    np.testing.assert_equal(before[1], after[1])
    pd.testing.assert_frame_equal(calculate(settings()).sample, uncensored.sample)
    censored = calculate(settings(censor_enabled=True, censor_time=600.0))
    np.testing.assert_allclose(censored.sample.Time, np.minimum(uncensored.sample.Time, 600))
    np.testing.assert_array_equal(
        (censored.sample.Status == "Censored").to_numpy(), (uncensored.sample.Time > 600).to_numpy()
    )
    assert not calculate(settings(seed=43)).sample.Time.equals(uncensored.sample.Time)


@pytest.mark.parametrize(
    "changes",
    [
        {"sample_size": 0},
        {"sample_size": 3.5},
        {"seed": -1},
        {"target": float("inf")},
        {"age": -1},
        {"censor_enabled": True, "censor_time": 0},
        {"life_percentiles": ""},
        {"e_model": "Beta"},
    ],
)
def test_invalid_drafts_are_rejected(changes):
    with pytest.raises(ValueError):
        calculate(settings(**changes))


def test_parameter_banks_are_independent_and_comparison_is_not_sample_source():
    s = settings(compare_enabled=True, c_model="Weibull")
    s["c_parameters"]["Weibull"]["alpha"] = 2000.0
    result = calculate(s)
    assert result.scenarios[0]["parameters"]["alpha"] == 1000
    assert len(chart(result).data) == 2
    pd.testing.assert_frame_equal(result.sample, calculate(settings()).sample)


def test_source_is_pinned_and_only_point_parameters_are_copied():
    run = {
        "id": "r1",
        "analysis_id": "a1",
        "analysis_name": "Fit",
        "created_at": now(),
        "data_hash": "hash",
        "settings": {"unit": "days"},
        "result": {
            "fits": {"Weibull": {"parameters": {"alpha": 20.0, "beta": 2.0, "alpha_SE": 3.0}}}
        },
    }
    source = source_from_run(run, "Weibull")
    assert source["parameters"] == {"alpha": 20.0, "beta": 2.0}
    s = settings(e_source=source, unit="days")
    s["e_parameters"]["Weibull"] = deepcopy(source["parameters"])
    result = calculate(s)
    run["result"]["fits"]["Weibull"]["parameters"]["alpha"] = 40.0
    assert result.scenarios[0]["source"]["parameters"]["alpha"] == 20.0
    assert len(saved_sources([run])) == 1
    with pytest.raises(ValueError):
        source_from_run({**run, "result": {"workspace": "alt"}}, "Weibull")


def test_roundtrip_transfer_and_report():
    s = settings(compare_enabled=True, censor_enabled=True, censor_time=1000.0)
    result = calculate(s)
    payload = json.loads(json.dumps(pack(result), allow_nan=False))
    restored = unpack(payload)
    np.testing.assert_allclose(result.sample.Time, restored.sample.Time)
    doc = new_project("Explorer", pd.DataFrame(), workspace="explorer")
    target = transfer_to_life(doc, restored, s, "run-1")
    assert len(doc["analyses"]) == 1 and len(target["analyses"]) == 2
    assert target["analyses"][-1]["settings"]["models"] == ["Weibull"]
    assert target["datasets"][-1]["simulation_source"]["run_id"] == "run-1"
    np.testing.assert_allclose(
        pd.DataFrame(target["datasets"][-1]["rows"]).Time, result.sample.Time
    )
    run = {
        "id": "run-1",
        "created_at": now(),
        "analysis_name": "Distribution scenario",
        "dataset_name": "Scenario",
        "data_hash": "unused",
        "settings": s,
        "view": VIEW,
        "notes": "",
        "data": [],
        "result": payload,
    }
    html, pdf = build_report("Explorer", [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Seed" in text and "Scenario B" in text and "remaining life" in text
    assert b"fixed parameters" in html and "Censored" in text and "simulated data" in text


def test_negative_simulation_is_preserved_but_not_transferred():
    s = settings(e_model="Normal")
    s["e_parameters"]["Normal"] = {"mu": -1000.0, "sigma": 1.0}
    result = calculate(s)
    assert result.sample.Time.lt(0).all()
    with pytest.raises(ValueError, match="Negative"):
        transfer_to_life(new_project("x", pd.DataFrame()), result, s, "r")


def test_ui_source_switching_persistence_reports_and_transfer(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "explorer")
    assert not app.exception and not app.error
    by_label(app.selectbox, "Unit").set_value("days").run()
    by_label(app.button, "Use saved parameters").click().run()
    assert by_label(app.selectbox, "Unit").value == "hours"
    assert not app.exception and not app.error and app.session_state.p_e_source
    by_label(app.checkbox, "Compare a second scenario").check().run()
    by_label(app.selectbox, "Scenario B distribution").set_value("Gamma").run()
    by_label(app.number_input, "Scenario B · Scale α").set_value(850.0).run()
    by_label(app.text_input, "Failure percentiles (%)").set_value("5, 25, 75").run()
    by_label(app.selectbox, "Scenario A distribution").set_value("Normal").run()
    assert by_label(app.text_input, "Failure percentiles (%)").value == "5, 25, 75"
    by_label(app.selectbox, "Scenario A distribution").set_value("Weibull").run()
    by_label(app.checkbox, "Right censor at a fixed time").check().run()
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    run = store.get_run(doc["analyses"][-1]["last_run_id"])
    assert run["settings"]["c_parameters"]["Gamma"]["alpha"] == 850.0
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run["id"]) == run
    navigate(app, "repairable")
    navigate(app, "explorer")
    assert not app.exception and not app.error
    assert by_label(app.number_input, "Scenario B · Scale α").value == 850.0
    monkeypatch.setattr(
        "explorer_ui.calculate",
        lambda *a, **k: pytest.fail("Saved scenarios must reopen without recalculation"),
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    by_label(reopened.button, "Send sample to Life Data").click().run()
    assert not reopened.exception and by_label(reopened.selectbox, "Workspace").value == "life"
    assert "Synthetic data" in reopened.session_state.p_notes
    assert len(reopened.session_state.data) == 100
