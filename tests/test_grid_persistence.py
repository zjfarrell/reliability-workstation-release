"""Browser adapter contract: edits preserve every observation and failed edits save nothing."""

from copy import deepcopy
from types import SimpleNamespace

import pandas as pd
import pytest

from grid_editor import ROW_ID, original_rows, render_dataset


class GridState(dict):
    save_error = ""

    @property
    def project_doc(self):
        return self["project_doc"]


@pytest.mark.parametrize("action", ["unchanged", "edit", "incomplete", "add", "remove"])
def test_grid_actions_preserve_data_and_commit_only_complete_edits(monkeypatch, action):
    frame = pd.DataFrame({"Time": [10.0, 20.0], "Status": ["Failed", "Censored"], "Count": [1, 2]})
    dataset = {"id": "dataset", "rows": frame.to_dict("records")}
    original = {"id": "project", "datasets": [dataset]}
    state = GridState(project_doc=deepcopy(original))
    commits = []

    def commit(document, callback=False):
        commits.append((deepcopy(document), callback))

    def grid(table, **options):
        assert options["data_return_mode"] == "AS_INPUT"
        assert options["allow_unsafe_jscode"] is False
        returned = table.iloc[::-1].copy()
        if action == "edit":
            returned.loc[0, "Time"] = 123.0
        if action == "incomplete":
            returned = returned.iloc[:1]
        options["callback"](SimpleNamespace(data=returned))
        return SimpleNamespace(selected_rows=table.iloc[[1]] if action == "remove" else None)

    def buttons(_count):
        return [
            SimpleNamespace(button=lambda *_args, **_kwargs: action == "add"),
            SimpleNamespace(button=lambda *_args, **_kwargs: action == "remove"),
        ]

    monkeypatch.setattr("st_aggrid.AgGrid", grid)
    monkeypatch.setattr("data_manager_ui.commit", commit)
    monkeypatch.setattr(
        "grid_editor.st",
        SimpleNamespace(session_state=state, columns=buttons, caption=lambda _text: None),
    )
    render_dataset(dataset, frame, {"Time": "Hours"})
    assert state.project_doc == original
    if action in {"unchanged", "incomplete"}:
        assert not commits
        assert bool(state.save_error) == (action == "incomplete")
    else:
        assert len(commits) == 1
        document, callback = commits[0]
        expected = deepcopy(dataset["rows"])
        if action == "edit":
            expected[0]["Time"] = 123.0
        elif action == "add":
            expected.append({"Time": None, "Status": None, "Count": 1})
        else:
            expected.pop(1)
        assert document["datasets"][0]["rows"] == expected
        assert callback == (action == "edit")
    if action == "unchanged":
        generation = state["grid_project_dataset_generation"]
        render_dataset(dataset, frame, {})
        assert state["grid_project_dataset_generation"] == generation


def test_blank_cells_are_preserved_and_missing_columns_are_rejected():
    baseline = pd.DataFrame({"Time": [10.0, 20.0], "Status": ["Failed", "Censored"]})
    returned = baseline.astype(object)
    returned[ROW_ID] = [0, 1]
    returned["Time"] = ["  ", None]
    assert [row["Time"] for row in original_rows(returned, baseline)] == [None, None]
    with pytest.raises(ValueError, match="incomplete columns"):
        original_rows(returned.drop(columns="Status"), baseline)
