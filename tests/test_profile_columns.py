from copy import deepcopy

import pytest
from test_app import analysis_app, by_label

from projects import ProjectStore


def test_add_temperature_and_humidity_columns_save_and_reopen():
    app = analysis_app(timeout=90)
    by_label(app.button, "Apply a mission profile").click().run()
    assert any(b.label == "Add column" for b in app.button), (
        "Profile has no way to add a temperature or humidity column"
    )
    by_label(app.selectbox, "Column type").set_value("Temperature").run()
    by_label(app.button, "Add column").click().run()
    assert not app.exception and not app.error
    by_label(app.selectbox, "Column type").set_value("Humidity").run()
    by_label(app.button, "Add column").click().run()
    assert not app.exception and not app.error
    assert [c["type"] for c in app.session_state.p_profile["channels"]] == [
        "Temperature",
        "Humidity",
    ]
    by_label(app.text_area, "Paste profile CSV").set_value(
        "Block,Duration,Duty,Temperature,Humidity\nUse,100,1,25,60\nHot,50,0.8,85,90"
    ).run()
    by_label(app.button, "Use profile CSV").click().run()
    assert not app.exception and not app.error
    profile = deepcopy(app.session_state.p_profile)
    assert profile["rows"][1]["Stress1"] == 85.0
    assert profile["rows"][1]["Stress2"] == 90.0
    by_label(app.selectbox, "Column to remove").set_value(0).run()
    by_label(app.button, "Remove column").click().run()
    assert not app.exception and not app.error
    assert [c["type"] for c in app.session_state.p_profile["channels"]] == ["Humidity"]
    assert app.session_state.p_profile["rows"][1]["Stress1"] == 90.0
    assert "Stress2" not in app.session_state.p_profile["rows"][1]
    path = app.session_state.project_path
    saved, *_ = ProjectStore(path).load()
    assert saved["profiles"][0]["channels"][0]["unit"] == "%RH"
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    assert reopened.session_state.p_profile["rows"][1]["Stress1"] == 90.0


def test_column_removal_preserves_other_values_and_input_snapshot():
    from mission_workspace import new_profile, profile_frame
    from profile_columns import add_column, import_frame, remove_column

    original = new_profile()
    p = add_column(original, "Temperature", "°C")
    p = add_column(p, "Humidity", "%RH")
    p = add_column(p, "Voltage", "V")
    p["rows"][0].update(Stress1=25.0, Stress2=60.0, Stress3=5.0)
    before = deepcopy(p)
    removed = remove_column(p, 1)
    assert p == before and not original["channels"]
    assert removed["rows"][0]["Stress1"] == 25.0 and removed["rows"][0]["Stress2"] == 5.0
    assert "Stress3" not in removed["rows"][0]
    imported = import_frame(removed, profile_frame(removed))
    assert imported.to_dict(orient="records") == removed["rows"]
    for bad in ["Duration", "Duty fraction", "Stress1", "Voltage"]:
        with pytest.raises(ValueError):
            add_column(removed, "Custom", "Other (positive)", bad, custom_unit="rpm")
    with pytest.raises(ValueError, match="before importing"):
        import_frame(removed, profile_frame(removed).assign(Unknown=42))
    removed["rows"] = []
    assert list(profile_frame(removed)) == [
        "Block",
        "Duration (hours)",
        "Duty fraction",
        "Temperature (°C)",
        "Voltage (V)",
    ]


def test_added_channels_feed_dual_stress_model_and_required_removal_is_explicit():
    from test_mission_workspace import run_for

    from alt import DUAL_SETTINGS, DUAL_VIEW, dual_example, fit_alt
    from mission_workspace import SETTINGS, calculate, mapped_rows, new_profile, source_from_run
    from profile_columns import add_column, remove_column

    fit = fit_alt(dual_example(), ["Weibull / Power Exponential"], stress_unit2="%RH")
    source = source_from_run(run_for(fit, DUAL_SETTINGS, DUAL_VIEW), "Weibull / Power Exponential")
    p = add_column(add_column(new_profile(), "Humidity", "RH fraction"), "Temperature", "K")
    p["rows"][0].update(Stress1=0.6, Stress2=343.15)
    mapped = mapped_rows(p, source)
    assert mapped[0]["Stress1"] == pytest.approx(70.0) and mapped[0]["Stress2"] == pytest.approx(
        60.0
    )
    result = calculate({**SETTINGS, "mission_source": source, "profile": p})
    assert result.metric == "Reliability" and "Lower CI" in result.timeline
    with pytest.raises(ValueError, match="Humidity channel"):
        calculate({**SETTINGS, "mission_source": source, "profile": remove_column(p, 0)})
