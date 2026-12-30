# orberad-skills

<img src="docs/orberad.svg" align="right" width="72" alt="The logo of Orberad">

Browse the skills of your coding agents and change their settings. A plugin of
[Orberad](https://github.com/Vasissualiyp/orberad).

![The Skills page: one skill open with a form for its settings](docs/screenshots/desktop.png)

## What it does

A skill is a directory with a `SKILL.md`. A skill that has settings also ships a `settings.schema.json`
beside it. This plugin lists the skills on a machine, keeps one set of values for all your machines, lets each
project group override single fields, and gives a skill's own scripts the effective values as JSON.

![The same form on a phone](docs/screenshots/phone.png)

## What you need

- Orberad, interface 1.12 or newer (below 2). No other plugin, program, service or Python package.
- Skills that declare settings, if you want forms. Without a schema a skill is only listed.

## Install

1. Install [Orberad](https://github.com/Vasissualiyp/orberad) and check it with `orberad doctor`.
2. Add the plugin. It shows what it declares and asks before it installs:

   ```
   orberad plugin add https://github.com/Vasissualiyp/orberad-skills
   ```

3. If the web server runs, `orberad web restart`.
4. See that it works: `orberad skills` lists your skills, and the web has a _Skills_ page.

**From a checkout** instead of step 2:

```toml
[plugins]
paths = ["~/src/orberad-skills"]
```

**Update, switch off, remove** (restart the web server after each):

```
orberad plugin update skills
orberad plugin disable skills     # back on: orberad plugin enable skills
orberad plugin remove skills      # --purge also deletes its state and settings
```

On several machines, set `[fleet] hub` in core's config and install the plugin on the hub and on every machine
that reads or changes settings.

## Use it

### The web page

_Skills_ in the menu (owner devices only) lists the skills and opens one in place: a form for its
settings, a project picker, where each value comes from, save and reset. `/` focuses the filter
(shown from nine skills on), Ctrl or Cmd with Enter saves, Escape closes an unchanged skill.
Model suggestions come from the harnesses; one that takes longer than 2 seconds to list its
models is left without suggestions for that opening, and any model name can still be typed.

### Command line

| command                                                                                 | does                                             |
| --------------------------------------------------------------------------------------- | ------------------------------------------------ |
| `orberad skills [ls]`                                                                   | list the skills                                  |
| `orberad skills show NAME [--group G] [--fresh]`                                        | fields, values and where each comes from         |
| `orberad skills get NAME [--group G] [--fresh]`                                         | effective values as JSON                         |
| `orberad skills set NAME FIELD=VALUE... [--inherit FIELD] [--group G] [--expect-rev N]` | change values; an agent field is `KIND:MODEL`    |
| `orberad skills reset NAME [--group G] [--expect-rev N]`                                | back to the inherited values                     |
| `orberad skills import DIR [--map OLD=GROUP] [--overwrite] [--yes]`                     | import settings files; a dry run without `--yes` |

### Reading settings from a skill

```sh
orberad skills get relay-build --group demo-project --json
```

prints one JSON object with the effective value of every field. Exit codes: 0 success, 2 a bad schema or
request, 3 refused or the store is unreachable, 4 unknown skill or group. Use this command; do not read the
store file.

A signed-in owner can change the values on the web. A skill must treat them as input: it never runs a string
setting as a command, never puts one into a shell line, and checks one before using it as a path.

The schema file and where the values are kept: [docs/schema.md](docs/schema.md).

## Where skills are found

By default:

| harness    | directory                   |
| ---------- | --------------------------- |
| `claude`   | `~/.claude/skills`          |
| `opencode` | `~/.config/opencode/skills` |
| `codex`    | `~/.codex/skills`           |

Change the list with the `roots` setting (at most 10 entries; `roots = []` turns discovery off):

```toml
[[plugins.skills.roots]]
harness = "claude"
path = "~/src/my-skills"
```

It names directories, so it is read from the config files only: the web page cannot change it, and
an entry in the web's `settings.json` is ignored.

Each direct child of a root that holds a `SKILL.md` is a skill. Its directory name is its name
(letters, digits, `_` and `-`, at most 64 characters) and may be a symbolic link. The description
comes from the front matter of `SKILL.md`. A name found under several roots is one skill, and the
first root provides its files. At most 500 skills are read.

## Settings

| Name                            | Default                     | Meaning                                      |
| ------------------------------- | --------------------------- | -------------------------------------------- |
| `[plugins.skills] roots`        | the three directories above | where skills are searched; config files only |
| `[fleet] hub` (core)            | empty (this machine)        | the machine that keeps the values            |
| `[models] deny`, `alias` (core) | none                        | models that cannot be used, and short names  |

## Many machines

The hub needs this plugin too. Other machines read and write through core's node protocol, over
its own SSH transport. They check what they receive against their own copy of the schema. When the
hub cannot be reached, `get` and `show` use the last answer for up to 7 days and warn about it;
`get --fresh` refuses it. Writes then fail; nothing is queued.

## Denied models

Core's `[models] deny` applies: a matching model cannot be saved, and a stored one is ignored.

```toml
[models]
deny = ["*-preview"]
```

`[models] alias` is applied too. A model that no list knows is accepted.

## Privacy and security

- Agents may read skill settings and may not change them, on this machine or through the hub.
  These settings choose the models other agents get. This is a rule of the plugin's commands,
  routes and node operations: an agent that runs as your own user can still edit the store file
  directly, as it can edit any of your files.
- The web page and its routes are for owner devices only.
- Values are not secrets: strings that look like one are refused. Journal and audit lines name
  fields, never values.
- The plugin opens no network connection itself. It reads the skill directories and writes only
  its own state.

## Limits and what is not verified

- Tested with made-up skills. The hub was tried only with a stand-in for a second machine.
- The pictures are from a browser at desktop and phone size, over made-up data; no real phone was used.

## For other plugins

Nothing is offered. The node operations `skills.read` and `skills.write` are internal.

## Development

Python 3.11 or newer and a checkout of orberad. The plugin itself is not installed: the tests
load it from this directory.

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e "../orberad[dev]"   # pytest, Playwright, ruff
playwright install chromium                    # for the browser tests

python -m pytest -q                            # ORBERAD_SHOTS=DIR keeps the pictures
node --test tests/js/*.test.mjs
```

## Licence

AGPL-3.0-or-later. See [LICENSE](LICENSE).
