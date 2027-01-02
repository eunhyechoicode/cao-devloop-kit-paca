# Who looks at what, and when

Agents that all check everything find the same things twice and the rest too late. This page says
what each one is for, how the two lanes and the search tools fit in, what was measured, and how to
tune it. The rules themselves are in [`agents/playbooks/`](../agents/playbooks).

## One question each

| Job | Looks first at | Search tool | When |
|---|---|---|---|
| conductor | Is this the right work, in the right pieces, built the right way, and may it go on? | semble | before an approach: what is there already, and which other places the change has to reach |
| | | ChunkHound | before a split or an approach, when it has to know how several parts work together and reading them takes too long |
| | | AgentsView | a teammate stalls, or a task fails its second round; with [`bin/devloop agentsview`](agent-tools.md#a-look-into-agentsview) |
| developer | Does it work, and what proves it? | semble | before writing a new function or check |
| | | ChunkHound | a `MAP` question, or parts that are too much to read in a few minutes |
| reviewer | Is it what the task asked for, does it fit this repository, and what breaks it? | semble | for each function or check the change adds; who else depends on what changed |
| | | ChunkHound | when the change does not show which other parts depend on it |
| filter | Which of the review's blockers hold? | semble | the place a blocker names |
| | | ChunkHound | when the reviewer would |

It is a focus, not a fence: whoever sees a blocker reports it.

## Two lanes

Each job but the conductor's exists twice, and a task runs in one lane from start to end.

| Job | normal lane | hard lane |
|---|---|---|
| developer | `devloop-developer`: Opus 5.6, medium | `devloop-developer-hard`: Opus 5.6, xhigh |
| reviewer | `devloop-reviewer`: GPT-6.3-Astra, medium | `devloop-reviewer-hard`: GPT-6.3-Astra, high |
| filter | `devloop-filter`: Sonnet 5.6, low | `devloop-filter-hard`: Opus 5.6, medium |

The conductor chooses the lane when it splits the Story. A task is hard when it is risky (state
between calls, time or order, money or points, code it is given to call), spread out (it joins more
code than can be read in a few minutes), touches security, or can lose or double data. Every other
task is normal; when the conductor cannot tell, it is hard. After
`limits.hard_lane_after_fixes` fixes of a normal task its reviews and filters are done by the hard lane,
and its fixes stay with the developer who wrote it.
The pull request's build and test and every `ADVICE` go to `devloop-reviewer-hard`.

## The order

```mermaid
flowchart LR
    S[split:<br/>tasks and lanes] --> AP[conductor reads the code,<br/>writes the approach]
    AP --> Q{risky?}
    Q -- yes --> A[devloop-reviewer-hard: what breaks<br/>this design?] --> T
    Q -- no --> T[TASK]
    T --> D[the lane's developer writes,<br/>then breaks the code<br/>to prove the tests]
    D --> R1{review}
    R1 -- "PASS or FAIL" --> FI{the filter<br/>weighs each blocker}
    FI -- FAIL --> F[one FIX<br/>with the filter's list] --> R1
    FI -- PASS --> M[measure the branch,<br/>next task]
```

| Rule | What it prevents |
|---|---|
| The conductor writes an **approach** for each task: how this repository already does such things, the files, what to reuse, how to test, what not to add. No code | a developer who knows only the task building beside what is there, or more than was asked |
| The reviewer does **not** get the approach | a review that checks the plan instead of the result, and a mistake of the conductor that nobody questions |
| A **risky** task has its design checked before any code | cases the task left open, coming back as blockers one round each |
| The developer **proves the tests**: break the code for a moment, see the test fail, restore | tests that pass whatever the code does |
| The reviewer and the filter share one definition of **blocker and nit** | a round spent on wording, or a gap that one lets pass and the other does not |
| After every review the **filter** weighs the report on the same commit: keeps each blocker it can reach, drops the rest with a written reason | a fix round spent on a blocker that does not hold |
| A normal task **moves up** after `limits.hard_lane_after_fixes` fixes | a hard task that looked easy, going round in the lane that could not settle it |
| Every role keeps the change **as small as the task**: the developer builds nothing the task does not use; code nothing uses is a blocker; a request for more than the task needs is no finding; the filter drops it | options, layers and abstractions nobody asked for, and fix rounds spent on them |
| The branch is **measured** after every task | a pull request that is too large when it is finished, and tests left out to save lines |
| The conductor's **acceptance review** names, for each criterion of the Story, the code that does it and the test that would fail without it | a pull request whose tasks all passed and that still does not do what the person asked |
| `bin/devloop story stats` after the merge | tuning by feeling |

## What was measured

Two Stories on the [test repository](https://github.com/jedikim/cao-devloop-testbed), 2026-12-17, before these
rules, by the earlier team of four: one developer, and two reviews of every task (review 1 by Sonnet
5.5, review 2 by Codex). Minutes from `bin/devloop story stats`.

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
| AgentsView, by the conductor | under 1 s each | showed how the developer had worked. A search for failed calls by task key finds nothing; the text now says how to ask. That was `agentsview` called directly; now the conductor looks with `bin/devloop agentsview`, which has the sessions read in first ([how](agent-tools.md#a-look-into-agentsview)). Its time was not measured |

So a tool is used when a step asks for it, not because it is listed. That is why the playbooks name the
moment, and `AGENTS.md` the command.

These rules come from those two Stories, and the two lanes are not measured yet. Compare the next
Stories with the table above.

## What the numbers mean

`bin/devloop story stats --story KEY` prints the table of one Story, and `--all` a line for each Story that was closed
as merged, with the median and the range of their times. "Not measured" is never 0: records from before the table lack
the size, the settings and the team preparation. `--json` prints the values
for a program instead; their `version` is 6 since DEV-451.

| Number | What it is | What it does not prove |
|---|---|---|
| total and parts | clock time between the entries of the Story's record, from the start of the clearing, or else from `open`; every moment is in one part | how long an agent worked: a part has the waiting in it, also until the conductor records the next step |
| stopped | the time of every stop, by its reason, whatever step it interrupted | that the step it interrupted was slow |
| team preparation | from the start of the clearing to `open` | anything when there was no clearing or it was skipped: it is not measured then |
| the rest | what the conductor does between the steps: the split, the approach, the gate | that this time was lost |
| counts | how often work came back | that a blocker was right, or that the reviewer was wrong when the filter passed a failed review |
| size | the merged pull request, with its tests and its task records | how much code the Story needed |
| model tokens of each role | what the models read and wrote in the role's sessions, for Claude Code with those of its subagents: input without the cache, cache writes for 5 minutes and for 1 hour (all of Codex's stand under 5 minutes), cache reads, and output | how much work was done or how good it was: a long session reads the same text from the cache again at each step |
| estimated cost | an estimate: the model tokens of the role times your prices in `model_prices` | what you pay: it is no invoice, it is only as right as your prices, and a subscription is not billed by model tokens |
| tool calls of each role | how many calls of a tool the role made in its sessions, for Claude Code with those of its subagents, for Codex only those that are over | how much work was done: one call can do much or nothing |
| failed calls | those that Claude Code marks as an error. For Codex they are "not measured", as it does not mark each call that failed | that the agent made a mistake: a test that has to fail at first counts too |
| repeated calls | how often the role called a tool again with the whole same input, and no call between the two may have changed something | that the call was needless: it can be right, for example after the program shortened its conversation. For Codex they are "not measured" for a session that has a call, as it does not record a command that never ended, which may have changed something |
| full test runs | how many shell lines ran one of `full_test_commands`, word for word. A line counts once. One that also has another command than a listed one, one that only reads or a `cd` has none | that the tests ran to their end or passed: a run also counts when another command of the line hides its exit code, as in `npm test \| tail -5`. When the shell could not start it, a line with a pipe does not count if its result has the message of bash or zsh for that, such as `npm: command not found`. It still counts when the line hides the message, as with `2>/dev/null`, or has no pipe, as in `npm test; ls` |
| full test runs without change | those of them that follow another one of the same session, and no call between the two may have changed something. For Codex they are "not measured" from two full test runs in a session on, for the same reason as the repeated calls | that the run was needless: a test that does not always end the same is a good reason to run it again |
| executions of semble, chunkhound and agentsview | how often a shell command of the role executed the program, read from the text of the command; `devloop agentsview` counts as agentsview | that the answer helped, or the exact number: a program that another one starts and each further round of a loop are missed, and one that the line has but never reaches, as after `\|\|`, is counted. What ChunkHound's calls to its providers cost is in no number here |
| settings | the kit's commit, the models, the efforts and the agent tools when the Story was opened. When `devloop team up` starts an agent during the Story with another provider, model or effort than its role had before, a line `Settings of <role> from <time> on` after them has the new values | that the kit's commit and the agent tools stayed so, or that an agent ran with what the line names: it has the values of `workplace.toml` at the start, and a profile that was not installed again still has the old ones. A start that an older kit recorded has no line |

The model tokens and the tool calls are those of the sessions that the kit cleared or started for the Story, each from
its start to its end.
Without a clearing it is the session that the agent wrote to last before the Story was opened. A session that a person
starts by hand adds no entry to the Story. A role is "not measured", with the reason, when the record is older than these values,
or when for one of its sessions no conversation file, or more than one, was found, or a file or its folder cannot be read.

The repeated calls and both numbers of test runs say "at least": only what is known counts. What a script starts by itself
is missed, and so is a test run that may not have been reached, as in `cd app && npm test` when the line fails. What is not
known to only read may have changed something. A command in the background, an agent and a call of an MCP server may do so
until the session ends, so after the first of them no repeated call and no test run without change is counted. Only for the
test runs without change, a line whose commands are all listed ones or only read, with at least one listed one, is no
change, also in the background. A run on any other line, such as one with a `cd`, is never one without a change. A call that
may ask how a command goes, such as one that reads its output file, is never a repeated one.

A session without a conversation file counts as 0 when the kit knows that the role did nothing in it: the Story is closed,
the files could be read and none fits, no other role with the same provider works in the same folder, and the record has no
work of the role from the start to the end of the session. Work is a step of a task, for the role that the record names, and
build and test of the pull request, for `devloop-reviewer-hard`, each with the stops in it. The conductor always has work.
When the record does not name the role of a step in that time, the session stays "not measured".

In one case a 0 is wrong: the Story had no clearing and the agent had not written anything yet. Then the record can name an
older session from the agent's folder, which has nothing in the time of the Story.

Three settings belong to the table. `conversation_folders` says where Claude Code and Codex keep their conversations: change it
only when the agents run with `CLAUDE_CONFIG_DIR` or `CODEX_HOME`. `model_prices` is shipped empty: fill in, for each model
that the team uses, its id and its five prices for a million model tokens, as the comment in `workplace.toml` shows. The
cost of a role is "not measured" while a price of a model that it used is missing.

`full_test_commands` is shipped empty: fill in the commands that are the whole test run, as `AGENTS.md` of the team's
repository names them, such as `["npm test"]`. Each is one command with all its words. A text that joins a `cd`
and the test, such as `cd app && npm test`, or that has a pipe, a variable, an assignment before the command or a pattern of
file names without quotes, never matches: `workplace check` warns of it and names its place in the list. Both numbers of
test runs are "not measured" while the setting is empty or wrong, or when none of its texts can match.

The close of a merged Story also writes six numbers of the table into custom fields of the Story in Paca, where a
setting names a field for them. They prove no more there than in the table.

| Setting in `[paca.custom_fields]` | The number of the table |
|---|---|
| `total_minutes` | the total time, in minutes |
| `estimated_cost` | the estimated costs of all roles, added up. The field stays empty until a person has filled in `model_prices` for every model that was used, and also when one role is not measured |
| `fix_rounds` | the fix rounds |
| `failed_final_reviews` | the change requests of the final review |
| `failed_verifies` | the failed verifies: builds and tests of the pull request |
| `developer_tool_calls` | the tool calls of both developers, added up. Not written when one of the two is not measured |

- **Once:** no command tries again, and prices that you fill in later change `stats` but not the field of a closed Story.
- **What is left out:** a number that is not measured is not written, and never as 0. A field that two settings name, that
  the project does not have or that is no number field is skipped. The command names each with the reason in a line
  `NOT_SHOWN paca.custom_fields`, also when Paca refuses or does not confirm the write, and goes on: it stops nothing.
- **Settings:** each value is the key of a field, as the project's settings in Paca show it; empty means no field. The kit
  takes only small letters, digits and `_`, so it cannot name a field that was made over Paca's API with other signs in
  its key. `bin/devloop check` compares the keys with the project and says `CUSTOM_FIELDS` for one that does not fit.
- **Permissions:** the kit only writes values, with the conductor's key. Reading the fields needs `tasks:read` and writing
  needs `tasks:write` on the Story; the role `Board Write Permission` has both. The kit makes no field and no panel: a person
  with the rights of an administrator makes the number fields, and the panels of Paca's Dashboard that show them.
- **Not tried** on a real Paca: this was read in the source of v0.24.0
  ([what was tried](paca.md#what-was-tried-on-a-real-paca-and-what-was-not)).

Compare two teams only on Stories of the same kind. No number is a goal for an
agent, and none goes into a message to one.

## Tuning

Look at `bin/devloop story stats --all`, and at `--story KEY` for a few Stories, before you change anything, and change one thing at
a time.

| You see | Try |
|---|---|
| the filter fails most | clearer acceptance points in the split; the task is too large; the approach named the wrong place |
| normal tasks often need the hard lane after `limits.hard_lane_after_fixes` fixes | the lane rule in the conductor's playbook (section 3): those tasks were hard from the start |
| hard tasks pass at once, with little to find | the same rule, the other way: the hard lane is several times slower |
| most blockers are about tests | the `Proved:` line of `DONE`: did the developer break the right thing? |
| many rounds, only nits left | the section "Blocker or nit", in the reviewer's and the filter's playbooks |
| `review` takes the most time | the reviewer's reasoning effort, `team.reviewer.effort` or `team.reviewer-hard.effort` in `workplace.toml` |
| the filter drops blockers that later turn out real | the drop reasons in the filter's playbook; its effort, `team.filter.effort` |
| the filter takes long or misses what the report names | `team.filter.effort` one level up |
| developers depart from the approach often | the conductor reads too little before it writes: `clones.conductor`, and section 4, step 1 of its playbook |
| changes larger than their task, new options or layers | the "Keep it small" rules in `agents/profiles/developer.md.tmpl`; the acceptance points of the split |
| pull requests near the limit | smaller Stories, before a higher `limits.max_changed_lines`: past it, a person looks |
| the code has outgrown reading | `agent_tools.chunkhound.enabled`, and `MAP` questions |

A changed playbook counts from the next message on: tell the agents to read it again. A changed profile needs
a new terminal.
