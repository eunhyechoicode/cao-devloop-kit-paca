# Test runs

Every run uses the public test repository
[jedikim/cao-devloop-testbed](https://github.com/jedikim/cao-devloop-testbed), a small Node.js
points wallet with CI (`test`), and Jira project `KAN`. The Story was given to the conductor by
hand, one at a time, as plain text; the conductor wrote it into Jira itself.

The runs below used Jira sub-tasks and the statuses AI Ready, AI In Progress, AI Review and Needs
Human. [jira.md](paca.md) describes what replaced them.

| | Run 1 | Run 2 | Run 3 | Run 4 |
|---|---|---|---|---|
| Story | KAN-31 Points charge, spend and history | KAN-35 Refund a spend and show a points summary | KAN-38 Export the ledger as CSV | CDL-1 Limit how many points one spend can use |
| Sub-tasks | KAN-32, KAN-33, KAN-34 | KAN-36, KAN-37 | KAN-39, KAN-40 | CDL-3, CDL-4 (AI); CDL-2, CDL-5 (person) |
| Pull request | [#2](https://github.com/jedikim/cao-devloop-testbed/pull/2) | [#3](https://github.com/jedikim/cao-devloop-testbed/pull/3) | [#4](https://github.com/jedikim/cao-devloop-testbed/pull/4) | [#5](https://github.com/jedikim/cao-devloop-testbed/pull/5) |
| Story → auto-merge armed | 13 min | 8 min (merged at once) | 6 min (merged at once) | 7 min after the person's decision (merged at once) |
| Review rounds | KAN-34: 1 fix round (Codex blocker) | KAN-37: 1 fix round (Codex blocker) | none (one Codex nit, fixed in the next sub-task) | none |
| Merged | after the setup fixes below | 8 min after the Story was sent | 6 min after the Story was sent | 9 min after the Story was started |

Team in every run: conductor Claude Fable 5.2, developer Claude Opus 5.5, task reviewer Claude
Sonnet 5.5, Codex reviewer GPT-6.3-Astra (reasoning effort high). CAO 2.6.0, Claude Code
2.1.346, Codex CLI 0.177.4, Node.js 24.

## Run 1: KAN-31

Timeline (UTC):

| Time | What |
|---|---|
| 13:51 | The conductor writes Story KAN-31 and sub-tasks KAN-32..34 in Jira and opens the branch |
| 13:52-13:56 | KAN-32, KAN-33: developer commit → review 1 PASS → review 2 PASS → Jira Done |
| 13:57 | KAN-34 head `f5786fc`: review 1 PASS |
| 13:58 | KAN-34 review 2 (Codex) **FAIL**, one blocker (below) |
| 13:59 | The developer fixes it: head `a3d7077` |
| 14:00-14:01 | KAN-34 review 1 PASS, review 2 PASS on the new head |
| 14:02 | Pull request #2 opened; the App posts the task review record |
| 14:02 | Codex VERIFY: 22 tests and the build pass on the head → `codex/build-test` success |
| 14:03 | The conductor's final review: APPROVE by the App → `fable/final-review` success |
| 14:04 | Merge gate `ARM`, auto-merge armed |

**What Codex caught.** `history()` returned shallow copies of ledger entries, so a reader could
change the wallet through an object `memo`. Review 2 failed it as a blocker with a
reproduction; review 1 had passed it. The developer restricted `memo` to an optional string
(anything else is a `TypeError`), and both reviews passed on the new head.

**What the run found in the kit**, all fixed before run 2:

1. **Worker replies were refused.** CAO lets a terminal message a sibling only with the
   `discovery` grant. The worker profiles lacked it, so every reply arrived through CAO's
   auto-forward instead of `send_message`. The loop still worked, but not by the designed path.
   The profiles now include `discovery`. The playbooks treat an auto-forward as the reply.
2. **The App's approval was not counted.** The App had Contents read-only. GitHub showed its
   approval but kept `reviewDecision` at `REVIEW_REQUIRED`, so the pull request stayed blocked
   with every check green. The gate now says `HOLD approval_not_counted`, and pr-watch reported
   it to the conductor, which explained it to the user. The fix is Contents: Read and write
   ([github-app.md](github-app.md)).
3. **Auto-merge did not notice the fix.** After the permission was granted, the pull request was
   approved, clean and armed, but stayed open: GitHub re-checks auto-merge only on events in the
   pull request. pr-watch now reports `armed_not_merging` after one interval, and the gate's
   `STALLED` / `--rearm` re-arms it. In the run, the newly launched conductor received
   `armed_not_merging` and ran `--rearm`; GitHub merged #2 at once (23:33).
4. **Codex folder trust.** The Codex reviewer, added to an existing session, showed "Trust this
   folder?" and CAO reported it `idle`. It was answered once; the answer is saved, and run 2
   had no prompt.

Then pr-watch reported `merged`. The conductor moved KAN-32..34 and KAN-31 to Done, commented
the pull request link on the Story, and closed the Story record.

## Run 2: KAN-35

Run 2 used the fixed kit: a freshly launched team (all four terminals replaced with the new
profiles), the App with Contents: Read and write, and the new pr-watch.

| Time | What |
|---|---|
| 23:41 | The Story is sent; the conductor writes KAN-35 and sub-tasks KAN-36, KAN-37 in Jira |
| 23:42-23:43 | KAN-36: commit → review 1 PASS (one nit: the message for an empty ledger) → review 2 PASS → Done |
| 23:44 | KAN-37: the developer also fixes the KAN-36 nit; review 1 PASS |
| 23:45 | KAN-37 review 2 (Codex) **FAIL**, one blocker and one nit (below) |
| 23:46 | The developer fixes both: head `7c010fc` |
| 23:46-23:47 | KAN-37 review 1 PASS, review 2 PASS on the new head |
| 23:48 | Pull request #3 opened; Codex VERIFY PASS; the conductor's final review APPROVE |
| 23:49 | Merge gate `ARM`; every requirement already held, so `gh` merged it at once |
| 23:53 | pr-watch reports `merged`; KAN-35..37 to Done, the Story record closed |

**What Codex caught.** `summary()` added up totals without checking them. A wallet could reach
a valid balance and still have a `charged` total past `Number.MAX_SAFE_INTEGER`, which
JavaScript rounds silently: charge `MAX_SAFE_INTEGER`, spend 2, charge 2. Review 1 had passed
it. The nit was a test in which `charged` and `spent` were equal, so swapping them would still
pass. The fix throws a `RangeError` for an unsafe total and makes the two numbers differ.

**What changed against run 1:**

- All 11 worker replies reached the conductor through `send_message` (the `discovery` grant);
  none came through CAO's auto-forward.
- GitHub counted the App's approval at once (`reviewDecision` APPROVED), so the gate armed
  and the pull request merged in the same minute.
- No health alerts; pr-watch woke the conductor three times (two for run 1's pull request, one
  for this `merged`).

## Run 3: KAN-38, with task records

Run 3 tried the task records ([doc-tasks.md](doc-tasks.md)) on the same team, without replacing
any terminal: the conductor was told to re-read the changed playbook sections, and it told the
developer the same in its `OPEN_PR`.

| Time | What |
|---|---|
| 00:07 | The Story is sent; the conductor writes KAN-38 and sub-tasks KAN-39, KAN-40, with the why and every criterion in the Story record |
| 00:08-00:09 | KAN-39 (`ledgerToCsv`): commit → review 1 PASS → review 2 PASS with one nit (no test for memos that look like spreadsheet formulas) |
| 00:10-00:11 | KAN-40 (AGENTS.md "Task records"): the developer also adds the missing test; review 1 PASS, review 2 PASS |
| 00:11:57 | Pull request #4 opened |
| 00:12:10 | The developer runs `story_doc.py write`, writes "What changed" for both sub-tasks, `check` prints OK, commits `KAN-38: task records` |
| 00:13 | Codex VERIFY PASS; the final review reads the records with the code and approves; the gate arms and the pull request merges at 00:13:42 |

The merged pages:
[doc-tasks/](https://github.com/jedikim/cao-devloop-testbed/tree/main/doc-tasks) (index),
[KAN-38](https://github.com/jedikim/cao-devloop-testbed/blob/main/doc-tasks/KAN-38-ledger-csv-export/README.md)
(Story page), and one page per sub-task. The Jira keys are plain text there because the
testbed is public (`doc_tasks.link_jira: false`).

## Run 4: CDL-1, a new Jira project with a person's sub-tasks

Run 4 used a new Jira project, CDL, set up for the loop ([jira.md](paca.md)): statuses AI Ready,
AI In Progress, AI Review and Needs Human next to To Do, In Progress and Done. The Story was
written in Jira the way a person would, with two steps only a person can take: decide the
default limit before it is coded, and tell the support team after the release. In this test the
person's steps were done by the operator, and no announcement was sent.

| Time | What |
|---|---|
| 00:22 | The Story is given to the conductor while still in To Do: it does not start, says why, and shows how it would split it |
| 00:23:41 | The Story is moved to AI Ready; the conductor writes CDL-2 (person: decide the default), CDL-3 and CDL-4 (AI), CDL-5 (person, after the merge; labels `human`, `after-merge`), assigns the person's sub-tasks, moves the Story to **Needs Human** with a comment, and stops |
| 00:25 | The person comments "10000 points" on CDL-2, moves it to Done and tells the conductor; the Story goes back to AI In Progress |
| 00:26-00:30 | CDL-3 and CDL-4: commit → review 1 PASS → review 2 PASS each; the default comes from the comment on CDL-2 |
| 00:30:39 | Pull request #5 opened; task records committed (the person's sub-tasks shown as "person" and "person, after merge") |
| 00:32:28 | Codex VERIFY PASS, final review approves, the gate arms and the pull request merges (CDL-5 does not block it) |
| 00:34:05 | pr-watch reports the merge; `story.py close` refuses with `HUMAN_OPEN CDL-5`; the Story goes to **Needs Human** with a comment |
| 00:41:58 | The person moves CDL-5 to Done and tells the conductor; the Story is closed and moved to Done in Jira |

What this showed: the conductor starts only from AI Ready, never moves or does a person's
sub-task, waits in Needs Human before and after the merge, and the gate and the Story record keep
the pull request moving while an after-merge task is still open.

