"""The rules of `[models]`, as core applies them, and the suggestions for agent fields."""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any

from agentctl_core.kernel.errors import NotFound, Refused
from agentctl_core.model.types import ModelInfo


def resolve(kind: str, model: str) -> str:
    """The model an alias stands for; Refused("denied_model") when it is not allowed."""
    from agentctl_core.agents import models, records

    try:
        return models.resolve(kind, model) or model
    except NotFound:  # a harness this machine does not have: only the globs can apply
        aliases = records.context().config.section("models.alias")
        model = aliases.get(model, model)
        if denied(model):
            raise Refused("denied_model", f"{model} is denied by [models] deny") from None
        return model


def denied(model: str) -> bool:
    from agentctl_core.agents import models

    return models.denied(model)


SUGGEST_S = 2.0  # how long an opened skill waits for model suggestions


class _Listing(threading.Thread):
    """One harness's model list, asked for in the background."""

    def __init__(self, kind: str, catalogue: Callable[[str], Sequence[ModelInfo]]) -> None:
        super().__init__(name=f"skills-models-{kind}", daemon=True)
        self.kind, self._catalogue = kind, catalogue
        self.found: tuple[ModelInfo, ...] | None = None

    def run(self) -> None:
        with contextlib.suppress(Exception):  # no list is shown as "unavailable"
            self.found = tuple(self._catalogue(self.kind))


_running: dict[str, _Listing] = {}
_running_lock = threading.Lock()


def listed(
    kinds: Sequence[str], catalogue: Callable[[str], Sequence[ModelInfo]], limit: float
) -> Callable[[str], Sequence[ModelInfo]]:
    """A catalogue that waits at most `limit` seconds in all for the given kinds, each listed once.
    A slow listing goes on in the background and is not started again while it runs; its kind
    raises TimeoutError here."""
    jobs = {}
    with _running_lock:
        for kind in dict.fromkeys(kinds):
            job = _running.get(kind)
            if job is None or not job.is_alive():
                job = _running[kind] = _Listing(kind, catalogue)
                job.start()
            jobs[kind] = job
    deadline = time.monotonic() + limit
    for job in jobs.values():
        job.join(max(0.0, deadline - time.monotonic()))

    def lookup(kind: str) -> Sequence[ModelInfo]:
        job = jobs[kind]
        if job.is_alive() or job.found is None:
            raise TimeoutError(kind)
        return job.found

    return lookup


def choices(
    kinds: Sequence[str],
    catalogue: Callable[[str], Sequence[ModelInfo]],
    is_denied: Callable[[str], bool] = denied,
) -> dict[str, dict[str, Any]]:
    """kind -> {"models": [{"id", "label"}], "error": str | None}, denied models left out."""
    found: dict[str, dict[str, Any]] = {}
    for kind in kinds:
        try:
            rows = [
                {"id": m.id, "label": f"{m.label} ({m.id})" if m.label not in ("", m.id) else m.id}
                for m in catalogue(kind)
                if m.id != "default" and not m.denied and not is_denied(m.id)
            ]
        except Exception:  # a list of suggestions is never worth a failure
            found[kind] = {"models": [], "error": "model list unavailable"}
            continue
        found[kind] = {"models": rows, "error": None}
    return found
