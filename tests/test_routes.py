import json
import os
from pathlib import Path

import pytest
from agentctl_core.testing import plugins
from agentctl_core.testing.web import pair

from conftest import TREE
from fixtures import make_skills

BASE = "/api/x/skills"
SAVE = f"{BASE}/skill/relay-build/save"
RESET = f"{BASE}/skill/relay-build/reset"


@pytest.fixture
def server():
    make_skills.build(Path(os.environ["HOME"]))
    with plugins.fixture_server(TREE, home=Path(os.environ["ACTL_HOME"])) as running:
        yield running


def _save(session, values, rev, group=None, url=SAVE, **extra):
    body = {"values": values, "expect_rev": rev, "via": "click", **extra}
    if group:
        body["group"] = group
    return session.post(url, body)


def test_list_detail_save_and_reset(server):
    session = server.session
    listed = session.get(f"{BASE}/list").json()
    assert listed["skills"][0]["name"] == "relay-build"
    detail = session.get(f"{BASE}/skill/relay-build").json()
    assert detail["rev"] == 0 and len(detail["fields"]) == 8
    assert session.get(f"{BASE}/skill/nope").status == 404
    assert session.get(f"{BASE}/skill/relay-build?group=g-none").status == 404

    saved = _save(session, {"parallel": 2, "branch_prefix": "private-words/"}, 0)
    assert saved.status == 200 and saved.json()["values"]["parallel"] == 2
    stale = _save(session, {"parallel": 4}, 0)
    assert stale.status == 409 and stale.json()["current"] == 1
    wrong = _save(session, {"parallel": 9}, 1)
    assert wrong.status == 400 and wrong.json()["field"] == "parallel"
    assert _save(session, {"parallel": 2}, 1, extra=1).status == 400
    assert session.post(SAVE, {"values": {"push": True}, "via": "click"}).status == 400
    assert (
        session.post(SAVE, {"values": {"push": True}, "expect_rev": True, "via": "click"}).status
        == 400
    )

    reset = session.post(RESET, {"expect_rev": 1, "via": "click"})
    assert reset.status == 200 and reset.json()["stored"] is False and reset.json()["rev"] == 2
    assert session.post(RESET, {"expect_rev": 2, "values": {}, "via": "click"}).status == 400


def test_group_save_on_a_fixture_group(server):
    saved = _save(server.session, {"parallel": 5}, 0, group="g-demo-project")
    assert saved.status == 200 and saved.json()["source"]["parallel"] == "group"
    listed = server.session.get(f"{BASE}/list").json()
    assert listed["skills"][0]["groups"] == ["g-demo-project"]


def test_who_may_change(server):
    session = server.session
    unmarked = session.post(SAVE, {"values": {"push": True}, "expect_rev": 0})
    assert unmarked.status == 403 and unmarked.json()["code"] == "human_only"
    made = session.post("/api/pair", {"viewer": True, "via": "click"})
    assert made.status == 200, made.body
    viewer = pair(server.url, made.json()["link"])
    assert viewer.get(f"{BASE}/list").status == 403
    assert _save(viewer, {"push": True}, 0).status == 403


def test_the_audit_file_names_fields_and_never_values(server):
    _save(server.session, {"branch_prefix": "private-words/"}, 0)
    _save(server.session, {"parallel": 9}, 1)
    auth = Path(os.environ["ACTL_HOME"]) / "state"
    lines = [
        line
        for path in auth.rglob("*audit*")
        if path.is_file()
        for line in path.read_text().splitlines()
        if "skills." in line
    ]
    assert len(lines) == 2, lines
    assert "private-words" not in "".join(lines)
    first, second = (json.loads(line) for line in lines)
    assert "branch_prefix" in json.dumps(first)
    assert "bad_request" in json.dumps(second)
