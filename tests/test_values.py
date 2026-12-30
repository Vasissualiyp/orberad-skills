import pytest
from agentctl_core.kernel.errors import Refused

from actl_skills import schema, values


def _field(**spec):
    document = {"version": 1, "fields": [{"id": "f", "label": "F", **spec}]}
    return schema.parse(document).fields[0]


BOOL = _field(type="bool", default=False)
WHOLE = _field(type="number", min=1, max=6, integer=True, default=3)
LOW = _field(type="number", min=1, default=3)
HIGH = _field(type="number", max=6, default=3)
TEXT = _field(type="string", max_len=60, default="")
ENUM = _field(type="enum", options=["a", {"value": 1, "label": "one"}], default="a")
AGENT = _field(type="agent", kinds=["claude", "fake"], default={"kind": "claude", "model": "opus"})


def _rules(kind, model):
    model = {"quick": "Big-Preview"}.get(model, model)
    if model.lower().endswith("-preview"):
        raise Refused("denied_model", f"{model} is denied by [models] deny")
    return model


def _check(field, value):
    return values.check(field, value, resolve=_rules)


@pytest.mark.parametrize(
    ("field", "value", "stored"),
    [
        (BOOL, True, True),
        (WHOLE, 3.0, 3),
        (LOW, 1.5, 1.5),
        (TEXT, "work/", "work/"),
        (ENUM, 1, 1),
        (AGENT, {"kind": "fake", "model": " m-1 "}, {"kind": "fake", "model": "m-1"}),
    ],
)
def test_valid_values(field, value, stored):
    result = _check(field, value)
    assert result == stored and type(result) is type(stored)


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        (BOOL, 1, "must be true or false"),
        (WHOLE, True, "must be a number"),
        (WHOLE, float("nan"), "must be a number"),
        (WHOLE, 2.5, "must be a whole number"),
        (WHOLE, 9, "must be between 1 and 6"),
        (LOW, 0, "must be at least 1"),
        (HIGH, 7, "must be at most 6"),
        (TEXT, 1, "must be a string"),
        (TEXT, "x" * 61, "too long"),
        (TEXT, "a\nb", "control characters"),
        (TEXT, "password=hunter2hunter2", "looks like a secret: not stored"),
        (ENUM, True, "not one of the options"),
        (ENUM, 1.0, "not one of the options"),
        (ENUM, "b", "not one of the options"),
        (AGENT, "claude:opus", "must be {kind, model}"),
        (AGENT, {"kind": "claude"}, "must be {kind, model}"),
        (AGENT, {"kind": "codex", "model": "m"}, "kind must be one of claude, fake"),
        (AGENT, {"kind": "claude", "model": "  "}, "model is required"),
        (AGENT, {"kind": "claude", "model": "a b"}, "bad model name"),
    ],
)
def test_invalid_values(field, value, reason):
    with pytest.raises(values.FieldError) as caught:
        _check(field, value)
    assert str(caught.value) == f"f: {reason}"
    assert (caught.value.field, caught.value.reason) == ("f", reason)


def test_alias_and_denial_come_from_resolve():
    value = {"kind": "claude", "model": "m-1-quick"}
    assert values.check(AGENT, value) == value
    with pytest.raises(values.DeniedError) as caught:
        _check(AGENT, {"kind": "claude", "model": "quick"})
    assert str(caught.value) == "f: Big-Preview is denied by [models] deny"


def _schema():
    fields = [
        {"id": "a", "label": "A", "type": "number", "default": 1},
        {"id": "b", "label": "B", "type": "number", "default": 2},
        {"id": "c", "label": "C", "type": "number", "default": 3},
    ]
    return schema.parse({"version": 1, "fields": fields})


def test_effective_layers_sources_and_invalid():
    general = {"a": 10, "b": 20, "gone": 1}
    group = {"b": 200, "c": "bad"}
    found = values.effective(_schema(), general, group)
    assert found.values == {"a": 10, "b": 200, "c": 3}
    assert found.source == {"a": "general", "b": "group", "c": "default"}
    assert found.inherited == {"a": 10, "b": 20, "c": 3}
    assert found.invalid == ("c", "gone")
    plain = values.effective(_schema(), general, None)
    assert plain.inherited == plain.values == {"a": 10, "b": 20, "c": 3}
    assert "group" not in plain.source.values()


@pytest.mark.parametrize(
    ("field", "text", "expected"),
    [
        (BOOL, "YES", True),
        (BOOL, "off", False),
        (WHOLE, "4", 4),
        (LOW, "1.5", 1.5),
        (ENUM, "1", 1),
        (ENUM, "zz", "zz"),
        (TEXT, "a=b", "a=b"),
        (AGENT, "fake:m:1", {"kind": "fake", "model": "m:1"}),
    ],
)
def test_parse_text(field, text, expected):
    assert values.parse_text(field, text) == expected


@pytest.mark.parametrize(("field", "text"), [(AGENT, "opus"), (BOOL, "maybe"), (WHOLE, "x")])
def test_parse_text_refuses(field, text):
    with pytest.raises(values.FieldError):
        values.parse_text(field, text)
