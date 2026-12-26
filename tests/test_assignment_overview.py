import asyncio
from types import SimpleNamespace

import pytest

from moodle_mcp import moodle
from moodle_mcp.server import mcp

INTRO = "<p>Write a report about <b>routing</b>.</p>"


@pytest.fixture(autouse=True)
def moodle_answer(monkeypatch):
    assignment = {"id": 50999, "name": "Lab 1", "duedate": 1_800_000_000, "cutoffdate": 0, "intro": INTRO}
    answer = {"courses": [{"id": 7, "fullname": "Networks", "assignments": [assignment]}]}
    monkeypatch.setattr(
        moodle.requests, "get", lambda *a, **kw: SimpleNamespace(status_code=200, json=lambda: answer)
    )


def call(tool, **arguments):
    return asyncio.run(mcp.call_tool(tool, arguments)).structured_content


@pytest.mark.parametrize("arguments", [{}, {"courseids": [7]}])
def test_overview_leaves_out_the_description(arguments):
    assert call("get_assignments", **arguments)["result"] == [
        {
            "id": 50999,
            "name": "Lab 1",
            "duedate": 1_800_000_000,
            "cutoffdate": 0,
            "courseid": 7,
            "coursename": "Networks",
        }
    ]


def test_description_comes_on_request():
    [row] = call("get_assignments", include_intro=True)["result"]
    assert row["intro"] == INTRO


def test_requirements_still_use_the_description():
    assert "routing" in call("extract_assignment_requirements", assignid=50999)["intro"]
