# Who looks at what, and when

Four agents that all check everything find the same things twice and the rest too late. This page says
what each one is for, how the search tools fit in, what was measured, and how to tune it. The rules
themselves are in [`playbooks/`](../playbooks).

## One question each

| Role | Looks first at | Search tool | When |
|---|---|---|---|
| conductor | Is this the right work, in the right pieces, and may it go on? | AgentsView | a teammate stalls, or a task fails its second round |
| developer | Does it work, and what proves it? | semble | before writing a new function or check |
| | | ChunkHound | a `MAP` question, only where the code is too much to read |
| task reviewer | Is it what the task asked for, and does it fit this repository? | semble | for each function or check the change adds |
| Codex reviewer | What breaks it? Does the pull request hold together as a whole? | semble | who else depends on what changed |

It is a focus, not a fence: whoever sees a blocker reports it.

## The order

```mermaid
flowchart LR
    S[split] --> Q{risky?}
    Q -- yes --> A[Codex: what breaks<br/>this design?] --> T
    Q -- no --> T[TASK]
    T --> D[developer writes,<br/>then breaks the code<br/>to prove the tests]
    D --> R1{review 1}
    R1 -- PASS --> R2{review 2}
    R1 -- "FAIL, first round" --> R2
    R2 -- "PASS or FAIL" --> FI{the filter<br/>review 1 weighs<br/>both reports}
    FI -- FAIL --> F[one FIX<br/>with the filter's list] --> R1
    R1 -- "FAIL, later round" --> F
    FI -- PASS --> M[measure the branch,<br/>next task]
```

| Rule | What it prevents |
|---|---|
| A **risky** task (state between calls, time or order, money or points, code it is given to call) has its design checked before any code | cases the task left open, coming back as blockers one round each |
| The developer **proves the tests**: break the code for a moment, see the test fail, restore | tests that pass whatever the code does |
| In the **first round** both reviewers look at the same commit before the fix; Codex is not shown the first report | defects that come out one per round |
| Both reviewers share one definition of **blocker and nit** | a round spent on wording, or a gap that one lets pass and the other does not |
| After review 2, review 1 **filters** both reports on the same commit: keeps each blocker it can reach, drops the rest with a written reason | a fix round spent on a blocker that does not hold, and two lists for the developer to weigh |
| Every role keeps the change **as small as the task**: the developer builds nothing the task does not use; code nothing uses is a blocker; a request for more than the task needs is no finding; the filter drops it | options, layers and abstractions nobody asked for, and fix rounds spent on them |
| The branch is **measured** after every task | a pull request that is too large when it is finished, and tests left out to save lines |
| `story.py stats` after the merge | tuning by feeling |

## What was measured

Two Stories on the [test repository](https://github.com/jedikim/cao-devloop-testbed), 2026-12-17, before these
rules. Minutes from `story.py stats`.

| | [#9](https://github.com/jedikim/cao-devloop-testbed/pull/9): prices, job log, workers | [#10](https://github.com/jedikim/cao-devloop-testbed/pull/10): orders, refunds, CSV |
|---|---|---|
| Story to merge | 31 min | 19 min |
| writing / fixing | 6.5 / 5.3 | 5.2 / 2.1 |
| review 1 / review 2 | 6.0 / 8.5 | 3.6 / 5.2 |
| reviews that failed | 3, all on one task | 2, both on one task |
| changed lines, of these task records | 1,474 of 1,500 allowed, 375 | 620, 228 |
| search tools | named in `AGENTS.md`, **never used** | asked for in the messages, used by all four |

- Of 10 blockers, 5 were wrong code, 4 were tests that proved nothing and 1 was a missing sentence. All
  five in the code belonged to one task (workers with a time-out), and mostly to cases its `TASK` had not settled.
- In #9, Codex first saw that task's code in the third and last round, and found three more blockers.

| Tool | Time | What it did |
|---|---|---|
| semble, 10 searches | 1-2 s each | right places nearly every time. The task reviewer saw with it that a refund lookup existed twice, and the two became one |
| ChunkHound `index` / `research` | 4 s / 79 s | a good account of how a job fails for good, but from old review records: the deciding file was not among its sources. Side by side, `--path-filter src/` answered the same question from the three right source files, in 51 s instead of 65 s. It prevented no blocker: 900 lines are read faster |
| AgentsView, by the conductor | under 1 s each | showed how the developer had worked. A search for failed calls by Jira key finds nothing; the text now says how to ask |

So a tool is used when a step asks for it, not because it is listed. That is why the playbooks name the
moment, and `AGENTS.md` the command.

These rules come from two Stories and are not measured themselves yet. Compare the next ones with the
table above.

## Tuning

Look at `story.py stats --story KEY` for a few Stories before you change anything, and change one thing at
a time.

| You see | Try |
|---|---|
| `review1` fails most | clearer acceptance points in the split; the task is too large |
| `review2` fails after `review1` passed | the task was risky and not marked as such |
| most blockers are about tests | the `Proved:` line of `DONE`: did the developer break the right thing? |
| many rounds, only nits left | the section "Blocker or nit", in both reviewers' playbooks |
| `review2` takes the most time | the Codex reviewer's reasoning effort, `team.codex_reviewer.effort` in `workplace.json` |
| the filter drops blockers that later turn out real | the drop reasons in the task reviewer's playbook; its effort, `team.task_reviewer.effort` |
| `filter` takes long or misses what a report names | `team.task_reviewer.effort` one level up |
| changes larger than their task, new options or layers | the "Keep it small" rules in `agents/devloop_developer.md.tmpl`; the acceptance points of the split |
| pull requests near the limit | smaller Stories, before a higher `limits.max_changed_lines`: past it, a person looks |
| the code has outgrown reading | `agent_tools.chunkhound.enabled`, and `MAP` questions |

A changed playbook counts from the next message on: tell the agents to read it again. A changed profile needs
a new terminal.
