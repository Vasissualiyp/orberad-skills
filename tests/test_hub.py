import pytest
from agentctl_core.kernel.clock import FakeClock
from agentctl_core.kernel.errors import Refused
from agentctl_core.kernel.journal import Journal
from agentctl_core.kernel.store import JsonStore
from agentctl_core.kernel.types import Actor

from actl_skills.hub import Hub
from actl_skills.store import NodeOps

ME = Actor("cli", human=True)
ENTRY = {"values": {"a": 1}, "rev": 2, "at": "2030-01-01T00:00:00+00:00", "by": "cli"}


class Remote:
    def __init__(self):
        self.calls, self.error = [], None

    def __call__(self, host, op, payload, timeout):
        self.calls.append((host, op, payload, timeout))
        if self.error:
            raise Refused(self.error, "no")
        if op == "skills.write":
            return {"entry": ENTRY}
        return {"host": "", "entries": {"relay": {"general": ENTRY, "groups": {}}}}


@pytest.fixture
def made(tmp_path):
    clock, remote = FakeClock(), Remote()
    ops = NodeOps(JsonStore(tmp_path / "v.json"), lambda: Journal(tmp_path / "j"), clock)
    cache = JsonStore(tmp_path / "cache.json", clock=clock)

    def hub(name="box1", own="box2"):
        config = {"fleet": {"hub": name}}
        return Hub(config=config, ops=ops, cache=cache, clock=clock, call=remote, own=own)

    return hub, remote, clock


def test_the_hub_itself_never_calls(made):
    hub, remote, _ = made
    for local in (hub("", "box1"), hub("box2", "box2")):
        assert local.local
        local.write("relay", None, {"a": 1}, replace=False, expect_rev=None, actor=ME, by="cli")
        assert local.read(["relay"], actor=ME).entries["relay"]["general"]["values"] == {"a": 1}
    assert remote.calls == []


def test_remote_payloads(made):
    hub, remote, _ = made
    there = hub()
    assert there.read(["relay"], actor=ME).entries["relay"]["general"] == ENTRY
    entry = there.write("relay", "g-x", {"a": 1}, replace=False, expect_rev=1, actor=ME, by="web")
    assert entry == ENTRY
    (host, op, read, timeout), (_, wop, write, _) = remote.calls
    assert (host, op, wop, timeout) == ("box1", "skills.read", "skills.write", 20.0)
    assert read["skills"] == ["relay"] and read["actor"]["human"] is True
    assert write["actor"]["surface"] == "cli"
    assert (write["group"], write["expect_rev"], write["by"]) == ("g-x", 1, "web")


def test_a_hub_without_the_plugin(made):
    hub, remote, _ = made
    remote.error = "unsupported"
    with pytest.raises(Refused, match="the skills plugin is not installed on box1"):
        hub().read(["relay"], actor=ME)


def test_an_unreachable_hub(made):
    hub, remote, clock = made
    hub().read(["relay"], actor=ME)
    remote.error = "host_down"
    clock.advance(3600)
    answer = hub().read(["relay"], actor=ME)
    assert answer.stale and answer.fetched_at.startswith("20")
    assert answer.entries["relay"]["general"] == ENTRY
    for attempt in (
        lambda: hub().read(["relay"], actor=ME, fresh=True),
        lambda: hub().read(["relay", "unseen"], actor=ME),
        lambda: hub().write("relay", None, {}, replace=True, expect_rev=None, actor=ME, by="cli"),
    ):
        with pytest.raises(Refused) as caught:
            attempt()
        assert caught.value.code == "host_down"
        assert str(caught.value) == "box1 is unreachable: skill settings are kept there"
    clock.advance(8 * 86_400)
    with pytest.raises(Refused):
        hub().read(["relay"], actor=ME)


def test_the_cache_of_another_hub_is_ignored(made):
    hub, remote, _ = made
    hub().read(["relay"], actor=ME)
    remote.error = "host_down"
    with pytest.raises(Refused):
        hub("box3").read(["relay"], actor=ME)


def test_a_write_updates_the_cached_row(made):
    hub, remote, _ = made
    hub().read(["relay"], actor=ME)
    hub().write("relay", "g-x", {"a": 1}, replace=False, expect_rev=None, actor=ME, by="cli")
    remote.error = "host_down"
    assert hub().read(["relay"], actor=ME).entries["relay"]["groups"] == {"g-x": ENTRY}
