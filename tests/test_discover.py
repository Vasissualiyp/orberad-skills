import logging
import os
from pathlib import Path

import pytest

from orberad_skills import discover, limits


def _make(root: Path, name: str, text: str = "---\ndescription: d\n---\n") -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(text)
    return directory


@pytest.mark.parametrize(
    ("block", "expected"),
    [
        ("name: a\ndescription: plain text", "plain text"),
        ('description: "quoted: text"', "quoted: text"),
        ("description: 'single'", "single"),
        ("description: >\n  one\n  two\nname: x", "one two"),
        ("description: |-\n  one\n\n  two", "one two"),
        ("description:\n  below", "below"),
        ("name: only", ""),
    ],
)
def test_front_matter_forms(block, expected):
    assert discover.frontmatter(f"---\n{block}\n---\nbody")["description"] == expected


def test_front_matter_missing_or_long():
    assert discover.frontmatter("# title\ndescription: no") == {"name": "", "description": ""}
    assert len(discover.frontmatter(f"---\ndescription: {'x' * 900}\n---")["description"]) == 400


def test_fixture_skills_and_harnesses_in_root_order(skills_root):
    found = discover.discover(list(skills_root.items()))
    assert sorted(found) == ["broken-schema", "long-desc", "plain-notes", "relay-build"]
    assert found["relay-build"].harnesses == ("claude", "opencode")
    assert found["relay-build"].dir == (skills_root["claude"] / "relay-build").resolve()
    assert found["relay-build"].path == "~/.claude/skills/relay-build"
    reversed_roots = list(reversed(list(skills_root.items())))
    assert discover.discover(reversed_roots)["relay-build"].harnesses == ("opencode", "claude")


def test_unusable_entries_are_skipped(tmp_path):
    root = tmp_path / "root"
    _make(root, ".dot")
    _make(root, "bad name")
    (root / "no-file").mkdir()
    (root / "a-file").write_text("x")
    (root / "fifo").mkdir()
    os.mkfifo(root / "fifo" / "SKILL.md")
    _make(root, "good")
    found = discover.discover([("claude", tmp_path / "missing"), ("claude", root)])
    assert list(found) == ["good"]


def test_a_symlinked_skill_directory_is_followed(tmp_path):
    real = _make(tmp_path / "repo", "linked")
    root = tmp_path / "root"
    root.mkdir()
    (root / "linked").symlink_to(real)
    assert discover.discover([("claude", root)])["linked"].dir == real.resolve()


def test_at_most_500_skills(tmp_path):
    for number in range(limits.MAX_SKILLS + 3):
        _make(tmp_path / "root", f"s{number:04}")
    assert len(discover.discover([("claude", tmp_path / "root")])) == limits.MAX_SKILLS


def test_roots_default_off_and_validation(tmp_path, caplog):
    home = Path(os.environ["HOME"])
    assert discover.roots({})[0] == ("claude", home / ".claude/skills")
    assert len(discover.roots({})) == 3
    assert discover.roots({"roots": []}) == ()
    given = [
        {"harness": "Bad", "path": "/a"},
        {"harness": "ok", "path": ""},
        {"harness": "ok", "path": "x" * 401},
        "text",
        {"harness": "ok", "path": "~/s"},
    ]
    with caplog.at_level(logging.WARNING):
        assert discover.roots({"roots": given}, log=logging.getLogger("t")) == (("ok", home / "s"),)
    many = [{"harness": "ok", "path": f"/r{n}"} for n in range(12)]
    assert len(discover.roots({"roots": many})) == 10


def test_short(tmp_path):
    home = Path(os.environ["HOME"])
    assert discover.short(home) == "~"
    assert discover.short(home / "a" / "b") == "~/a/b"
    assert discover.short(Path("/opt/x")) == "/opt/x"
