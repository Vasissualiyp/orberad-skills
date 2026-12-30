"""Invented skills, and a directory of settings files in the layout `import` reads.

Run as a script: make_skills.py HOME, or make_skills.py --old DIR.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _agent(fid: str, label: str, kind: str, model: str) -> dict:
    return {
        "id": fid,
        "label": label,
        "type": "agent",
        "kinds": ["claude", "opencode", "fake"],
        "default": {"kind": kind, "model": model},
    }


RELAY_SCHEMA: dict = {
    "version": 1,
    "title": "Build pipeline",
    "fields": [
        _agent("spec", "Planner", "claude", "opus"),
        _agent("implement", "Builder", "fake", "fake-1"),
        _agent("merge", "Merger", "fake", "fake-1"),
        _agent("review", "Reviewer", "claude", "sonnet"),
        {
            "id": "parallel",
            "label": "Parallel parts",
            "type": "number",
            "min": 1,
            "max": 6,
            "integer": True,
            "default": 3,
        },
        {
            "id": "style",
            "label": "Commit style",
            "type": "enum",
            "options": ["short", {"value": "long", "label": "Long form"}],
            "default": "short",
        },
        {
            "id": "branch_prefix",
            "label": "Branch prefix",
            "type": "string",
            "max_len": 40,
            "default": "work/",
        },
        {"id": "push", "label": "Push when done", "type": "bool", "default": False},
    ],
}


def _skill(root: Path, name: str, front: str, schema: dict | None = None) -> Path:
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(f"---\n{front}\n---\n\nInstructions.\n")
    if schema is not None:
        (directory / "settings.schema.json").write_text(json.dumps(schema, indent=2))
    return directory


def build(home: Path, *, extra_roots: bool = True) -> dict[str, Path]:
    """Write the fixture skills below `home`; returns the roots by harness."""
    claude = home / ".claude" / "skills"
    relay = _skill(
        claude,
        "relay-build",
        "name: relay-build\ndescription: Builds a change in parallel parts.",
        RELAY_SCHEMA,
    )
    _skill(claude, "plain-notes", 'name: plain-notes\ndescription: "Keeps short notes."')
    _skill(
        claude,
        "broken-schema",
        "description: Has a schema nobody can read.",
        {"version": 2, "fields": []},
    )
    folded = "\n".join("  " + "word " * 12 for _ in range(10))
    _skill(claude, "long-desc", f"description: >\n{folded}")
    found = {"claude": claude}
    if not extra_roots:
        return found
    opencode = home / ".config" / "opencode" / "skills"
    opencode.mkdir(parents=True, exist_ok=True)
    if not (opencode / "relay-build").is_symlink():
        (opencode / "relay-build").symlink_to(relay, target_is_directory=True)
    codex = home / ".codex" / "skills"
    _skill(codex, ".hidden", "description: not listed")
    _skill(codex, "bad name", "description: not listed")
    return {**found, "opencode": opencode, "codex": codex}


def old_layout(dest: Path) -> Path:
    """One complete general file per skill, overrides below groups/<id>/, and some bad files."""
    dest.mkdir(parents=True, exist_ok=True)
    complete = {f["id"]: f["default"] for f in RELAY_SCHEMA["fields"]}
    complete["review"] = {"kind": "claude", "model": "haiku"}
    (dest / "relay-build.json").write_text(json.dumps(complete))
    (dest / "plain-notes.json").write_text(json.dumps({"depth": 2}))
    (dest / "broken.json").write_text("{")
    (dest / "big.json").write_text(json.dumps({"text": "x" * 70_000}))
    if not (dest / "link.json").is_symlink():
        (dest / "link.json").symlink_to("relay-build.json")
    for group, values in (("g-demo-project", {"parallel": 2}), ("g-gone", {"push": True})):
        directory = dest / "groups" / group
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "relay-build.json").write_text(json.dumps(values))
    return dest


if __name__ == "__main__":
    if sys.argv[1:2] == ["--old"]:
        old_layout(Path(sys.argv[2]))
    else:
        build(Path(sys.argv[1]))
