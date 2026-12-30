"""List, show, resolve, save and reset: what the command line and the routes do."""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentctl_core.kernel.config import Config, View
from agentctl_core.kernel.errors import Ambiguous, NotFound, Refused
from agentctl_core.kernel.types import Actor
from agentctl_core.model.types import ModelInfo

from actl_skills import limits, models, runtime, schema, values
from actl_skills.discover import Skill, discover, roots, short
from actl_skills.hub import Answer, Hub

Schema = schema.Schema


@dataclass(frozen=True)
class Ctx:
    roots: tuple[tuple[str, Path], ...]
    hub: Hub
    actor: Actor
    resolve: values.Resolve  # the rules of [models]: alias and deny
    catalogue: Callable[[str], Sequence[ModelInfo]]
    groups: Callable[[], list[dict[str, str]]]  # live groups [{"id", "name"}], sorted by name


def make_ctx(
    config: Mapping[str, Any] | Config,
    *,
    actor: Actor,
    catalogue: Callable[[str], Sequence[ModelInfo]],
    groups: Callable[[], list[dict[str, str]]],
    hub: Hub | None = None,
) -> Ctx:
    rt = runtime.current()
    view = config if isinstance(config, View) else View(config)
    if hub is None:
        hub = Hub(config=view, ops=rt.ops, cache=rt.cache, clock=rt.clock)
    return Ctx(
        # directories are named in the config files only, never in settings.json
        roots=roots(view.section("plugins.skills"), log=rt.log),
        hub=hub,
        actor=actor,
        resolve=_once(models.resolve),
        catalogue=catalogue,
        groups=groups,
    )


def _once(resolve: values.Resolve) -> values.Resolve:
    """The rules of [models], each (kind, model) judged once per request: core may list a
    harness's models to judge one, which can take seconds."""
    seen: dict[tuple[str, str], tuple[str | None, Refused | None]] = {}

    def judged(kind: str, model: str) -> str:
        if (kind, model) not in seen:
            try:
                seen[kind, model] = (resolve(kind, model), None)
            except Refused as error:
                seen[kind, model] = (None, error)
        found, error = seen[kind, model]
        if error is not None:
            raise error
        return found

    return judged


def _values(entry: Mapping[str, Any] | None) -> dict[str, Any]:
    return entry["values"] if entry else {}


@dataclass(frozen=True)
class _Layers:
    """The stored entries of one skill."""

    general: Mapping[str, Any] | None
    groups: Mapping[str, Mapping[str, Any]]

    @classmethod
    def of(cls, answer: Answer, name: str) -> _Layers:
        row = answer.entries.get(name) or {}
        return cls(row.get("general"), row.get("groups") or {})


def _resolve(ctx: Ctx, found: Schema, layers: _Layers, group: str | None) -> values.Resolved:
    general = _values(layers.general)
    override = None if group is None else _values(layers.groups.get(group))
    return values.effective(found, general, override, resolve=ctx.resolve)


def _customized(ctx: Ctx, found: Schema, layers: _Layers, group: str | None) -> bool:
    """Whether that layer holds at least one value the schema accepts."""
    wanted = "general" if group is None else "group"
    return wanted in _resolve(ctx, found, layers, group).source.values()


def _row(
    ctx: Ctx,
    skill: Skill,
    loaded: tuple[Schema | None, str | None],
    layers: _Layers | None,
    live: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    found, error = loaded
    customized, groups = False, []
    if found and layers:
        customized = _customized(ctx, found, layers, None)
        groups = [g["id"] for g in live if _customized(ctx, found, layers, g["id"])]
    return {
        "name": skill.name,
        "description": skill.description,
        "harnesses": list(skill.harnesses),
        "path": skill.path,
        "has_settings": found is not None,
        "settings_error": error,
        "customized": customized,
        "groups": groups,
    }


def listing(ctx: Ctx) -> dict[str, Any]:
    skills = discover(ctx.roots)
    loaded = {name: schema.load(skill.dir) for name, skill in skills.items()}
    answer, hub_error = None, None
    try:
        answer = ctx.hub.read([n for n, (s, _) in loaded.items() if s], actor=ctx.actor)
    except Refused as error:
        if error.code not in ("host_down", "unsupported"):
            raise
        hub_error = error.text
    live = ctx.groups() if answer else []
    rows = [
        _row(ctx, skill, loaded[name], _Layers.of(answer, name) if answer else None, live)
        for name, skill in skills.items()
    ]
    rows.sort(key=lambda r: (not r["has_settings"], r["name"].casefold()))
    out = {
        "skills": rows,
        "roots": [{"harness": h, "path": short(p), "exists": p.is_dir()} for h, p in ctx.roots],
        "hub": ctx.hub.name,
        "stale": bool(answer and answer.stale),
    }
    if answer and answer.stale:
        out["fetched_at"] = answer.fetched_at
    if hub_error:
        out["hub_error"] = hub_error
    return out


def _find(ctx: Ctx, name: str) -> Skill:
    skill = discover(ctx.roots).get(name)
    if skill is None:
        raise NotFound("unknown skill")
    return skill


def _live(ctx: Ctx, group: str | None) -> list[dict[str, str]]:
    live = ctx.groups()
    if group is not None and all(g["id"] != group for g in live):
        raise NotFound(f"no group {group!r}")
    return live


def declared(ctx: Ctx, name: str) -> Schema:
    """The schema of a skill whose settings can be changed."""
    return _required(_find(ctx, name))


def _required(skill: Skill) -> Schema:
    found, error = schema.load(skill.dir)
    if error:
        raise Refused("bad_request", f"settings schema invalid: {error}")
    if found is None:
        raise Refused("bad_request", "this skill declares no settings")
    return found


def detail(ctx: Ctx, name: str, group: str | None = None, *, fresh: bool = False) -> dict[str, Any]:
    skill = _find(ctx, name)
    live = _live(ctx, group)
    loaded = schema.load(skill.dir)
    found = loaded[0]
    answer = ctx.hub.read([name] if found else [], actor=ctx.actor, fresh=fresh)
    layers = _Layers.of(answer, name)
    row = _row(ctx, skill, loaded, layers, live)
    out = {
        "skill": row,
        "title": "",
        "fields": [],
        "values": {},
        "defaults": {},
        "source": {},
        "stored": False,
        "invalid": [],
        "rev": 0,
        "group": group,
        "overrides": [],
        "groups": [
            {"id": g["id"], "name": g["name"], "customized": g["id"] in row["groups"]} for g in live
        ],
        "hub": ctx.hub.name,
        "stale": answer.stale,
    }
    if answer.stale:
        out["fetched_at"] = answer.fetched_at
    if found is None:
        return out
    resolved = _resolve(ctx, found, layers, group)
    # what a field falls back to: the general settings in a group, the schema's default without
    inherited = resolved.inherited if group else found.defaults()
    entry = layers.general if group is None else layers.groups.get(group)
    out.update(
        title=found.title,
        fields=_fields(ctx, found, inherited),
        values=resolved.values,
        defaults=inherited,
        source=resolved.source,
        stored=bool(_values(entry)),
        invalid=list(resolved.invalid),
        rev=entry["rev"] if entry else 0,
        overrides=[fid for fid, origin in resolved.source.items() if origin == "group"],
    )
    return out


def _fields(ctx: Ctx, found: Schema, inherited: Mapping[str, Any]) -> list[dict[str, Any]]:
    # each harness is listed once, and the form never waits long for a slow one
    kinds = [kind for field in found.fields for kind in field.get("kinds", ())]
    catalogue = models.listed(kinds, ctx.catalogue, models.SUGGEST_S)
    return [_shown(catalogue, field, inherited[field["id"]]) for field in found.fields]


def _shown(
    catalogue: Callable[[str], Sequence[ModelInfo]], field: Mapping[str, Any], inherited: Any
) -> dict[str, Any]:
    shown = copy.deepcopy(dict(field))
    shown["schema_default"] = shown["default"]
    shown["default"] = copy.deepcopy(inherited)
    if field["type"] == "agent":
        shown["choices"] = models.choices(field["kinds"], catalogue)
    return shown


def effective(
    ctx: Ctx, name: str, group: str | None = None, *, fresh: bool = False
) -> tuple[dict[str, Any], Answer]:
    """The values a skill's own scripts get; {} for a skill without settings."""
    skill = _find(ctx, name)
    _live(ctx, group)
    found, error = schema.load(skill.dir)
    if error:
        raise Refused("bad_request", f"settings schema invalid: {error}")
    if found is None:
        return {}, Answer({}, ctx.hub.name)
    answer = ctx.hub.read([name], actor=ctx.actor, fresh=fresh)
    return _resolve(ctx, found, _Layers.of(answer, name), group).values, answer


def _checked(ctx: Ctx, found: Schema, given: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(given, Mapping) or not 1 <= len(given) <= limits.MAX_FIELDS:
        raise Refused("bad_request", f"values: 1 to {limits.MAX_FIELDS} fields")
    out = {}
    for fid, value in given.items():
        field = found.field(fid)
        if field is None:
            raise Refused("bad_request", f"unknown field: {fid}")
        if value is None:
            out[fid] = None
            continue
        try:
            out[fid] = values.check(field, value, resolve=ctx.resolve)
        except values.DeniedError as error:
            raise Refused("denied_model", str(error), field=error.field) from None
        except values.FieldError as error:
            raise Refused("bad_request", str(error), field=error.field) from None
    return out


def revision(ctx: Ctx, name: str, group: str | None) -> int:
    """The current revision of one layer of a skill, asked of the hub; 0 when it has none."""
    layers = _Layers.of(ctx.hub.read([name], actor=ctx.actor, fresh=True), name)
    entry = layers.general if group is None else layers.groups.get(group)
    return entry["rev"] if entry else 0


def save(
    ctx: Ctx,
    name: str,
    values: Mapping[str, Any],
    *,
    group: str | None,
    expect_rev: int,
    by: str,
) -> dict[str, Any]:
    found = declared(ctx, name)
    _live(ctx, group)
    changes = _checked(ctx, found, values)
    layers = _Layers.of(ctx.hub.read([name], actor=ctx.actor, fresh=True), name)
    entry = layers.general if group is None else layers.groups.get(group)
    for fid in _values(entry):  # fields the schema no longer has go with the next write
        if found.field(fid) is None and len(changes) < limits.MAX_FIELDS:
            changes[fid] = None
    ctx.hub.write(
        name,
        group,
        changes,
        replace=False,
        expect_rev=expect_rev,
        actor=ctx.actor,
        by=by,
    )
    return detail(ctx, name, group)


def reset(ctx: Ctx, name: str, *, group: str | None, expect_rev: int, by: str) -> dict[str, Any]:
    declared(ctx, name)
    _live(ctx, group)
    ctx.hub.write(name, group, {}, replace=True, expect_rev=expect_rev, actor=ctx.actor, by=by)
    return detail(ctx, name, group)


def resolve_group(ctx: Ctx, text: str) -> str:
    """A live group by id, exact name or unique prefix of either, whatever the case."""
    live = ctx.groups()
    wanted = text.casefold()
    for group in live:
        if group["id"] == text:
            return group["id"]
    matches = [g for g in live if g["name"].casefold() == wanted]
    if not matches and wanted:
        matches = [
            g
            for g in live
            if g["id"].casefold().startswith(wanted) or g["name"].casefold().startswith(wanted)
        ]
    if not matches:
        raise NotFound(f"no group {text!r}")
    if len(matches) > 1:
        candidates = tuple(f"{g['name']} ({g['id']})" for g in matches)
        raise Ambiguous(f"several groups match {text!r}: {', '.join(candidates)}", candidates)
    return matches[0]["id"]
