import hashlib
import json
import os
import stat
from pathlib import Path

import pytest
from agentctl_core import groups
from agentctl_core.kernel.errors import Conflict, NotFound, Refused
from agentctl_core.kernel.types import Actor

from actl_skills import importer, service
from fixtures import make_skills


@pytest.fixture
def ctx(booted, skills_root):
    config = booted(full=True).config
    groups.apply("new", Actor("cli", human=True), None, name="demo-project")
    live = [{"id": "g-demo-project", "name": "demo-project"}]
    actor = Actor("cli", human=True)
    return service.make_ctx(config, actor=actor, catalogue=lambda k: (), groups=lambda: live)


@pytest.fixture
def old(tmp_path) -> Path:
    return make_skills.old_layout(tmp_path / "old")


def _snapshot(root: Path) -> dict:
    found = {}
    for path in sorted([root, *root.rglob("*")]):
        info = path.lstat()
        digest = ""
        if stat.S_ISREG(info.st_mode):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        found[str(path)] = (info.st_mode, info.st_mtime_ns, digest)
    return found


def _lock(root: Path, directory_mode: int, file_mode: int) -> None:
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink():
            path.chmod(directory_mode if path.is_dir() else file_mode)


def _run(ctx, old, *, yes=False, maps=None, overwrite=False):
    return importer.run(old, ctx, maps=maps or {}, overwrite=overwrite, yes=yes)


def _reasons(report):
    return {row["path"]: row["reason"] for row in report["skipped"]}


def test_a_dry_run_writes_nothing(ctx, old):
    report = _run(ctx, old)
    assert report["dry_run"] is True and report["written"]
    assert not (Path(os.environ["ACTL_HOME"]) / "state/plugins/skills/values.json").exists()


def test_import_of_a_read_only_tree(ctx, old):
    _lock(old, 0o500, 0o400)
    before = _snapshot(old)
    try:
        report = _run(ctx, old, yes=True)
        assert _snapshot(old) == before
    finally:
        _lock(old, 0o700, 0o600)
    rows = {(r["skill"], r["group"]): r for r in report["written"]}
    assert rows["relay-build", None]["fields"] == ["review"]
    assert rows["relay-build", "g-demo-project"]["fields"] == ["parallel"]
    assert rows["plain-notes", None]["checked"] is False
    reasons = _reasons(report)
    assert reasons["link.json"] == "symlink"
    assert reasons["big.json"] == "too large"
    assert reasons["broken.json"] == "not JSON"
    assert reasons["groups/g-gone/relay-build.json"] == (
        "no such group here (use --map g-gone=NAME)"
    )
    found, _ = service.effective(ctx, "relay-build", "g-demo-project")
    assert found["parallel"] == 2 and found["review"]["model"] == "haiku"


def test_map_exists_and_overwrite(ctx, old):
    _run(ctx, old, yes=True)
    again = _run(ctx, old, yes=True)
    assert again["written"] == []
    assert _reasons(again)["relay-build.json"] == "exists (use --overwrite)"
    mapped = _run(ctx, old, yes=True, maps={"g-gone": "demo-project"})
    assert _reasons(mapped)["groups/g-gone/relay-build.json"] == "exists (use --overwrite)"
    over = _run(ctx, old, yes=True, maps={"g-gone": "demo-project"}, overwrite=True)
    assert ("relay-build", None) in {(r["skill"], r["group"]) for r in over["written"]}
    assert _reasons(over)["groups/g-gone/relay-build.json"] == "another file already writes this"


def test_map_imports_an_unknown_group(ctx, old):
    (old / "groups/g-demo-project/relay-build.json").write_text("{}")
    report = _run(ctx, old, yes=True, maps={"g-gone": "demo"})
    assert _reasons(report)["groups/g-demo-project/relay-build.json"] == "nothing to import"
    found, _ = service.effective(ctx, "relay-build", "g-demo-project")
    assert found["push"] is True


def test_bad_values_are_dropped_and_named(ctx, tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    values = {"parallel": 9, "push": True, "gone": 1}
    (source / "relay-build.json").write_text(json.dumps(values))
    (source / "plain-notes.json").write_text(json.dumps({"key": "password=hunter2hunter2"}))
    (source / "bad name.json").write_text("{}")
    (source / "list.json").write_text("[]")
    report = _run(ctx, source)
    reasons = [(r["path"], r["reason"]) for r in report["skipped"]]
    assert ("relay-build.json", "parallel dropped: must be between 1 and 6") in reasons
    assert ("relay-build.json", "gone dropped: unknown field") in reasons
    assert ("plain-notes.json", "key dropped: looks like a secret: not stored") in reasons
    assert ("bad name.json", "bad name") in reasons and ("list.json", "not an object") in reasons
    assert [r["fields"] for r in report["written"]] == [["push"]]


def test_a_change_meanwhile_stops_the_run(ctx, old, monkeypatch):
    def write(*args, **kwargs):
        raise Conflict(3)

    monkeypatch.setattr(ctx.hub, "write", write)
    report = _run(ctx, old, yes=True)
    assert report["conflict"] == 3 and report["written"] == []


def test_refusals(ctx, old, tmp_path):
    with pytest.raises(NotFound):
        _run(ctx, tmp_path / "missing")
    with pytest.raises(NotFound):
        _run(ctx, old / "broken.json")
    with pytest.raises(NotFound):
        _run(ctx, old, maps={"g-gone": "zzz"})
    agent = service.make_ctx(
        {}, actor=Actor("cli", agent="unknown"), catalogue=lambda k: (), groups=list
    )
    with pytest.raises(Refused, match="agent may read"):
        _run(agent, old, yes=True)
