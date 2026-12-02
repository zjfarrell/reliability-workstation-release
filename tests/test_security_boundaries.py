"""Hostile labels and imported archives remain data."""

import io
import sqlite3
import zipfile

import pytest
from defusedxml import ElementTree
from hypothesis import given
from hypothesis import strategies as st

from projects import import_project_archive, project_root
from system_canvas import svg


@given(st.binary(min_size=0, max_size=500))
def test_random_database_bytes_fail_without_leaving_an_import(data):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("project.sqlite3", data)
    before = set(project_root().glob("*"))
    with pytest.raises((sqlite3.DatabaseError, ValueError)):
        import_project_archive(buffer.getvalue())
    assert set(project_root().glob("*")) == before


def test_svg_labels_cannot_create_elements_or_event_handlers():
    hostile = '"><script>alert(1)</script><svg onload="alert(1)">'
    result = svg({"id": hostile, "name": hostile, "kind": "part", "source": None})
    root = ElementTree.fromstring(result)
    assert not any(node.tag.endswith("script") for node in root.iter())
    assert not any(key.startswith("on") for node in root.iter() for key in node.attrib)
    group = root.find("{http://www.w3.org/2000/svg}g")
    assert group is not None
    assert group.attrib["data-node"] == hostile
