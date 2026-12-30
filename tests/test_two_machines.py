"""box1 keeps the settings; the test process is box2 and reaches it through core's stand-in ssh."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from agentctl_core.testing import fakessh, plugins
from agentctl_core.testing.web import PERSON

from conftest import TREE
from fixtures import make_skills

STORE = "state/plugins/skills/values.json"


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    box1 = tmp_path / "box1"
    box2 = Path(os.environ["ACTL_HOME"])
    make_skills.build(box1)
    make_skills.build(Path(os.environ["HOME"]))
    plugins.home_with(TREE, box1 / "actl")
    plugins.home_with(TREE, box2)
    down = tmp_path / "down"
    down.write_text("")
    script = fakessh.write_script(tmp_path)
    for name, value in fakessh.environment(script, {"box1": box1}, down).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ACTL_HOST_NAME", "box2")
    node = json.dumps([sys.executable, "-P", "-m", "agentctl_core"])
    (box2 / "config").mkdir(parents=True, exist_ok=True)
    (box2 / "config" / "config.toml").write_text(
        f'[fleet]\nhub = "box1"\n[[hosts]]\nname = "box1"\nnode = {node}\n'
    )

    def run(*args, code=0):
        done = subprocess.run(
            [sys.executable, "-P", "-c", PERSON, "skills", *args],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert done.returncode == code, (args, done.returncode, done.stdout, done.stderr)
        return done

    return run, box1 / "actl", box2, down


def test_settings_are_written_and_read_on_the_hub(two):
    run, box1, box2, _ = two
    run("set", "relay-build", "parallel=2")
    stored = json.loads((box1 / STORE).read_text())
    assert stored["general"]["relay-build"]["values"] == {"parallel": 2}
    assert not (box2 / STORE).exists()
    assert json.loads(run("get", "relay-build").stdout)["parallel"] == 2
    run("set", "relay-build", "push=true", "--expect-rev", "0", code=5)


def test_an_unreachable_hub(two):
    run, _, _, down = two
    run("set", "relay-build", "parallel=2")
    run("get", "relay-build")
    down.write_text("box1\n")
    cached = run("get", "relay-build")
    assert json.loads(cached.stdout)["parallel"] == 2
    assert "warning: box1 is unreachable; using its answer from" in cached.stderr
    assert "box1 is unreachable" in run("get", "relay-build", "--fresh", code=3).stderr
    run("set", "relay-build", "parallel=4", code=3)


def test_a_hub_without_the_plugin(two):
    run, box1, _, _ = two
    (box1 / "config").mkdir(parents=True, exist_ok=True)
    (box1 / "config" / "config.toml").write_text('[plugins]\ndisabled = ["skills"]\n')
    assert "not installed on box1" in run("get", "relay-build", code=3).stderr
