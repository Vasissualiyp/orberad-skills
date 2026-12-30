import threading
import time

import pytest
from agentctl_core.kernel.errors import Ambiguous, Conflict, NotFound, Refused
from agentctl_core.kernel.types import Actor
from agentctl_core.model.types import ModelInfo

from actl_skills import models, service
from actl_skills.hub import Answer

GROUPS = [
    {"id": "g-demo-project", "name": "Demo-project"},
    {"id": "g-demo-two", "name": "demo-two"},
]
CONFIG = '[models]\ndeny = ["*-banned"]\nalias = {quick = "fake-1"}\n'


def _catalogue(kind):
    return (ModelInfo("fake-1", "Fake"), ModelInfo("hidden-1", "Hidden", denied=True))


@pytest.fixture
def ctx(booted, skills_root):
    config = booted(CONFIG, full=True).config
    actor = Actor("cli", human=True)
    return service.make_ctx(config, actor=actor, catalogue=_catalogue, groups=lambda: GROUPS)


def _save(ctx, values, group=None, rev=0):
    return service.save(ctx, "relay-build", values, group=group, expect_rev=rev, by="web")


def test_listing_order_customized_and_groups(ctx):
    first = service.listing(ctx)
    assert [r["name"] for r in first["skills"]] == [
        "relay-build",
        "broken-schema",
        "long-desc",
        "plain-notes",
    ]
    assert first["skills"][0]["has_settings"] and not first["skills"][0]["customized"]
    assert first["skills"][1]["settings_error"] == "schema: version must be 1"
    assert first["hub"] == "box1" and first["stale"] is False and "hub_error" not in first
    assert [r["exists"] for r in first["roots"]] == [True, True, True]
    _save(ctx, {"parallel": 2})
    _save(ctx, {"push": True}, group="g-demo-two")
    row = service.listing(ctx)["skills"][0]
    assert row["customized"] is True and row["groups"] == ["g-demo-two"]


def test_listing_answers_when_the_hub_is_down(ctx, monkeypatch):
    def down(*args, **kwargs):
        raise Refused("host_down", "box9 is unreachable")

    monkeypatch.setattr(ctx.hub, "read", down)
    found = service.listing(ctx)
    assert found["hub_error"] == "box9 is unreachable"
    assert found["skills"][0]["customized"] is False and found["skills"][0]["groups"] == []


def test_detail_with_and_without_a_group(ctx):
    _save(ctx, {"parallel": 2, "style": "long"})
    saved = _save(ctx, {"style": "short"}, group="g-demo-project")
    assert saved["values"]["style"] == "short" and saved["values"]["parallel"] == 2
    assert saved["defaults"]["style"] == "long"
    assert saved["source"]["style"] == "group" and saved["source"]["parallel"] == "general"
    assert saved["overrides"] == ["style"] and saved["rev"] == 1 and saved["stored"]
    assert [g["customized"] for g in saved["groups"]] == [True, False]
    fields = {f["id"]: f for f in saved["fields"]}
    assert (fields["parallel"]["default"], fields["parallel"]["schema_default"]) == (2, 3)
    assert fields["review"]["choices"]["claude"]["models"] == [
        {"id": "fake-1", "label": "Fake (fake-1)"}
    ]
    general = service.detail(ctx, "relay-build")
    assert general["overrides"] == [] and general["rev"] == 1
    assert general["source"]["push"] == "default"
    assert general["values"]["parallel"] == 2 and general["defaults"]["parallel"] == 3


def test_a_slow_harness_listing_does_not_hold_up_the_form(booted, skills_root, monkeypatch):
    """The form comes at once; the slow kind is offered without suggestions, and a second
    opening does not start that listing again while it runs."""
    release, calls = threading.Event(), []

    def catalogue(kind):
        calls.append(kind)
        if kind == "opencode":
            release.wait(30)
        return _catalogue(kind)

    monkeypatch.setattr(models, "SUGGEST_S", 0.3)
    config = booted(CONFIG, full=True).config
    slow = service.make_ctx(
        config, actor=Actor("cli", human=True), catalogue=catalogue, groups=lambda: GROUPS
    )
    try:
        for _ in range(2):
            started = time.monotonic()
            found = service.detail(slow, "relay-build")
            assert time.monotonic() - started < 3
            choices = {f["id"]: f for f in found["fields"]}["review"]["choices"]
            assert choices["opencode"] == {"models": [], "error": "model list unavailable"}
            assert choices["claude"]["models"] == [{"id": "fake-1", "label": "Fake (fake-1)"}]
        assert calls.count("opencode") == 1
    finally:
        release.set()
    models._running["opencode"].join(5)
    found = service.detail(slow, "relay-build")
    choices = {f["id"]: f for f in found["fields"]}["review"]["choices"]
    assert choices["opencode"]["error"] is None


def test_each_model_is_judged_once_per_request(booted, skills_root, monkeypatch):
    """Judging a model can mean listing a harness, which can take seconds."""
    judged = []

    def resolve(kind, model):
        judged.append((kind, model))
        if model.endswith("-banned"):
            raise Refused("denied_model", f"{model} is denied by [models] deny")
        return model

    monkeypatch.setattr(models, "resolve", resolve)
    config = booted(CONFIG, full=True).config

    def request():
        actor = Actor("cli", human=True)
        return service.make_ctx(config, actor=actor, catalogue=_catalogue, groups=lambda: GROUPS)

    small = {"kind": "fake", "model": "slow-1"}
    _save(request(), {"merge": small, "implement": small}, group="g-demo-project")
    judged.clear()
    counted = request()
    found = service.detail(counted, "relay-build", "g-demo-project")
    assert found["values"]["merge"] == small
    assert judged == [("fake", "slow-1")]
    for _ in range(2):
        with pytest.raises(Refused, match="denied"):
            _save(counted, {"review": {"kind": "claude", "model": "x-banned"}}, rev=1)
    assert judged.count(("claude", "x-banned")) == 1


def test_the_revision_of_a_layer(ctx):
    assert service.revision(ctx, "relay-build", None) == 0
    _save(ctx, {"parallel": 2})
    _save(ctx, {"parallel": 4}, rev=1)
    _save(ctx, {"push": True}, group="g-demo-project")
    assert service.revision(ctx, "relay-build", None) == 2
    assert service.revision(ctx, "relay-build", "g-demo-project") == 1
    assert service.revision(ctx, "relay-build", "g-demo-two") == 0


def test_detail_without_settings_and_unknown(ctx):
    plain = service.detail(ctx, "plain-notes")
    assert (plain["fields"], plain["values"], plain["rev"]) == ([], {}, 0)
    assert service.effective(ctx, "plain-notes")[0] == {}
    with pytest.raises(NotFound, match="unknown skill"):
        service.detail(ctx, "nope")
    with pytest.raises(NotFound):
        service.detail(ctx, "relay-build", "g-gone")
    with pytest.raises(Refused, match="settings schema invalid: schema: version must be 1"):
        service.effective(ctx, "broken-schema")


def test_effective_values(ctx):
    _save(ctx, {"review": {"kind": "claude", "model": "quick"}})
    found, answer = service.effective(ctx, "relay-build")
    assert isinstance(answer, Answer)
    assert found["review"] == {"kind": "claude", "model": "fake-1"} and found["parallel"] == 3


def test_nulls_drop_and_reset_counts_on(ctx):
    _save(ctx, {"parallel": 2, "push": True})
    after = _save(ctx, {"parallel": None}, rev=1)
    assert after["source"]["parallel"] == "default" and after["rev"] == 2
    empty = service.reset(ctx, "relay-build", group=None, expect_rev=2, by="web")
    assert empty["stored"] is False and empty["rev"] == 3
    with pytest.raises(Conflict):
        _save(ctx, {"push": True}, rev=0)


def test_a_write_drops_fields_the_schema_lost(ctx):
    ctx.hub.write(
        "relay-build",
        None,
        {"gone": 1},
        replace=False,
        expect_rev=None,
        actor=ctx.actor,
        by="cli",
    )
    assert service.detail(ctx, "relay-build")["invalid"] == ["gone"]
    assert _save(ctx, {"push": True}, rev=1)["invalid"] == []


@pytest.mark.parametrize(
    ("values", "code", "field"),
    [
        ({"nope": 1}, "bad_request", None),
        ({"parallel": 9}, "bad_request", "parallel"),
        ({"review": {"kind": "claude", "model": "x-banned"}}, "denied_model", "review"),
        ({}, "bad_request", None),
    ],
)
def test_refused_saves(ctx, values, code, field):
    with pytest.raises(Refused) as caught:
        _save(ctx, values)
    assert caught.value.code == code and caught.value.extra.get("field") == field


def test_saves_need_a_schema(ctx):
    for name, text in (("plain-notes", "declares no settings"), ("broken-schema", "invalid")):
        with pytest.raises(Refused, match=text):
            service.reset(ctx, name, group=None, expect_rev=0, by="web")


def test_resolve_group(ctx):
    assert service.resolve_group(ctx, "g-demo-two") == "g-demo-two"
    assert service.resolve_group(ctx, "demo-PROJECT") == "g-demo-project"
    assert service.resolve_group(ctx, "demo-p") == "g-demo-project"
    with pytest.raises(Ambiguous) as caught:
        service.resolve_group(ctx, "demo")
    assert len(caught.value.candidates) == 2
    with pytest.raises(NotFound):
        service.resolve_group(ctx, "zzz")


def test_roots_come_from_the_config_files(booted, tmp_path):
    other = tmp_path / "other" / "lonely"
    other.mkdir(parents=True)
    (other / "SKILL.md").write_text("---\ndescription: d\n---\n")
    text = f'[[plugins.skills.roots]]\nharness = "claude"\npath = "{other.parent}"\n'
    config = booted(text, full=True).config
    ctx = service.make_ctx(config, actor=Actor("cli"), catalogue=_catalogue, groups=list)
    assert [r["name"] for r in service.listing(ctx)["skills"]] == ["lonely"]
