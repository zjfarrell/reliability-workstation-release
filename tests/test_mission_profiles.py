import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, navigate

from mechanism_models import KB, MODELS, SETTINGS, VIEW, calculate, chart
from mission_profiles import context, display_frame, get_rows, limit_exposure
from projects import ProjectStore, import_project_archive, now
from reports import build_report
from snapshots import pack, unpack


def settings(**changes):
    s = deepcopy(SETTINGS)
    s.update(mission_enabled=True)
    s.update(changes)
    return s


def profile(s, rows, prefix="a"):
    s["mission_profiles"].setdefault(context(s)["bank"], {})[prefix] = deepcopy(rows)
    return s


def test_arrhenius_known_equivalence_damage_and_partial_final_block():
    s = settings(
        temp_unit="K",
        a_use_temp=300.0,
        a_test_temp=400.0,
        a_ea_arrhenius=1200 * KB,
        reference_enabled=True,
        a_reference_life=10.0,
        mission_repetitions=3.0,
    )
    rows = [
        {"Block": "Low", "Exposure": 5.0, "Temperature": 300.0},
        {"Block": "High", "Exposure": 2.0, "Temperature": 400.0},
    ]
    r = calculate(profile(s, rows))
    d = r.mission["designs"][0]
    af = np.exp(1)
    assert d["profile_equivalent"] == pytest.approx(5 + 2 * af)
    assert d["total_equivalent"] == pytest.approx(3 * (5 + 2 * af))
    damage = 5 / (10 * af) + 2 / 10
    assert d["profile_damage"] == pytest.approx(damage)
    assert d["total_damage"] == pytest.approx(3 * damage)
    assert d["repetitions_to_limit"] == pytest.approx(1 / damage)
    # Two full profiles, low block, then part of high block.
    remainder = 1 - 2 * damage
    expected = 14 + 5 + (remainder - 5 / (10 * af)) * 10
    assert d["life_exposure"] == pytest.approx(expected)
    assert sum(row["Contribution (%)"] for row in d["rows"]) == pytest.approx(100.0)
    assert d["rows"][-1]["Cumulative damage"] == pytest.approx(damage)
    # Constant use blocks reduce exactly to the given use-life projection.
    profile(s, [{"Block": "Use", "Exposure": 7.0, "Temperature": 300.0}])
    assert calculate(s).mission["designs"][0]["life_exposure"] == pytest.approx(10 * af)


@pytest.mark.parametrize("model", MODELS)
def test_all_models_match_constant_test_condition_and_zero_reference(model):
    s = settings(mechanism=model)
    base = calculate({**s, "mission_enabled": False})
    p = base.designs[0]["conditions"]
    c = context(s)
    row = {"Block": "Test", "Exposure": 5.0}
    if c["thermal"]:
        row.update(Minimum=p["test_min_k"], Maximum=p["test_max_k"], Frequency=p["test_frequency"])
    else:
        row["Temperature"] = p["test_k"]
    if c["kind"]:
        row["Stress"] = p["test_stress"]
    d = calculate(profile(s, [row])).mission["designs"][0]
    assert d["profile_equivalent"] == pytest.approx(5 * base.designs[0]["af"])
    assert "total_damage" not in d and "life_exposure" not in d
    assert np.isfinite(chart(calculate(s)).data[0].y).all()


def test_thermal_cycles_damage_and_ordered_elapsed_time():
    s = settings(
        mechanism="Thermal Coffin–Manson",
        a_thermal_use_min=0.0,
        a_thermal_use_max=10.0,
        a_thermal_test_min=0.0,
        a_thermal_test_max=10.0,
        a_thermal_n_cm=2.0,
        thermal_reference_enabled=True,
        a_thermal_reference_cycles=100.0,
    )
    rows = [
        {"Block": "Mild", "Exposure": 20.0, "Minimum": 273.15, "Maximum": 283.15, "Frequency": 1.0},
        {
            "Block": "Harsh",
            "Exposure": 10.0,
            "Minimum": 273.15,
            "Maximum": 293.15,
            "Frequency": 2.0,
        },
    ]
    d = calculate(profile(s, rows)).mission["designs"][0]
    assert d["profile_equivalent"] == pytest.approx(60.0)
    assert d["profile_damage"] == pytest.approx(0.6)
    assert d["total_hours"] == pytest.approx(25.0)
    assert d["life_exposure"] == pytest.approx(55.0)  # 30 full + 20 mild + 5 harsh
    assert d["life_hours"] == pytest.approx(47.5)
    profile(s, list(reversed(rows)))
    reversed_d = calculate(s).mission["designs"][0]
    assert reversed_d["profile_damage"] == pytest.approx(0.6)
    assert reversed_d["life_exposure"] == pytest.approx(40.0)
    assert reversed_d["life_hours"] == pytest.approx(30.0)


def test_norris_frequency_eyring_interaction_and_unit_invariance():
    for model in ["Norris–Landzberg", "Generalized Eyring", "Black’s equation", "Hallberg–Peck"]:
        s = settings(mechanism=model, compare_enabled=True, eyring_interaction=True)
        for prefix in ["a", "b"]:
            profile(s, get_rows(s, prefix), prefix)
        before = calculate(s)
        from stress_units import convert_stress

        if context(s)["thermal"]:
            for prefix in ["a", "b"]:
                for side in ["use", "test"]:
                    for end in ["min", "max"]:
                        key = prefix + "_thermal_" + side + "_" + end
                        s[key] = float(convert_stress(s[key], "°C", "°F"))
            s["thermal_temp_unit"] = "°F"
        else:
            for prefix in ["a", "b"]:
                for side in ["use", "test"]:
                    key = prefix + "_" + side + "_temp"
                    s[key] = float(convert_stress(s[key], "°C", "K"))
            s["temp_unit"] = "K"
        if model == "Generalized Eyring":
            for prefix in ["a", "b"]:
                for field in ["use", "test", "basis"]:
                    s[prefix + "_eyring_voltage_" + field] *= 1000
            s["eyring_voltage_unit"] = "mV"
        if model == "Black’s equation":
            for prefix in ["a", "b"]:
                for side in ["use", "test"]:
                    s[prefix + "_" + side + "_j"] /= 100
            s["density_unit"] = "A/mm²"
        after = calculate(s)
        for a, b in zip(before.mission["designs"], after.mission["designs"], strict=False):
            assert a["total_equivalent"] == pytest.approx(b["total_equivalent"])
        for prefix in ["a", "b"]:
            shown = display_frame(s, get_rows(s, prefix))
            restored = display_frame(s, shown.to_dict(orient="records"), False)
            pd.testing.assert_frame_equal(
                restored, pd.DataFrame(get_rows(s, prefix))[restored.columns], check_dtype=False
            )
    s = settings(mechanism="Norris–Landzberg")
    rows = get_rows(s, "a")
    base = calculate(profile(s, rows)).mission["designs"][0]
    for row in rows:
        row["Frequency"] *= 8
    changed = calculate(profile(s, rows)).mission["designs"][0]
    assert changed["total_equivalent"] == pytest.approx(base["total_equivalent"] / 2)
    assert changed["total_hours"] == pytest.approx(base["total_hours"] / 8)


@pytest.mark.parametrize(
    "rows,match",
    [
        ([], "at least one"),
        ([{"Exposure": 0.0, "Temperature": 300.0}], "Profile exposure"),
        ([{"Exposure": -1.0, "Temperature": 300.0}], "Block exposure"),
        ([{"Exposure": None, "Temperature": 300.0}], "Block"),
        ([{"Exposure": 1.0, "Temperature": 0.0}], "Temperature"),
        ([{"Exposure": 1.0}], "Temperature"),
        ([{"Exposure": 1.0, "Temperature": 300.0}] * 501, "500"),
    ],
)
def test_invalid_profiles_and_no_stale_results(rows, match):
    with pytest.raises(ValueError, match=match):
        calculate(profile(settings(), rows))


def test_zero_blocks_and_first_profile_failure_extreme_numbers():
    life, hours = limit_exposure([10.0, 20.0], [0.0, 2.0], [5.0, 10.0])
    assert life == 20.0 and hours == 10.0
    assert limit_exposure([10.0], [0.5])[0] == 20.0
    s = settings(a_ea_arrhenius=10.0, a_use_temp=-273.14)
    with pytest.raises(ValueError, match="numerical range"):
        calculate(s)
    s = settings(mission_enabled=False, mission_profiles={"Arrhenius": {"a": []}})
    assert calculate(s).mission is None


def test_saved_mission_reports_legacy_snapshot_and_chart(monkeypatch):
    s = settings(mechanism="Norris–Landzberg", compare_enabled=True, thermal_reference_enabled=True)
    r = calculate(s)
    payload = json.loads(json.dumps(pack(r), allow_nan=False))
    assert unpack(payload).mission == r.mission
    monkeypatch.setattr(
        "mission_profiles.calculate", lambda *a: pytest.fail("Report must use stored result")
    )
    run = {
        "id": "mission-test",
        "created_at": now(),
        "analysis_name": "Thermal mission",
        "dataset_name": "Conditions",
        "settings": s,
        "view": VIEW,
        "data": [],
        "data_hash": "empty",
        "notes": "",
        "result": payload,
    }
    _html, pdf = build_report("Missions", [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for word in [
        "Mission profile",
        "Design B",
        "Cumulative damage",
        "Life to D = 1",
        "Frequency (cycles/hour)",
    ]:
        assert word in text
    payload.pop("mission")
    assert unpack(payload).mission is None
    fig = chart(r, selected="Design B", show_comparison=False, mission_plot="Damage by block")
    assert len(fig.data) == 1 and "Design B" in fig.data[0].name


def test_ui_legacy_physics_profile_migrates_to_separate_workspace(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "physics")
    by_label(app.selectbox, "Analysis type").set_value("physics_mechanism").run()
    assert not any(x.label == "Mission profile" for x in app.checkbox)
    by_label(app.button, "Apply a mission profile").click().run()
    assert not app.exception and not app.error
    assert app.session_state.result.metric == "Equivalent exposure"
    by_label(app.text_area, "Paste profile CSV").set_value(
        "Block,Duration,Duty,Stress1\nLow,10,1,25\nHigh,5,1,85"
    ).run()
    by_label(app.button, "Use profile CSV").click().run()
    assert not app.error and not app.exception
    assert app.session_state.result.timeline.Elapsed.iloc[-1] == 15.0
    by_label(app.number_input, "Profile repetitions").set_value(3.0).run()
    assert app.session_state.result.timeline.Elapsed.iloc[-1] == 45.0
    by_label(app.text_area, "Paste profile CSV").set_value(
        "Block,Duration,Duty,Stress1\nBad,-1,1,25"
    ).run()
    by_label(app.button, "Use profile CSV").click().run()
    assert app.error and not app.metric and not app.exception
    by_label(app.button, "New profile for this model").click().run()
    assert not app.error and not app.exception
    store = ProjectStore(app.session_state.project_path)
    doc, *_ = store.load()
    run_id = doc["analyses"][-1]["last_run_id"]
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run_id) == store.get_run(run_id)
    monkeypatch.setattr(
        "mission_workspace.calculate", lambda *a: pytest.fail("Reopen uses snapshot")
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and reopened.metric
