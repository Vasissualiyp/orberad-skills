"""Parse a skill's settings.schema.json."""

from __future__ import annotations

import copy
import json
import math
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from orberad_skills import limits, values
from orberad_skills.discover import read_regular


class SchemaError(ValueError):
    """Message "<field id | 'schema'>: <reason>"."""


@dataclass(frozen=True)
class Schema:
    title: str
    fields: tuple[dict[str, Any], ...]  # normalised field dicts

    def field(self, fid: str) -> dict[str, Any] | None:
        return next((f for f in self.fields if f["id"] == fid), None)

    def defaults(self) -> dict[str, Any]:
        return {f["id"]: copy.deepcopy(f["default"]) for f in self.fields}


def _fail(where: str, reason: str) -> SchemaError:
    return SchemaError(f"{where}: {reason}")


def _text(value: Any, low: int, high: int) -> bool:
    return isinstance(value, str) and low <= len(value) <= high


def _finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or math.isfinite(value)


def parse(obj: Any) -> Schema:
    """The checked and normalised schema; SchemaError says what is wrong."""
    if not isinstance(obj, Mapping):
        raise _fail("schema", "not an object")
    if type(obj.get("version")) is not int or obj["version"] != 1:
        raise _fail("schema", "version must be 1")
    title = obj.get("title", "")
    if not _text(title, 0, 80):
        raise _fail("schema", "title must be a string of at most 80 characters")
    raw = obj.get("fields")
    if not isinstance(raw, list) or not 1 <= len(raw) <= limits.MAX_FIELDS:
        raise _fail("schema", f"fields must be a list of 1 to {limits.MAX_FIELDS} objects")
    fields: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        field = _field(item)
        if field["id"] in seen:
            raise _fail(field["id"], "duplicate id")
        seen.add(field["id"])
        fields.append(field)
    return Schema(title, tuple(fields))


def _field(item: Any) -> dict[str, Any]:
    if not isinstance(item, Mapping):
        raise _fail("schema", "a field must be an object")
    fid = item.get("id")
    if not isinstance(fid, str) or not limits.FIELD_RE.match(fid):
        raise _fail("schema", "a field needs an id of lower-case letters, digits and _")
    label, kind, help_text = item.get("label"), item.get("type"), item.get("help", "")
    if not _text(label, 1, 80):
        raise _fail(fid, "label must be a string of 1 to 80 characters")
    if not isinstance(kind, str) or kind not in limits.TYPES:
        raise _fail(fid, f"type must be one of {', '.join(limits.TYPES)}")
    if not _text(help_text, 0, 300):
        raise _fail(fid, "help must be a string of at most 300 characters")
    field = {"id": fid, "label": label, "type": kind, "help": help_text}
    if kind == "enum":
        field["options"] = _options(fid, item.get("options"))
    elif kind == "number":
        field.update(_range(fid, item))
    elif kind == "string":
        max_len = item.get("max_len", 200)
        if type(max_len) is not int or not 1 <= max_len <= 2000:
            raise _fail(fid, "max_len must be an integer from 1 to 2000")
        field["max_len"] = max_len
    elif kind == "agent":
        field["kinds"] = _kinds(fid, item.get("kinds", list(limits.DEFAULT_KINDS)))
    if "default" not in item:
        raise _fail(fid, "default is required")
    try:
        field["default"] = values.check(field, item["default"])
    except values.FieldError as error:
        raise _fail(fid, f"default {error.reason}") from None
    return field


def _options(fid: str, raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= limits.MAX_OPTIONS:
        raise _fail(fid, f"options must be a list of 1 to {limits.MAX_OPTIONS} items")
    options, seen = [], set()
    for item in raw:
        if isinstance(item, str):
            value, label = item, item
        elif isinstance(item, Mapping):
            value, label = item.get("value"), item.get("label")
            if not (isinstance(value, str) or _finite(value)) or not _text(label, 0, 80):
                raise _fail(fid, "an option needs a text or number value and a short label")
        else:
            raise _fail(fid, "an option must be a string or {value, label}")
        if (type(value), value) in seen:
            raise _fail(fid, "option values must be unique")
        seen.add((type(value), value))
        options.append({"value": value, "label": label})
    return options


def _range(fid: str, item: Mapping[str, Any]) -> dict[str, Any]:
    low, high, integer = item.get("min"), item.get("max"), item.get("integer", False)
    if any(bound is not None and not _finite(bound) for bound in (low, high)):
        raise _fail(fid, "min and max must be numbers")
    if low is not None and high is not None and low > high:
        raise _fail(fid, "min is greater than max")
    if not isinstance(integer, bool):
        raise _fail(fid, "integer must be true or false")
    return {"min": low, "max": high, "integer": integer}


def _kinds(fid: str, raw: Any) -> list[str]:
    if not (
        isinstance(raw, list)
        and 1 <= len(raw) <= limits.MAX_KINDS
        and all(isinstance(k, str) and limits.KIND_RE.match(k) for k in raw)
        and len(set(raw)) == len(raw)
    ):
        raise _fail(fid, f"kinds must be 1 to {limits.MAX_KINDS} different harness names")
    return list(raw)


def load(skill_dir: Path) -> tuple[Schema | None, str | None]:
    """(None, None) without a schema file; (None, reason) for one that cannot be used."""
    path = skill_dir / limits.SCHEMA_FILE
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return None, None
    except OSError:
        return None, "unreadable"
    if not stat.S_ISREG(mode):
        return None, "not a regular file"
    raw = read_regular(path, limits.MAX_SCHEMA_BYTES)
    if raw is None:
        return None, "unreadable"
    if len(raw) > limits.MAX_SCHEMA_BYTES:
        return None, "too large"
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None, "not JSON"
    try:
        return parse(obj), None
    except SchemaError as error:
        return None, str(error)
