from copy import deepcopy

import pytest
from test_app import analysis_app, by_label, dataset_settings, project_page

from projects import ProjectStore


def test_conversion_preview_and_restore_keep_saved_results_and_shared_rows():
    app = analysis_app(timeout=90)
    original = deepcopy(app.session_state.project_doc)
    d, a = original["datasets"][0], original["analyses"][0]
    store = ProjectStore(app.session_state.project_path)
    run = store.get_run(a["last_run_id"])
    dataset_settings(app)
    by_label(app.radio, "Unit change").set_value("Convert values").run()
    by_label(app.selectbox, "Dataset time unit").set_value("days")
    by_label(app.button, "Preview conversion").click().run()
    assert store.load()[0]["datasets"][0]["rows"] == d["rows"]
    by_label(app.button, "Apply unit conversion").click().run()
    assert not app.exception and not app.error
    converted = deepcopy(store.load()[0]["datasets"][0])
    assert converted["rows"][0]["Time"] == pytest.approx(d["rows"][0]["Time"] / 24)
    assert store.get_run(run["id"]) == run
    project_page(app, "Reports")
    by_label(app.button, "Restore run inputs").click().run()
    assert not app.exception and not app.error
    restored = store.load()[0]
    assert restored["datasets"][0] == converted
    active = next(x for x in restored["analyses"] if x["id"] == a["id"])
    dataset = next(x for x in restored["datasets"] if x["id"] == active["dataset_id"])
    assert dataset["id"] != d["id"]
    assert dataset["rows"] == run["data"]
    assert dataset["metadata"]["unit"] == "hours"
    assert dataset["restored_from_run"] == run["id"]
    assert "unit_changes" not in dataset
