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
- The code must run on Python 3.10.

## How the code is written

These rules hold for new and changed code; no other file is changed for them. `paca-receiver/` is the example.

- **Names use the platform's own word and say what the code does.** Paca says event, task, comment, assignee; GitHub
  says pull request, review, check run; CAO says terminal, inbox, session. A word of our own is only for a thing for
  which the platform has none, with one sentence that says what it means.
- **Code reads like sentences:** questions with a name, early returns, no chains of `elif`.
- **One file for each role, and one file that only puts them together** (there: `receiver.py`).

A reviewer checks new names against these rules.
