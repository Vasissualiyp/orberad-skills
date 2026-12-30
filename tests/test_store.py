import json
import stat

import pytest
from agentctl_core.kernel.clock import FakeClock
from agentctl_core.kernel.errors import Conflict, Refused
from agentctl_core.kernel.journal import Journal
from agentctl_core.kernel.store import JsonStore
from agentctl_core.kernel.types import Actor

from actl_skills import limits
from actl_skills.store import NodeOps, actor_from, actor_payload, check_values

PERSON = actor_payload(Actor("cli", human=True))


@pytest.fixture
def ops(tmp_path):
    clock = FakeClock()
    store = JsonStore(tmp_path / "state" / "values.json", clock=clock)
    return NodeOps(store, lambda: Journal(tmp_path / "journal", clock=clock), clock)


def _write(ops, values, *, group=None, replace=False, expect=None, actor=PERSON, skill="relay"):
    payload = {"skill": skill, "group": group, "values": values, "replace": replace}
    payload.update(expect_rev=expect, by="cli", actor=actor)
    return ops.write(payload)["entry"]


def _read(ops, *names):
    return ops.read({"skills": list(names), "from": "box1"})


def test_read_of_unknown_names(ops):
    assert _read(ops, "nothing") == {
        "host": "box1",
        "entries": {"nothing": {"general": None, "groups": {}}},
    }


@pytest.mark.parametrize("names", [[], ["../x"], "relay", ["a"] * 501])
def test_read_refuses_bad_names(ops, names):
    with pytest.raises(Refused):
        ops.read({"skills": names})


def test_merge_null_replace_and_revisions(ops):
    assert _write(ops, {"a": 1, "b": "x"})["rev"] == 1
    assert _write(ops, {"c": True, "a": None})["values"] == {"b": "x", "c": True}
    assert _write(ops, {"d": 2.5}, replace=True)["values"] == {"d": 2.5}
    empty = _write(ops, {}, replace=True)
    assert (empty["values"], empty["rev"]) == ({}, 4)
    assert _read(ops, "relay")["entries"]["relay"]["general"]["rev"] == 4
    assert _write(ops, {"a": 1}, group="g-demo")["rev"] == 1
    assert _read(ops, "relay")["entries"]["relay"]["groups"]["g-demo"]["values"] == {"a": 1}


def test_a_stale_revision_writes_nothing(ops):
    _write(ops, {"a": 1}, expect=0)
    with pytest.raises(Conflict) as caught:
        _write(ops, {"a": 2}, expect=0)
    assert caught.value.current == 1
    assert _read(ops, "relay")["entries"]["relay"]["general"]["values"] == {"a": 1}


@pytest.mark.parametrize(
    ("actor", "code"),
    [
        (actor_payload(Actor("cli", human=False, agent="box1/fake-000000000000")), "inside_agent"),
        (
            {"surface": "cli", "human": True, "agent": "box1/fake-000000000000", "role": "owner"},
            "inside_agent",
        ),
        (actor_payload(Actor("web", human=True, role="viewer")), "viewer"),
        (actor_payload(Actor("cli", human=False)), "human_only"),
        (None, "viewer"),
        ({"surface": "cli", "human": True, "agent": 3, "role": "owner"}, "viewer"),
    ],
)
def test_only_a_person_writes(ops, actor, code):
    with pytest.raises(Refused) as caught:
        _write(ops, {"a": 1}, actor=actor)
    assert caught.value.code == code


def test_an_agent_is_never_a_person():
    found = actor_from({"actor": {"surface": "cli", "human": True, "agent": "x", "role": "owner"}})
    assert found.human is False


@pytest.mark.parametrize(
    "over",
    [
        {"skill": "../x"},
        {"group": "demo"},
        {"by": "Bad Name"},
        {"values": {}},
        {"values": []},
        {"values": {"A": 1}},
        {"values": {"a": [1]}},
        {"values": {"a": float("inf")}},
        {"values": {"a": "x" * 2001}},
        {"values": {"a": {"kind": "claude"}}},
        {"values": {f"f{n}": 1 for n in range(31)}},
        {"values": {"a": None}, "replace": True},
        {"expect_rev": True},
        {"replace": "yes"},
    ],
)
def test_structural_refusals(ops, over):
    payload = {"skill": "relay", "values": {"a": 1}, "by": "cli", "actor": PERSON, **over}
    with pytest.raises(Refused) as caught:
        ops.write(payload)
    assert caught.value.code == "bad_request"


@pytest.mark.parametrize("replace", [False, True])
def test_a_write_from_elsewhere_never_stores_a_secret(ops, replace):
    """Another machine sends only structure; anyone may read the store afterwards."""
    with pytest.raises(Refused, match="a: looks like a secret: not stored"):
        _write(ops, {"a": "password=hunter2hunter2"}, replace=replace)
    assert _read(ops, "relay")["entries"]["relay"]["general"] is None


def test_check_values_allows_an_empty_replacement():
    assert check_values({}, allow_null=False) == {}


def test_entry_and_store_size_caps(ops, monkeypatch):
    with pytest.raises(Refused, match="too large"):
        _write(ops, {f"f{n}": "é" * 2000 for n in range(17)})
    monkeypatch.setattr(limits, "MAX_STORE_BYTES", 300)
    _write(ops, {"a": "x" * 50})
    with pytest.raises(Refused, match="too large"):
        _write(ops, {"a": "x" * 200}, skill="other")
    assert _read(ops, "other")["entries"]["other"]["general"] is None


def test_the_store_is_4_mib_at_most(ops):
    values = {f"f{n}": "x" * 2000 for n in range(30)}
    with pytest.raises(Refused, match="too large"):
        for number in range(80):
            _write(ops, values, skill=f"s{number}")


def test_file_mode_and_journal_without_values(ops, tmp_path):
    _write(ops, {"a": "private-words", "b": 1})
    path = tmp_path / "state" / "values.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    lines = "".join(p.read_text() for p in (tmp_path / "journal").glob("*.jsonl"))
    event = json.loads(lines.splitlines()[-1])
    assert event["name"] == "skills.changed" and event["origin"] == "plugin:skills"
    assert event["data"] == {"skill": "relay", "group": None, "fields": ["a", "b"], "rev": 1}
    assert "private-words" not in lines


def test_a_failing_journal_does_not_fail_the_write(tmp_path):
    def broken():
        raise OSError("full")

    ops = NodeOps(JsonStore(tmp_path / "v.json"), broken, FakeClock())
    assert _write(ops, {"a": 1})["rev"] == 1
