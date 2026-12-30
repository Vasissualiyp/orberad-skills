"""The settings store on the hub and the two node operations that reach it."""

from __future__ import annotations

import contextlib
import json
import math
from collections.abc import Callable, Mapping
from typing import Any

from agentctl_core.hosts.protocol import actor_from
from agentctl_core.kernel import redact
from agentctl_core.kernel.clock import Clock, iso
from agentctl_core.kernel.errors import Conflict, Refused
from agentctl_core.kernel.journal import Journal
from agentctl_core.kernel.store import JsonStore
from agentctl_core.kernel.types import Actor, Event

from actl_skills import limits

AGENT_REFUSAL = "an agent may read skill settings, not change them"


def actor_payload(actor: Actor) -> dict[str, Any]:
    return {
        "surface": actor.surface,
        "human": actor.human,
        "agent": actor.agent,
        "role": actor.role,
    }


def _bad(text: str) -> Refused:
    return Refused("bad_request", text)


def _plain(value: Any) -> bool:
    if isinstance(value, (bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, str):
        return len(value) <= 2000
    return (
        isinstance(value, dict)
        and set(value) == {"kind", "model"}
        and all(isinstance(part, str) for part in value.values())
        and limits.KIND_RE.match(value["kind"]) is not None
        and limits.MODEL_RE.match(value["model"]) is not None
    )


def check_values(values: Any, *, allow_null: bool) -> dict[str, Any]:
    """Structure only, without any schema: the hub need not have the skill. A merge
    (`allow_null`) needs at least one field; a replacement may be empty."""
    if not isinstance(values, dict):
        raise _bad("values: not an object")
    if len(values) > limits.MAX_FIELDS or (allow_null and not values):
        raise _bad(f"values: 1 to {limits.MAX_FIELDS} fields")
    for key, value in values.items():
        if not isinstance(key, str) or not limits.FIELD_RE.match(key):
            raise _bad("values: not a field id")
        if not ((value is None and allow_null) or _plain(value)):
            raise _bad(f"{key}: not a value")
    return values


def entry_of(found: Any) -> dict[str, Any] | None:
    """A stored or received entry when it is well formed, else None."""
    if (
        isinstance(found, dict)
        and isinstance(found.get("values"), dict)
        and type(found.get("rev")) is int
    ):
        return found
    return None


def row_of(general: Any, groups: Any) -> dict[str, Any]:
    """One skill of a `skills.read` answer, with malformed parts left out."""
    groups = groups if isinstance(groups, dict) else {}
    return {
        "general": entry_of(general),
        "groups": {gid: entry for gid, raw in groups.items() if (entry := entry_of(raw))},
    }


def _table(data: Mapping[str, Any], key: str) -> dict[str, Any]:
    found = data.get(key)
    return found if isinstance(found, dict) else {}


def _size(data: Any) -> int:
    return len(json.dumps(data, ensure_ascii=False).encode("utf-8", "backslashreplace"))


def _skill_name(value: Any) -> str:
    if not isinstance(value, str) or not limits.SKILL_RE.match(value):
        raise _bad("not a skill name")
    return value


class NodeOps:
    def __init__(self, store: JsonStore, journal: Callable[[], Journal], clock: Clock) -> None:
        self._store, self._journal, self._clock = store, journal, clock

    def read(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Node op "skills.read": the entries of the asked skills. Anyone may read."""
        names = payload.get("skills")
        if not isinstance(names, list) or not 1 <= len(names) <= limits.MAX_SKILLS:
            raise _bad(f"skills: 1 to {limits.MAX_SKILLS} names")
        names = [_skill_name(name) for name in names]
        data = self._store.read()
        general, groups = _table(data, "general"), _table(data, "groups")
        entries = {}
        for name in names:
            own = {gid: _table(groups, gid).get(name) for gid in groups}
            entries[name] = row_of(general.get(name), own)
        return {"host": payload.get("from") or "", "entries": entries}

    def write(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Node op "skills.write": merge into, or replace, one entry."""
        _may_write(actor_from(payload))
        skill, group, values, replace, expect_rev, by = _request(payload)
        changed: list[str] = []
        written: dict[str, Any] = {}

        def apply(data: dict) -> dict:
            general, groups = _table(data, "general"), _table(data, "groups")
            table = general if group is None else _table(groups, group)
            current = entry_of(table.get(skill)) or {"values": {}, "rev": 0}
            if expect_rev is not None and expect_rev != current["rev"]:
                raise Conflict(current["rev"])
            old = current["values"]
            new = dict(values) if replace else {**old, **values}
            new = {key: value for key, value in new.items() if value is not None}
            entry = {
                **current,
                "values": new,
                "rev": current["rev"] + 1,
                "at": iso(clock=self._clock),
                "by": by,
            }
            table[skill] = entry
            if group is not None:
                groups[group] = table
            out = {**data, "general": general, "groups": groups}
            if _size(entry) > limits.MAX_ENTRY_BYTES or _size(out) > limits.MAX_STORE_BYTES:
                raise _bad("too large")
            keys = old.keys() | new.keys()
            changed.extend(sorted(k for k in keys if old.get(k) != new.get(k)))
            written.update(entry)
            return out

        self._store.update(apply)
        self._record(skill, group, changed[: limits.MAX_FIELDS], written["rev"])
        return {"entry": written}

    def _record(self, skill: str, group: str | None, fields: list[str], rev: int) -> None:
        data = {"skill": skill, "group": group, "fields": fields, "rev": rev}
        with contextlib.suppress(Exception):  # a failing journal never fails the write
            self._journal().append(Event("skills.changed", data, origin="plugin:skills"))


def _may_write(actor: Actor) -> None:
    if actor.agent is not None:
        raise Refused("inside_agent", AGENT_REFUSAL)
    if actor.role == "viewer":
        raise Refused("viewer", "a viewer cannot change skill settings")
    if not actor.human:
        raise Refused("human_only", "skill settings are changed by a person")


def _request(payload: Mapping[str, Any]) -> tuple:
    skill = _skill_name(payload.get("skill"))
    group, by = payload.get("group"), payload.get("by")
    replace, expect_rev = payload.get("replace", False), payload.get("expect_rev")
    if group is not None and not (isinstance(group, str) and limits.GROUP_RE.match(group)):
        raise _bad("not a group id")
    if not isinstance(by, str) or not limits.BY_RE.match(by):
        raise _bad("by: not a name")
    if not isinstance(replace, bool):
        raise _bad("replace: not true or false")
    if expect_rev is not None and (type(expect_rev) is not int or expect_rev < 0):
        raise _bad("expect_rev: not a revision")
    values = check_values(payload.get("values"), allow_null=not replace)
    for key, value in values.items():
        # anyone may read the store, so it never holds what looks like a secret, whoever writes
        if isinstance(value, str) and redact.text(value) != value:
            raise _bad(f"{key}: looks like a secret: not stored")
    return skill, group, values, replace, expect_rev, by
