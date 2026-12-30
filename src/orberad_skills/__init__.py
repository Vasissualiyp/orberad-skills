"""Skills: browse the skills of your coding agents and edit their settings."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from orberad.kernel.contrib import AssetBundle, CliCommand, Policy, Route
from orberad.kernel.lazy import lazy

from orberad_skills import node, runtime
from orberad_skills.store import NodeOps

STATIC = Path(__file__).parent / "static"

_READ = Policy(role="owner")
_CHANGE = Policy(role="owner", human=True, rate="settings", audit=None)
_ROUTES = (
    ("GET", "/api/x/skills/list", "list_skills", _READ),
    ("GET", "/api/x/skills/skill/{name}", "show_skill", _READ),
    ("POST", "/api/x/skills/skill/{name}/save", "save_skill", _CHANGE),
    ("POST", "/api/x/skills/skill/{name}/reset", "reset_skill", _CHANGE),
)


class Extension:
    id = "skills"
    owner = "skills"
    requires: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()

    def register(self, api: Any) -> None:
        ops = NodeOps(api.store("values"), api.journal, api.clock)
        cache = api.store("hub-cache")
        runtime.install(runtime.Runtime(ops, cache, api.clock, api.log))
        command = CliCommand(
            "skills",
            "skills of your agents and their settings",
            "orberad_skills.cli:COMMAND",
            inside_agent="allow",
        )
        api.points.contribute("core.cli", command)
        for method, path, handler, policy in _ROUTES:
            target = lazy(f"orberad_skills.routes:{handler}")
            api.points.contribute("core.routes", Route(method, path, target, policy))
        if (STATIC / "page.js").is_file():
            bundle = AssetBundle(
                "skills", str(STATIC), entries=("page.js",), surface="app", css=("skills.css",)
            )
            api.points.contribute("core.assets", bundle)


contributor = (Extension(), node.contributor)
