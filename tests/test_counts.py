import io
import json

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, open_project_analysis, project_page

from analysis import fit_models, fitted_survival_bounds, sample_data, validate_data
from life_data import (
    event_times,
    grouped_example,
    map_import,
    observation_totals,
    rows_frame,
    with_counts,
)
from life_plots import life_chart
from models import STANDARD_MODELS as MODELS
from projects import ProjectStore, fingerprint, frame_rows, import_project_archive
from reports import build_report, report_sections
from snapshots import pack, unpack


def expanded(data):
    failures, censored = event_times(data)
    return pd.DataFrame(
        {
            "Time": np.r_[failures, censored],
            "Status": ["Failed"] * len(failures) + ["Censored"] * len(censored),
        }
    )


@pytest.mark.parametrize("value", [0, -1, 1.5, None, "", "bad", True, np.nan, np.inf, 1e100])
def test_counts_are_strict_positive_integers(value):
    data = grouped_example().astype({"Count": object})
    data.loc[1, "Count"] = value
    with pytest.raises(ValueError, match=r"Count.*row.*2"):
        validate_data(data)


def test_total_observation_limit_is_checked_before_expansion(monkeypatch):
    data = grouped_example()
    data.loc[0, "Count"] = 10000
    monkeypatch.setattr(
        np, "repeat", lambda *a, **k: pytest.fail("Must reject before allocating repeated data")
    )
    with pytest.raises(ValueError, match="sum of Count"):
        fit_models(data, ["Weibull"])
    with pytest.raises(ValueError, match="sum of Count"):
        event_times(data)


def test_counted_failures_use_total_units_and_distinct_times():
    data = pd.DataFrame(
        {"Time": [10, 20, 30], "Status": ["Failed", "Failed", "Censored"], "Count": [2, 1, 10]}
    )
    assert observation_totals(validate_data(data)) == (13, 3, 10)
    data.loc[1, "Time"] = 10
    with pytest.raises(ValueError, match="different values"):
        validate_data(data)


def test_csv_mapping_preserves_counts_and_legacy_hashes():
    raw = pd.read_csv(io.StringIO("age,event,quantity\n10,1,2\n20,1,3\n30,0,4\n"))
    data = validate_data(map_import(raw, "age", "event", "quantity"))
    assert data.Count.tolist() == [2, 3, 4]
    assert observation_totals(data) == (9, 5, 4)
    assert validate_data(pd.read_csv(io.StringIO(data.to_csv(index=False)))).equals(data)
    assert map_import(raw, "age").Count.tolist() == [1, 1, 1]
    legacy = frame_rows(sample_data())
    assert fingerprint(legacy, {}) == fingerprint(frame_rows(with_counts(sample_data())), {})
    counted = frame_rows(grouped_example())
    assert fingerprint(counted, {}) == fingerprint(
        [{**r, "Count": float(r["Count"])} for r in counted], {}
    )
    assert len(rows_frame(legacy)) == len(legacy)
    assert rows_frame(counted).Count.tolist() == grouped_example().Count.tolist()


@pytest.fixture(scope="module")
def grouped_results():
    data = grouped_example()
    # One common 0–1 scale lets us include Beta in the same equivalence check.
    data["Time"] = data.Time / 3000
    return data, fit_models(data, list(MODELS)), fit_models(expanded(data), list(MODELS))


@pytest.mark.parametrize("name", list(MODELS))
def test_all_models_match_repeated_individual_observations(grouped_results, name):
    _data, grouped, individual = grouped_results
    assert name in grouped.fits and name in individual.fits
    a, b = grouped.fits[name], individual.fits[name]
    assert a.data_method == ("Grouped counts" if name == "Weibull" else "Expanded counts")
    assert a.loglik == pytest.approx(b.loglik, rel=1e-5, abs=1e-6)
    assert a.BIC == pytest.approx(b.BIC, rel=1e-5, abs=1e-6)
    np.testing.assert_allclose(
        a.distribution.quantile([0.1, 0.5, 0.9]),
        b.distribution.quantile([0.1, 0.5, 0.9]),
        rtol=2e-4,
    )
    if name != "Beta":
        np.testing.assert_allclose(
            fitted_survival_bounds(a.distribution, [0.2, 0.4, 0.6], 0.95),
            fitted_survival_bounds(b.distribution, [0.2, 0.4, 0.6], 0.95),
            rtol=3e-4,
        )
    restored = unpack(json.loads(json.dumps(pack(grouped), allow_nan=False)))
    assert restored.fits[name].data_method == a.data_method


def test_counted_empirical_estimates_and_all_failure_points_match_expanded(grouped_results):
    data, grouped, individual = grouped_results
    np.testing.assert_allclose(grouped.empirical.SF, individual.empirical.SF)
    np.testing.assert_allclose(grouped.empirical.SF_lower, individual.empirical.SF_lower)
    np.testing.assert_allclose(grouped.empirical.SF_upper, individual.empirical.SF_upper)
    a = life_chart(grouped, "Weibull", data, 0.5, "fraction", show_km=True, show_km_ci=True)
    b = life_chart(
        individual, "Weibull", expanded(data), 0.5, "fraction", show_km=True, show_km_ci=True
    )
    for name, count in [("Failures", 18), ("Censored", 6)]:
        ta = next(t for t in a.data if t.name == name)
        tb = next(t for t in b.data if t.name == name)
        assert len(ta.x) == count
        np.testing.assert_allclose(ta.x, tb.x)
        np.testing.assert_allclose(ta.y, tb.y)


def test_grouped_weibull_does_not_accept_upstream_failed_mle(monkeypatch):
    from reliability.Fitters import Fit_Weibull_2P_grouped

    def failed(**kwargs):
        fit = Fit_Weibull_2P_grouped(**kwargs)
        print(  # noqa: T201 - imitates the library
            "WARNING: MLE estimates failed for Fit_Weibull_2P_grouped. The least squares estimates have been returned."
        )
        return fit

    monkeypatch.setattr("analysis.Fit_Weibull_2P_grouped", failed)
    result = fit_models(grouped_example(), ["Weibull", "Exponential"])
    assert list(result.fits) == ["Exponential"]
    assert "did not converge" in result.notices[0]


def test_grouped_app_autosave_invalid_draft_restore_export_and_report(monkeypatch):
    app = analysis_app(timeout=60)
    by_label(app.button, "Load grouped example").click().run()
    assert not app.exception
    assert not app.metric
    by_label(app.button, "Run analysis →").click().run()
    assert not app.exception
    assert not app.error
    assert any("24 observations" in m.value and "18 failures" in m.value for m in app.markdown)
    assert app.session_state.result.fits["Weibull"].data_method == "Grouped counts"
    path = app.session_state.project_path
    store = ProjectStore(path)
    run_id = app.session_state.project_doc["analyses"][0]["last_run_id"]
    run = store.get_run(run_id)
    assert [r["Count"] for r in run["data"]] == grouped_example().Count.tolist()
    summary, _, _, notes = report_sections(run)
    assert "24 / 18 / 6" in summary.Value.tolist()
    assert not any("Fewer than" in n for n in notes)
    html, pdf = build_report("Grouped lab", [run], include_data=True)
    assert b"Count" in html and b"Grouped counts" in html
    pages = PdfReader(io.BytesIO(pdf)).pages
    assert "24 / 18 / 6" in pages[0].extract_text()
    assert "Count" in pages[-1].extract_text()
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run_id) == run
    assert imported.load()[0]["datasets"][0]["rows"] == store.load()[0]["datasets"][0]["rows"]
    # The imported copy has the same timestamp; select the original explicitly.
    monkeypatch.setattr("analysis.fit_models", lambda *a, **k: pytest.fail("Unexpected refit"))
    reopened = analysis_app(timeout=60)
    by_label(reopened.selectbox, "Project").select(path).run()
    open_project_analysis(reopened, run["analysis_id"])
    assert not reopened.exception
    assert len(reopened.metric) == 3
    revision = reopened.session_state.revision
    reopened.session_state[f"editor_{revision}"] = {
        "edited_rows": {0: {"Count": None}},
        "added_rows": [],
        "deleted_rows": [],
    }
    reopened.run()
    assert not reopened.metric
    assert any("Count must" in e.value for e in reopened.error)
    assert ProjectStore(path).load()[0]["datasets"][0]["rows"][0]["Count"] is None
    assert store.get_run(run_id)["data"][0]["Count"] == 1
    project_page(reopened, "Reports")
    by_label(reopened.button, "Restore run inputs").click().run()
    assert not reopened.exception
    assert len(reopened.metric) == 3
    assert reopened.session_state.data.Count.tolist() == grouped_example().Count.tolist()


def test_editing_count_invalidates_existing_result():
    app = analysis_app(timeout=60)
    assert len(app.metric) == 3
    revision = app.session_state.revision
    payload = {"edited_rows": {0: {"Count": 5}}, "added_rows": [], "deleted_rows": []}
    app.session_state[f"editor_{revision}"] = payload
    app.run()
    assert not app.metric
    app.session_state[f"editor_{revision}"] = payload
    by_label(app.button, "Run analysis →").click().run()
    assert not app.exception
    assert len(app.metric) == 3
    assert any("28 observations" in m.value and "22 failures" in m.value for m in app.markdown)
