"""Core's test isolation, fresh process context per test, and a boot with the plugin."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from agentctl_core import builtin
from agentctl_core.agents import records
from agentctl_core.kernel import config as configuration
from agentctl_core.kernel.boot import boot
from agentctl_core.kernel.paths import Paths
from agentctl_core.testing import plugins

from actl_skills import runtime
from fixtures import make_skills

pytest_plugins = ["agentctl_core.testing.isolation"]
TREE = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def fresh_context(isolated, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(records, "_current", None)
    runtime.clear()
    yield
    runtime.clear()


@pytest.fixture(autouse=True)
def no_real_harness(isolated, actl_stubs: Path) -> None:
    """Core lists a harness's models by running it. Core's isolation puts a failing stub of each
    first on PATH, and every process a test starts inherits it: no test may reach a real one."""
    for name in ("claude", "codex", "opencode"):
        assert shutil.which(name) == str(actl_stubs / name), name


@pytest.fixture
def skills_root() -> dict[str, Path]:
    return make_skills.build(Path(os.environ["HOME"]))


@pytest.fixture
def booted():
    """Boot core with the plugin from its tree: light (as node and MCP do, the node entry only) or
    full with the fixture backend."""

    def start(config_text: str = "", *, full: bool = False):
        paths = Paths.from_env()
        paths.config_dir.mkdir(parents=True, exist_ok=True)
        paths.config_file.write_text(config_text)
        if full:
            return plugins.boot_with(TREE, home=paths.home)
        plugins.home_with(TREE, paths.home)
        config = configuration.load(paths)
        found = builtin.light_contributors(config=config, env={})
        return boot(found, paths=paths, config=config)

    return start
