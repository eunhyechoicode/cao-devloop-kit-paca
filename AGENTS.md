# Working on this repository

## Check your work

Run this from the repository root, which is the kit's folder, before every commit; every test must pass:

```sh
python3 -m unittest discover -s tests -t .
```

This is the project's check. The `test` job in `.github/workflows/test.yml` runs the same command
for pull requests and for pushes to `main`. There is no npm and no build step.

One test file alone, from the same folder: `python3 -m unittest tests.shared.paca.test_paca_api`.

## Rules

- Python standard library only: add no dependency.
- The code runs and is tested on the Python that `.tool-versions` names. The number stands only there.

## How the code is written

These rules hold for new and changed code; no other file is changed for them. `services/paca_receiver/` is the example.

- **Names use the platform's own word and say what the code does.** Paca says event, task, comment, assignee; GitHub
  says pull request, review, check run; CAO says terminal, inbox, session. A word of our own is only for a thing for
  which the platform has none, with one sentence that says what it means.
- **"Token" is a secret token only.** A template has blanks and values; what a model uses are "model tokens".
- **Code reads like sentences:** questions with a name, early returns, no chains of `elif`.
- **One file for each role, and one file that only puts them together** (there: `receiver.py`).
- **A value that a person may change stands in the TOML settings and nowhere else**, such as `read_interval_seconds`
  under `[paca_receiver]` in `workplace.toml`. **What breaks the kit when it is changed stands in the code, once**,
  with its name and unit: `CONNECTION_TIMEOUT_SECONDS = 10` in `shared/connections.py`, as `start_tool.py` waits 15.

A reviewer checks new names against these rules.

**One question decides where a file stands: what role has it?**

| Folder | What stands there |
|---|---|
| `bin/` | `devloop`, the one file that starts every command and program |
| `commands/` | the commands that a person or an agent calls, each through `bin/devloop`; `story_commands/` is the inside of `commands/story.py`, `gate/` of `commands/merge_gate.py`, `task_records/` of `commands/story_doc.py`, `analyst_folder/` of `commands/analyst_clone.py`, `workplace_checks/` of `commands/workplace.py` |
| `services/` | programs that run all the time, each with its `start.sh` and its systemd unit; `start_in_tmux.sh` is the inside of each `start.sh` |
| `shared/` | code that two or more programs or commands import; nobody calls it |
| `agents/` | what an agent is given: profiles, playbooks, the Analyst |
| `setup/` | what a person runs or imports to set the kit up |
| `docs/` | the documents |
| `tests/` | the tests, in the same shape as the code |

- **A new test goes to the path of what it tests**, under `tests/`: `tests/commands/`, `tests/services/paca_receiver/`,
  `tests/shared/paca/`, `tests/setup/`, `tests/agents/analyst/`, `tests/bin/`. It goes to `tests/` itself when it tests
  the kit as a whole. **A new folder of `tests/` needs an empty `__init__.py`**: without it unittest passes over the
  tests in it without a word; `tests/test_starts.py` fails then.
- **A helper that several test files use goes to `tests/helpers/`**, into the file for what it stands in for, such as
  `PacaCase` in `tests/helpers/paca.py`. No test file imports from another test file.
- **A test that ends a process uses one that it started itself, and a stand-in for a process never reaches a real
  signal.** In the test run `os.kill` and `os.killpg` refuse 1, less than 1, and what is no real whole number, such as a
  `MagicMock`, which counts as 1: `tests/helpers/signal_guard.py`.
- **Imports go in one direction:** `commands/`, `services/` and `setup/` import from `shared/`, and `shared/` from
  none of them. No command or service imports from another command; a command and its own folder, such as
  `commands/story.py` and `story_commands/`, are one. `tests/test_imports.py` checks both.
- **Folder names have `_`**, so that Python can import them.
- **A fixed set of words is an enum**, a `StrEnum` that is defined once: `task['status'] == TaskStatus.DONE`, not
  `== 'done'`. It stands beside the thing it describes, in `shared/` only when two or more files outside use it.
  There is no `enums.py`. A member is its word in `str()`, an f-string and JSON, but not in `repr()` or a printed list,
  so the `choices` of a command are plain words: `[status.value for status in TaskStatus]`.
- **Imports have one form:** `from shared.team.roles import ROLE_ORDER` and `from shared.store import Store`, with the
  kit's own folder on Python's search path and never `commands/` or `shared/` itself. With two forms Python loads a file
  twice, and an exception or a lock exists two times.
- **Only `bin/devloop` has a line that changes the search path.** For the tests their command puts the kit's
  folder there.

A reviewer checks where new files stand against these rules.
