"""Check values against schema fields, layer them, and read them from command-line text."""

from __future__ import annotations

import copy
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from agentctl_core.kernel import redact
from agentctl_core.kernel.errors import Refused

from actl_skills import limits

if TYPE_CHECKING:
    from actl_skills.schema import Schema

_TRUE = ("true", "yes", "1", "on")
_FALSE = ("false", "no", "0", "off")

# (kind, model) -> the model an alias stands for; Refused("denied_model") when not allowed
Resolve = Callable[[str, str], str]


class FieldError(ValueError):
    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}: {reason}")
        self.field, self.reason = field, reason


class DeniedError(FieldError):
    """The model is one that `[models] deny` refuses."""


@dataclass(frozen=True)
class Resolved:
    values: dict[str, Any]
    source: dict[str, str]  # field id -> "group" | "general" | "default"
    invalid: tuple[str, ...]  # stored field ids that failed, sorted
    inherited: dict[str, Any]  # what each field would be without the group layer


def check(field: Mapping[str, Any], value: Any, *, resolve: Resolve | None = None) -> Any:
    """The value to store or use; FieldError when the field cannot take it. Without `resolve`
    no alias is applied and no model is denied."""
    fid, kind = field["id"], field["type"]
    if kind == "bool":
        if not isinstance(value, bool):
            raise FieldError(fid, "must be true or false")
        return value
    if kind == "number":
        return _number(field, value)
    if kind == "string":
        return _string(field, value)
    if kind == "enum":
        for option in field["options"]:
            if type(option["value"]) is type(value) and option["value"] == value:
                return option["value"]
        raise FieldError(fid, "not one of the options")
    return _agent(field, value, resolve)


def _number(field: Mapping[str, Any], value: Any) -> int | float:
    fid = field["id"]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FieldError(fid, "must be a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise FieldError(fid, "must be a number")
    if field["integer"]:
        if isinstance(value, float) and not value.is_integer():
            raise FieldError(fid, "must be a whole number")
        value = int(value)
    low, high = field["min"], field["max"]
    if (low is not None and value < low) or (high is not None and value > high):
        if low is None:
            raise FieldError(fid, f"must be at most {high}")
        if high is None:
            raise FieldError(fid, f"must be at least {low}")
        raise FieldError(fid, f"must be between {low} and {high}")
    return value


def _string(field: Mapping[str, Any], value: Any) -> str:
    fid = field["id"]
    if not isinstance(value, str):
        raise FieldError(fid, "must be a string")
    if len(value) > field["max_len"]:
        raise FieldError(fid, "too long")
    if any(char < " " for char in value):
        raise FieldError(fid, "control characters")
    if redact.text(value) != value:
        raise FieldError(fid, "looks like a secret: not stored")
    return value


def _agent(field: Mapping[str, Any], value: Any, resolve: Resolve | None) -> dict[str, str]:
    fid = field["id"]
    if not (
        isinstance(value, Mapping)
        and set(value) == {"kind", "model"}
        and all(isinstance(part, str) for part in value.values())
    ):
        raise FieldError(fid, "must be {kind, model}")
    kind, model = value["kind"], value["model"].strip()
    if kind not in field["kinds"]:
        raise FieldError(fid, f"kind must be one of {', '.join(field['kinds'])}")
    if not model:
        raise FieldError(fid, "model is required")
    if resolve is not None:
        try:
            model = resolve(kind, model)
        except Refused as error:
            raise DeniedError(fid, error.text) from None
    if not limits.MODEL_RE.match(model):
        raise FieldError(fid, "bad model name")
    return {"kind": kind, "model": model}


def effective(
    schema: Schema,
    general: Mapping[str, Any] | None,
    group: Mapping[str, Any] | None,
    *,
    resolve: Resolve | None = None,
) -> Resolved:
    """Group override, else general value, else schema default; stored values that fail are
    left out and named in `invalid`."""
    invalid: set[str] = set()
    known = {field["id"] for field in schema.fields}
    for layer in (general, group):
        invalid.update(fid for fid in layer or {} if fid not in known)
    values, source, inherited = {}, {}, {}
    for field in schema.fields:
        fid = field["id"]
        value, origin = copy.deepcopy(field["default"]), "default"
        for name, layer in (("general", general), ("group", group)):
            if name == "group":
                inherited[fid] = copy.deepcopy(value)
            if layer is None or fid not in layer:
                continue
            try:
                value, origin = check(field, layer[fid], resolve=resolve), name
            except FieldError:
                invalid.add(fid)
        values[fid], source[fid] = value, origin
    return Resolved(values, source, tuple(sorted(invalid)), inherited)


def parse_text(field: Mapping[str, Any], text: str) -> Any:
    """The right-hand side of a command-line `FIELD=VALUE`, typed for the field."""
    fid, kind = field["id"], field["type"]
    if kind == "agent":
        agent, colon, model = text.partition(":")
        if not colon:
            raise FieldError(fid, "expected KIND:MODEL")
        return {"kind": agent, "model": model}
    if kind == "bool":
        if text.lower() in _TRUE:
            return True
        if text.lower() in _FALSE:
            return False
        raise FieldError(fid, "must be true or false")
    if kind == "number":
        for convert in (int, float):
            try:
                return convert(text)
            except ValueError:
                continue
        raise FieldError(fid, "must be a number")
    if kind == "enum":
        for option in field["options"]:
            if str(option["value"]) == text:
                return option["value"]
    return text
