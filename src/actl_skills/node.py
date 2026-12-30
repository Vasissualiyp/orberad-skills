"""The part that also runs on machines with only the node: the two node operations."""

from __future__ import annotations

from typing import Any

from agentctl_core.kernel.contrib import NodeOp

from actl_skills.store import NodeOps


class NodeExtension:
    id = "skills-node"
    owner = "skills"
    requires: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()

    def register(self, api: Any) -> None:
        ops = NodeOps(api.store("values"), api.journal, api.clock)
        api.points.contribute("core.node_ops", NodeOp("skills.read", ops.read))
        api.points.contribute("core.node_ops", NodeOp("skills.write", ops.write))


contributor = NodeExtension()
