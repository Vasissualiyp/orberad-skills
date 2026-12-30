"""A real `actl web serve --fixture` with the plugin and the fixture skills, and paired pages."""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from agentctl_core.testing import browser, plugins
from agentctl_core.testing.web import PERSON

from conftest import TREE
from fixtures import make_skills

PHONE, DESKTOP = browser.PHONE, {"viewport": {"width": 1280, "height": 800}}


class App:
    def __init__(self, server) -> None:
        self.server = server
        self.watches = []

    @contextmanager
    def page(self, size=DESKTOP, theme: str = "light"):
        with browser.browser_page("chromium", size, theme) as page:
            watch = browser.watch_console(page)
            self.watches.append(watch)
            browser.paired_page(self.server, page, self._link())
            yield page, watch

    def _link(self) -> str:
        return self.server.session.post("/api/pair", {"via": "click"}).json()["link"]

    def open(self, page, query: str = "") -> None:
        page.goto(f"{self.server.url.rstrip('/')}/app/x/skills{query}")
        page.locator(".sk-row").first.wait_for()

    def actl(self, *args: str) -> str:
        done = subprocess.run(
            [sys.executable, "-P", "-c", PERSON, *args],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        return done.stdout


@pytest.fixture
def app(isolated):
    home = Path(os.environ["HOME"])
    make_skills.build(home)
    with plugins.fixture_server(TREE, home=Path(os.environ["ACTL_HOME"])) as server:
        yield App(server)
