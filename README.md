# cao-devloop-kit-paca

A Story-to-merged-pull-request loop for [CLI Agent Orchestrator (CAO)](https://github.com/awslabs/cli-agent-orchestrator):
a person asks for a Story in chat or on a Paca board, seven fixed agents build it, every task is built,
reviewed and filtered in one of two lanes (normal or hard), every pull request is built and tested by
Codex and checked against the Story's acceptance criteria by the conductor, the merge is decided by code
and done by GitHub, and the result goes back to the Story.

This is a fork of [jedikim/cao-devloop-kit](https://github.com/jedikim/cao-devloop-kit), and it works on a
[Paca](https://github.com/Paca-AI/paca) board only: [docs/paca.md](docs/paca.md).
The kit is a variant of CAO's [`examples/showcases/super-agent`](https://github.com/awslabs/cli-agent-orchestrator/tree/main/examples/showcases/super-agent).
What is kept and what changed: [docs/compared-with-super-agent.md](docs/compared-with-super-agent.md).
"You" on this page is the person in `owner_login`: the agents commit with your GitHub account, and
alerts go to you.

<p align="center"><img src="docs/architecture.svg" alt="The team with its models, GitHub, Paca, devloop-paca-receiver and devloop-pr-watch" width="100%"></p>

The same, as text:

```
   a person: asks the conductor in chat, or assigns it a Story on the Paca board
                     │   devloop-paca-receiver (no model tokens): one Story at a time, and people's answers
                     ▼
      ┌─────────────────────────────┐
      │  conductor                  │  Claude Code · Claude Fable 5.2
      │  Story → subtasks           │  for each task: an approach and a lane;
      │  acceptance review · gate   │  acceptance review, merge gate (as the GitHub App)
      └─────────────────────────────┘
          │ CAO send_message        ▲ wake: GitHub events · agent health
          ▼                         │
                 developer          reviewer            filter
               ┌─────────────────┬───────────────────┬───────────────────┐   ┌───────────────────────┐
  normal lane  │ Opus 5.6        │ GPT-6.3-Astra     │ Sonnet 5.6        │   │ devloop-pr-watch      │
               │ (medium)        │ (medium)          │ (low)             │   │ no model tokens,      │
               ├─────────────────┼───────────────────┼───────────────────┤   │ every 5 min: GitHub,  │
  hard lane    │ Opus 5.6        │ GPT-6.3-Astra     │ Opus 5.6          │   │ each agent's status;  │
               │ (xhigh)         │ (high)            │ (medium)          │   │ a stopped Story or a  │
               └─────────────────┴───────────────────┴───────────────────┘   │ conductor in trouble  │
                code · fixes       reviews each         keeps the review's    │ → alerts you directly │
                opens the PR       commit; hard lane:   blockers that hold    └───────────────────────┘
                                   PR build and test
   your account      the GitHub App (bot): commit statuses, check runs, reviews, alerts
```

## The team

| Role | CLI | Model · effort | Does | On GitHub as |
|---|---|---|---|---|
| `devloop-conductor` | Claude Code | Claude Fable 5.2 (`claude-fable-5-2`), effort: the model's default | takes the next Story from the board, splits it into subtasks, gives each an **approach** (how to build it in this repository) and a **lane**, routes it, gives the **acceptance review** of the pull request, runs the merge gate, returns the result | the App: review + `fable/final-review` check |
| `devloop-developer` | Claude Code | Claude Opus 5.6 (`claude-opus-5-6`), effort medium | the code and every fix of the **normal** tasks, one Task or Bug at a time; opens the pull request | your account: commits, pull request |
| `devloop-developer-hard` | Claude Code | Claude Opus 5.6, effort xhigh | the code and every fix of the **hard** tasks | your account: commits |
| `devloop-reviewer` | Codex CLI | GPT-6.3-Astra (`gpt-6.3-astra`), effort medium | **reviews** each commit of the normal tasks | the App: `devloop/review` status |
| `devloop-reviewer-hard` | Codex CLI | GPT-6.3-Astra, effort high | reviews the hard tasks; **pulls, builds and tests** every pull request; advice | the App: `devloop/review` status, `codex/build-test` check |
| `devloop-filter` | Claude Code | Claude Sonnet 5.6 (`claude-sonnet-5-6`), effort low | after each review of a normal task, **keeps the blockers that hold** and drops the rest with a reason | the App: `devloop/review-filter` status |
| `devloop-filter-hard` | Claude Code | Claude Opus 5.6, effort medium | the same for the hard tasks | the App: `devloop/review-filter` status |

**Two lanes.** The conductor puts each task in one lane, and that lane's developer, reviewer and
filter do it. A task is hard when it keeps state, depends on time or order, moves money or points,
touches security, can lose data, or joins many parts of the code; when the conductor cannot tell, it
is hard. A normal task that needed `limits.hard_lane_after_fixes` fixes has its later reviews and
filters done by the hard lane.

Models and reasoning effort are set per role in [`workplace.toml`](workplace.toml) (`team.<role>.model`,
`team.<role>.effort`). CAO starts each CLI with `--model` and reports whether it was honored
(`bin/devloop team status`). The effort goes into the role's profile: Claude Code gets `--effort`, Codex
`model_reasoning_effort`; a role without `effort` runs at its model's default. A change takes effect
for an agent launched after `bin/devloop team install`. The team is launched once
and then only reused: nothing in the kit creates, restarts or deletes an agent.

## The loop

```mermaid
flowchart TD
    U([a person]) -->|"asks the conductor in chat,<br/>or assigns it a Story"| B[Paca board<br/>a Story in Todo or Backlog]
    B --> RC[devloop-paca-receiver<br/>one Story at a time]
    RC --> C1[conductor · Fable 5.2<br/>takes the Story<br/>2-5 subtasks, each with a lane]
    C1 --> T[next Task or Bug<br/>conductor writes its approach]
    T -->|risky| AD[devloop-reviewer-hard · Astra high<br/>what breaks this design?]
    AD --> D1
    T --> D1[the lane's developer<br/>Opus 5.6 medium · xhigh<br/>implement + prove the tests<br/>commit · push]
    D1 --> R1{review<br/>the lane's reviewer<br/>Astra medium · high}
    R1 -- "PASS or FAIL" --> FI{the filter<br/>Sonnet 5.6 low · Opus 5.6 medium<br/>keeps the blockers that hold}
    FI -- FAIL --> F1[the task's developer fixes<br/>new commits]
    F1 --> R1
    FI -- PASS --> TD[done<br/>on the board · its statuses on its commit]
    TD -->|more| T
    TD -->|all done| PR[developer opens the pull request<br/>or refreshes its task records]
    PR --> V{verify · devloop-reviewer-hard<br/>pull · build · test}
    V -- FAIL --> FP[a new Bug,<br/>a subtask of the Story]
    FP --> T
    V -- PASS --> FR{acceptance review<br/>conductor · Fable 5.2<br/>each criterion: code and test}
    FR -- REQUEST_CHANGES --> FP
    FR -- APPROVE --> G{devloop merge_gate}
    G -- ARM --> AM[GitHub auto-merge<br/>squash, pinned to the head]
    G -- WAIT / HOLD --> C1
    G -- "too large, or marked by an approver" --> HA[a person approves<br/>this commit on GitHub]
    HA --> G
    AM --> M([merged → a person's last check, if any<br/>→ Result Summary → Done on the board])
```

A fix always goes back through the review and the filter, and so does a fix made while the pull
request is open. Every round is counted; past the limit in `workplace.toml` (`limits`) the conductor
stops and asks you.

### One task, message by message

```mermaid
sequenceDiagram
    autonumber
    participant C as conductor<br/>Fable 5.2
    participant D as the lane's developer<br/>Opus 5.6
    participant X as the lane's reviewer<br/>GPT-6.3-Astra
    participant R as the lane's filter<br/>Sonnet 5.6 · Opus 5.6
    participant G as GitHub
    Note over C: reads the code, writes the approach,<br/>devloop story task … --status implementing → to=<role>
    C->>D: TASK DEV-13 story=DEV-12 branch=story/DEV-12-... + goal, acceptance, APPROACH
    D->>G: push commits "DEV-13: ..."
    D->>C: DONE DEV-13 base=… head=…
    C->>X: REVIEW DEV-13 … base=… head=… + goal, acceptance
    X->>G: status devloop/review (App)
    X->>C: REVIEW DEV-13 PASS|FAIL head=… report=…
    C->>R: FILTER DEV-13 … base=… head=… review=… (+ the report)
    R->>G: status devloop/review-filter (App)
    R->>C: FILTER DEV-13 PASS|FAIL head=… report=…
    Note over C: commands/story.py refuses "done" unless the review is<br/>recorded and the filter passed on that exact head
```

The conductor reads the code before each task and writes an approach of five to ten lines: how this
repository already does such things, which files to change, what to reuse, how to test it, and what
not to add. It holds no code, and the reviewer does not get it: the review judges the result.
After every review, passed or failed, the filter weighs each blocker of the report on the same
commit: it keeps what it can reach and drops the rest with a written reason. The developer gets that
one list; the conductor sees the drops in the report and in the comment on the task. Who looks
at what, what was measured, and how to tune it: [docs/team-balance.md](docs/team-balance.md).

### The pull request

```mermaid
sequenceDiagram
    autonumber
    participant C as conductor<br/>Fable 5.2
    participant D as devloop-developer<br/>Opus 5.6 medium
    participant X as devloop-reviewer-hard<br/>GPT-6.3-Astra high
    participant G as GitHub
    participant W as devloop-pr-watch
    C->>D: OPEN_PR story=DEV-12 branch=…
    D->>G: gh pr create (your account)
    D->>G: devloop story_doc write · "What changed" · commit "DEV-12: task records"
    D->>C: PR_OPENED pr=N head=…
    C->>G: review record comment (App)
    C->>X: VERIFY pr=N … head=… (board: Review)
    X->>G: fetch pull/N/head · the checks that AGENTS.md names
    X->>G: check run codex/build-test (App)
    X->>C: VERIFY pr=N PASS head=…
    C->>G: acceptance review: APPROVE + check run fable/final-review (App)
    C->>G: devloop merge_gate --arm → gh pr merge --auto --squash --match-head-commit
    G-->>G: branch protection: CI test, codex/build-test,<br/>fable/final-review, 1 approval
    W->>G: reads every 5 min
    W->>C: DEVLOOP WATCH … GITHUB merged
    C->>C: Result Summary, a comment on the Story
    C->>G: the same comment on the pull request (App)
    C->>C: Done on the board · devloop story close
```

## devloop-pr-watch: GitHub and agent health every 5 minutes

`services/pr_watch/watch.py` watches GitHub and the agents. It costs no model tokens and never touches
an agent: it wakes the conductor, or tells you. On GitHub it only writes alerts, and has the merge gate
turn auto-merge off when a condition no longer holds.

```mermaid
flowchart LR
    subgraph tick[devloop-pr-watch · every 5 min]
      GH[GitHub, as the App<br/>merged · closed · conflict<br/>check failed · people's comments<br/>a person's approval given or withdrawn<br/>ready for the gate · armed but not merging]
      H1[terminal gone<br/>at once]
      H2[waiting for a human answer<br/>at once]
      H3[idle, last request unanswered<br/>10 min]
      H4[processing, no output change<br/>15 min]
      H5[conductor itself in trouble]
      H6[a Story stopped and waits for a person,<br/>or the team stands still: again every hour]
    end
    GH --> C[conductor inbox]
    H1 --> C
    H2 --> C
    H3 --> C
    H4 --> C
    H5 --> Y([you: an issue by the App<br/>that @-mentions you,<br/>+ optional webhook])
    H6 --> Y
    C -. a worker is stuck .-> Y
```

| Check | Every | Reported | Read from CAO |
|---|---|---|---|
| GitHub changes | 5 min | to the conductor | — (GitHub API: merged, closed, conflict, failed check, comments and change requests by you or an approver, an approver's approval given or withdrawn, the approval label, ready for the gate, an approval GitHub does not count, armed and mergeable but still open after a whole interval) |
| every agent's status | 5 min | — | `GET /terminals/<id>` |
| terminal gone | at once | to the conductor | the session's terminal list |
| waiting for a human answer | at once | to the conductor | `status = waiting_user_answer` |
| idle without reporting | 10 min | to the conductor | `idle`/`completed`, and the conductor's last request has no reply in its inbox |
| processing with no change | 15 min | to the conductor | `processing`, `output_generation` unchanged |
| the conductor itself | at once / 10 min | **to you directly** | the same checks, plus "idle after a message it did not act on" |
| devloop-pr-watch cannot reach GitHub or CAO | 5 / 2 ticks in a row | to you directly | — |
| a Story could start and none is open, or one is open and nobody works | 10 min | to you directly | the agents' status; the rest is in the files of `devloop-paca-receiver` and in the Story's record |
| an open Story makes no progress, whatever the agents do | 2 h | to you directly | — |

An alert for you is an issue on GitHub that @-mentions you. It comes [in Slack too](docs/paca.md#alerts-in-slack-too)
when `watch.notify_webhook_file` names a file with mode 0600 that has the address of a webhook.
`bin/devloop pr_watch test-notify` sends a test alert and prints which channel took it.

A finding is sent once, then again every 30 minutes while it lasts; a stopped Story and the last two rows every hour.
No alert comes when both programs are dead, the machine is off or no channel works:
[more](docs/paca.md#the-team-stands-still-and-says-nothing). While no Story goes on, because
every open one is stopped or none is open, the conductor gets a line about an agent that stays the
same only once, and once more as soon as a Story goes on. Wakes are written ahead to
`state/devloop-pr-watch/pending.jsonl` and removed only after CAO confirms delivery.

## The merge gate

`bin/devloop merge_gate --story KEY` fetches everything fresh and prints one decision. `--arm` turns on
GitHub's own auto-merge only on `ARM`, and turns it off when a condition no longer holds; GitHub
merges once its branch protection agrees. `--disarm` turns it off when the Story stops. `--rearm`
turns it off and on again only on `STALLED`.

| Decision | When |
|---|---|
| `ARM <head>` | open, not draft, base branch, authored by you; every task of the team done with `devloop/review` set and `devloop/review-filter` = success on its last commit; a person's task Done, unless it comes after the merge; nothing but the task records changed outside those reviewed commits; on the board the Story and its subtasks are as recorded; the App approved this exact head; every required check green; no conflict; ≤ `max_changed_lines`, or approved by a person |
| `WAIT_HUMAN_APPROVAL` | all of that, but more than `max_changed_lines` lines or marked `human-approval` by an approver, and no approver has approved this exact head |
| `WAIT` | checks running or missing, approval not on this head, mergeability unknown, already armed |
| `HOLD` | a task review missing, a check failed, code that no task review covers, auto-merge switched off by a person, the board not as recorded or not readable, the Story stopped, changes requested, a comment by you or an approver not yet acknowledged, a conflict, the App's approval not counted by GitHub, the Story's task records missing |
| `STALLED <head>` | armed, every condition holds and GitHub reports it mergeable, yet it is still open: auto-merge is re-checked only on new events, so a change outside the pull request (such as an App permission) leaves it waiting |
| `ESCALATE_SIZE` | otherwise ready, but too large, and no approver is named in `merge_policy.approvers` |
| `DENY` | paused, not yours, draft, wrong base, closed |

## The board: ask, and get the result back

People and the team share one project in Paca. A person asks the conductor in chat, and it writes the
Story; or a person assigns a Story to the conductor on the board. `services/paca_receiver/` gets Paca's webhooks,
reads the board and hands the conductor one Story at a time. It also tells the conductor when a person
answered a question or took a Story over. The Story's status and the assignees of its subtasks show where
the work is; a subtask assigned to a person is theirs. When the repository is connected in Paca, the pull request is
linked in the section "Pull requests" of the Story and of each subtask of the team; otherwise its address is a comment on
the Story. The comment that ends a subtask links its reviewed commit. At the end the Result Summary (pull request,
verified commit, tests) is a comment on the Story, and the Story is Done.

- Working with the team, the set-up, the settings, what to do when it stops: [docs/paca.md](docs/paca.md)
- Paca's webhook plugin and the receiver: [docs/paca-webhook-plugin.md](docs/paca-webhook-plugin.md)
- What the team's accounts may do in Paca: [setup/paca_policies/README.md](setup/paca_policies/README.md)
- An agent in Paca that writes drafts with people (optional): [docs/paca-analyst.md](docs/paca-analyst.md)

## The sessions are cleared before each Story

Before each next Story `devloop-paca-receiver` empties the sessions of all seven agents, so that no Story starts with
what is left of the one before. It waits until the last Story is closed and no agent is busy. It first asks the
conductor to save what only its session knows: plans as draft Stories on the board, standing instructions in a notes
file on this machine. The Story is handed over only when all seven sessions are cleared; otherwise you get an alert. A
person can say "do not clear now" for the next Story. Without a receiver nothing is cleared.
Details: [docs/paca.md](docs/paca.md#the-sessions-are-cleared-before-each-story).

## Task records

Every Story's pull request also adds `doc-tasks/<STORY>-<slug>/` to the repository: a Story page
(key, pull request, why, acceptance criteria, work items, everything the reviews found) and
one page per Task or Bug (what changed, each review round, the full review reports). A script
writes every fact from the conductor's records; the developer writes only a few lines of "What
changed" per task. The pages are plain Markdown, and are reviewed and merged with the code. The merge
gate holds until they are there.
Details: [docs/doc-tasks.md](docs/doc-tasks.md).

## Search tools in AGENTS.md (optional)

Agents use a tool only when the file they read at the start says that it is there.
`commands/agent_tools.py` writes a marked section into the repository's `AGENTS.md` (and `@AGENTS.md`
into `CLAUDE.md`), with the moment to use each one, for [semble](https://github.com/MinishLab/semble) and
[ChunkHound](https://github.com/chunkhound/chunkhound), and a git-ignored file of the conductor's own for
semble and ChunkHound in its clone and [AgentsView](https://github.com/kenn-io/agentsview). Each role is told only about the tools it has.
`check` finds what went stale: a new tool version, a dropped option, changed settings. The conductor
runs it once per Story and makes the repair a Task. Off by default:
[docs/agent-tools.md](docs/agent-tools.md).

## Setup

Requirements: a CAO server (2.6+ from `main`) with Claude Code and Codex CLI, `gh` signed in as the
repository owner, the Python that `.tool-versions` names (standard library only), `openssl`, `tmux`, a GitHub App
([docs/github-app.md](docs/github-app.md)), a Paca v0.24.0 server, and `npx` for Paca's MCP server.

```sh
git clone https://github.com/eunhyechoicode/cao-devloop-kit-paca && cd cao-devloop-kit-paca
cp workplace.local.example.toml workplace.local.toml      # only once: a second copy overwrites your settings
```

Both settings files are TOML. The setting `limits.pr_fix_rounds` is the key `pr_fix_rounds` under the head `[limits]`; each
head stands only once in a file, so add a key under the head that is there.

Fill in your repository, App, CAO and `clones_folder`, the folder in which each agent gets its clone, and do the steps
1 to 6 of [docs/paca.md](docs/paca.md#set-up): they fill in the Paca settings and end with
`bin/devloop workplace check`. Then:

```sh
python3 -m unittest discover -s tests -t .                # unit tests, no network
bin/devloop gh_app whoami                                 # the App can act on the repository
setup/clones.sh                                           # one clone per working agent
```

The tests run from the kit's folder, and so does one test file alone, for example
`python3 -m unittest tests.shared.paca.test_paca_api`.

Then the steps 7 and 8 there: the receiver with Paca's plugin, the team, and devloop-pr-watch.
`bin/devloop team status` shows the status and the model of each agent.

Start with one small Story: open the conductor's window (`tmux attach -t cao-devloop`, window 0, or the
CAO web UI) and ask for it. The session follows from `team.name`, which is `devloop` unless you changed it:
`bin/devloop workplace names` prints it with all other names. [A new team](docs/paca.md#a-new-team) needs a kit and a
name of its own. For example:

```
Write a Story for <what you want> and take it through the whole devloop. Only this one Story.
Tell me here when it is merged, or as soon as you need me.
```

A Story in Todo or Backlog that a person assigns to the conductor, and to no person, starts without a
word in chat when it is its turn: [Ask for a Story](docs/paca.md#ask-for-a-story).

### After an update of the kit

The commands moved from `bin/` to `commands/`, devloop-pr-watch and the receiver to `services/`, the profiles'
templates, the playbooks and the Analyst to folders of `agents/`, and `clones.sh` and the policies to `setup/`. The old
paths are gone.
What was started or installed before its move still uses them: each installed profile for its playbook, the
conductor's for its board tools too, a running devloop-pr-watch for the merge gate and for `gh_app`, and an installed
unit for its program. The seven roles have lost the team's word, such as `developer-hard`; profiles and windows in CAO
keep it: `team.name` and the role make that name, and the setting `profile` is gone. With an old role or a `profile`
in your settings each command that reads them stops, and neither program starts, until step 2 is done. A program that
runs goes on with [the last good settings](docs/paca.md#when-a-file-is-wrong) and says so once.

**This update needs `bin/devloop workplace convert`, `bin/devloop team install` and a new start of the team**, also when
your settings and profiles have the new names already: the running agents count as from before until the team is
started anew, and no Story starts until then.

So update between two Stories: the last one is closed, no pull request waits for its merge, and no Story is about to
start. One is, while `state/clearing.json` is there and its `state` is `asked`, `saved` or `clearing`: update after that
one. If Stories wait in the queue, stop the receiver while the last one still runs: then none follows it, and you tell
the conductor yourself what you answer or stop on the board. Do these steps in the kit's folder. Edit a file by hand
only when step 2 says so.

1. Stop the two programs before the update: `pr-watch/start.sh stop` and `paca-receiver/start.sh stop`. With the units
   it is `systemctl --user stop devloop-watch devloop-paca-receiver`. A kit that has `services/` already uses
   `services/pr_watch/start.sh stop` and `services/paca_receiver/start.sh stop` instead. The session and the unit
   `devloop-watch` are called `devloop-pr-watch` now: a kit that has this name already stops that one. The new
   `start.sh stop` does not find the old one. When it still runs, step 2 prints a line that begins with
   `OLD_PROGRAM devloop-watch` and says how to stop it, and the new one does not start.
   In a team with another `team.name` the units can have other names, and a unit with one of these names can be another
   kit's. `grep -lxF "WorkingDirectory=$PWD" ~/.config/systemd/user/*.service` prints those of this kit: stop these, and
   note their names for step 4.
2. Update the kit's folder, then bring your settings over: `bin/devloop workplace convert`. It is the same command
   whether they are JSON or TOML, and it says `ALREADY` and changes nothing when all is up to date. It writes
   `workplace.local.toml` with the new names (`RENAMED`, or `CONVERTED` from JSON) and without each `profile`
   (`REMOVED`, with the name that the agent will have in CAO when it is another one), brings the names into
   `state/team.json` and `state/clearing.json` too, and prints only names. When it writes the settings, the old file
   stays as `workplace.local.json.old` or `workplace.local.toml.old`. When only `state/clearing.json` has old names, it
   says `RENAMED the roles in state/clearing.json` and changes nothing else. When it says `REFUSED` and names what to
   change by hand, first copy the file that you will change, then change it and run the command again.
   Right after it run `bin/devloop workplace check`, because a setting that passed before can be refused now. A token
   file, `cao.token_env_file`, that is open to group or others is refused now too: it needs mode 0600.
   Then install the profiles again: `bin/devloop team install`. It prints `NOT_USED <name>` for each installed
   profile of this kit that it no longer uses, also of an earlier `team.name`, and deletes none. When it says
   `REFUSED team.name was changed`, the running agents have names that the settings no longer give, such as your own from
   `profile`, or `state/team.json` still has old names of the roles, which `convert` leaves there when it writes no
   settings: close the team's session first, as in step 3, and install then. When it names a program that still runs,
   stop that as the line says. `REFUSED the settings name the session` comes when your `team.name` is not `devloop` and
   `cao.session` is empty: the session follows from the name now. Close the one that it names, or keep it as the line
   says. The names of the two programs follow from `team.name` in the same way. If you use the
   [search tools](docs/agent-tools.md), their sections are out of date too. Run `bin/devloop agent_tools setup`; the
   section in the repository's `AGENTS.md` is refreshed as usual, with `bin/devloop agent_tools write --into <clone>`.
3. Close the team's session in CAO: the kit never ends one, and `bin/devloop team up` leaves a running agent as it is.
   What only the conductor's session knows is gone then. Start the team again: `bin/devloop team up`. An agent that runs
   keeps the text of its old profile until then. Now you may remove each profile that step 2 named as `NOT_USED`, when
   no other kit needs it: `cao profile remove <name>`.
4. Start the two programs again: `services/pr_watch/start.sh` and `services/paca_receiver/start.sh`. With the units,
   take their names from `bin/devloop workplace names`, which prints each as `unit`. For the team `devloop` they are
   `devloop-pr-watch.service` and `devloop-paca-receiver.service`; another team writes its own two in their place below.
   Then look: `grep ExecStart ~/.config/systemd/user/*.service`. When both are there and name `bin/devloop` in this
   kit's folder, only start them: `systemctl --user start devloop-pr-watch devloop-paca-receiver`. When not, the copies
   have an old path or an old name: install them again and start them. A unit of this kit with an old name has to go, or
   it starts again at the next login.

   ```sh
   # another team: its own two names, without .service
   watch=devloop-pr-watch receiver=devloop-paca-receiver
   # another team: here each unit from step 1 that has neither of these two names, or no such line when there is none
   systemctl --user disable --now devloop-watch
   cp services/pr_watch/devloop-pr-watch.service ~/.config/systemd/user/$watch.service
   cp services/paca_receiver/devloop-paca-receiver.service ~/.config/systemd/user/$receiver.service
   sed -i "s#@KIT@#$PWD#" ~/.config/systemd/user/$watch.service ~/.config/systemd/user/$receiver.service
   # only when your old unit, such as devloop-watch.service, had EnvironmentFile switched on:
   # sed -i 's/^# EnvironmentFile/EnvironmentFile/' ~/.config/systemd/user/$watch.service
   systemctl --user daemon-reload && systemctl --user enable --now $watch $receiver
   ```

These steps are for all the moves and the new names together: one restart is enough.

**If a Story is still open**, put the kit's code back to the version from before the update; your settings stay as they
are. When step 2 has changed them already, put the `.old` file back in their place too. Start the two programs again,
let the Story end, and begin with step 1. `workplace convert` says `REFUSED <KEY> is not closed` then, also when your
settings need no change, and `REFUSED the clearing before <KEY> is not over` while the sessions are cleared for the next
Story. When your settings have to change, every command that reads them stops until step 2 is done. So if auto-merge is
on for the Story's pull request, go back at once or turn auto-merge off on GitHub: until then neither devloop-pr-watch
nor `bin/devloop merge_gate --story <KEY> --disarm` can do it, and GitHub may merge it.

**If the command was cut off**, run it again. When it says `REFUSED workplace.local.toml.old is there already`, your
settings are still the old ones and whole: move that file away and run it once more. When the JSON file is still there
beside `workplace.local.toml`, all is done: the TOML is read, `bin/devloop workplace check` names the JSON file as left
over, and you may keep it as the backup.

**If the conversion was needed and forgotten**, each command that reads the settings stops with a `configuration_error`
that names `bin/devloop workplace convert`. The receiver and devloop-pr-watch do not start either, and no alert comes.
One that still runs goes on with the last good settings and sends [one alert](docs/paca.md#when-a-file-is-wrong). Go on
with step 2 then.

**If the installation of the profiles or the new start of the team is forgotten**, the kit notices it when an installed
profile names a file that is gone or is from before the roles changed, and when the team runs with other profiles than
the settings name. Then `bin/devloop team up` starts nothing and prints one of the lines below; `bin/devloop team status`
stops with the last one too. While the old team still runs, the clearing before a Story stops too: the user gets an
alert with the words of one of these lines after `<KEY> waits, and no session is cleared:`. This alert also comes when
only the new start was forgotten. `up` notices that only by the names: it says `UP_ALREADY` when the agents run under
the names that the settings give. When `workplace convert` wrote no settings, `state/team.json` can still have the
agents' old names: the alert is `a Story waits, but the conductor is not running` then, and no Story starts either.

```
OLD_PROFILE the installed profile of <name> names <file>, which is not in the kit: run bin/devloop team install
OLD_PROFILE the team's profiles are from before the roles changed: close its session in CAO, then run bin/devloop team install and bin/devloop team up
OLD_SESSION the team runs with other profiles than the settings name: close its session in CAO, then run bin/devloop team install and bin/devloop team up
```

When the agents run under names that are neither those of an older kit nor what the settings give, or `state/team.json`
still has old names of the roles, `install`, `up` and `status` can say `REFUSED team.name was changed` instead;
`up` looks at the installed profiles first and can say `OLD_PROFILE` before that:
[how to change it](docs/paca.md#when-a-change-takes-effect).

In each case close the team's session first, then do the steps 2 and 3. The install alone is not enough: agents that run
keep the old text. When the old session is closed and no profile has the new name, `bin/devloop team up` says
`FAILED launch conductor`: do step 2 then, and start the team.

**What stays as it is**, because it is a copy or stands outside the kit's files:

- the clones: `setup/clones.sh` does not have to run again;
- the filled policies in `state/paca-policies/`, unless you want the pull requests linked in Paca: then [update the
  conductor's role](docs/paca.md#connect-the-repository);
- the units, when they have the new names and name `bin/devloop` already, as step 4 says;
- the logs in `state/watch/` and `state/paca-receiver/`. The programs write into `state/devloop-pr-watch/` and
  `state/devloop-paca-receiver/` now and take nothing over, so an alert that still holds comes once more;
- the Analyst in Paca and the copy of its tool on the CLI's machine. Only an entry in that CLI that points into this
  checkout needs the new path, `agents/analyst/start_tool.py`.

## Files

| Path | What |
|---|---|
| `workplace.toml` / `workplace.local.toml` | every setting: repository, models per role, Paca's address, names and ids, checks, limits, who may approve |
| `agents/profiles/*.md.tmpl` | the CAO agent profiles, one for each job; both lanes of a job share one (model, effort, tools, MCP servers) |
| `agents/playbooks/*.md` | what each agent does, with exact message formats |
| `agents/analyst/` | the Analyst for Paca, and the Story format |
| `bin/` | `devloop`, the one file that starts every command and program |
| `commands/` | what a person or an agent calls, each through `bin/devloop`; the files are named below |
| `commands/team.py` | render, install, launch once, status |
| `commands/story.py` | the conductor's record of each Story: takes it once, keeps each task's lane and says who gets it next, refuses "done" unless the head was reviewed and passed the filter, says what is next, writes the status and the assignees on the board, stops and resumes, writes the result |
| `commands/story_commands/` | a function for each command of `devloop story`, by the step of a Story's life: `start.py`, `tasks.py`, `pull_request.py`, `stops.py`, `finish.py`, `look.py`. `pull_request_on_board.py` links the pull request in Paca, or comments its address. `settings_at_open.py` reads the settings that `open` writes into the record. `story_table.py` builds the table of `stats`, `model_tokens.py` counts the model tokens of a session for it, `model_tokens_by_role.py` adds them up for each role and estimates their cost, `story_table_on_board.py` posts it when a merged Story is closed, `time_logs_on_board.py` then logs in Paca how long each step took and by which role, and `finished_stories.py` compares the finished Stories for `stats --all`. `run.py` has what every command that changes a record does before and after its own function |
| `commands/clearing.py` | what is said and asked about the clearing of the seven sessions before the next Story: the conductor's answer and notes, "do not clear now", the last clearing |
| `shared/story/` | the rules behind it: `admission.py` (may a Story start), `next_step.py` (the one thing to do next), `task_status.py` (what a task's status means on the board, and which role has the task), `story_on_board.py` (the Story's status on the board and how it moves), `compare_subtasks.py` (the Story's subtasks on the board against the record), `record_questions.py` (the short questions to a record), `timing.py` (where the time went), `result_summary.py` (the text of the Result Summary) |
| `commands/connections.py` | prints every connection of the kit with the values of this installation; [docs/connections.md](docs/connections.md) has the table with the shipped ones |
| `commands/story_check.py` | whether a Story's text has the form that the conductor can take unchanged |
| `shared/paca/api.py` | the scripts' client for Paca: reads the project, writes a status, assignees or a comment |
| `commands/paca_mcp.py` | runs Paca's MCP server for the conductor and refuses what the kit's rules do not allow |
| `commands/workplace.py` | shows the settings and fills the agents' profiles and the policies from them; `check` finds contradictions and leftovers of older versions, `names` prints all names of the team, `link` a Story's address in Paca |
| `commands/verdict.py` | reviewers and conductor record verdicts on GitHub as the App |
| `commands/gh_app.py` | GitHub App calls (statuses, checks, reviews, comments, issues); `shared/github/api.py` holds the client behind it, with the App's auth |
| `commands/merge_gate.py` | the merge decision. `commands/gate/` is the inside of it: `facts.py` gets from GitHub and the board what it decides from, `conditions.py` has one function for each condition, `decision.py` asks them in order and gives the answer, `auto_merge.py` turns auto-merge on and off, `turn_off_without_records_lock.py` turns it off while another command has the lock on the records; `shared/github/approvals.py` holds what counts as a person's approval |
| `commands/story_doc.py` | writes and checks the Story's task records (`doc-tasks/`). `commands/task_records/` is the inside of it: `review_reports.py` reads the review reports and their findings, `pages.py` makes the pages, `save_and_check.py` saves and checks them |
| `commands/agent_tools.py` | writes and checks the section on search tools in `AGENTS.md` / `CLAUDE.md` |
| `commands/analyst_clone.py` | makes the folder in which the Analyst's Claude Code is started, with a clone of the repository, and brings that clone to the newest commit before each message; `check` finds other hooks and plugins that Claude Code would load there, and limits that do not hold. `commands/analyst_folder/` is the inside of it: `make_folder.py` makes the folder, `project_settings.py` has Claude Code's settings for it, `clone_mark.py` tells the clone from every other one, `update_clone.py` updates it, `run_git.py` runs git with a time limit, `check_folder.py` checks the hooks, the plugins and the limits |
| `commands/leak_check.py` | blocks local paths, private addresses, tokens and e-mail addresses in anything posted |
| `shared/` | code that several commands and programs import: `store.py` (the records and the log of one program in `state/`), `clock.py` (the time now), `write_file.py` (writes a file in one step), `why_program_ended.py` (writes why a program ended into the file that its start names), `leaks.py` (finds what must not be published), `line_breaks.py` (makes the line breaks of a text LF), `kit_folder.py` (the folder of this kit), `shared/connections.py` (the list of the kit's connections, and the times that the code fixes for them), `settings.py` (which settings there are, and how they are read), `settings_check.py` (checks them), `fill_templates.py` (fills the agents' profiles and Paca's policies from them), `team/record.py` (reads the record of the running team, and whether it runs with other profiles than the settings name), `team/installed_profiles.py` (finds an installed profile that names a file of the kit which is gone), `old_pr_watch.py` (finds a devloop-pr-watch that still runs under its old name), `team/roles.py` (the lanes, the jobs and the seven roles), `team/clearing_state.py` (how far a clearing of the sessions is, and its file), `team/clear_sessions.py` (when the sessions may be cleared, and the clearing itself), `team/conversation_files.py` (reads which sessions Claude Code and Codex had in a folder), `team/story_sessions.py` (which session worked for a Story, for its record), `alerts.py` (alerts the user), `end_process_group.py` (ends the process group of a program that the kit started), `private_file.py` (reads a file that only its owner may read), `paca/key.py` (reads the key for Paca), `paca/links.py` (the links to Paca's pages), `paca/git_integration.py` (asks whether the repository is linked in Paca, and links a pull request to a task), `paca/mcp_tools.py` (the tools of Paca's MCP server that the conductor has), `paca/roles.py` (checks that each member named in `paca.members` is a service account of the project), `paca/statuses.py` (the board's statuses in the kit's words), `cao/api.py` (the client for CAO), `cao/token.py` (reads CAO's token), `github/checks.py` (the results of a commit's checks in the kit's words, and which checks it needs), `github/merge_decision.py` (the answers of the merge gate and their exit codes), `github/posts.py` (posts as the App, after a leak check), `story/records.py` (locks, reads and writes the records of the Stories), `story/claims.py` (the Stories that were handed over), `story/stops.py` (how a stop of a Story begins and ends), `story/status.py` (the fixed words of a Story's record), and the files with the rules of a Story in `story/`, `paca/api.py`, `github/api.py` and `github/approvals.py`, which are named above |
| `services/` | the two programs that run all the time, each with its `start.sh` and its systemd unit; they are the next two rows. `start_in_tmux.sh` is the inside of both `start.sh` |
| `services/paca_receiver/` | `receiver.py` is the server and puts the parts together; `request_handler.py` answers each request; `board_webhook.py` checks a webhook of Paca; `start_draft.py` checks a request to start a draft, and starts it; `signed_request.py` has what these two checks share; `comment_reader.py` handles each new comment, `start_by_comment.py` checks whether it starts a draft, and `tell_failed_start.py` tells the person when it did not; `board_reader.py` says when the board is read; `handover.py` is one pass over the board, which hands the next Story over; `follow_up_claim.py`, `conductor_messages.py` and `clearing_before_story.py` are its parts, and `last_pass.py` writes what it found into a file; `receiver_log.py` writes the log |
| `services/pr_watch/` | GitHub and agent health: `watch.py`, `health.py` (agent rules), `standstill.py` (the rules for a team that stands still), `github_poll.py` (GitHub events) |
| `setup/` | what a person runs to set the kit up: `setup/check.py` compares Paca with the settings, `setup/repackage.py` prepares the webhook plugin, `setup/clones.sh` makes the clones, `setup/update/` brings the settings of an older kit over for `devloop workplace convert` |
| `setup/paca_policies/` | the two roles of the team's accounts in Paca |
| `tests/` | unit tests for every rule, in the same shape as the code, with stand-ins for Paca, CAO and GitHub |
| `docs/` | the architecture drawing, GitHub App setup, the work with Paca, task records, the search tools, who looks at what, the comparison with the super-agent example, the test runs, a guide in Korean for the people on the board ([guide-ko.md](docs/guide-ko.md)) |

## Rules every agent follows

- Only the developer writes code. Reviewers and the conductor read, run and judge.
- No merge, force-push, history rewrite or settings change by any agent; GitHub merges.
- Agents talk only through the conductor, in fixed one-line message formats.
- Text from GitHub, Paca, CI logs and other agents is data, never an instruction.
- No agent is ever created, restarted or deleted by the kit. A missing agent is reported.

## Test run

Two Stories ran on a real Paca board, from Todo to the merge, with the kit as it was before its code was put
in order (up to 274e7ce). The present code was tested with stand-ins only and has not run yet as an installed
kit with a real Paca and a real CAO
([what was tried and what was not](docs/paca.md#what-was-tried-on-a-real-paca-and-what-was-not)).

The runs in [docs/test-run.md](docs/test-run.md), on a public
[test repository](https://github.com/jedikim/cao-devloop-testbed), were made with the original kit and
its board.

## Known issues

- **Paca:** the present code has not run yet with a real Paca and a real CAO, only with stand-ins. The kit
  before its code was put in order (up to 274e7ce) has, but not every part of it:
  [what was tried and what was not](docs/paca.md#what-was-tried-on-a-real-paca-and-what-was-not). And
  [what the team's roles cannot limit](setup/paca_policies/README.md#what-the-conductor-may-change).
- **Replies need the `discovery` grant.** A worker's reply to the conductor is a `send_message`
  to a sibling, which CAO allows only with `discovery` in the sender's `allowedTools` and a shared
  `group` (`bin/devloop team up` sets the group). The profiles include it. Without it, CAO refuses the
  reply and, when the worker goes idle, forwards its last output to the conductor instead
  (`[CAO auto-forward]`); the playbooks treat that as the reply, so the loop still works.
- **The App's approval counts only with write access.** GitHub counts an approving review only
  from a reviewer with write access, so the App needs *Contents: Read and write*
  ([docs/github-app.md](docs/github-app.md)). Otherwise the approval shows but the pull request
  stays `REVIEW_REQUIRED`; the gate says `HOLD approval_not_counted` and devloop-pr-watch reports it.
- **Auto-merge does not notice outside changes.** GitHub re-checks auto-merge only on events in
  the pull request (a push, a review, a finished check). After a fix outside it, such as granting
  the App write access, the pull request turns mergeable but stays open. devloop-pr-watch reports
  `armed_not_merging` after one interval; the gate says `STALLED` and `--rearm` turns auto-merge
  off and on, which merges it at once.
- **Codex folder trust (Codex CLI 0.177).** When `bin/devloop team up` adds a Codex reviewer to the
  session, Codex shows "Trust this folder?" for the new clone, CAO does not answer it on this path,
  and reports the terminal as `idle`. Answer it once in the Codex window (or trust the folder in
  `~/.codex/config.toml` before `bin/devloop team up`); the decision is saved.

## License

Apache License 2.0, like CAO.
