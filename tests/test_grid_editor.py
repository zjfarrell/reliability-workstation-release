import pandas as pd
import pytest

from grid_editor import ROW_ID, original_rows


def test_sorted_filtered_view_keeps_all_observations_and_invalid_drafts():
    original = pd.DataFrame(
        {
            "System": ["001", "002", "003"],
            "Time": [1.0, 2.0, 3.0],
            "Status": ["Failure", "Failure", "End"],
        }
    )
    returned = original.copy()
    returned[ROW_ID] = [0, 1, 2]
    returned = returned.astype(object)
    returned.loc[1, "Time"] = "needs correction"
    rows = original_rows(returned.iloc[[2, 0, 1]], original)
    assert [r["System"] for r in rows] == ["001", "002", "003"]
    assert rows[1]["Time"] == "needs correction"
    with pytest.raises(ValueError, match="incomplete"):
        original_rows(returned.iloc[[0]], original)
    returned[ROW_ID] = [0, 0, 2]
    with pytest.raises(ValueError, match="incomplete"):
        original_rows(returned, original)
