"""Names, patterns and size limits."""

from __future__ import annotations

import re

SKILL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
FIELD_RE = re.compile(r"[a-z][a-z0-9_]{0,39}\Z")
GROUP_RE = re.compile(r"g-[A-Za-z0-9_.-]{1,64}\Z")
KIND_RE = re.compile(r"[a-z][a-z0-9_]{0,15}\Z")
MODEL_RE = re.compile(r"[A-Za-z0-9][\w.:/@\[\]-]{0,199}\Z")
BY_RE = re.compile(r"[a-z][a-z0-9:_-]{0,39}\Z")
TYPES = ("enum", "string", "number", "bool", "agent")
DEFAULT_KINDS = ("claude", "codex", "opencode")
DEFAULT_ROOTS = (
    ("claude", "~/.claude/skills"),
    ("opencode", "~/.config/opencode/skills"),
    ("codex", "~/.codex/skills"),
)
SCHEMA_FILE = "settings.schema.json"
MAX_ROOTS, MAX_SKILLS, MAX_FIELDS, MAX_OPTIONS, MAX_KINDS = 10, 500, 30, 50, 8
MAX_SCHEMA_BYTES, MAX_SKILLMD_BYTES = 32_768, 16_384
MAX_ENTRY_BYTES, MAX_STORE_BYTES = 65_536, 4 * 1024 * 1024
CACHE_MAX_AGE_S = 7 * 86_400
