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
