# Task records (`doc-tasks/`)

Every Story leaves a written record in the repository it changed: what each task did, every
review round with its full report, and what the reviews caught. The record is added by the
Story's own pull request, so it is reviewed and merged together with the code. It is plain
Markdown, so people can read it on GitHub at any time and move it to Confluence (or any wiki)
page by page.

## Layout

```
doc-tasks/
  README.md                              index: one row per Story
  KAN-35-refund-and-points-summary/      <STORY>-<slug> (the Story branch without "story/")
    README.md                            the Story page
    KAN-36.md                            one page per Task or Bug
    KAN-37.md
```

| Page | Holds |
|---|---|
| `doc-tasks/README.md` | every Story: key, summary, number of work items, pull request |
| Story page | the link to the Story in Paca, with `board_links` only; pull request, branch, base commit, start time, the team and its models; why; acceptance criteria; the work item table (type, who added and who does it, last commit, fix rounds, the verdicts of the review and the filter); **Found in review** (the findings of each commit: the filter's list where it failed, the review's own where it passed, its severity and what became of it, also when the filter did not keep it); the pull request results recorded so far |
| Task or Bug page | type, result, fix rounds, commit range, the lane and who developed, reviewed and filtered it; **What changed** (written by the developer); the review history (round, commit, review, filter); every review and filter report in full |

## Who writes what

| Part | Written by | From |
|---|---|---|
| Keys, commits, verdicts, rounds, findings, reports, team | `commands/story_doc.py` | the conductor's Story record (`state/stories/`) and the review reports (`state/reports/`) |
| Why, acceptance criteria | the conductor, with `--why` and `--criterion` of `bin/devloop story open`, or of `describe` when they were agreed later | the Story on the board |
| What changed (per task) | the developer, 2-5 lines | its own commits |

Everything but "What changed" is generated, so the record matches what actually happened and
costs no model tokens. The developer's text sits between two markers and survives every rewrite.

## When

```
all tasks done
  → developer: gh pr create                       (pull request N)
  → developer: devloop story_doc write --story S --pr N --into .
  → developer: writes "What changed" in each task page
  → developer: devloop story_doc check (must print OK)
  → developer: commit "<STORY>: task records", push, reply PR_OPENED with that head
  → the build and test (`VERIFY`) and the conductor's acceptance review cover the records with the code
  → merge: the records land in the base branch with the code
```

A defect found after that becomes a Bug in the same pull request. Once it has passed its reviews,
the conductor sends `REFRESH_DOCS`: the developer runs `write` again, fills in the Bug's page and
commits only `doc-tasks/`. The pages then also show the results recorded since (for example a failed
Codex verification). Codex verifies that newest commit. The acceptance review and the merge happen after
the last write, so they are on the pull request and not in the pages. The Story on the board gets the result.

## Enforcement

- `bin/devloop story_doc check` fails while a page is missing, a "What changed" is still the placeholder,
  a page would publish a local path, a private address, a token or an e-mail address, or a write that
  was stopped has left a `.tmp` file.
- `bin/devloop story_doc write` refuses to write a page that would leak (exit 2).
- The merge gate holds with `HOLD doc_tasks_missing:<pages>` until the pull request adds the
  Story page and every task page, and with `HOLD unreviewed_changes` when a commit after the last
  task review touches anything but `doc-tasks/`.
- `bin/devloop story verify` refuses while the pages are older than the tasks.
- The conductor's acceptance review reads the pages like code: a wrong "What changed" is a finding.

## Settings

`workplace.toml`:

```toml
[doc_tasks]
enabled = true
dir = "doc-tasks"
board_links = false
```

- `enabled = false` turns the whole feature off (no step for the developer, no gate condition).
- `dir` changes the folder name.
- `board_links = false`, the default, keeps Paca's address out of the repository: the pages have no link to
  the board, and where a text from the board holds the address as the settings have it, `(board)` stands
  instead. With `true` the Story page and each task page link to their task in Paca. The switch also counts
  for the kit's alerts on GitHub.

## Moving pages to Confluence

Each page uses only headings, tables, lists, links and code blocks, which Confluence pages have
too, so a page moves over one to one: the Story page becomes a parent page and the task pages
its children. The two hidden markers (`<!-- ... -->`) are not shown on GitHub and can be dropped.
A person moves the pages.
