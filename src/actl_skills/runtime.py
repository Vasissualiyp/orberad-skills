"""What register() leaves behind for the command line and the web routes."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from agentctl_core.kernel.clock import Clock
from agentctl_core.kernel.store import JsonStore

from actl_skills.store import NodeOps


@dataclass
class Runtime:
    ops: NodeOps
    cache: JsonStore
    clock: Clock
    log: logging.Logger


_installed: list[Runtime] = []


def install(rt: Runtime) -> None:
    _installed[:] = [rt]


def current() -> Runtime:
    if not _installed:
        raise RuntimeError("the skills plugin did not boot")
    return _installed[0]


def clear() -> None:
    _installed.clear()
