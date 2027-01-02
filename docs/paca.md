# Paca and the devloop

People and the AI team work on one board: a project in [Paca](https://github.com/Paca-AI/paca). A person asks for a
Story, the conductor takes it, seven agents build it, and the board shows how far it is. A person decides what is built,
answers questions, and can take a Story over at any time.

[For the people on the board](#who-does-what) comes first, [the set-up](#set-up) after it.

This page is for Paca **v0.24.0**. What it says about Paca's own pages and buttons was read in Paca's source and
documentation at that release and not tried. Two whole Stories ran on a real Paca, with the kit as it was before its
code was put in order (up to 274e7ce). The present code was tested with stand-ins only and has not run yet as an
installed kit with a real Paca and a real CAO.
[One table](#what-was-tried-on-a-real-paca-and-what-was-not) says what was seen and what was not tried.

## Who does what

| | Does | Never does |
|---|---|---|
| You, a person of the project | ask for Stories, approve drafts, answer questions, do the tasks assigned to you, approve exceptional pull requests on GitHub | — |
| `devloop-conductor` | writes Stories and drafts, splits a Story into subtasks, sets the status and the assignees of what the team works on, asks you | touch a task that is assigned to a person |
| the other six roles | code, reviews, filters. On the board they are only assignees: they show who has a task now | read or write the board |
| devloop-paca-receiver, a program | [clears the agents' sessions](#the-sessions-are-cleared-before-each-story) before the next Story; tells the conductor of that Story, of your answer, of a Story that you took away, stopped or let go on, and of your task after the merge; [starts a draft](#drafts) of the Analyst when the Analyst reports your approval or you comment on the draft that it should start, and says in a comment when your comment could not start it | change anything else on the board |
| devloop-pr-watch, a program | watches GitHub and the agents, and alerts the person in `owner_login` | change anything on the board |
| the Analyst, if you have one | talks a vague idea through with you in Paca's chat and writes drafts ([its page](paca-analyst.md)) | start a draft without your word, write code |

### What a status means

| Status | A Story | A subtask of the team |
|---|---|---|
| Refinement | a draft, stopped by a person, or given up by the team | — |
| Backlog, Todo | not started; it starts when it is assigned to the conductor | not started |
| In Progress | its subtasks are built and reviewed | being built or fixed |
| Review | build and test, the conductor's acceptance review, the merge | in the review or the filter |
| Done | merged and checked, the result is a comment on it | reviewed and passed |

A Story that waits for you keeps its status. You see it by its assignees: you stand beside the conductor.

## Working with the team

### Ask for a Story

- **In chat:** tell the conductor what you want. It writes the Story, which then waits for its turn like any other.
- **On the board:** create a task of the type **Story**, in Todo or Backlog, and assign it to the conductor and to no
  person. When another Story has to be done first, [link the two](#the-queue) before you assign the conductor. Paca's
  default type is Task, which never starts. The [Story format](../agents/analyst/story-format.md) says what the text
  needs.

You need no second step. When a Story that is assigned to the conductor cannot start, for example because a person
stands on it too, the person in `owner_login` gets an alert that says why, and again every `watch.remind_seconds`, an
hour by default, while it lasts. A task of another type is not noticed.

### The queue

The team works on one Story at a time, and a stopped Story keeps its place. Of those that wait, the one with the highest
importance comes first, then the one with the lowest number.

When one Story needs another, link them: open the one that comes first, and under **Linked Tasks** choose **Add link**,
the relationship **Blocks**, and the later one. The later one waits until the first is Done. An order that stands only
in a text is not kept.

### The sessions are cleared before each Story

So that no Story starts with what is left of the one before, the receiver empties the sessions of all seven agents once
before each next Story. There is no timer. It waits until the last Story is closed with nothing left to report, no
agent works or asks a person something, and no message waits for one. While the kit is `paused` no clearing
starts, and one that waits goes no further; one that is clearing sessions right then ends first.

1. The receiver asks the conductor to save what only its session knows. Planning goes on the board as [drafts](#drafts).
   Your standing instructions go into `state/notes.md` in the kit's folder: only the file's owner can read it, and it
   goes into no commit, pull request or log. The conductor reads it again when the Story starts.
2. The receiver clears one session after the other and asks each agent for its role.
3. Only when all seven are cleared is the Story handed over. Otherwise it waits, and
   [you get an alert](#a-story-waits-for-the-clearing).

- **A start in chat goes the same way.** The Story waits for its turn in the queue and for the clearing.
- **"Do not clear now":** tell the conductor in chat, or run `bin/devloop clearing skip --by <your name>`. It holds
  for the next Story only. Say it before the clearing starts: a pass that is already clearing does not look at the mark,
  so the other sessions may be cleared too. `bin/devloop clearing status` shows it as `SKIP by=...`, and the last
  clearing.
- **Leave nothing half-typed in an agent's window** when a Story is about to start: it is sent together with the command
  that clears the session.
- **The receiver has to run.** When all of its settings are filled in it is in use, and while it is stopped no Story
  starts, also not from chat. Without those settings a Story from chat starts at once, and nothing is cleared.

### Drafts

A draft is a Story in **Refinement** that is assigned to nobody. The conductor writes one when a request is too vague or
when it finds work outside the running Story; the Analyst puts nothing else on the board. A draft waits until a person
approves it, in one of two ways:

- tell the conductor in chat to go on with it, by its key;
- or move it to **Todo** and assign the conductor, on the board. For a draft that a person wrote this is the only way.

A draft of the Analyst has a third way, when [its tool is set up](paca-analyst.md#let-it-start-a-draft-that-you-approve):
tell the Analyst in its chat to start it, by its key. The receiver then moves the draft to Todo and assigns the
conductor, with the conductor's key, and the Story waits for its turn: the team begins when no other Story is open and
its sessions are cleared, which takes some minutes. The receiver then writes a comment on it, that the Analyst reported
your approval, that no program checked it and that the Story waits; when that write fails, the Story is started all the
same.

A fourth way, also only for a draft of the Analyst, is **a comment on the draft**. Any person of the project may write
it. The whole comment has to be one of these:

- `start`, `start it`, `start this`, `start this draft`, `start this story`, `/start`
- `시작`, `시작해`, `시작해줘`, `시작해 주세요`, `진행해`, `진행해줘`, `진행해 주세요`

Capitals and spaces do not matter. One mention in front, picked from the editor's menu, may be there, and so may `.`,
`!`, `…`, `。` or `！` at the end. Anything else starts nothing and gets no answer: a question mark, a longer sentence, a
list, styled text. For a comment that fits, the receiver starts the draft as above, also while it clears the sessions
for another Story, and its comment on the Story names yours and you as the author.

On a task that is no draft, such a comment gets no answer either: on one that is no Story, not in Refinement, or
assigned to the conductor. Only the receiver's log says why nothing was done. The comment starts nothing later either:
when the task becomes a draft afterwards, write a new one.

When your comment did not start the draft, the receiver writes one comment that says so and names the check that failed,
such as `assignee` (somebody has it), `reporter` (not the Analyst's draft), `form` (not in the Story format), `changed`
(changed just then) or `paca` (Paca could not be read, or refused the change), with Paca's status when that is the
reason. When Paca did not confirm the change, the comment says that this is not known: look at the Story then. When the
receiver cannot write that comment, the person in `owner_login` gets one alert with what failed and Paca's status for
both. Only the log says so when your comment itself could not be read from Paca, or when the receiver cannot keep that
it handled the comment.

A comment is good for one start: after that nothing more is done for it, also when the receiver stopped in between, and
one that came while the receiver did not run is not made up for. Then, and whenever nothing happens, look at the draft
and write a new comment.

This way needs `paca.accounts.analyst` and [the webhook](paca-webhook-plugin.md), but no secret and no tool of the
Analyst. Without `paca.accounts.analyst` it does not exist.

**This is a rule the conductor follows, and not a lock.** Paca would also let the conductor's account move a draft of
its own or of the Analyst without your word. You can check it: the **Activity** of the draft shows who moved it and
when, once you switch it from Comments to **All activity**. To take the move back, open the menu of that entry and
choose **Revert** (on both entries, when the status and the assignee have one each): the draft is in Refinement again
and assigned to nobody. If the team had begun by then, it stops for good, as when you [take a Story
over](#take-a-story-over).

**In the Analyst's chat, one part is checked and one is trust. With a comment on the draft, both are checked.**

- **Checked by the program:** which draft can start (a Story in Refinement, assigned to nobody, reported by the Analyst,
  in the Story format), and to what: Todo, with the conductor.
- **Trust:** that a person really asked. The chat is private in Paca, so only the Analyst saw it. Whoever holds the
  tool's secret can start any such draft, and nothing else.
- **With a comment, that a person asked is checked too:** Paca itself writes the author of a comment, and the receiver
  reads the comment from Paca. The author has to be a person of the project.
- "Reported by the Analyst" means its reporter now, and whoever may write the task can change that. What you approve is
  the draft as it stands when the receiver reads it, so read it before you say yes.

### The conductor or the Analyst?

| You have | Talk to |
|---|---|
| a clear request | the conductor, in chat: it writes the Story |
| an idea that needs talking through | either one. The Analyst is in Paca's chat, asks back and writes a draft |
| a question about a Story that runs, or a decision on it | the conductor |

Without an Analyst it is always the conductor.

### Answer a question

When the team cannot go on without you, the conductor writes the question as a comment on the Story and adds you as an
assignee **beside itself**. devloop-pr-watch alerts the person in `owner_login`, and again every hour until the Story
goes on. If that is somebody else, you see the question in the view [Waiting for me](#two-views-worth-saving).

1. Answer **in a comment on the Story**. Any person of the project may. Put all of it into one comment: the team goes on
   with the first one that it sees after the question.
2. Or **take yourself off** the Story: go on without an answer from me.
3. Or tell the conductor in chat.

You are taken off the Story when it goes on. Two mistakes to avoid:

- Do not take the **conductor** off: that is no answer, but takes the Story over.
- To set your own task to Done is no answer. When a question was asked, also write the comment.

### Take a Story over

Take the conductor off the Story, or delete the Story. The team stops for good and leaves the branch and an open pull
request as they are. If auto-merge is on already, turn it off on GitHub first: the kit does so only at its next check.
The same Story never starts again: for more work of the team make a new one.

### Your own work in a Story

- **Add work:** make a Task or a Bug as a subtask of the running Story, in Todo. Assigned to nobody it is the team's.
  Assigned to you it is yours: no agent touches it, and the Story waits until you set it to Done. When it can be done
  only after the merge, do not add it yourself: ask the conductor to. After the merge set it to Done; you need to say
  nothing in chat. What comes once the merge is released belongs in a new Story.
- **Take work out:** take the subtask off the Story and tell the conductor.
- **Stop a running Story:** set it to **Refinement** and leave the conductor on it. An agent that is at work finishes,
  and nothing new is handed out. To let the Story go on, set back the status it had: the stop's note names it, in chat
  and in devloop-pr-watch's alert. You need to say nothing in chat. A question that the team asked still needs its
  answer. If auto-merge is on, the kit turns it off, but only at its next check: until then GitHub can merge. When you
  turn it off yourself, the team later asks you whether that commit may merge, and only a yes in chat counts.
- **Otherwise leave the status and the assignees** of a running Story and of the team's subtasks alone. The team does
  not overwrite such a change: it stops, and you [set the old value back or say that your change
  stays](#when-your-change-stopped-the-team).

An ordinary pull request merges without a person. Two kinds wait for one, on GitHub and not on the board: [Pull requests
that need a person](github-app.md#6-pull-requests-that-need-a-person).

### Find the pull request and the commits

- **The pull request** stands in the section **Pull requests** of the Story and of each subtask of the team, once it is
  open. After the merge it stands there as merged. This needs [the repository to be connected in
  Paca](#connect-the-repository). Without that, the Story gets one comment with the address while the pull request is
  open, and the subtasks get nothing.
- **The commit** of a subtask that passed its review is a link in the comment that ends the subtask.
- **The result**, with the pull request and the verified commit, is a comment on the Story, as before.

While auto-merge is on nothing is linked, so a link that is still missing then comes after the merge.

### What a Story took

When a merged Story is closed, its table comes once as a comment on the Story, on the board only. When Paca does not
confirm the comment, the command prints `NOT_SHOWN` and goes on, and no command tries again.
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
| full test runs | how many shell lines ran one of `full_test_commands`, word for word. A line counts once. One that also has another command than a listed one, one that only reads or a `cd` has none | that the tests ran to their end or passed: a run also counts when another command of the line hides its exit code, as in `npm test \| tail -5` or `npm test; ls`. When the shell could not start it, it does not count if the result of the line has the message of bash or zsh for that, such as `npm: command not found`. It still counts when the line hides the message, as with `2>/dev/null` |
| full test runs without change | those of them that follow another one of the same session, and no call between the two may have changed something. For Codex they are "not measured" from two full test runs in a session on, for the same reason as the repeated calls | that the run was needless: a test that does not always end the same is a good reason to run it again |
| executions of semble, chunkhound and agentsview | how often a shell command of the role executed the program, read from the text of the command; `devloop agentsview` counts as agentsview | that the answer helped, or the exact number: a program that another one starts and each further round of a loop are missed, and one that the line has but never reaches, as after `\|\|`, is counted |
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
- **Not tried** on a real Paca: [the table](#what-was-tried-on-a-real-paca-and-what-was-not) says so.

With `paca.time_logging` on, the close of a merged Story also logs on it, with Paca's plugin Time Logging, how long each
step took and by which role. The steps are writing, review, filter, fixing, and the build and test and the final review of
the pull request. Each step and role gets one time log, with the note `<role>: <step>` and the date of the close in UTC.

- **Minutes:** the seconds of a step and role are added up over the whole Story and then rounded down to whole minutes.
- **What is left out:** a step and role under a minute; the stopped time, the wait for the merge, the team preparation and
  the rest; and time for which an older record names no role.
- **What it does not prove:** how long an agent worked. It is clock time as in the table, with the waiting in it. All time
  logs stand under the conductor's account, whose key the kit uses, so Paca's sums by person say nothing about a role.
- **Once:** no command tries again, and after the first failure nothing more is sent. `close` prints
  `NOT_SHOWN time logs of <KEY> on the board` and goes on. Without the plugin the line names the time logs that are
  missing; when Paca refuses or does not confirm one, it names that one and those that were not sent. When the record names
  no role for some of the time, such a line names the steps, and the other time is still logged.
- **Setting:** `paca.time_logging` is shipped `false`. The kit does not install the plugin, and it logs under no person's
  account. Paca's Dashboard reads the custom fields and not the time logs.
- **Permissions:** the key needs `projects:read`, and `tasks:read` and `tasks:write` on the Story. The role
  `Board Write Permission` has them, but time was not logged with that role yet:
  [the table](#what-was-tried-on-a-real-paca-and-what-was-not) says what was tried.

Compare two teams only on Stories of the same kind. No number is a goal for an
agent, and none goes into a message to one.

### When your change stopped the team

The conductor tells you what is different and how the team left it. You can do one of two things:

- **Set the old value back**, and tell the conductor to go on.
- **Say that your change stays**, and which one: in chat, or in a comment on the Story when the conductor has asked
  there. A comment from before the question does not count.

| You changed | Can it stay? |
|---|---|
| the status of the Story or of a subtask | Yes, until the work takes its next step: then the team sets the status again. A subtask whose work the team has just finished cannot stay like this: set the old status back, and the team sets Done. Before the merge the Story has to stand in Review, and the conductor asks you to set that. A status of the Story that the conductor finds only when it compares the board cannot stay: set the old one back |
| the assignee of an unfinished subtask of the team, to one person alone | Yes. It is that person's task then: the team does no more on it, and the merge waits until they set it to Done. What the team had already committed for it is still reviewed |
| the assignees in any other way, such as a person beside a role | No: set the old ones back |
| the status to Done before the reviews passed, or to none | No: give it another status. When you took the subtask over, set it to Done once the conductor has made it yours |
| a subtask, so that it left the Story or is no Task or Bug any more | No: undo that, or say that the subtask goes |

When you change it again, the team stops again and needs your word again. To take the conductor off the Story, or to set
the Story to Refinement, is something else: you [take it over](#take-a-story-over) or [stop
it](#your-own-work-in-a-story).

### Take a change back

Every task has an **Activity** list, which under **All activity** says who changed what and when. An entry that changed
a field has **Revert** in its menu, for everyone who may edit the task. Revert is a new change, by you, that sets the
fields of that entry to their old values, also when somebody changed them again since: look at the later entries first.
A text or an importance can be taken back at any time. For a status or an assignee of a running Story the rule above
holds.

### Two views worth saving

Both on the project's **Product Backlog** page. To add a view takes a role that may write views.

**Waiting for me**

1. **Add view**, name `Waiting for me`, layout **Table**, **Create view**.
2. Open **View settings**. On the tab **Filters** choose yourself under **Assignees**, and all but Done under
   **Statuses**.
3. On the tab **Display** set **Subtasks** to **Hidden (flat list)**, so that a subtask of yours stands on its own.
4. **Save only for me**. The view is there for everyone, but the filter is yours: each person sets their own.

**Progress by role**

1. **Add view**, name `Progress by role`, layout **Board**, **Create view**.
2. **View settings**, tab **Display**: **Column by** Status, **Swimlanes** Assignee.
3. In the menu beside the button choose **Save for everyone**.

Each role has a lane then, and a task moves from lane to lane as it goes from the developer to the reviewer and the
filter. A task with two assignees stands in one lane only: a Story that waits for you may stand in the conductor's.

## Set-up

You need a super administrator of the Paca workspace for the steps 2 to 4, and an administrator for the plugin. The
settings go into `workplace.local.toml`. Before step 1, copy `workplace.local.example.toml` to it, or add its `paca` and
`paca_receiver` tables to the one you have. Replace at once each value that says in words what belongs there; the
accounts' ids come in step 2.

`bin/devloop workplace names` prints every name that these steps ask for, as it follows from `team.name`. A team that is
not the first one on its machine begins with [the steps for a new team](#a-new-team).

1. **The project and its status Review.** Call the project `<Team> Team`, such as `Old Team`. The kit never asks for
   this name, so a project with another one can stay as it is. A new project has every status of the kit but this one.
   In the project's Settings, Task Statuses, choose **New status**: the name `Review`, the category **In Progress**.
   Put it between In Progress and Done and do not make it the default. The types Story, Task and Bug are there
   already.
2. **Seven service accounts.** Administration, Service Accounts, **New service account**: one for each role,
   with the name that `bin/devloop workplace names` prints for the role. An account's id is in the address of its page
   and goes into `paca.accounts`.
3. **One key**, for the conductor's account ([below](#the-keys)).
4. **The two roles.** Do what [the page on the roles](../setup/paca_policies/README.md#put-them-into-paca) says: it
   fills two policies with your ids, and you paste them into Paca as the roles `Board Write Permission` and
   `Board Read Permission`. Roles that have the older names go on working. What the two cannot limit is on that page too. The
   accounts join the project on its Team page, **Service account**, each with its role.
5. **The members' ids.** An account has another id as a member of the project, and that one goes into `paca.members`.
   Paca's pages do not show it. Ask with the conductor's key:

   ```sh
   curl -H "X-API-Key: $API_KEY" "https://paca.example.com/api/v1/projects/<project id>/members?page_size=100"
   ```

   In the answer `id` is the member and `service_account_id` the account.
6. **The settings** ([below](#the-settings)), then `bin/devloop workplace check`: an `ERROR` line is a wrong setting,
   a `WARN` line one that is still empty, or one that was set by hand to [another team's name](#a-new-team).
7. **The receiver and the webhook plugin**: [their page](paca-webhook-plugin.md) has the steps. Its
   `bin/devloop check` also compares the settings with the project: the statuses, the types, the members and the
   release. It also asks Paca whether the conductor may create tasks and, when the Analyst has an unassigned draft in
   Refinement, whether it may start that one. A `PERMISSIONS` line names what the role does not allow: then run
   `bin/devloop workplace policies` and [put the policy into Paca](../setup/paca_policies/README.md#put-them-into-paca)
   again. Without such a draft the line says that the start was not checked, which is no error.
   A `WARN` line of it names an agent whose account has another display name in Paca; it stops nothing,
   because the ids decide. Its `PULL_REQUESTS` line says whether pull requests are linked on the board; it is no error
   either.
8. **The team and devloop-pr-watch:** `setup/clones.sh`, which makes the roles' clones, then `bin/devloop team install`,
   then `bin/devloop team up`, then `services/pr_watch/start.sh` (or the unit beside it). Without devloop-pr-watch no
   alert comes when a Story stops. Codex asks once for each new clone whether you trust the folder: answer it in the
   agent's window ([Known issues](../README.md#known-issues)). When another kit runs on this machine,
   [the steps for a new team](#a-new-team) come first.
9. If you want one, **the Analyst**: [its page](paca-analyst.md).
10. If you want the pull requests on the board, **the repository** ([below](#connect-the-repository)).

### A new team

Each team has a kit of its own, and two kits differ only in `workplace.local.toml`. For a second team, also on the same
machine, keep this order:

1. **A copy of the kit:** clone it into a new folder, as [Setup](../README.md#setup) says, and do all that follows there.
2. **The team's name:** copy `workplace.local.example.toml` to `workplace.local.toml` and give `team.name` a name that no
   other team has, such as `old`. These settings follow from it while they are empty: `cao.session`, `cao.group`,
   `paca_receiver.name`, `watch.name` and, in the folder that `clones_folder` names, each of `clones`. Leave them
   empty: one that you set stays as you set it. `bin/devloop workplace check` warns when one that was set by hand has
   the name that another team gives it.
3. **All names of the team:** `bin/devloop workplace names` prints them, with `--json` for a program: the agents, the
   accounts, the project and the roles in Paca, the session, the group, the two programs with their units, and the
   folders. Take every name in the next steps from there.
4. **What is the team's own**, in the same file:
   - `repo`, on which [the GitHub App](github-app.md#2-install-it-on-the-repository) has to be installed too;
   - the project in Paca, with its `paca.project_id` and `paca.task_prefix`, and the ids in `paca.accounts` and
     `paca.members`;
   - the files with keys: `paca.key_file`, `paca_receiver.secret_file` and, if you use it,
     `paca_receiver.start_secret_file`;
   - another `paca_receiver.port`, when both receivers listen on the same address.

   The steps 1 to 7 of [Set-up](#set-up) say how each is made.
5. **The commands**, in the new kit's folder:

   ```sh
   bin/devloop workplace check         # the settings fit together
   bin/devloop gh_app whoami           # the App can act on the repository
   setup/clones.sh                     # one clone for each agent
   bin/devloop team install
   bin/devloop team up
   services/paca_receiver/start.sh     # or the unit beside it
   services/pr_watch/start.sh          # or the unit beside it
   ```

When `team install` says that another kit's profiles have these names, or a `start.sh` says `OTHER_KIT`, the two kits
still share a name: compare what `bin/devloop workplace names` prints in both folders.

### Why service accounts and not agents

In Paca an `agent` member is an agent that Paca runs itself: to assign a task to it starts a run. The kit's agents run
in CAO, and the assignee only shows who has the task. A service account can be assigned and starts nothing. The kit
refuses to start a Story while one of `paca.members` is anything else.

### The keys

| Key | Where it is | Who uses it |
|---|---|---|
| the API key of the conductor's account | a file with mode 0600, named in `paca.key_file` | the kit's scripts, the receiver, and the conductor's board tools |
| the webhook's signing secret | a file with mode 0600, named in `paca_receiver.secret_file`, and in Paca | the plugin signs with it, the receiver checks it |
| the address of a webhook for alerts, such as Slack's, if you use one | a file with mode 0600, named in `watch.notify_webhook_file` | devloop-pr-watch and the receiver, for each alert |
| the secret of the Analyst's tool, if you use it | a file with mode 0600, named in `paca_receiver.start_secret_file`, and a copy on the machine of the Analyst's CLI | the tool signs with it, the receiver checks it |

Make the API key on the account's page, **New key**. Paca shows it once. When it has an expiry date, the team stops on
that day. The other six accounts need no key. No key belongs in `workplace.local.toml`.

### Connect the repository

Paca reads a pull request through its plugin **GitHub** (paca-plugin-github), which an administrator installs. The kit
needs reading only, and only of the one repository in `repo`.

1. On GitHub make a fine-grained personal access token, best of a machine user that can do no more than read this
   repository. Choose only this repository, and read-only access to **Pull requests**; GitHub adds **Metadata**. Paca's
   form asks for more, also for writing: the links do not need it. The other way, **App**, is not for reading only:
   Paca makes a GitHub App that may write.
2. In the project's Settings, Git, under **Connections**, add GitHub: connect with **Access token**, available to **This
   project only**. Paste the token there and nowhere else: neither it nor another key belongs in the kit's files or in
   chat.
3. **Link a repository**: the one in `repo`, and no other. Paca then says that events from this repository aren't
   reaching it, because the token may not add a webhook. Leave it so: the kit links the pull request again after the
   merge, and Paca reads its state then.
4. On the same page, under **Automation** and there **Advanced**, switch on **Pause automation** and save. Leave Paca's
   own work on pull requests off: its automatic reviews, its answers and its merge ([why](#what-is-not-used)).
5. `bin/devloop check` says in its `PULL_REQUESTS` line whether it worked.

**An existing installation** also has to update the conductor's role, which needs the new action `git:read`: run
`bin/devloop workplace policies` and paste `conductor.json` into the role again ([the
steps](../setup/paca_policies/README.md#put-them-into-paca)). Until then the Story gets the comment instead of the
links, also when the repository is connected.

Nothing has to be restarted. While a pull request is not linked, a later `devloop story` command tries again, but not
while auto-merge is on or the Story is stopped for Refinement.

### Alerts in Slack too

By default an alert goes to one place: an issue on GitHub that mentions the person in `owner_login`. To get each alert
in a Slack channel too:

1. In Slack make an app for your workspace, switch on its **Incoming Webhooks**, add a webhook for the channel and copy
   its address. Whoever has the address can write into the channel, so it is a secret.
2. Put the address alone into a file with mode 0600. So that it does not get into the shell's history, run this, paste
   the address, and press Enter and then Ctrl-D:

   ```sh
   mkdir -p -m 700 ~/.config/devloop
   (umask 077; cat > ~/.config/devloop/alerts-webhook)
   ```

3. Name the file in `workplace.local.toml`:

   ```toml
   [watch]
   notify_webhook_file = "~/.config/devloop/alerts-webhook"
   ```

4. `bin/devloop check` prints a `FILE` line when the file is missing, empty or open to others. Then
   `bin/devloop pr_watch test-notify` sends a test alert, also as an issue, which you close. It prints for each channel
   whether it took the alert, and ends with an error when none did.

Nothing has to be restarted, in tmux or with systemd: the running programs take the setting
[at the next round](#when-a-change-takes-effect), and read the file again for each alert. When the webhook does not take
an alert, the log of the program says why, without the address.

While `watch.notify_webhook_file` is empty, the address comes from the environment variable that
`watch.notify_webhook_env` names, if the program was started with it. `watch.notify_command` is a command of your own
that gets each alert on its standard input.

### The settings

`workplace.local.example.toml` has those that you have to give. While a value still says in words what
belongs there, `bin/devloop workplace check` prints an `ERROR` for it. The empty ones come in a later step of the set-up: the
members' ids, the receiver's address, the Analyst's account. The paths are examples, and only
`bin/devloop check` looks whether the files are there.

What connects to Paca, how often and with which time limits: [connections.md](connections.md).

| Setting | What it is |
|---|---|
| `paca.enabled` | `true`. With `false` the scripts write nothing to the board and give no links, the conductor has no board tools, and `bin/devloop story open` starts a Story without asking Paca: the other settings of `paca` and `paca_receiver` need no value for it. Finish such a Story before you set `true` |
| `paca.url` | Paca's address for the kit's own calls. The conductor's key travels to it: without https only the network itself protects the key |
| `paca.web_url` | Paca's address for people, when it is another one |
| `paca.project_id`, `paca.task_prefix` | the id in the address of the project's pages; the task ID prefix in its general settings |
| `paca.key_file` | the file with the conductor's key |
| `paca.statuses`, `paca.types` | the names on your board, when you use others |
| `paca.members` | the seven members' ids |
| `paca.accounts` | the seven accounts' ids, and the Analyst's |
| `paca.custom_fields` | the keys of the custom fields for [six numbers of a merged Story](#what-a-story-took). Empty: the number is not written |
| `paca.time_logging` | `false`. With `true` the close of a merged Story [logs the time of its steps](#what-a-story-took) with Paca's plugin Time Logging, which a person has to install |
| `paca.mcp` | the MCP server of the supported release: [leave it](#the-supported-version) |
| `paca_receiver` | where the receiver listens, its files and its limits: [the table](paca-webhook-plugin.md#the-receivers-settings) |
| `paca_receiver.start_secret_file` | the file with the secret of [the Analyst's tool](paca-analyst.md#let-it-start-a-draft-that-you-approve). Empty: the Analyst can start no draft |
| `paca_receiver.read_interval_seconds` | 600: the receiver reads the board at least this often, also when a webhook got lost |
| `paca_receiver.open_within_seconds` | 900: an alert comes when the conductor has not opened a Story this long after it got it |
| `watch.remind_seconds` | 3600: the receiver tells again after this time what keeps a Story from its start, and devloop-pr-watch that a Story is stopped or [the team stands still](#the-team-stands-still-and-says-nothing), while it lasts |
| `watch.idle_team_seconds`, `watch.no_progress_seconds` | 600 and 7200: [when a team counts as standing still](#the-team-stands-still-and-says-nothing) |
| `watch.notify_webhook_file` | the file with the address of a webhook for alerts, such as [Slack's](#alerts-in-slack-too). Empty: an alert is only an issue on GitHub, unless `watch.notify_webhook_env` or `watch.notify_command` adds a channel |
| `doc_tasks.board_links` | `false` keeps Paca's address out of GitHub, that is out of the task records and the alerts there. `true` puts links in |
| `paused` | `true`: the receiver hands over no Story and tells nothing that lets one go on, only that a person stopped one or took it away, and the merge gate refuses. It takes effect [at the next round](#when-a-change-takes-effect): a hand-over or a clearing of the sessions that is going on ends first |

### When a change takes effect

Change a setting in `workplace.local.toml`, and save the file in one step. A half-written file can be valid TOML, and
then it counts as a change. So write the new file beside the old one and rename it:

```sh
cp -p workplace.local.toml workplace.local.toml.new     # then edit workplace.local.toml.new
mv workplace.local.toml.new workplace.local.toml
bin/devloop workplace check
```

devloop-paca-receiver and devloop-pr-watch read `workplace.toml` and `workplace.local.toml` again at each round:

| A change takes effect | Settings |
|---|---|
| **at the next round** of each program | all that are not in the rows below, such as `paused`, `mode`, `merge_policy`, `limits`, `paca.key_file`, and the intervals and limits in `paca_receiver` and `watch` |
| **at the next Story**: when the Stories that were open when the program saw the change are closed; with none open, at the next round | `repo`, `base_branch`, `checks`, `doc_tasks`, and of `paca`: `enabled`, `url`, `project_id`, `task_prefix`, `statuses`, `types`, `members`, `accounts` |
| **after a restart** of devloop-paca-receiver | of `paca_receiver`: `name`, `address`, `listen_on_every_interface`, `port`, `path`, `cert_file`, `key_file`, `secret_file`, `start_secret_file`; also when only what stands in one of the files is new |
| **after a restart** of devloop-pr-watch | `watch.name`, also when it is empty and `team.name` is new |
| **after a restart** of the agent `devloop-conductor` | `paca.mcp` |
| **after a restart** of the team, devloop-paca-receiver and devloop-pr-watch | `cao.session`, `cao.group`, `team.name`, and of each agent in `team`: `provider`, `model`, `effort`, `workdir`. `team.name` also changes [each setting that follows from it](#a-new-team). A new folder in `clones`, also one that follows from `team.name` or `clones_folder`, changes the `workdir` that names it |

- **A round** of the receiver begins at most 5 seconds after the last one ended, and one that clears the sessions takes
  minutes. A webhook, a request of the Analyst's tool or a comment that starts a draft does not wait for that, and gets
  the settings that were read last. A round of devloop-pr-watch is one look: the next one comes `watch.interval_seconds`
  after the last one ended, 300 by default.
- **The commands that use the settings read the files at each call**, the merge gate among them. For them nothing waits,
  also not what the programs keep for the next Story. So change the settings of all rows but the first between two
  Stories.
- **What is right only together waits together**, such as an agent's ids in `members` and `accounts`.
- **`paused`** does not break off the round that is going on: its hand-over, or its clearing of the sessions, ends
  first.
- **A program that starts takes the files as they are**, also what was waiting for the next Story.
- **An environment variable** that a setting names, such as `watch.notify_webhook_env`, has the value that it had when
  the program started. The file that `watch.notify_webhook_file` names is read again for each alert.

**To restart** a program, run its `start.sh stop` and then its `start.sh`, in `services/paca_receiver/` or
`services/pr_watch/`, or `systemctl --user restart` with its unit. `stop` finds the program by its `name`: stop it
before you change that, or the `team.name` from which an empty one follows. With systemd a new `name` needs more than
a restart: disable the old unit, and install one with the new name as the first lines of the `.service` file say. For
the team, close its session in CAO between two Stories, then run `bin/devloop team install` and `bin/devloop team up`,
and restart both programs. For the conductor alone, close it in CAO between two Stories and run
`bin/devloop team up --add-missing`.

**To change `team.name`** is more than new names for the agents: with it change the session, the group, the two programs
and the clones, that is [each setting that follows from it](#a-new-team) and is empty. Keep this order, between two
Stories:

1. Close the team's session in CAO.
2. Stop both programs while they have the earlier name: `services/paca_receiver/start.sh stop` and
   `services/pr_watch/start.sh stop`, or `systemctl --user disable --now <name>` for each unit.
3. Change the setting. `bin/devloop workplace check` says whether it is right, and `bin/devloop workplace names` prints
   the new names.
4. Run `setup/clones.sh`. A clone that follows from `clones_folder` has a new path now, and the script makes it. One
   whose path you set in `[clones]` keeps that path and stays in use; to take over the new layout for it too, empty its
   path and set `clones_folder` before you run the script.
   The script deletes nothing. Delete an older clone yourself, but only when `bin/devloop workplace names` does not
   print its folder, no `workdir` that you set names it, and it holds nothing that you still need.
5. Run `bin/devloop team install`, then `bin/devloop team up`.
6. Start both programs: their `start.sh` takes the new name by itself. With systemd install each unit under its new name,
   as the first lines of the `.service` file say.

While a Story is open, or an agent or a program with the earlier name still runs, `install`, `up` and `status` say
`REFUSED team.name was changed` and change nothing. The answer names the Story, the agents with their session, and each
program with the command that stops it under its earlier name, such as
`DEVLOOP_WATCH_SESSION=<earlier name> services/pr_watch/start.sh stop` or `systemctl --user disable --now <earlier name>`.
A program whose name you set by hand keeps it and is not named there.
**While a Story is open**, put the earlier settings back and let the Story end first. Then begin with step 1.

No Story starts either while the running team has other names than the settings. `install` prints `NOT_USED <name>` for
each profile with the earlier name and deletes none. In Paca you rename the accounts and the project yourself:
`bin/devloop check` says which name each of the seven accounts should have, and the kit never asks for the project's.

#### In the middle of a Story

- **`merge_policy`** counts for the open pull request from the merge gate's next call. devloop-pr-watch calls the gate
  at each look while auto-merge is on, and the gate turns it off when the new rules want a person. Until then GitHub
  can merge.
- **`limits`** counts from the next command that asks for the limit. The rounds so far stay counted, and a Story that
  has stopped at a limit stays stopped until you answer. `max_changed_lines` goes the way of `merge_policy`. Change
  `hard_lane_after_fixes` between two Stories: it decides who reviews a task that is being fixed.
- **What waits for the next Story** keeps its old value in the two programs, but not in the commands.

#### When a file is wrong

When a file cannot be read, or something that would take effect in this round is wrong, a program takes nothing of the
files: it goes on with the last good settings as a whole. Its log names what is wrong, and the person in `owner_login`
gets one alert from each program that finds it, `[devloop] the settings are wrong`. No second one comes before the
files are good again; one that could not be sent is tried again after 5 minutes. When the files are good again, the log
has a line, and the changes count as in the table above.

- **A mistake in a setting that waits shows later**: when the next Story would bring it, or when a program that checks
  it starts. The other changes in the file take effect until then. `bin/devloop workplace check` names it at once.
- **devloop-pr-watch checks only its own table, `watch`**, and whether the files can be read. A wrong value elsewhere it
  takes as it is; the receiver checks all settings.
- **The commands have no last good settings.** When a file cannot be read, each command that uses the settings ends with
  an error. The merge gate does too, so it cannot turn auto-merge off until the file is good.
- **Before a restart run `bin/devloop workplace check`.** Neither program starts with a file that cannot be read. With
  a mistake in it, or an empty setting that it needs, the receiver does not start; devloop-pr-watch does not start with
  a mistake in `watch`.

#### Where to see it

Each program writes into its own log, `state/devloop-paca-receiver/log.md` and `state/devloop-pr-watch/log.md`. The
lines name the settings, never a value:

| Line | What it means |
|---|---|
| `settings changed: <settings>` | these take effect now |
| `settings changed while <KEY> is open: <settings>` | comes after it for `merge_policy` and `limits`: the change is in the middle of this Story |
| `<settings>: the change waits until <KEY> is closed` | at the next Story. `settings changed: ...` comes then |
| `<settings>: the change takes effect after a restart of <what>` | the old value stays until you restart that |
| `settings changed back, nothing waits for them: <settings>` | you took a change back before it took effect |
| `the settings are wrong, the last good ones stay: <settings>; ...` | [nothing of the files is taken](#when-a-file-is-wrong). When a file cannot be read, the reason can stand there instead of the settings |
| `the settings are good again` | the files count again |
| `the settings were not read again, the last good ones stay: <error>` | the reading itself failed; the next round tries again |

After a restart the log says only that the program started: `devloop-paca-receiver started`, or
`devloop-pr-watch started, interval 300s`. The commands write no such line.

### Two addresses

| | Paca's web address | The receiver's address |
|---|---|---|
| Example | `https://paca.example.com` | `https://receiver.example.com:9890/paca` |
| Who opens it | people, and the conductor's links lead there | only Paca, from its API container, and the Analyst's tool, if you use it. Nothing is to be seen there |
| Setting | `paca.web_url`, or `paca.url` when that is empty | the webhook's URL in Paca; `address`, `port` and `path` in `paca_receiver` |
| https | your choice | **required**, with a certificate for that name that Paca's API container trusts |

`bin/devloop workplace link <KEY>` prints the link to a task as the conductor gives it, or `NO_LINK` with the reason.

### https on a private network

A certificate is for a name, so each address needs one. These are the ways; the kit prefers none.

| Way | What it needs |
|---|---|
| **A domain of your own** that points to the private address, with a certificate of Let's Encrypt through the DNS-01 challenge | a domain, and best a DNS provider with an API, because the challenge is a TXT record that is written anew for each renewal. Nothing has to be open to the internet. Let's Encrypt warns of the provider's API key on the web server: give it few rights, or renew on another machine. Nobody has to install anything to trust the certificate |
| **An internal certificate authority** | every machine from which people open Paca, the kit's machine and Paca's API container have to trust it. For the container see `SSL_CERT_FILE` on [the plugin's page](paca-webhook-plugin.md#steps); for the conductor's MCP server set `NODE_EXTRA_CA_CERTS` in the conductor's environment |
| **The reverse proxy of your VPN's provider** | the provider's service, and that Paca's server reaches it. It brings a name and a certificate. A page that asks for a login must not stand before the receiver: the plugin cannot log in |

- **A VPN's DNS name alone may come without a certificate.** NetBird gives every machine a name; its documentation on
  DNS mentions no certificate for it.
- **NetBird's Reverse Proxy is in beta, and a service is public on the internet unless you restrict it**, by a login, by
  address, or to machines of your own network ("NetBird-Only Access", which its shared cloud clusters do not offer).
- The receiver reads its certificate when it starts: start it again after a renewal.

The facts about [Let's Encrypt](https://letsencrypt.org/docs/challenge-types/) and
[NetBird](https://docs.netbird.io/manage/reverse-proxy) were read in their documentation on 25 December 2026. None of
the three ways was tried here.

### Plugins run on the conductor's machine

When the conductor starts, Paca's MCP server loads the MCP module of **every enabled plugin** of your Paca and runs it
on that machine, with the conductor's key in reach. In Paca only an administrator may enable a plugin: enable only those
that you trust. `commands/paca_mcp.py` hides a plugin's tools, but cannot stop its code. This was read in the source and not
tried.

`paca.mcp.version` pins the npm package and not what it depends on, and `npx` may download both at the first start.

## What is not used

| Of Paca | Why not |
|---|---|
| Its own agents for code (a task assigned to an `agent`) | they would work past the kit's reviews. Only the Analyst runs in Paca, and it writes no code |
| Its automatic reviews (an agent's Git tab, **Review every pull request**) | the merge gate counts only the kit's own reviews, each tied to one commit. Leave the switch off |
| Its answers on GitHub (a mention, the label `paca`, feedback or a failed check on a pull request) | the kit's developers do every fix, and the kit's reviews follow. **Pause automation** in the project's Git settings stops these, and the automatic reviews too |
| The automation action **Git: Merge Pull Request** | one place decides on a merge, `commands/merge_gate.py`. The action knows none of the gate's conditions |
| Automatic assignment (the assignee **Auto**, by Jev AI) | an assignment to the conductor is your order to start. No program should give it |

The same goes for an automation that sets the status or the assignees of the team's tasks: the team takes it for a
person's change, and stops.

## When the conductor cannot go on

### It stopped and says why

It tells you in chat, and devloop-pr-watch sends an alert, again every `watch.remind_seconds` while the stop lasts, with
the reason and what is needed: an issue on GitHub that mentions the person in `owner_login`. By default it goes nowhere
else; you can [add Slack](#alerts-in-slack-too) or a command of your own. The reason and the note also stand in a
comment on the Story. It is no question, and no comment answers it. There is none when the team asks you a question, as
that comment is the question, or when you stopped the Story yourself with Refinement.

| Reason | What it waits for |
|---|---|
| `HUMAN_DECISION` | your answer. When it waits for a task of yours, set that to Done and answer too |
| `HUMAN_APPROVAL` | an approver's review of the newest commit, on GitHub |
| `DEPENDENCY` | work in another project |
| `INFRASTRUCTURE` | the repair of the build machine, the network, a permission or a setting |
| `AGENT_FAILURE` | an agent that is gone or does not answer: bring it back, as below |
| `RETRY_LIMIT` | your decision after too many rounds of fixes; the conductor adds what it recommends |
| `AFTER_MERGE` | your check after the merge: set that task to Done |
| `REFINEMENT` | the status that the Story had: you or somebody else set it to Refinement. Set back the one that the note names |

Four things reach the conductor by themselves: an answer on the Story, an approval on GitHub, your task for after the
merge set to Done, and the status set back after Refinement. For the others tell it in chat when the cause is gone.

After `BOARD_REFUSED` the line says why:

- *The team left it with …*: set the task back to exactly that, or [say that your change
  stays](#when-your-change-stopped-the-team).
- *Set its … to go on*: set that one value.
- *paca 403* on a subtask that is assigned only to an account outside the team, such as the Analyst's: take that account
  off. On one that stands in Refinement: move it to Todo. Do both when both are so, and change nothing else on it.
- Paca refused the write for another cause, such as a permission: repair that, and leave the task as it is.

Then tell the conductor to go on.

### It does not answer at all

The conductor is the only agent that changes the board, so you mark the Story yourself.

1. `bin/devloop team status` shows each agent. The kit never restarts one.
2. If it takes longer and the Story has not stopped already, set it to **Refinement** and write a comment that says
   `AGENT_FAILURE` and which status it had. Leave the conductor as its assignee, or you take the Story over. Leave a
   Story that has stopped as it is: a comment there can count as the answer to its question.
3. Bring the agent back: `bin/devloop team up` when the whole team is gone, `bin/devloop team up --add-missing`
   when one role is.
4. If you changed the status, set it back. Tell the conductor in chat that the agent is there again. It finds
   its place with `bin/devloop story next`.

### A Story waits for the clearing

The person in `owner_login` gets one alert for a continuous wait, also when its reason changes, and a separate one when
the clearing fails. Each comes again every `watch.remind_seconds`, an hour by default, while the Story waits, with the
reason of that time; the receiver's log has the latest:

| Alert | What happened | What to do |
|---|---|---|
| `<KEY> was not started: the sessions were not all cleared` | It says how many of the seven were cleared, at which role it stopped and why. When it stopped at the conductor, that may be what could not be saved. It is not tried again for this Story | Look at that session, then run `bin/devloop clearing skip --by <your name>`: the Story starts without another clearing |
| `<KEY> still waits for the clearing of the sessions` | It has waited for `open_within_seconds`, 15 minutes by default. The alert says for what: an agent that works, a message that did not arrive, an answer of the conductor | Look at that session: the clearing goes on by itself when the cause is gone. Or run the same command |

The receiver's log, `state/devloop-paca-receiver/log.md`, has a line for each session that was reached,
`clearing <id>: <role> cleared at <time>` (`sending` or `empty` where it failed), and one for the whole:
`clearing <id>: cleared 7/7`, or `failed` with the number, the role and why. When the conductor could not save, it only
says `<KEY> waits: clearing <id> failed`. After `skip` it says `<KEY> goes without a clearing`, and whose mark that was.

### The team stands still and says nothing

devloop-pr-watch alerts the person in `owner_login`, and again every `watch.remind_seconds` while it lasts, when

- a Story could have started for `watch.idle_team_seconds`, 10 minutes, and none is open. The alert says what is known
  of the reason. The clearing before a Story may take `paca_receiver.open_within_seconds`;
- a Story is open and not stopped, and for the same time no agent worked and its record got no entry. Not while GitHub
  has the next step: a required check that runs, or auto-merge that is on;
- the record of such a Story got no entry for `watch.no_progress_seconds`, 2 hours, whatever the agents do.

None comes for a cause that another alert has told, while the kit is `paused`, or for a waiting Story after
`services/paca_receiver/start.sh stop`. `systemctl stop` leaves no mark of that, so with systemd the alert comes all the
same.

**No alert can tell you** that devloop-pr-watch itself is dead, alone or with the receiver, that the machine is off, or
that no channel for alerts works. When nothing moves and no alert came, run `services/pr_watch/start.sh status`, and
`bin/devloop pr_watch test-notify`.

### What nobody tells the conductor

Say these in chat:

- your own task for before the merge is Done, when the team asked no question about it; also one that was still open
  when somebody merged the pull request by hand;
- you wrote a comment on a Story when the team had asked nothing, unless the comment [started a draft](#drafts).

To give a Story up, tell the conductor: it writes why on the Story and leaves it in Refinement with itself as the only
assignee. It is no draft then, and it never starts again.

## The supported version

One release: **v0.24.0**, with the plugin paca-plugin-webhook v0.2.1. `bin/devloop check` says when the server
runs another. So a newer Paca needs a change of the kit first. What to compare with the new release before that:

- the numbered assumptions at the head of `shared/paca/api.py`, and those in `commands/paca_mcp.py` (the names and the fields of
  the MCP server's tools) and in `services/paca_receiver/board_webhook.py` (the form of a webhook);
- the assumptions on [the page on the roles](../setup/paca_policies/README.md#assumptions);
- the steps on [the plugin's page](paca-webhook-plugin.md), [the Analyst's page](paca-analyst.md) and this one.

## What was tried on a real Paca, and what was not

**Seen** means: seen on a real Paca v0.24.0, in trials with the kit as it was before its code was put in order, up to
274e7ce. The present code was tested with stand-ins only and has not run yet as an installed kit with a real Paca and a
real CAO.

| Part | State |
|---|---|
| a whole Story, from Todo and the assignment to the merge | seen, two Stories |
| the webhook, the receiver, the hand-over of a Story | seen |
| the clearing of all seven sessions before a Story | seen twice, 7 of 7, each window checked by a person's eye |
| the repackaged webhook plugin | seen, installed over the API |
| the two roles: what they allow | seen |
| the two roles: what Paca refuses because of them | **not tried** |
| the real MCP server behind `commands/paca_mcp.py` | seen; the modules of plugins in it were not looked at |
| the team started through a real CAO, its statuses and its inbox | seen |
| `bin/devloop check`, the server's release, the kinds of members | seen |
| what `bin/devloop check` asks about the conductor's permissions, and the list of the Analyst's drafts for it | **not tried**, read in the source of v0.24.0 |
| the Analyst over ACP, made by hand: chat, drafts, its refusal to start one | seen |
| the Analyst's import from the bundle; the ways LLM and Provider CLI | **not tried** |
| an answer to a question, a takeover, a stop through Refinement and the way back, a person's change that stays, a subtask put right after Paca refused it | **not tried** |
| a write refused over the task's version, a list of more than one page | **not tried** |
| the link `<web address>/<KEY>`, opened by a person | **not tried** |
| the numbers of a merged Story in custom fields: the read of the fields and the write | **not tried**, read in the source of v0.24.0 |
| the time logs of a merged Story | the request was tried on a throwaway Paca, with a key that may read projects and read and write tasks. **Not tried**: the role `Board Write Permission`, and the answers when the plugin is missing or refuses, which were read in the source of Paca and of the plugin's release 0.2.5 |
| how a comment of several lines is shown | **not tried**, read in the source of v0.24.0 and of BlockNote 0.48.1, which its web app pins: [see below](#how-a-comment-of-several-lines-is-shown) |
| the systemd units; the views and Revert; the set-up steps on Paca's pages (done over the API instead) | **not tried** |
| new since then: the start of a draft by the Analyst's tool and by a comment, a changed setting while the programs run, the Analyst's clone that updates itself, the links to the pull request | **not tried** on a real Paca |

Not tried either:

- [connecting the repository](#connect-the-repository) with a token that only reads, and the comment instead of the links;
- the way back from Refinement after devloop-pr-watch's note with `AGENT_FAILURE`;
- what the receiver tells the conductor beyond the hand-over of a Story;
- the names of the roles and the ids of the accounts of members, as `shared/paca/api.py` reads them;
- everything else on [the Analyst's page](paca-analyst.md), but for what that page itself says was tried.

An earlier trial by hand showed how Paca reads and writes tasks and how the plugin sends. What [the plugin's
page](paca-webhook-plugin.md) marks as tried comes from it.

The clearing of the sessions depends on CAO and not on Paca. Besides the two clearings of the whole team, a trial through
CAO, once for each of the two programs and with one agent, showed: `/clear` emptied a session whose turn had ended, and
the agent kept its terminal, its role and its inbox. Only read in CAO's source: how to tell that a session is ready, and
what a person's typing in a window changes. The head of `commands/clearing.py` has the rest.

### How a comment of several lines is shown

This was read in Paca's source at v0.24.0 and not tried. The way to Paca decides it:

- **Through Paca's MCP server**, as the conductor posts the Result Summary: the text is read as Markdown. `addTaskComment()`
  in `apps/mcp/src/api/task-extended-client.ts` makes blocks of it with `markdownToBlocknote()` in
  `apps/mcp/src/utils/converters.ts`. Lines that follow each other without an empty line become one paragraph, with a space
  in place of each line break. Each item of a list becomes a block of its own, so the Result Summary is a list. GitHub
  shows the same text as a list too.
- **Over the API**, as the kit posts the table "What ... took" and the reason for a stop: Paca keeps the text as it is.
  `activity-item.tsx` in `apps/web/src/components/projects/interactions/task-detail/` puts it whole into one paragraph with
  `textToBlocks()` in `apps/web/src/components/shared/comment-blocknote.tsx`. BlockNote makes a `<br>` of each line break in
  it (`styledTextToNodes()` in `src/api/nodeConversions/blockToNode.ts` of `@blocknote/core`) and keeps the spaces at the
  start of a line (`white-space: pre-wrap` in `src/editor/Block.css`). So each line stands on its own line, with its
  indentation, and an empty line stays. Markdown in such a text is shown as it is written.
