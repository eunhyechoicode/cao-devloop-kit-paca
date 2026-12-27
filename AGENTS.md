# Working on this repository

## Check your work

Run this from the repository root before every commit; every test must pass:

```sh
python3 -m unittest discover -s tests
```

This is the project's check. The `test` job in `.github/workflows/test.yml` runs the same command
for pull requests and for pushes to `main`. There is no npm and no build step.

## Rules

- Python standard library only: add no dependency.
- The code runs and is tested on the Python that `.tool-versions` names. The number stands only there.

## How the code is written

These rules hold for new and changed code; no other file is changed for them. `paca-receiver/` is the example.

- **Names use the platform's own word and say what the code does.** Paca says event, task, comment, assignee; GitHub
  says pull request, review, check run; CAO says terminal, inbox, session. A word of our own is only for a thing for
  which the platform has none, with one sentence that says what it means.
- **Code reads like sentences:** questions with a name, early returns, no chains of `elif`.
- **One file for each role, and one file that only puts them together** (there: `receiver.py`).

A reviewer checks new names against these rules.

**One question decides where a file stands: what role has it?**

| Folder | What stands there |
|---|---|
| `bin/` | `devloop`, the one file that starts every command, and `clones.sh` until it moves |
| `commands/` | the commands that a person or an agent calls, each through `bin/devloop` |
| `services/` | programs that run all the time, each with its `start.sh` and its systemd unit |
| `shared/` | code that two or more programs or commands import; nobody calls it |
| `agents/` | what an agent is given: profiles, playbooks, the Analyst |
| `setup/` | what a person runs or imports to set the kit up |
| `docs/` | the documents |
| `tests/` | the tests, in the same shape as the code |

- **Not there yet:** `services/` and `setup/`. Until they come, the programs stand in `paca-receiver/` and `pr-watch/`,
  their units in `systemd/`, and the policies in `paca-policies/`. `agents/` has only the profiles: the playbooks
  stand in `playbooks/`, the Analyst in `paca-analyst/`.
- **Imports go in one direction:** `commands/`, `services/` and `setup/` import from `shared/`, and `shared/` from
  none of them. Not everywhere yet: `shared/` still imports `workplace` and `leak_check` from `commands/`. The
  refactoring of the big files ends that, and the test for the direction comes with it.
- **Folder names have `_`**, so that Python can import them.
- **An enum stands beside the thing it describes**, in `shared/` only when two or more files outside use it. There is no
  `enums.py`.
- **Imports have one form:** `from commands.story import read_story` and `from shared.store import Store`, with the
  kit's own folder on Python's search path and never `commands/` or `shared/` itself. With two forms Python loads a file
  twice, and an exception or a lock exists two times.
- **Only `bin/devloop`, the programs and the tests have a line that changes the search path.** The programs and the
  tests lose theirs later.

A reviewer checks where new files stand against these rules.
