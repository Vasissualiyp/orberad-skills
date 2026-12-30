"""A real server, without the fixture backend: `roots` names directories, so the web can neither
change nor show it, and what settings.json holds about it is ignored."""

from __future__ import annotations

import json
import os
from pathlib import Path

from orberad.testing import plugins, web

from conftest import TREE
from fixtures import make_skills


def _names(owner) -> list[str]:
    answer = owner.get("/api/x/skills/list")
    assert answer.status == 200, answer.json()
    return sorted(row["name"] for row in answer.json()["skills"])


def test_the_web_cannot_change_roots(isolated, tmp_path: Path) -> None:
    home = Path(os.environ["HOME"])
    make_skills.build(home)
    other = tmp_path / "elsewhere" / "outside-skill"
    other.mkdir(parents=True)
    (other / "SKILL.md").write_text("---\nname: outside-skill\n---\n")
    wanted = [{"harness": "claude", "path": str(other.parent)}]

    orberad_home = plugins.home_with(TREE, Path(os.environ["ORBERAD_HOME"]))
    state = orberad_home / "state"
    state.mkdir(parents=True, exist_ok=True)
    stored = {"v": 1, "rev": 1, "items": {"skills": {"roots": wanted}}}
    (state / "settings.json").write_text(json.dumps(stored))

    with web.ServerProcess() as server:
        owner = web.pair(server.url, server.pair_link)
        before = _names(owner)
        assert "relay-build" in before
        assert "outside-skill" not in before

        shown = owner.get("/api/settings")
        assert shown.status == 200
        assert "skills" not in shown.json()["values"]
        assert str(other.parent) not in json.dumps(shown.json())

        body = {
            "owner": "skills",
            "values": {"roots": wanted},
            "expect_rev": shown.json()["rev"],
            "via": "click",
        }
        refused = owner.post("/api/settings", body)
        assert refused.status == 404, refused.json()
        assert _names(owner) == before
