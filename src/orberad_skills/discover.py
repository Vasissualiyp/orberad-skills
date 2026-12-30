"""Find the skills below the configured roots and read their front matter."""

from __future__ import annotations

import logging
import os
import stat
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from orberad_skills import limits

SKILL_FILE = "SKILL.md"
_DESCRIPTION_CAP = 400
_FRONT_LINES = 60
_FOLDED = ("", ">", "|", ">-", "|-")


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    harnesses: tuple[str, ...]
    dir: Path  # resolved
    path: str  # dir with $HOME as "~"


def roots(
    settings: Mapping[str, Any], *, log: logging.Logger | None = None
) -> tuple[tuple[str, Path], ...]:
    """(harness, directory) pairs of `[plugins.skills] roots`; the public defaults when unset."""
    given = settings.get("roots")
    if given is None:
        given = [{"harness": h, "path": p} for h, p in limits.DEFAULT_ROOTS]
    log = log or logging.getLogger("orberad.skills")
    if not isinstance(given, list):
        log.warning("roots must be an array of tables; no skills are read")
        return ()
    if len(given) > limits.MAX_ROOTS:
        log.warning("only the first %d roots are read", limits.MAX_ROOTS)
    found = []
    for entry in given[: limits.MAX_ROOTS]:
        harness = entry.get("harness") if isinstance(entry, Mapping) else None
        path = entry.get("path") if isinstance(entry, Mapping) else None
        if not (isinstance(harness, str) and limits.KIND_RE.match(harness) and _path_text(path)):
            log.warning("a root is skipped: it needs a harness name and a path")
            continue
        found.append((harness, Path(os.path.expanduser(path))))
    return tuple(found)


def _path_text(value: Any) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= 400 and "\0" not in value


def frontmatter(text: str) -> dict[str, str]:
    """`name` and `description` of the block between the leading `---` lines."""
    found = {"name": "", "description": ""}
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].rstrip() != "---":
        return found
    block = []
    for line in lines[1:_FRONT_LINES]:
        if line.rstrip() == "---":
            break
        block.append(line)
    for number, line in enumerate(block):
        key, colon, value = line.partition(":")
        if colon and key in found:
            found[key] = _value(value.strip(), block[number + 1 :])
    found["description"] = found["description"][:_DESCRIPTION_CAP]
    return found


def _value(value: str, following: list[str]) -> str:
    if value in _FOLDED:
        parts = []
        for line in following:
            if line.strip() and not line[0].isspace():
                break
            if line.strip():
                parts.append(line.strip())
        return " ".join(parts)
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def short(path: Path) -> str:
    """The path as shown to people: the home directory written as `~`."""
    home = Path(os.path.expanduser("~"))
    for base in (home, _resolved(home) or home):
        if path == base:
            return "~"
        if path.is_relative_to(base) and base != Path(base.anchor):
            return f"~/{path.relative_to(base).as_posix()}"
    return str(path)


def _resolved(path: Path) -> Path | None:
    try:
        return path.resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def read_regular(path: Path, cap: int) -> bytes | None:
    """At most `cap + 1` bytes of a regular file; None when there is no readable one."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
    except (OSError, ValueError):
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = b""
        while len(data) <= cap:
            chunk = os.read(fd, cap + 1 - len(data))
            if not chunk:
                break
            data += chunk
        return data
    except OSError:
        return None
    finally:
        os.close(fd)


def discover(roots: Sequence[tuple[str, Path]]) -> dict[str, Skill]:
    """Skills by name, in discovery order; the first root that has a name provides its files."""
    found: dict[str, Skill] = {}
    for harness, root in roots:
        for name in _names(root):
            known = found.get(name)
            if known is None and len(found) >= limits.MAX_SKILLS:
                continue
            directory = root / name
            raw = read_regular(directory / SKILL_FILE, limits.MAX_SKILLMD_BYTES)
            resolved = _resolved(directory)
            if raw is None or resolved is None:
                continue
            if known is None:
                text = raw[: limits.MAX_SKILLMD_BYTES].decode("utf-8", errors="replace")
                description = frontmatter(text)["description"]
                found[name] = Skill(name, description, (harness,), resolved, short(resolved))
            elif harness not in known.harnesses:
                found[name] = replace(known, harnesses=(*known.harnesses, harness))
    return found


def _names(root: Path) -> list[str]:
    try:
        with os.scandir(root) as entries:
            names = [entry.name for entry in entries]
    except (OSError, ValueError):
        return []
    return sorted(name for name in names if limits.SKILL_RE.match(name))
