import pytest
from agentctl_core.kernel.errors import Refused
from agentctl_core.model.types import ModelInfo

from actl_skills import models


def test_denied_and_default_are_left_out():
    listed = (
        ModelInfo("default", "Default"),
        ModelInfo("m-1", "One"),
        ModelInfo("m-2", "m-2"),
        ModelInfo("m-preview", "Preview"),
        ModelInfo("m-3", "", denied=True),
    )
    found = models.choices(["claude"], lambda kind: listed, lambda m: m.endswith("-preview"))
    assert found["claude"] == {
        "models": [{"id": "m-1", "label": "One (m-1)"}, {"id": "m-2", "label": "m-2"}],
        "error": None,
    }


def test_a_failing_catalogue_gives_an_error_row():
    def broken(kind):
        raise RuntimeError(kind)

    assert models.choices(["codex"], broken, lambda m: False) == {
        "codex": {"models": [], "error": "model list unavailable"}
    }


@pytest.mark.parametrize("kind", ["claude", "not_installed"])
def test_resolve_applies_alias_and_deny(booted, kind):
    booted('[models]\ndeny = ["*-PREVIEW"]\nalias = {quick = "m-2", slow = "big-preview"}\n')
    assert models.resolve(kind, "quick") == "m-2"
    assert models.resolve(kind, "other") == "other"
    with pytest.raises(Refused, match="big-preview is denied"):
        models.resolve(kind, "slow")
    assert models.denied("x-preview") and not models.denied("x")
