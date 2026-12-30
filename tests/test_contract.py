import os
import subprocess
import sys
import tomllib
from pathlib import Path

from agentctl_core.hosts import node
from agentctl_core.testing import plugins

ROOT = Path(__file__).resolve().parent.parent
NODE_ONLY = """
import sys
from agentctl_core.kernel import config
from agentctl_core.kernel.paths import Paths
before = set(sys.modules)
from agentctl_core.kernel.boot import boot
from agentctl_core.kernel.corepoints import CorePoints
from actl_skills.node import contributor
booted = boot([CorePoints(), contributor], paths=Paths.from_env(), config=config.Config())
print(",".join(sorted(o.op for o in booted.points.items("core.node_ops"))))
for name in set(sys.modules) - before:
    top = name.split(".")[0]
    if top == "agentctl_core":
        parts = name.split(".")
        if len(parts) > 1 and parts[1] in ("web", "auth", "tui", "cli"):
            print("outside:", name)
    elif top != "actl_skills" and top not in sys.stdlib_module_names:
        print("outside:", name)
"""


def _report(found):
    return {e.status for e in found.report if e.owner == "skills"}


def test_the_contract_of_a_plugin():
    assert plugins.contract(ROOT) == []


def test_the_manifest_asks_for_the_core_the_page_needs():
    """The page's `/` command is scoped to the page, which core offers from interface 1.12 on;
    an older core would take the key everywhere."""
    page = (ROOT / "src" / "actl_skills" / "static" / "page.js").read_text()
    manifest = tomllib.loads((ROOT / "plugin.toml").read_text())
    lowest = next(
        part.removeprefix(">=") for part in manifest["requires"]["core"].split(",") if ">=" in part
    )
    if "scope: 'page:" in page:
        assert tuple(int(n) for n in lowest.split(".")) >= (1, 12)


def test_both_contributor_lists_boot(booted):
    for full in (False, True):
        assert _report(booted(full=full)) == {"ok"}


def test_no_setting_is_editable_on_the_web(booted):
    found = booted(full=True)
    assert [s for s in found.points.items("core.settings") if s.owner == "skills"] == []


def test_what_is_contributed(booted):
    found = booted(full=True)
    ops = {o.op for o in found.points.items("core.node_ops")}
    assert {"skills.read", "skills.write"} <= ops
    command = next(c for c in found.points.items("core.cli") if c.name == "skills")
    assert command.target == "actl_skills.cli:COMMAND" and command.inside_agent == "allow"
    routes = {
        (r.method, r.path): r.policy
        for r in found.points.items("core.routes")
        if r.path.startswith("/api/x/skills/")
    }
    assert len(routes) == 4
    for (method, _), policy in routes.items():
        assert policy.role == "owner" and policy.audit is None
        assert policy.human == (method == "POST")
    page = ROOT / "src" / "actl_skills" / "static" / "page.js"
    assets = [a for a in found.points.items("core.assets") if a.owner == "skills"]
    assert bool(assets) == page.is_file()


def test_the_node_dispatches_to_the_plugin(booted):
    booted(full=True)
    answer = node.call("box1", "skills.read", {"skills": ["relay-build"]})
    assert answer == {
        "host": "box1",
        "entries": {"relay-build": {"general": None, "groups": {}}},
    }


def test_the_node_entry_stays_light():
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    done = subprocess.run(
        [sys.executable, "-c", NODE_ONLY],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    assert done.stdout.strip() == "skills.read,skills.write"
