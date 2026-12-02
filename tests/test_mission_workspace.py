import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy.stats import norm
from test_app import analysis_app, by_label, navigate

from mission_workspace import (
    SETTINGS,
    VIEW,
    calculate,
    create_test_plan,
    mapped_rows,
    new_profile,
    source_from_run,
)
from projects import ProjectStore, import_project_archive, new_project, now
from reports import build_report
from snapshots import pack, unpack


def run_for(result, settings, view=None):
    return dict(
        id="source-run",
        created_at=now(),
        analysis_id="source-analysis",
        analysis_name="Source fit",
        dataset_id="source-data",
        dataset_name="Observations",
        settings=deepcopy(settings),
        view=view or {},
        result=pack(result),
        data=[],
        data_hash="empty",
        notes="",
        workspace=getattr(result, "workspace", "life"),
    )


def prediction(source, rows=None, **changes):
    p = new_profile(source)
    if rows is not None:
        p["rows"] = rows
    s = {**deepcopy(SETTINGS), "mission_source": source, "profile": p, **changes}
    return calculate(s), s


@pytest.fixture(scope="module")
def alt_result():
    from alt import alt_example, fit_alt

    return fit_alt(
        alt_example(), [f"{f} / Exponential" for f in ["Weibull", "Lognormal", "Exponential"]]
    )


@pytest.mark.parametrize("family", ["Weibull", "Lognormal", "Exponential"])
def test_alt_cumulative_exposure_and_full_covariance(alt_result, family):
    from alt import ALT_SETTINGS, ALT_VIEW

    name = family + " / Exponential"
    src = source_from_run(run_for(alt_result, ALT_SETTINGS, ALT_VIEW), name)
    rows = [
        dict(Block="First", Duration=500.0, Duty=0.5, Stress1=70.0),
        dict(Block="Second", Duration=120.0, Duty=1.0, Stress1=120.0),
    ]
    r, s = prediction(src, rows)
    m = alt_result.fits[name]
    p = m.parameters

    def prob(params):
        eta = params["b"] * np.exp(params["a"] / np.array([343.15, 393.15]))
        z = np.sum(np.array([250.0, 120.0]) / eta)
        return (
            np.exp(-(z ** params["beta"]))
            if family == "Weibull"
            else norm.sf(np.log(z) / params["sigma"])
            if family == "Lognormal"
            else np.exp(-z)
        )

    expected = prob(p)
    assert r.timeline.Reliability.iloc[-1] == pytest.approx(expected)
    # Independently finite-difference the transformed survival to check the full
    # covariance, including common shape/spread and cross-covariances.
    transform = (lambda x: np.log(-np.log(x))) if family != "Lognormal" else norm.isf
    g = []
    for key, v in p.items():
        h = max(abs(v), 1) * 1e-5
        left = {**p, key: v - h}
        right = {**p, key: v + h}
        g.append((transform(prob(right)) - transform(prob(left))) / (2 * h))
    width = norm.ppf(0.975) * np.sqrt(np.array(g) @ m.covariance @ np.array(g))
    q = transform(expected)
    bounds = (
        [np.exp(-np.exp(q + width)), np.exp(-np.exp(q - width))]
        if family != "Lognormal"
        else [norm.sf(q + width), norm.sf(q - width)]
    )
    np.testing.assert_allclose(r.timeline[["Lower CI", "Upper CI"]].iloc[-1], bounds, rtol=1e-6)
    # Splitting a block must preserve accumulated aging and its uncertainty.
    s["profile"]["rows"] = [dict(rows[0], Duration=250.0), dict(rows[0], Duration=250.0), rows[1]]
    other = calculate(s)
    np.testing.assert_allclose(
        other.timeline[["Reliability", "Lower CI", "Upper CI"]].iloc[-1],
        r.timeline[["Reliability", "Lower CI", "Upper CI"]].iloc[-1],
    )
    assert r.timeline.Reliability.iloc[0] == 1.0


def test_order_fractional_repetition_idle_and_units(alt_result):
    from alt import ALT_SETTINGS, ALT_VIEW

    src = source_from_run(run_for(alt_result, ALT_SETTINGS, ALT_VIEW), "Weibull / Exponential")
    rows = [
        dict(Block="On", Duration=10.0, Duty=1.0, Stress1=70.0),
        dict(Block="Idle", Duration=30.0, Duty=0.0, Stress1=120.0),
    ]
    r, s = prediction(src, rows, repetitions=1.5)
    assert r.blocks.Block.tolist() == ["On", "Idle", "On", "Idle"]
    assert r.blocks.Duration.tolist() == [10, 30, 10, 10]
    assert r.timeline.Elapsed.iloc[-1] == 60 and r.timeline["Operating exposure"].iloc[-1] == 20
    assert r.blocks.Reliability.iloc[0] == r.blocks.Reliability.iloc[1]
    expected = r.timeline.Reliability.iloc[-1]
    s["profile"]["unit"] = "days"
    for row in s["profile"]["rows"]:
        row["Duration"] /= 24
        row["Stress1"] += 273.15
    s["profile"]["channels"][0]["unit"] = "K"
    assert calculate(s).timeline.Reliability.iloc[-1] == pytest.approx(expected)
    s["profile"]["rows"][0]["Duty"] = 1.1
    with pytest.raises(ValueError, match="duty"):
        calculate(s)


def test_life_and_repairable_operating_clock():
    from analysis import distribution_values, fit_models, sample_data
    from projects import DEFAULT_SETTINGS
    from repairable import SETTINGS as RS
    from repairable import analyze, example, predictions

    fit = fit_models(sample_data(), ["Weibull"])
    src = source_from_run(run_for(fit, DEFAULT_SETTINGS), "Weibull")
    rows = [
        dict(Block="Use", Duration=100.0, Duty=0.25),
        dict(Block="Store", Duration=50.0, Duty=0.0),
    ]
    r, s = prediction(src, rows)
    assert r.timeline.Reliability.iloc[-1] == pytest.approx(
        distribution_values(fit.fits["Weibull"].distribution, 25.0)
    )
    repaired = analyze(example())
    src = source_from_run(run_for(repaired, RS))
    r, s = prediction(src, rows)
    assert r.metric == "Expected cumulative failures"
    assert r.timeline[r.metric].iloc[-1] == pytest.approx(
        predictions(repaired.model, [25], 0.95)[0][0]
    )
    assert r.timeline[r.metric].iloc[0] == 0
    with pytest.raises(ValueError, match="lifetime model"):
        create_test_plan(new_project("Test", pd.DataFrame()), run_for(r, s, VIEW))


@pytest.mark.parametrize("thermal", [False, True])
def test_fitted_physics_agrees_with_constant_condition_lifetime(thermal):
    from test_mechanism_fitting import settings as static_settings
    from test_thermal_fitting import settings as thermal_settings

    from mechanism_models import calculate as model_calculate

    s = thermal_settings() if thermal else static_settings()
    fit = model_calculate(s)
    src = source_from_run(run_for(fit, s), "Design A")
    d = fit.designs[0]
    c = d["conditions"]
    from stress_units import convert_stress

    p = new_profile(src)
    if thermal:
        p["rows"] = [
            dict(
                Block="Use",
                Duration=50.0,
                Duty=0.5,
                Stress1=float(convert_stress(c["use_min_k"], "K", p["channels"][0]["unit"])),
                Stress2=float(convert_stress(c["use_max_k"], "K", p["channels"][1]["unit"])),
                Stress3=c["use_frequency"],
            )
        ]
        exposure = 25 * c["use_frequency"]
    else:
        p["rows"] = [
            dict(
                Block="Use",
                Duration=50.0,
                Duty=0.5,
                Stress1=float(convert_stress(c["use_k"], "K", p["channels"][0]["unit"])),
            )
        ]
        exposure = 25
    r = calculate({**SETTINGS, "mission_source": src, "profile": p})
    assert r.metric == "Reliability"
    assert r.timeline.Reliability.iloc[-1] == pytest.approx(
        np.exp(-((exposure / d["projected"]) ** d["fit"]["beta"]))
    )
    assert "Lower CI" in r.timeline
    assert fit.mission is None


def test_deterministic_legacy_profile_copy_and_report_snapshot(monkeypatch):
    from mechanism_models import KB
    from mechanism_models import SETTINGS as MS
    from mechanism_models import calculate as mc
    from mission_profiles import context

    s = deepcopy(MS)
    s.update(
        temp_unit="K",
        a_use_temp=300.0,
        a_test_temp=400.0,
        a_ea_arrhenius=1200 * KB,
        reference_enabled=True,
        a_reference_life=10.0,
    )
    s["mission_profiles"][context(s)["bank"]] = {
        "a": [
            dict(Block="Use", Exposure=5.0, Temperature=300.0),
            dict(Block="Hot", Exposure=2.0, Temperature=400.0),
        ]
    }
    src = source_from_run(run_for(mc(s), s), "Design A")
    r, ms = prediction(src)
    assert r.metric == "Cumulative damage"
    assert r.timeline[r.metric].iloc[-1] == pytest.approx(5 / (10 * np.e) + 0.2)
    assert "Lower CI" not in r.timeline
    payload = json.loads(json.dumps(pack(r), allow_nan=False))
    restored = unpack(payload)
    pd.testing.assert_frame_equal(restored.timeline, r.timeline, check_dtype=False)
    monkeypatch.setattr(
        "mission_workspace.calculate", lambda *a: pytest.fail("Reports use saved results")
    )
    html, pdf = build_report("Mission test", [run_for(r, ms, VIEW)])
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Cumulative damage" in text and "Mission blocks" in text
    assert b"failure probability" in html


def test_ui_profiles_autosave_duplicate_reopen_and_test_plan(monkeypatch):
    app = analysis_app(timeout=90)
    source_id = app.session_state.project_doc["active_analysis"]
    by_label(app.button, "Apply a mission profile").click().run()
    assert not app.exception and not app.error and len(app.metric) == 3
    assert app.session_state.result.metric == "Reliability"
    by_label(app.text_area, "Paste profile CSV").set_value(
        "Block,Duration,Duty\nUse,10,1\nIdle,20,0"
    ).run()
    by_label(app.button, "Use profile CSV").click().run()
    by_label(app.number_input, "Profile repetitions").set_value(1.5).run()
    assert not app.error and not app.exception
    assert app.session_state.result.timeline.Elapsed.iloc[-1] == 45
    original = deepcopy(app.session_state.p_profile)
    by_label(app.button, "Duplicate profile").click().run()
    assert not app.error and not app.exception
    assert app.session_state.p_profile["id"] != original["id"]
    assert app.session_state.p_profile["rows"] == original["rows"]
    by_label(app.button, "New profile for this model").click().run()
    assert not app.error and not app.exception
    by_label(app.selectbox, "Mission profile").set_value(original["id"]).run()
    assert app.session_state.result.timeline.Elapsed.iloc[-1] == 45
    mission_id = app.session_state.project_doc["active_analysis"]
    store = ProjectStore(app.session_state.project_path)
    doc, *_ = store.load()
    imported = ProjectStore(import_project_archive(store.export()))
    copy, *_ = imported.load()
    assert copy["profiles"] == doc["profiles"]
    by_label(app.button, "Create test plan for this mission").click().run()
    assert not app.error and not app.exception
    assert app.session_state.p_mission_profile_source["analysis_id"] == mission_id
    assert by_label(app.number_input, "Mission elapsed time").disabled
    by_label(app.button, "Open mission analysis").click().run()
    assert not app.error and not app.exception
    by_label(app.button, "Open source analysis").click().run()
    assert app.session_state.project_doc["active_analysis"] == source_id
    assert not app.error and not app.exception
    navigate(app, "mission")
    monkeypatch.setattr("analysis.fit_models", lambda *a, **kw: pytest.fail("Reopen must not fit"))
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and reopened.metric


def test_reuse_pins_old_profile_until_explicit_update():
    app = analysis_app(timeout=90)
    by_label(app.button, "Apply a mission profile").click().run()
    first = app.session_state.project_doc["active_analysis"]
    asset = deepcopy(app.session_state.p_profile)
    by_label(app.button, "Open source analysis").click().run()
    by_label(app.button, "Apply a mission profile").click().run()
    by_label(app.selectbox, "Mission profile").set_value(asset["id"]).run()
    by_label(app.text_area, "Paste profile CSV").set_value("Block,Duration,Duty\nNew,200,1").run()
    by_label(app.button, "Use profile CSV").click().run()
    assert not app.exception and not app.error
    by_label(app.selectbox, "Analysis").set_value(first).run()
    assert app.session_state.p_profile["revision"] == asset["revision"]
    assert app.session_state.result.timeline.Elapsed.iloc[-1] == 100
    assert any("Newer profile available" in x.value for x in app.caption)
    by_label(app.button, "Use latest profile").click().run()
    assert not app.exception and not app.error
    assert app.session_state.result.timeline.Elapsed.iloc[-1] == 200
    before = app.session_state.result.timeline.Reliability.iloc[-1]
    by_label(app.selectbox, "Profile time unit").set_value("days").run()
    assert not app.exception and not app.error
    assert app.session_state.result.timeline.Elapsed.iloc[-1] == pytest.approx(200 / 24)
    assert app.session_state.result.timeline.Reliability.iloc[-1] == pytest.approx(before)


def test_dual_alt_maps_reordered_channels_and_converts_units():
    from alt import DUAL_SETTINGS, DUAL_VIEW, dual_example, fit_alt

    f = fit_alt(dual_example(), ["Weibull / Power Exponential"], stress_unit2="%RH")
    src = source_from_run(run_for(f, DUAL_SETTINGS, DUAL_VIEW), "Weibull / Power Exponential")
    p = new_profile(src)
    p["channels"] = [dict(p["channels"][1], unit="RH fraction"), dict(p["channels"][0], unit="K")]
    p["rows"] = [dict(Block="Use", Duration=100.0, Duty=1.0, Stress1=0.5, Stress2=298.15)]
    s = {**SETTINGS, "mission_source": src, "profile": p}
    r = calculate(s)
    m = f.fits[src["model"]]
    eta = np.exp(m.loglife(np.array([[298.15, 50.0]]))[0][0])
    assert r.timeline.Reliability.iloc[-1] == pytest.approx(
        np.exp(-((100 / eta) ** m.parameters["beta"]))
    )
    assert r.blocks.Stress1.iloc[0] == 0.5  # user's units retained in tables
    p["rows"][0]["Stress1"] = 1.5
    with pytest.raises(ValueError, match="Humidity"):
        calculate(s)
    p["channels"].pop()
    with pytest.raises(ValueError, match="unambiguous"):
        calculate(s)


def test_all_specified_physics_models_have_explicit_nonprobability_outputs():
    from mechanism_models import MODELS
    from mechanism_models import SETTINGS as MS
    from mechanism_models import calculate as mc

    for name in MODELS:
        s = deepcopy(MS)
        s["mechanism"] = name
        source = source_from_run(run_for(mc(s), s), "Design A")
        r, _ = prediction(source)
        assert r.metric == "Equivalent exposure"
        assert np.isfinite(r.timeline[r.metric]).all()


def test_zero_exposure_lognormal_has_certain_survival_even_with_large_uncertainty(alt_result):
    from alt import ALT_SETTINGS, ALT_VIEW

    src = source_from_run(run_for(alt_result, ALT_SETTINGS, ALT_VIEW), "Lognormal / Exponential")
    src["payload"]["fits"][src["model"]]["covariance"] = (np.eye(3) * 1e6).tolist()
    r, _ = prediction(src, [dict(Block="Idle", Duration=100.0, Duty=0.0, Stress1=25.0)])
    assert (r.timeline[["Reliability", "Lower CI", "Upper CI"]] == 1.0).all().all()


def test_custom_units_are_not_silently_reinterpreted(alt_result):
    from alt import ALT_SETTINGS, ALT_VIEW

    src = source_from_run(
        run_for(
            alt_result,
            {
                **ALT_SETTINGS,
                "stress_unit": "Other (positive)",
                "stress_type": "Custom",
                "stress_name": "Speed",
                "stress_custom_unit": "rpm",
            },
            ALT_VIEW,
        ),
        "Weibull / Exponential",
    )
    p = new_profile(src)
    p["channels"][0]["custom_unit"] = "radians/second"
    with pytest.raises(ValueError, match="Custom stress"):
        mapped_rows(p, src)


def test_optional_mission_handoff_keeps_legacy_plan_fingerprint():
    from planning import PLAN_SETTINGS
    from projects import fingerprint

    legacy = {k: v for k, v in PLAN_SETTINGS.items() if k != "mission_profile_source"}
    assert fingerprint([], legacy) == fingerprint([], PLAN_SETTINGS)
