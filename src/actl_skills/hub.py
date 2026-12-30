"""Which machine holds the store; read and write there, with a read cache for when it is down."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from agentctl_core.kernel.clock import Clock, iso
from agentctl_core.kernel.config import Config, View
from agentctl_core.kernel.errors import Refused, StoreError
from agentctl_core.kernel.store import JsonStore
from agentctl_core.kernel.types import Actor

from actl_skills import limits
from actl_skills.store import NodeOps, actor_payload, entry_of, row_of

TIMEOUT_S = 20.0


@dataclass(frozen=True)
class Answer:
    entries: dict[str, dict[str, Any]]  # as skills.read
    host: str  # hub name
    stale: bool = False
    fetched_at: str = ""  # ISO, set when stale


class Hub:
    def __init__(
        self,
        *,
        config: Mapping[str, Any] | Config,
        ops: NodeOps,
        cache: JsonStore,
        clock: Clock,
        call: Callable[..., dict] | None = None,
        own: str | None = None,
    ) -> None:
        if own is None:
            from agentctl_core.hosts.inventory import hosts

            own = hosts()[0].name
        if call is None:
            from agentctl_core.hosts.node import call
        view = config if isinstance(config, View) else View(config)
        self.name: str = view.get("fleet.hub") or own
        self.local: bool = self.name == own
        self._ops, self._cache, self._clock, self._call = ops, cache, clock, call

    def read(self, skills: Sequence[str], *, actor: Actor, fresh: bool = False) -> Answer:
        names = list(skills)
        if not names:
            return Answer({}, self.name)
        payload = {"skills": names, "actor": actor_payload(actor)}
        if self.local:
            found = self._ops.read({**payload, "from": self.name})
            return Answer(found["entries"], self.name)
        try:
            found = self._remote("skills.read", payload)
        except Refused as error:
            if error.code != "host_down":
                raise
            cached = None if fresh else self._cached(names)
            if cached is None:
                raise self._down() from error
            return cached
        entries = found.get("entries")
        entries = entries if isinstance(entries, dict) else {}
        rows = {}
        for name in names:
            raw = entries.get(name)
            raw = raw if isinstance(raw, dict) else {}
            rows[name] = row_of(raw.get("general"), raw.get("groups"))
        self._remember(rows)
        return Answer(rows, self.name)

    def write(
        self,
        skill: str,
        group: str | None,
        values: Mapping[str, Any],
        *,
        replace: bool,
        expect_rev: int | None,
        actor: Actor,
        by: str,
    ) -> dict[str, Any]:
        """The new entry. Never queued and never answered from the cache."""
        payload = {
            "skill": skill,
            "group": group,
            "values": dict(values),
            "replace": replace,
            "expect_rev": expect_rev,
            "by": by,
            "actor": actor_payload(actor),
        }
        if self.local:
            return self._ops.write({**payload, "from": self.name})["entry"]
        try:
            entry = entry_of(self._remote("skills.write", payload).get("entry"))
        except Refused as error:
            if error.code == "host_down":
                raise self._down() from error
            raise
        if entry is None:
            raise Refused("host_down", f"{self.name} gave an unusable answer", host=self.name)
        self._update_cached(skill, group, entry)
        return entry

    def _remote(self, op: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._call(self.name, op, payload, TIMEOUT_S)
        except Refused as error:
            if error.code == "unsupported":
                text = f"the skills plugin is not installed on {self.name}"
                raise Refused("unsupported", text) from error
            raise

    def _down(self) -> Refused:
        text = f"{self.name} is unreachable: skill settings are kept there"
        return Refused("host_down", text, host=self.name)

    def _rows(self, data: Mapping[str, Any]) -> dict[str, Any]:
        rows = data.get("skills")
        return rows if data.get("hub") == self.name and isinstance(rows, dict) else {}

    def _cached(self, names: list[str]) -> Answer | None:
        try:
            stored = self._rows(self._cache.read())
        except StoreError:
            return None
        now, entries, ages = self._clock.now(), {}, []
        for name in names:
            row = stored.get(name)
            at = row.get("fetched_at") if isinstance(row, dict) else None
            if not isinstance(at, (int, float)) or now - at >= limits.CACHE_MAX_AGE_S:
                return None
            entries[name] = row_of(row.get("general"), row.get("groups"))
            ages.append(at)
        return Answer(entries, self.name, stale=True, fetched_at=iso(min(ages)))

    def _remember(self, rows: Mapping[str, Any]) -> None:
        now = self._clock.now()

        def change(data: dict) -> dict:
            kept = dict(self._rows(data))
            kept.update({name: {**row, "fetched_at": now} for name, row in rows.items()})
            newest = sorted(kept.items(), key=lambda item: _age(item[1]), reverse=True)
            return {**data, "hub": self.name, "skills": dict(newest[: limits.MAX_SKILLS])}

        self._save(change)

    def _update_cached(self, skill: str, group: str | None, entry: dict[str, Any]) -> None:
        """Put a written layer into a cached row; its age stays that of the older layers."""

        def change(data: dict) -> dict | None:
            rows = dict(self._rows(data))
            row = rows.get(skill)
            if not isinstance(row, dict):
                return None
            if group is None:
                rows[skill] = {**row, "general": entry}
            else:
                rows[skill] = {**row, "groups": {**(row.get("groups") or {}), group: entry}}
            return {**data, "skills": rows}

        self._save(change)

    def _save(self, change: Callable[[dict], dict | None]) -> None:
        try:
            self._cache.update(change)
        except (OSError, StoreError):
            return  # without a cache the next outage is an error, which is safe


def _age(row: Any) -> float:
    at = row.get("fetched_at") if isinstance(row, dict) else None
    return at if isinstance(at, (int, float)) else 0.0
