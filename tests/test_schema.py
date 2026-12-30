import json
import os

import pytest

from fixtures import make_skills
from orberad_skills import schema


def _one(**over):
    field = {"id": "a", "label": "A", "type": "bool", "default": True, **over}
    return {"version": 1, "fields": [field]}


def test_the_fixture_schema_parses():
    found = schema.parse(make_skills.RELAY_SCHEMA)
    assert found.title == "Build pipeline"
    assert [f["id"] for f in found.fields][:2] == ["spec", "implement"]
    assert found.field("style")["options"][0] == {"value": "short", "label": "short"}
    assert found.field("parallel")["integer"] is True
    assert found.field("nothing") is None
    defaults = found.defaults()
    defaults["spec"]["model"] = "changed"
    assert found.defaults()["spec"]["model"] == "opus"


def test_missing_optional_keys_are_filled():
    agent = schema.parse(_one(type="agent", default={"kind": "codex", "model": "m"})).fields[0]
    assert agent["kinds"] == ["claude", "codex", "opencode"]
    number = schema.parse(_one(type="number", default=1)).fields[0]
    assert (number["min"], number["max"], number["integer"]) == (None, None, False)
    assert schema.parse(_one(type="string", default="")).fields[0]["max_len"] == 200


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ([], "schema: not an object"),
        ({"version": True, "fields": []}, "schema: version must be 1"),
        ({"version": 2, "fields": []}, "schema: version must be 1"),
        ({"version": 1, "title": "x" * 81}, "schema: title"),
        ({"version": 1, "fields": []}, "schema: fields"),
        ({"version": 1, "fields": [{}] * 31}, "schema: fields"),
        ({"version": 1, "fields": [1]}, "schema: a field must be an object"),
        (_one(id="A"), "schema: a field needs an id"),
        ({"version": 1, "fields": _one()["fields"] * 2}, "a: duplicate id"),
        (_one(label=""), "a: label"),
        (_one(type="list"), "a: type"),
        (_one(help="x" * 301), "a: help"),
        ({"version": 1, "fields": [{"id": "a", "label": "A", "type": "bool"}]}, "a: default is"),
        (_one(default=1), "a: default must be true or false"),
        (_one(type="enum", options=[], default="x"), "a: options"),
        (_one(type="enum", options=["x", "x"], default="x"), "a: option values must be unique"),
        (_one(type="enum", options=[{"value": True, "label": "y"}], default="x"), "a: an option"),
        (_one(type="enum", options=[3], default=3), "a: an option"),
        (_one(type="number", min=True, default=1), "a: min and max"),
        (_one(type="number", min=2, max=1, default=1), "a: min is greater"),
        (_one(type="number", integer=1, default=1), "a: integer"),
        (_one(type="string", max_len=0, default=""), "a: max_len"),
        (_one(type="agent", kinds=[], default={}), "a: kinds"),
        (_one(type="agent", kinds=["a", "a"], default={}), "a: kinds"),
    ],
)
def test_each_rule_is_refused_with_its_message(document, message):
    with pytest.raises(schema.SchemaError) as caught:
        schema.parse(document)
    assert str(caught.value).startswith(message)


def test_load(tmp_path):
    path = tmp_path / "settings.schema.json"
    assert schema.load(tmp_path) == (None, None)
    path.write_text(json.dumps(_one()))
    assert schema.load(tmp_path)[0].field("a")
    path.write_text(" " * 32_769)
    assert schema.load(tmp_path) == (None, "too large")
    path.write_text("{")
    assert schema.load(tmp_path) == (None, "not JSON")
    path.write_text("[]")
    assert schema.load(tmp_path) == (None, "schema: not an object")


def test_a_fifo_is_not_a_regular_file(tmp_path):
    os.mkfifo(tmp_path / "settings.schema.json")
    assert schema.load(tmp_path) == (None, "not a regular file")


def test_a_denied_default_still_parses():
    default = {"kind": "claude", "model": "anything-preview"}
    assert schema.parse(_one(type="agent", default=default))
