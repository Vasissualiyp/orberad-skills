import json
import os
import subprocess
import sys

import pytest
from orberad import groups
from orberad.agents import records
from orberad.kernel.types import Actor
from orberad.testing import plugins
from orberad.testing.web import PERSON

from conftest import TREE

CONFIG = """
[harness.claude]
models = ["claude-demo-1"]
[models]
deny = ["*-banned"]
alias = {quick = "fake-1"}
"""


@pytest.fixture
def orberad(skills_root):
    """`orberad ...` as a person outside any agent; `env` adds variables."""
    home = plugins.home_with(TREE, records.Path(os.environ["ORBERAD_HOME"]))
    (home / "config").mkdir(exist_ok=True)
    (home / "config" / "config.toml").write_text(CONFIG)

    def run(*args, env=None, code=0):
        done = subprocess.run(
            [sys.executable, "-P", "-c", PERSON, *args],
            env={**os.environ, **(env or {})},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert done.returncode == code, (args, done.returncode, done.stdout, done.stderr)
        return done

    return run


def test_ls_show_and_get(orberad):
    text = orberad("skills").stdout
    assert text.splitlines()[0].startswith("* relay-build")
    assert len(text.splitlines()) == 4 and "claude,opencode" in text
    listed = json.loads(orberad("skills", "ls", "--json").stdout)["skills"]
    assert listed[0]["name"] == "relay-build"
    shown = orberad("skills", "show", "relay-build").stdout
    assert "kept on: box1" in shown and "parallel       3  (default)" in shown
    values = json.loads(orberad("skills", "get", "relay-build").stdout)
    assert values["parallel"] == 3 and values["spec"] == {"kind": "claude", "model": "opus"}
    assert orberad("skills", "get", "plain-notes").stdout.strip() == "{}"
    assert "no settings" in orberad("skills", "show", "plain-notes").stdout
    assert "schema: version" in orberad("skills", "get", "broken-schema", code=2).stderr
    orberad("skills", "get", "nope", code=4)


def test_set_get_and_refusals(orberad):
    out = orberad(
        "skills", "set", "relay-build", "review=claude:claude-demo-1", "parallel=2"
    ).stdout
    assert (
        out.startswith("saved") and "claude:claude-demo-1  (general, default claude:sonnet)" in out
    )
    found = json.loads(orberad("skills", "get", "relay-build").stdout)
    assert found["parallel"] == 2 and found["review"]["model"] == "claude-demo-1"
    done = orberad("skills", "set", "relay-build", "review=claude:x-banned", code=3)
    assert "denied by [models] deny" in done.stderr
    assert "unknown field: nope" in orberad("skills", "set", "relay-build", "nope=1", code=2).stderr
    orberad("skills", "set", "relay-build", "parallel=9", code=2)
    orberad("skills", "set", "relay-build", code=2)
    orberad("skills", "set", "relay-build", "push=true", "--expect-rev", "0", code=5)
    orberad("skills", "set", "relay-build", "review=claude:quick")
    assert json.loads(orberad("skills", "get", "relay-build").stdout)["review"]["model"] == "fake-1"
    orberad("skills", "set", "relay-build", "--inherit", "parallel")
    assert json.loads(orberad("skills", "get", "relay-build").stdout)["parallel"] == 3
    assert "reset to defaults" in orberad("skills", "reset", "relay-build").stdout


def test_a_group_overrides_and_inherits(orberad):
    groups.apply("new", Actor("cli", human=True), None, name="demo-project")
    orberad("skills", "set", "relay-build", "parallel=2", "style=long")
    orberad("skills", "set", "relay-build", "parallel=5", "--group", "demo")
    shown = orberad("skills", "show", "relay-build", "--group", "demo-project").stdout
    assert "group: demo-project" in shown and "5  (group, default 2)" in shown
    assert "long  (general" in shown
    got = json.loads(orberad("skills", "get", "relay-build", "--group", "demo-project").stdout)
    assert (got["parallel"], got["style"]) == (5, "long")
    assert json.loads(orberad("skills", "get", "relay-build").stdout)["parallel"] == 2
    out = orberad("skills", "reset", "relay-build", "--group", "demo-project").stdout
    assert "inherits the general settings" in out
    got = json.loads(orberad("skills", "get", "relay-build", "--group", "demo-project").stdout)
    assert got["parallel"] == 2
    orberad("skills", "get", "relay-build", "--group", "zzz", code=4)


def test_an_agent_reads_and_does_not_change(orberad, tmp_path):
    inside = {"ORBERAD_AGENT": "fake-000000000000"}
    assert json.loads(orberad("skills", "get", "relay-build", env=inside).stdout)["parallel"] == 3
    orberad("skills", "ls", env=inside)
    for args in (("set", "relay-build", "push=true"), ("reset", "relay-build")):
        assert "agent may read" in orberad("skills", *args, env=inside, code=3).stderr
    orberad("skills", "import", str(tmp_path), env=inside, code=3)
