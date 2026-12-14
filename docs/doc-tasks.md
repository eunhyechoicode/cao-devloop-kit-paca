# Task records (`doc-tasks/`)

Every Story leaves a written record in the repository it changed: what each sub-task did, every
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
    KAN-36.md                            one page per sub-task
    KAN-37.md
```

| Page | Holds |
|---|---|
| `doc-tasks/README.md` | every Story: key, summary, number of sub-tasks, pull request |
| Story page | Jira key, pull request, branch, base commit, start time, the team and its models; why; acceptance criteria; the sub-task table (last commit, fix rounds, both verdicts); **Found in review** (every finding of every review, its severity and what became of it); the pull request results recorded so far |
| Sub-task page | result, fix rounds, commit range; **What changed** (written by the developer); the review history (round, commit, review 1, review 2); every review report in full |

## Who writes what

| Part | Written by | From |
|---|---|---|
| Keys, commits, verdicts, rounds, findings, reports, team | `bin/story_doc.py` | the conductor's Story record (`state/stories/`) and the review reports (`state/reports/`) |
| Why, acceptance criteria | the conductor, once, in `story.py open --why --criterion` | the Jira Story it wrote |
| What changed (per sub-task) | the developer, 2-5 lines | its own commits |

Everything but "What changed" is generated, so the record matches what actually happened and
costs no model tokens. The developer's text sits between two markers and survives every rewrite.

## When

```
all sub-tasks done
  → developer: gh pr create                       (pull request N)
  → developer: story_doc.py write --story S --pr N --into .
  → developer: writes "What changed" in each sub-task page
  → developer: story_doc.py check (must print OK)
  → developer: commit "<STORY>: task records", push, reply PR_OPENED with that head
  → Codex VERIFY and the conductor's final review cover the records with the code
  → merge: the records land in the base branch with the code
```

A `FIX_PR` runs `write` again in the same fix commit; the pages then also show the results
recorded since (for example a failed Codex verification). The final review and the merge happen
after the last write, so they are on the pull request and in Jira, not in the pages.

## Enforcement

- `story_doc.py check` fails while a page is missing, a "What changed" is still the placeholder,
  or a page would publish a local path, a private address, a token or an e-mail address.
- `story_doc.py write` refuses to write a page that would leak (exit 2).
- The merge gate holds with `HOLD doc_tasks_missing:<pages>` until the pull request adds the
  Story page and every sub-task page.
- The conductor's final review reads the pages like code: a wrong "What changed" is a finding.

## Settings

`workplace.json`:

```json
"doc_tasks": { "enabled": true, "dir": "doc-tasks", "link_jira": true }
```

- `enabled: false` turns the whole feature off (no step for the developer, no gate condition).
- `dir` changes the folder name.
- `link_jira: false` writes Jira keys as plain text instead of links to your Jira site. Use it
  for a public repository whose Jira site should not be published.

## Moving pages to Confluence

Each page uses only headings, tables, lists, links and code blocks, which Confluence pages have
too, so a page moves over one to one: the Story page becomes a parent page and the sub-task pages
its children. The two hidden markers (`<!-- ... -->`) are not shown on GitHub and can be dropped.
The Atlassian MCP server the conductor already uses for Jira also offers Confluence tools, so
publishing could later become one more conductor step; today a person moves the pages.
