import io
import json
from copy import deepcopy

import numpy as np
import pytest
from pypdf import PdfReader
from scipy.stats import norm
from test_app import analysis_app, by_label, navigate

from explorer import STANDARD_MODELS, distribution
from projects import ProjectStore, import_project_archive, now
from reports import build_report
from snapshots import pack, unpack
from stress_strength import (
    SETTINGS,
    VIEW,
    calculate,
    chart,
    probability,
    probability_label,
    saved_sources,
)


def settings(**changes):
    return {**deepcopy(SETTINGS), **changes}


def test_normal_exact_matches_library_and_direction():
    from reliability.Distributions import Normal_Distribution
    from reliability.Other_functions import stress_strength_normal

    r = calculate(settings()).designs[0]
    expected = stress_strength_normal(
        Normal_Distribution(mu=50, sigma=8),
        Normal_Distribution(mu=80, sigma=10),
        show_plot=False,
        print_results=False,
        warn=False,
    )
    assert r["failure"] == pytest.approx(expected, rel=1e-12)
    assert r["failure"] == pytest.approx(norm.sf(30 / np.hypot(8, 10)))
    swapped = probability(
        "Normal", {"mu": 80.0, "sigma": 10.0}, "Normal", {"mu": 50.0, "sigma": 8.0}
    )
    assert swapped["failure"] == pytest.approx(r["reliability"])
    assert r["resolution"] == 0


@pytest.mark.parametrize("model", STANDARD_MODELS)
def test_identical_independent_continuous_distributions_have_half_failure(model):
    p = SETTINGS["s_parameters"][model]
    r = probability(model, p, model, p)
    assert r["failure"] == pytest.approx(0.5, abs=2e-9)
    assert r["reliability"] == pytest.approx(0.5, abs=2e-9)


@pytest.mark.parametrize("stress,strength", [(0.1, 0.2), (1e-8, 100.0), (10.0, 0.001)])
def test_exponential_closed_form_and_rare_event_labels(stress, strength):
    r = probability("Exponential", {"Lambda": stress}, "Exponential", {"Lambda": strength})
    assert r["failure"] == pytest.approx(strength / (stress + strength), abs=1e-9)
    assert r["failure"] + r["reliability"] == pytest.approx(1.0, abs=1e-9)
    rare = probability("Exponential", {"Lambda": 1e9}, "Exponential", {"Lambda": 1e-9})
    assert rare["failure"] < rare["resolution"]
    assert probability_label(rare["failure"], rare["resolution"]).startswith("Below")


def test_equal_shape_weibull_beta_and_scale_invariance():
    for scale in [1e-6, 1.0, 1e6]:
        r = probability(
            "Weibull",
            {"alpha": 50 * scale, "beta": 3.0},
            "Weibull",
            {"alpha": 80 * scale, "beta": 3.0},
        )
        assert r["failure"] == pytest.approx(50**3 / (50**3 + 80**3), abs=1e-9)
    r = probability("Beta", {"alpha": 1.0, "beta": 1.0}, "Beta", {"alpha": 2.0, "beta": 5.0})
    assert r["failure"] == pytest.approx(5 / 7, abs=1e-9)


def test_generic_integration_matches_upstream_and_complements():
    from reliability.Distributions import Gamma_Distribution, Weibull_Distribution
    from reliability.Other_functions import stress_strength

    p = {"alpha": 2.0, "beta": 3.0, "gamma": 1.0}
    q = {"alpha": 2.0, "beta": 3.0, "gamma": 3.0}
    r = probability("Weibull 3P", p, "Gamma 3P", q)
    native = stress_strength(
        Weibull_Distribution(**p),
        Gamma_Distribution(**q),
        show_plot=False,
        print_results=False,
        warn=False,
    )
    assert r["failure"] == pytest.approx(native, abs=1e-7)
    swapped = probability("Gamma 3P", q, "Weibull 3P", p)
    assert r["failure"] + swapped["failure"] == pytest.approx(1.0, abs=1e-8)


def test_disjoint_supports_and_extreme_normal_do_not_claim_false_exact_zero():
    p = {"alpha": 1.0, "beta": 1.0}
    q = {"alpha": 2.0, "beta": 3.0, "gamma": 2.0}
    r = probability("Beta", p, "Weibull 3P", q)
    assert r == {
        "failure": 0.0,
        "reliability": 1.0,
        "resolution": 0.0,
        "method": "Disjoint supports",
    }
    assert probability("Weibull 3P", q, "Beta", p)["failure"] == 1
    rare = probability("Normal", {"mu": 0.0, "sigma": 1.0}, "Normal", {"mu": 100.0, "sigma": 1.0})
    assert rare["resolution"] > 0 and probability_label(rare["failure"], rare["resolution"]) != "0%"
    small = probability("Normal", {"mu": 0.0, "sigma": 1.0}, "Normal", {"mu": 15.0, "sigma": 1.0})
    assert small["failure"] > 0 and "e-" in probability_label(small["failure"])
    assert probability_label(small["reliability"], complement=small["failure"]) == "≈100%"
    assert probability_label(1.0, complement=0.0) == "100%"


def test_design_b_changes_only_b_and_chart_shading_is_density_overlap():
    result = calculate(settings(compare_enabled=True))
    assert result.designs[1]["failure"] < result.designs[0]["failure"]
    fig = chart(result)
    x = np.asarray(fig.data[0].x)
    expected = np.minimum(
        distribution("Normal", {"mu": 50.0, "sigma": 8.0}).pdf(x),
        distribution("Normal", {"mu": 80.0, "sigma": 10.0}).pdf(x),
    )
    np.testing.assert_allclose(fig.data[1].y, expected)
    contribution = chart(result, plot_view="Failure contribution")
    integral = np.trapezoid(contribution.data[0].y, contribution.data[0].x)
    assert integral == pytest.approx(result.designs[0]["failure"], abs=2e-6)
    assert len(chart(result, selected="Design B", show_overlap=False).data) == 2


@pytest.mark.parametrize("change", [{"unit": ""}, {"unit": "x" * 41}])
def test_invalid_shared_unit_rejected(change):
    with pytest.raises(ValueError):
        calculate(settings(**change))


def test_design_switch_resends_parameters_to_remounted_browser_controls():
    app = analysis_app(timeout=90)
    navigate(app, "stress_strength")
    by_label(app.number_input, "Stress A · Location μ").set_value(55.0).run()
    by_label(app.checkbox, "Compare another design").check().run()
    for design in ["Design B", "Design A", "Design B", "Design A"]:
        by_label(app.selectbox, "Displayed design").set_value(design).run()
        # Browser remounts can receive a subsequent rerun before committing
        # input state. AppTest alone retains values even when the frontend
        # receives only the widget's default (its lower bound).
        app.run()
        assert not app.exception and not app.error and len(app.metric) == 3
        for widget in app.number_input:
            assert widget.proto.set_value
            assert widget.proto.value == widget.value
        if design == "Design A":
            assert by_label(app.number_input, "Stress A · Location μ").value == 55.0
            assert by_label(app.number_input, "Strength A · Location μ").value == 80.0


def test_source_units_provenance_and_explorer_sources():
    s = settings()
    s["s_source"] = {
        "unit": "hours",
        "model": "Normal",
        "parameters": deepcopy(s["s_parameters"]["Normal"]),
        "analysis_name": "Load",
        "run_id": "old",
        "saved_at": now(),
    }
    with pytest.raises(ValueError, match="saved source uses hours"):
        calculate(s)
    s["unit"] = "hours"
    result = calculate(s)
    assert result.designs[0]["stress"]["source"]["run_id"] == "old"
    s["s_parameters"]["Normal"]["mu"] = 70.0
    assert result.designs[0]["stress"]["parameters"]["mu"] == 50.0
    assert any("modified from" in n for n in calculate(s).notices)
    run = {
        "id": "r",
        "analysis_id": "a",
        "analysis_name": "Scenario",
        "created_at": now(),
        "data_hash": "h",
        "settings": {"unit": "MPa"},
        "result": {
            "workspace": "explorer",
            "scenarios": [
                {"label": "Scenario A", "model": "Normal", "parameters": {"mu": 40.0, "sigma": 3.0}}
            ],
        },
    }
    sources = saved_sources([run])
    assert len(sources) == 1 and next(iter(sources.values()))["unit"] == "MPa"


def test_snapshot_and_report_reconstruct_both_designs():
    s = settings(compare_enabled=True)
    result = calculate(s)
    payload = json.loads(json.dumps(pack(result), allow_nan=False))
    restored = unpack(payload)
    assert restored.designs == result.designs
    np.testing.assert_allclose(chart(restored).data[-1].y, chart(result).data[-1].y)
    run = {
        "id": "r",
        "created_at": now(),
        "analysis_name": "Stress–strength analysis",
        "dataset_name": "Specification",
        "data_hash": "empty",
        "data": [],
        "settings": s,
        "view": VIEW,
        "notes": "",
        "result": payload,
    }
    html, pdf = build_report("Designs", [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Design A" in text and "Design B" in text and "Distribution parameters" in text
    assert "not the probability of failure" in text and "source data" not in text
    assert b"Fixed-parameter" in html


def test_ui_editing_sources_navigation_reopen_export_and_invalid_draft(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "stress_strength")
    assert not app.exception and not app.error and len(app.metric) == 3
    assert by_label(app.button, "Use saved parameters").disabled
    by_label(app.checkbox, "Compare another design").check().run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    by_label(app.number_input, "Strength B · Location μ").set_value(100.0).run()
    assert not app.exception and float(app.metric[0].value.rstrip("%")) < 0.1
    by_label(app.selectbox, "Chart").set_value("Failure contribution").run()
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    run = store.get_run(doc["analyses"][-1]["last_run_id"])
    assert run["view"]["selected"] == "Design B"
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run["id"]) == run
    navigate(app, "explorer")
    navigate(app, "stress_strength")
    assert (
        not app.exception and by_label(app.number_input, "Strength B · Location μ").value == 100.0
    )
    by_label(app.selectbox, "Displayed design").set_value("Design A").run()
    assert by_label(app.number_input, "Stress A · Location μ").value == 50.0
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    assert by_label(app.number_input, "Strength B · Location μ").value == 100.0
    by_label(app.text_input, "Shared unit").set_value("hours").run()
    by_label(app.button, "Use saved parameters").click().run()
    assert not app.exception and not app.error and app.session_state.p_s_source
    by_label(app.text_input, "Shared unit").set_value("MPa").run()
    assert app.error and not app.metric
    assert store.load()[0]["analyses"][-2]["workspace"] == "stress_strength"
    by_label(app.button, "Detach Stress A source").click().run()
    assert not app.exception and not app.error and len(app.metric) == 3
    by_label(app.checkbox, "Compare another design").uncheck().run()
    assert by_label(app.selectbox, "Displayed design").value == "Design A"
    monkeypatch.setattr(
        "stress_strength_ui.calculate",
        lambda *a, **k: pytest.fail("Saved results must reopen without integration"),
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and len(reopened.metric) == 3
