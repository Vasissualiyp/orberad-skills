"""Import a directory of per-skill settings files: <name>.json and groups/<id>/<name>.json.

The source is only ever read, and a link in it is never followed.
"""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from orberad.kernel import redact
from orberad.kernel.errors import Conflict, NotFound, Refused

from orberad_skills import limits, schema, service
from orberad_skills.discover import discover
from orberad_skills.store import check_values
from orberad_skills.values import FieldError, check

_CAP = 64 * 1024


@dataclass(frozen=True)
class Planned:
    skill: str
    group: str | None
    values: dict[str, Any]
    source: str  # path relative to DIR
    checked: bool  # the skill's schema was found here and every kept value passed it
    rev: int = 0  # of the entry when the plan was made


@dataclass(frozen=True)
class _File:
    path: Path
    name: str  # relative to DIR
    skill: str
    old_group: str | None
    values: dict[str, Any] = field(default_factory=dict)


class _Skips(list):
    def add(self, path: str, reason: str) -> None:
        self.append({"path": path, "reason": reason})


def _entries(directory: Path) -> list[os.DirEntry]:
    try:
        with os.scandir(directory) as found:
            return sorted(found, key=lambda e: e.name)
    except OSError as error:
        raise NotFound(f"cannot read {directory}: {error.strerror}") from error


def _files(directory: Path, old_group: str | None, prefix: str, skips: _Skips) -> list[_File]:
    found = []
    for entry in _entries(directory):
        name = prefix + entry.name
        if entry.is_symlink():
            skips.add(name, "symlink")
        elif entry.name.endswith(".json") and not entry.is_dir():
            skill = entry.name.removesuffix(".json")
            if limits.SKILL_RE.match(skill):
                found.append(_File(Path(entry.path), name, skill, old_group))
            else:
                skips.add(name, "bad name")
    return found


def _group_files(directory: Path, skips: _Skips) -> list[_File]:
    groups = directory / "groups"
    if groups.is_symlink() or not groups.is_dir():
        return []  # a link is already listed by the general pass
    found = []
    for entry in _entries(groups):
        name = f"groups/{entry.name}"
        if entry.is_symlink():
            skips.add(name, "symlink")
        elif entry.is_dir():
            if limits.GROUP_RE.match(entry.name):
                found += _files(Path(entry.path), entry.name, f"{name}/", skips)
            else:
                skips.add(name, "bad group id")
    return found


def _read(path: Path) -> tuple[dict[str, Any] | None, str]:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError:
        return None, "unreadable"
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None, "not a regular file"
        raw = handle.read(_CAP + 1)
    if len(raw) > _CAP:
        return None, "too large"
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None, "not JSON"
    if not isinstance(data, dict):
        return None, "not an object"
    try:
        return check_values(data, allow_null=False), ""
    except Refused:
        return None, "bad values"


def _secret(value: Any) -> bool:
    text = value.get("model", "") if isinstance(value, dict) else value
    return isinstance(text, str) and redact.text(text) != text


def _kept(
    item: _File, found: service.Schema | None, ctx: service.Ctx, skips: _Skips
) -> dict[str, Any]:
    """The values worth writing; what is dropped is listed."""
    kept: dict[str, Any] = {}
    for fid, value in item.values.items():
        if found is None:
            if _secret(value):
                skips.add(item.name, f"{fid} dropped: looks like a secret: not stored")
            else:
                kept[fid] = value
            continue
        known = found.field(fid)
        if known is None:
            skips.add(item.name, f"{fid} dropped: unknown field")
            continue
        try:
            clean = check(known, value, resolve=ctx.resolve)
        except FieldError as error:
            skips.add(item.name, f"{fid} dropped: {error.reason}")
            continue
        # the old general files held every field; the store keeps only real choices
        if not (item.old_group is None and clean == known["default"]):
            kept[fid] = clean
    return kept


def _mapping(ctx: service.Ctx, maps: Mapping[str, str]) -> tuple[dict[str, str], set[str]]:
    mapped = {old: service.resolve_group(ctx, text) for old, text in maps.items()}
    return mapped, {g["id"] for g in ctx.groups()}


def plan(
    directory: Path, ctx: service.Ctx, *, maps: Mapping[str, str], overwrite: bool
) -> tuple[list[Planned], list[dict[str, str]]]:
    """(what would be written, what is skipped and why). Writes nothing."""
    try:
        directory = Path(directory).resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise NotFound(f"no directory {str(directory)!r}") from error
    if not directory.is_dir():
        raise NotFound(f"not a directory: {str(directory)!r}")
    skips = _Skips()
    mapped, live = _mapping(ctx, maps)
    files = []
    for item in [*_files(directory, None, "", skips), *_group_files(directory, skips)]:
        values, reason = _read(item.path)
        if values is None:
            skips.add(item.name, reason)
        else:
            files.append(_File(item.path, item.name, item.skill, item.old_group, values))
    skills = discover(ctx.roots)
    names = sorted({f.skill for f in files})
    answer = ctx.hub.read(names, actor=ctx.actor, fresh=True)
    planned: list[Planned] = []
    targets: set[tuple[str, str | None]] = set()
    for item in files:
        group = None
        if item.old_group is not None:
            group = mapped.get(item.old_group, item.old_group if item.old_group in live else None)
            if group is None:
                reason = f"no such group here (use --map {item.old_group}=NAME)"
                skips.add(item.name, reason)
                continue
        skill = skills.get(item.skill)
        found = schema.load(skill.dir)[0] if skill else None
        values = _kept(item, found, ctx, skips)
        row = answer.entries.get(item.skill) or {}
        entry = row.get("general") if group is None else row.get("groups", {}).get(group)
        if (item.skill, group) in targets:
            skips.add(item.name, "another file already writes this")
        elif entry and entry["values"] and not overwrite:
            skips.add(item.name, "exists (use --overwrite)")
        elif not values:
            skips.add(item.name, "nothing to import")
        else:
            targets.add((item.skill, group))
            rev = entry["rev"] if entry else 0
            planned.append(Planned(item.skill, group, values, item.name, found is not None, rev))
    return planned, list(skips)


def run(
    directory: Path,
    ctx: service.Ctx,
    *,
    maps: Mapping[str, str],
    overwrite: bool,
    yes: bool,
) -> dict[str, Any]:
    """The report; with `yes` the plan is written. A write made meanwhile by someone else stops
    the run, and the report then carries `conflict`, the current revision."""
    planned, skipped = plan(directory, ctx, maps=maps, overwrite=overwrite)
    written: list[dict[str, Any]] = []
    report: dict[str, Any] = {"dry_run": not yes, "written": written, "skipped": skipped}
    for item in planned:
        if yes:
            try:
                ctx.hub.write(
                    item.skill,
                    item.group,
                    item.values,
                    replace=True,
                    expect_rev=item.rev,
                    actor=ctx.actor,
                    by="cli:import",
                )
            except Conflict as error:
                report["conflict"] = error.current
                break
        written.append(
            {
                "skill": item.skill,
                "group": item.group,
                "fields": sorted(item.values),
                "checked": item.checked,
            }
        )
    return report
