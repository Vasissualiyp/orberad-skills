# Settings of a skill

## The schema: `settings.schema.json`

A UTF-8 JSON object of at most 32 KiB:

```json
{
  "version": 1,
  "title": "Build pipeline",
  "fields": [
    {
      "id": "review",
      "label": "Reviewer",
      "type": "agent",
      "kinds": ["claude", "opencode"],
      "default": { "kind": "claude", "model": "opus" },
      "help": "Reads the merged work."
    },
    {
      "id": "parallel",
      "label": "Parallel parts",
      "type": "number",
      "min": 1,
      "max": 6,
      "integer": true,
      "default": 3
    },
    {
      "id": "style",
      "label": "Commit style",
      "type": "enum",
      "options": ["short", { "value": "long", "label": "Long form" }],
      "default": "short"
    },
    {
      "id": "branch_prefix",
      "label": "Branch prefix",
      "type": "string",
      "max_len": 40,
      "default": "work/"
    },
    { "id": "push", "label": "Push when done", "type": "bool", "default": false }
  ]
}
```

`version` is 1, `title` is optional (80 characters), and there are 1 to 30 fields. Every field has
an `id` (lower-case letters, digits and `_`, unique), a `label` (80 characters), a `type`, a
`default` that is valid for the field, and optionally `help` (300 characters).

| type     | extra keys                                           | value                                              |
| -------- | ---------------------------------------------------- | -------------------------------------------------- |
| `bool`   |                                                      | `true` or `false`                                  |
| `number` | `min`, `max`, `integer`                              | a finite number in range; whole with `integer`     |
| `string` | `max_len` (1-2000, default 200)                      | one line; text that looks like a secret is refused |
| `enum`   | `options` (1-50 strings or `{"value", "label"}`)     | one of the option values, same type                |
| `agent`  | `kinds` (1-8, default `claude`, `codex`, `opencode`) | `{"kind", "model"}`                                |

A schema that breaks a rule is reported with the skill, which then has no settings until fixed.

### A skill treats its settings as input

A signed-in owner can change the values on the web. A skill must treat them as input: it never
runs a string setting as a command, never puts one into a shell line, and checks one before using
it as a path.

### Reading settings from a skill

```sh
orberad skills get relay-build --group demo-project --json
```

prints one JSON object with the effective value of every field. Exit codes: 0 success, 2 a bad
schema or request, 3 refused or the store is unreachable, 4 unknown skill or group. Use this
command; do not read the store file.

## Where values live

There is one store, on the machine named by `[fleet] hub` in core's config (empty means this
machine): `plugins/skills/values.json` below the state directory, which is `$ORBERAD_HOME/state`, or
`${XDG_STATE_HOME:-~/.local/state}/orberad`. Files are mode 0600 in 0700 directories.

```json
{
  "v": 1,
  "rev": 7,
  "general": {
    "relay-build": {
      "values": { "parallel": 2 },
      "rev": 3,
      "at": "2030-01-01T12:00:00+00:00",
      "by": "web"
    }
  },
  "groups": {
    "g-demo-project": {
      "relay-build": {
        "values": { "push": true },
        "rev": 1,
        "at": "2030-01-01T12:00:00+00:00",
        "by": "cli"
      }
    }
  }
}
```

Only fields that were set are stored. The effective value of a field is the project's override,
else the general value, else the schema default. A stored value that no longer fits the schema is
ignored and reported. The format may change with the plugin's version (`v`).
