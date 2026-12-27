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
| `bin/` | commands that a person or an agent calls; their paths stay |
| `services/` | programs that run all the time, each with its `start.sh` and its systemd unit |
| `shared/` | code that two or more programs or commands import; nobody calls it |
| `agents/` | what an agent is given: profiles, playbooks, the Analyst |
| `setup/` | what a person runs or imports to set the kit up |
| `docs/` | the documents |
| `tests/` | the tests, in the same shape as the code |

- **Not there yet:** `services/` and `setup/`. Until they come, the programs stand in `paca-receiver/` and `pr-watch/`,
  their units in `systemd/`, and the policies in `paca-policies/`. `agents/` has only the profiles: the playbooks
  stand in `playbooks/`, the Analyst in `paca-analyst/`.
- **Begun:** `bin/` holds only commands, and what was only imported there is in `shared/`. Some commands are still
  imported too; a later change splits `workplace.py` and `leak_check.py`.
- **Folder names have `_`**, so that Python can import them.
- **An enum stands beside the thing it describes**, in `shared/` only when two or more files outside use it. There is no
  `enums.py`.
- **`shared/` is imported in one form:** `from shared.store import Store`, with the kit's own folder on Python's search
  path and never `shared/` itself. With two forms Python loads a file twice, and an exception or a lock exists two times.

A reviewer checks where new files stand against these rules.
