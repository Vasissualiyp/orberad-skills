"""The web routes: list, show, save and reset. Owner devices only; see the policies."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from agentctl_core import groups
from agentctl_core.web.http import HttpError, Request

from actl_skills import limits, service
from actl_skills.cli import live_groups

_SAVE_KEYS = {"values", "expect_rev", "group", "via"}
_RESET_KEYS = {"expect_rev", "group", "via"}


def _groups(req: Request) -> Callable[[], list[dict[str, str]]]:
    def live() -> list[dict[str, str]]:
        try:
            registry = req.app.backend.groups()
        except NotImplementedError:
            registry = groups.view()
        return live_groups(registry)

    return live


def _ctx(req: Request) -> service.Ctx:
    return service.make_ctx(
        req.app.config,
        actor=req.actor,
        catalogue=lambda kind: req.app.backend.models(kind=kind),
        groups=_groups(req),
    )


def list_skills(req: Request) -> dict[str, Any]:
    return service.listing(_ctx(req))


def show_skill(req: Request) -> dict[str, Any]:
    return service.detail(_ctx(req), req.params["name"], req.arg("group") or None)


def _bad(message: str) -> HttpError:
    return HttpError(400, "bad_request", message)


def _body(req: Request, allowed: set[str]) -> tuple[Mapping[str, Any], str | None, int]:
    body = req.json
    if not isinstance(body, Mapping):
        raise _bad("the body must be an object")
    if set(body) - allowed:
        raise _bad("unknown field")
    group = body.get("group")
    if group is not None and not isinstance(group, str):
        raise _bad("group must be a string")
    rev = body.get("expect_rev")
    if type(rev) is not int or rev < 0:
        raise _bad("expect_rev required")
    return body, group, rev


def _audited(req: Request, action: str, change: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Run a change and note it: ids and the revision only, never a value."""
    body = req.json if isinstance(req.json, Mapping) else {}
    given = body.get("values")
    fields = sorted(f for f in given if limits.FIELD_RE.match(f)) if isinstance(given, dict) else []
    group = body.get("group")
    group = group if isinstance(group, str) and limits.GROUP_RE.match(group) else None
    name = req.params["name"]
    rev, code, result = None, None, "error"
    try:
        answer = change()
        rev, result = answer["rev"], "ok"
        return answer
    except Exception as error:
        code = getattr(error, "code", "internal")
        raise
    finally:
        req.app.audit.write(
            action,
            result=result,
            actor=req.actor,
            device_name=req.device.name if req.device else None,
            address=req.client,
            target=name if limits.SKILL_RE.match(name) else None,
            args={"group": group, "fields": fields, "rev": rev},
            code=code,
        )


def save_skill(req: Request) -> dict[str, Any]:
    def change() -> dict[str, Any]:
        body, group, rev = _body(req, _SAVE_KEYS)
        return service.save(
            _ctx(req),
            req.params["name"],
            body.get("values"),
            group=group,
            expect_rev=rev,
            by="web",
        )

    return _audited(req, "skills.set", change)


def reset_skill(req: Request) -> dict[str, Any]:
    def change() -> dict[str, Any]:
        _, group, rev = _body(req, _RESET_KEYS)
        return service.reset(_ctx(req), req.params["name"], group=group, expect_rev=rev, by="web")

    return _audited(req, "skills.reset", change)
