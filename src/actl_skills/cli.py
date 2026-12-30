"""`actl skills`: list, show, get, set, reset and import."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from typing import Any, TextIO

from agentctl_core import groups
from agentctl_core.agents.rails import cli_actor
from agentctl_core.kernel.errors import Conflict, Refused

from actl_skills import importer, service
from actl_skills.store import AGENT_REFUSAL
from actl_skills.values import FieldError, parse_text

_CHANGES = ("set", "reset", "import")


def _no_suggestions(kind: str) -> tuple[()]:
    """The command line prints no model suggestions, and listing a harness's models can mean
    running it."""
    return ()


def live_groups(registry: Any) -> list[dict[str, str]]:
    found = [{"id": g.id, "name": g.name} for g in registry.groups if not g.archived]
    return sorted(found, key=lambda g: g["name"].casefold())


def _groups() -> list[dict[str, str]]:
    return live_groups(groups.view())


class Command:
    @staticmethod
    def configure(parser: argparse.ArgumentParser) -> None:
        actions = parser.add_subparsers(dest="action", metavar="ACTION")
        actions.add_parser("ls", help="list the skills")
        for name, text in (("show", "fields and values"), ("get", "effective values as JSON")):
            sub = _named(actions, name, text)
            sub.add_argument("--fresh", action="store_true", help="never use a cached answer")
        sub = _named(actions, "set", "change values")
        sub.add_argument("assignments", nargs="*", metavar="FIELD=VALUE")
        sub.add_argument("--inherit", action="append", default=[], metavar="FIELD")
        sub.add_argument("--expect-rev", type=int)
        sub = _named(actions, "reset", "back to the inherited values")
        sub.add_argument("--expect-rev", type=int)
        sub = actions.add_parser("import", help="import a directory of settings files")
        sub.add_argument("directory")
        sub.add_argument("--map", action="append", default=[], metavar="OLD=GROUP")
        sub.add_argument("--overwrite", action="store_true")
        sub.add_argument("--yes", action="store_true", help="write; without it a dry run")

    @staticmethod
    def run(args: argparse.Namespace, out: TextIO) -> int:
        actor = cli_actor()
        action = args.action or "ls"
        if action in _CHANGES and actor.agent is not None:
            raise Refused("inside_agent", AGENT_REFUSAL)
        if (getattr(args, "expect_rev", None) or 0) < 0:
            raise Refused("bad_request", "--expect-rev is 0 or more")
        ctx = service.make_ctx(
            args.booted.config, actor=actor, catalogue=_no_suggestions, groups=_groups
        )
        _ACTIONS[action](ctx, args, out)
        return 0


COMMAND = Command


def _named(actions: Any, name: str, help_text: str) -> argparse.ArgumentParser:
    sub = actions.add_parser(name, help=help_text)
    sub.add_argument("name", metavar="NAME")
    sub.add_argument("--group", metavar="GROUP", help="a project group, by name or id")
    return sub


def _print_json(out: TextIO, data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False), file=out)


def _group(ctx: service.Ctx, args: argparse.Namespace) -> str | None:
    return None if args.group is None else service.resolve_group(ctx, args.group)


def _warn_stale(hub: str, fetched_at: str) -> None:
    text = f"warning: {hub} is unreachable; using its answer from {fetched_at}"
    print(text, file=sys.stderr)


def _ls(ctx: service.Ctx, args: argparse.Namespace, out: TextIO) -> None:
    found = service.listing(ctx)
    if args.json:
        _print_json(out, found)
        return
    for row in found["skills"]:
        mark = "*" if row["has_settings"] else " "
        harnesses = ",".join(row["harnesses"])
        line = f"{mark} {row['name']:<22} {harnesses:<24} {row['description'][:70]}"
        print(line.rstrip(), file=out)
    if not found["skills"]:
        print("(no skills found)", file=out)
    if "hub_error" in found:
        print(f"note: {found['hub_error']}", file=out)


def _get(ctx: service.Ctx, args: argparse.Namespace, out: TextIO) -> None:
    found, answer = service.effective(ctx, args.name, _group(ctx, args), fresh=args.fresh)
    if answer.stale:
        _warn_stale(answer.host, answer.fetched_at)
    _print_json(out, found)


def _show(ctx: service.Ctx, args: argparse.Namespace, out: TextIO) -> None:
    detail = service.detail(ctx, args.name, _group(ctx, args), fresh=args.fresh)
    if detail["stale"]:
        _warn_stale(detail["hub"], detail["fetched_at"])
    _print_detail(out, args, detail)


def _print_detail(out: TextIO, args: argparse.Namespace, detail: Mapping[str, Any]) -> None:
    if args.json:
        _print_json(out, detail)
        return
    skill = detail["skill"]
    cached = f" (cached {detail['fetched_at']})" if detail["stale"] else ""
    print(f"name: {skill['name']}", file=out)
    print(f"description: {skill['description']}", file=out)
    print(f"path: {skill['path']}", file=out)
    print(f"kept on: {detail['hub']}{cached}", file=out)
    if detail["group"]:
        name = next(g["name"] for g in detail["groups"] if g["id"] == detail["group"])
        print(f"group: {name} (other values are inherited)", file=out)
    if skill["settings_error"]:
        print(f"settings schema invalid: {skill['settings_error']}", file=out)
    elif not skill["has_settings"]:
        print("no settings", file=out)
    for field in detail["fields"]:
        fid = field["id"]
        source = detail["source"][fid]
        default = "" if source == "default" else f", default {_text(field['default'])}"
        print(f"  {fid:<14} {_text(detail['values'][fid])}  ({source}{default})", file=out)


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        return f"{value['kind']}:{value['model']}"
    return str(value)


def _assignments(found: service.schema.Schema, args: argparse.Namespace) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for item in args.assignments:
        fid, equals, text = item.partition("=")
        if not equals:
            raise Refused("bad_request", "expected FIELD=VALUE")
        field = found.field(fid)
        if field is None:
            raise Refused("bad_request", f"unknown field: {fid}")
        try:
            values[fid] = parse_text(field, text)
        except FieldError as error:
            raise Refused("bad_request", str(error), field=error.field) from None
    for fid in args.inherit:
        if fid in values:
            raise Refused("bad_request", f"{fid}: both set and inherited")
        values[fid] = None
    if not values:
        raise Refused("bad_request", "nothing to set: give FIELD=VALUE or --inherit FIELD")
    return values


def _rev(ctx: service.Ctx, args: argparse.Namespace, group: str | None) -> int:
    """The revision to expect; without --expect-rev the current one, so the last writer wins."""
    if args.expect_rev is not None:
        return args.expect_rev
    return service.revision(ctx, args.name, group)


def _set(ctx: service.Ctx, args: argparse.Namespace, out: TextIO) -> None:
    values = _assignments(service.declared(ctx, args.name), args)
    group = _group(ctx, args)
    detail = service.save(
        ctx, args.name, values, group=group, expect_rev=_rev(ctx, args, group), by="cli"
    )
    if not args.json:
        print("saved", file=out)
    _print_detail(out, args, detail)


def _reset(ctx: service.Ctx, args: argparse.Namespace, out: TextIO) -> None:
    service.declared(ctx, args.name)
    group = _group(ctx, args)
    detail = service.reset(ctx, args.name, group=group, expect_rev=_rev(ctx, args, group), by="cli")
    if args.json:
        _print_json(out, detail)
    elif group:
        print("reset: the project inherits the general settings", file=out)
    else:
        print("reset to defaults", file=out)


def _import(ctx: service.Ctx, args: argparse.Namespace, out: TextIO) -> None:
    maps = {}
    for item in args.map:
        old, equals, group = item.partition("=")
        if not equals:
            raise Refused("bad_request", "--map needs OLD=GROUP")
        maps[old] = group
    report = importer.run(args.directory, ctx, maps=maps, overwrite=args.overwrite, yes=args.yes)
    conflict = report.pop("conflict", None)
    if args.json:
        _print_json(out, report)
    else:
        verb = "would write" if report["dry_run"] else "wrote"
        for row in report["written"]:
            target = f"group {row['group']}" if row["group"] else "general"
            unchecked = "" if row["checked"] else " (unchecked: no schema here)"
            fields = ", ".join(row["fields"])
            print(f"{verb} {target} {row['skill']}: {fields}{unchecked}", file=out)
        for row in report["skipped"]:
            print(f"skip {row['path']}: {row['reason']}", file=out)
        if report["dry_run"]:
            print("dry run: nothing written; add --yes", file=out)
    if conflict is not None:
        raise Conflict(conflict, "changed elsewhere: the import stopped")


_ACTIONS = {
    "ls": _ls,
    "show": _show,
    "get": _get,
    "set": _set,
    "reset": _reset,
    "import": _import,
}
