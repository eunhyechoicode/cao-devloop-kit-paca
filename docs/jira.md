# Jira and the devloop

People decide in their own Jira project. The AI team works in a second one. Delegating a Story
creates its counterpart in the AI project; a small program on the CAO machine hands that one to
the conductor; the result comes back to the person's Story, and the person collects it.

```
person's project APP                     AI project APPAI                     CAO machine
APP-123  Ready
   │  a person: Ready → Delegated
   ▼
APP-123  Delegated ──Jira rule──▶ APPAI-456  To Do
                                     linked, Delegation ID set,
                                     Agent Key of APP-123 set
                                  APPAI-456  Ready ───── jira-dispatch ─────▶ conductor
                                  In Progress · Testing · Review  ◀────────── the loop
                                  Done + Result Summary  ◀─────────────────── merged and checked
APP-123  AI State = Done, Result Summary ◀──Jira rule──
   │  a person: Delegated → Review → Done
```

`APP` and `APPAI` are examples. One CAO team serves one AI project and one repository; with
several products, each has its own pair of projects and its own machine or team.

## Who does what

| | Does | Never does |
|---|---|---|
| A person | writes and delegates the Story, does `human` tasks, approves exceptional pull requests on GitHub, collects the result | moves the AI Story during a normal run |
| Jira Automation | creates and links the AI Story, sets Delegation ID and Agent Key, moves it To Do → Ready, copies state and result back | starts development, moves the person's Story out of Delegated |
| jira-dispatch | reads the AI project, hands over one Ready Story at a time | changes anything in Jira or GitHub, starts or stops agents |
| conductor | every other change in the AI project | touches the person's project, or a person's task |

## Statuses

Names are the defaults in `workplace.json` (`jira.statuses`).

**AI Story**

| Status | Means | Moved there by |
|---|---|---|
| To Do | being linked; never started from here | the Jira rule |
| Ready | delegated and linked: the only place a run starts from | the Jira rule |
| In Progress | its tasks are being built and reviewed; a defect is being fixed | conductor |
| Testing | Codex builds and tests the pull request's newest commit | conductor |
| Review | the conductor's acceptance review and the merge gate | conductor |
| Blocked | it cannot go on; see below | conductor (a person, when the conductor is down) |
| Done | merged, every check done, Result Summary saved | conductor |

Transitions needed: To Do → Ready → In Progress → Testing → Review → Done; Testing and Review →
In Progress; In Progress, Testing and Review ⇄ Blocked; Blocked → Done. The kit uses no others: to
test again from Review, it moves the Story through In Progress.

**AI Task and Bug**: To Do → In Progress → Review → Done, and Review → In Progress. Review covers
both task reviews. The Story stays In Progress meanwhile.

**A person's Task in the AI project** (label `human`): To Do → In Progress → Done, moved only by
that person.

Inside the kit the record has finer steps (`review`, `filter`, `fixing`); they are not Jira
statuses. `story.py` prints each Jira change that is due, as `JIRA <KEY> -> <status>`, and the
conductor makes it. `story.py sync` compares the two and prints a change again that got lost.

## Tasks and Bugs

The conductor splits a Story into standard **Task** items of the AI project and links each to the
Story (`jira.link_type`, shown as "relates to"). There are no sub-tasks and no Parent. A defect
found in the pull request becomes a linked **Bug**, and passes both task reviews like any task.

| Label | Done by | Holds |
|---|---|---|
| `ai`, or no label | the AI team | the pull request |
| `human` (Tasks only) | the assigned person | the pull request |
| `human` + `after-merge` | the assigned person, after the merge | closing the Story |

`ai` with `human`, `after-merge` without `human`, or `human` on a Bug is a contradiction: the loop
stops and asks.

**Adding work yourself:** create a Task or Bug in the AI project and link it to the AI Story. It
joins the running Story; it never starts a run of its own. The conductor looks at the links before
it plans, after every task, and right before the merge. Work linked after auto-merge was armed
belongs to a follow-up Story. **Taking work out:** remove the link and tell the conductor; a task
that is not done then leaves the Story. The merge gate holds while a linked item is missing from the record,
not Done, or cannot be read.

## Blocked

Both fields are set on entry and cleared on the way back; the solution goes into a comment.

| Blocked Reason | Means | Solved by |
|---|---|---|
| HUMAN_DECISION | an open question, or a `human` task comes next | the answer, or the task Done; then tell the conductor |
| HUMAN_APPROVAL | an exceptional pull request waits for approval | an approver's GitHub review of the newest commit |
| DEPENDENCY | work in another project has to land first | that work |
| INFRASTRUCTURE | the build machine, a permission, a setup problem | the repair; the same commit is tested again |
| AGENT_FAILURE | an agent is gone or does not answer | bringing the session back |
| RETRY_LIMIT | too many rounds of review and fix: the script stops the Story itself, and the conductor adds its final check (which findings it finds real, why the rounds did not end, what it recommends) | your decision how to go on, and how many more rounds |
| AFTER_MERGE | merged, a person's check is left | that check; then Done |

**Resume Status** says where the Story goes on: In Progress, Testing or Review, or Done for
AFTER_MERGE. A blocked Story never goes back to Ready, and no other Story starts meanwhile. When
you give a Story up, tell the conductor: it closes its record, the AI Story stays Blocked with a
comment for you to settle, and the next Story can start.

**Approval is the exception.** A pull request merges without a person unless it changes more than
`limits.max_changed_lines` lines, or an approver set the GitHub label `human-approval`. Setup:
[github-app.md](github-app.md), "Pull requests that need a person".

### When the conductor cannot

If the conductor itself stops answering, pr-watch alerts you directly and names the open Story.
Set it to Blocked in Jira yourself, with AGENT_FAILURE and the status it had as Resume Status.
When the conductor is back, tell it to go on: `story.py next` gives it the exact step.

## Setting up Jira

Once per AI project, by a Jira administrator. The Atlassian MCP server cannot create projects,
statuses, fields or rules.

1. **Work types**: Story, Task, Bug.
2. **Workflows** with the statuses and transitions above, one for Story and one for Task and Bug.
   Board columns in the same order.
3. **Fields** on the AI Story:

   | Field | Type | Written by |
   |---|---|---|
   | Delegation ID | Number | the Jira rule: the internal id of the person's Story |
   | Blocked Reason | Single select, the seven values above | conductor |
   | Resume Status | Single select: In Progress, Testing, Review, Done | conductor |
   | Result Summary | Paragraph | conductor |

   The person's Story has Agent Key (text), AI State (single select) and Result Summary, all
   written by the Jira rules.
4. **The delegation rule** (Jira Automation, when the person's Story goes to Delegated). Its order
   matters, because jira-dispatch may take the Story the moment it is Ready:
   1. look for an AI Story with the same Delegation ID; if there is one, repair its link instead of
      creating another;
   2. create the AI Story in To Do, with the instructions, the acceptance criteria and the
      Delegation ID;
   3. link the two with "relates to", set Agent Key on the original, and read both back;
   4. only then move the AI Story to Ready.
5. **The report rule** (when the AI Story changes status): copy the status to AI State if the
   original's Agent Key is this Story. For Done, write AI State and Result Summary in one edit.
   The original's own status stays Delegated until the person collects the result.

### Two kinds of access

| | Used by | Can | Setting |
|---|---|---|---|
| MCP token | the conductor, through the Atlassian MCP server | read and write the AI project | `jira.headers_helper` |
| Read token | jira-dispatch, `story.py`, `merge_gate.py` | only read | `jira.rest.headers_helper`, `jira.rest.cloud_id` |

### The read token

A token made for the MCP server answers REST calls with 401, so the scripts need their own. Use
an API token **with scopes**, with only `read:jira-work`, preferably of a service account that can
see nothing but the AI project. Tokens expire; note the date.

The kit never stores a token. `jira.rest.headers_helper` is a program of yours that prints the
headers; keep the token in a file only you can read:

```bash
#!/bin/bash
set -a; . "$HOME/.config/atlassian/read.env"; set +a      # JIRA_READ_TOKEN (service account)
printf '{"Authorization":"Bearer %s"}\n' "$JIRA_READ_TOKEN"
```

For a personal token print `Basic` with `base64(email:token)` instead. A token with scopes needs
`jira.rest.cloud_id` (`https://<site>.atlassian.net/_edge/tenant_info` shows it).

Without a read token everything but jira-dispatch still works: the conductor lists the linked work
items for `story.py sync` through MCP, and the merge gate accepts that list for ten minutes
(`jira.sync_max_age_seconds`).

### Settings

```json
"jira": {
  "site": "your-site.atlassian.net", "project": "APPAI",
  "headers_helper": "~/.local/bin/atlassian-auth-header",
  "rest": { "cloud_id": "...", "headers_helper": "~/.local/bin/jira-read-header" },
  "fields": { "delegation_id": "customfield_10001", "blocked_reason": "customfield_10002",
              "resume_status": "customfield_10003", "result_summary": "customfield_10004" }
}
```

```sh
python3 bin/workplace.py check              # the settings agree with each other
python3 jira-dispatch/dispatch.py check     # ... and with the real project (read-only)
```

The second command also prints the ids of fields that have the expected names.

**One project only.** Set `jira.require_delegation` to `false` to use the loop without a person's
project: a person (or the conductor, when you give it the Story in chat) moves the Story to Ready,
and no Delegation ID is needed.

## jira-dispatch

`jira-dispatch/dispatch.py` looks every 30 seconds. It uses no model tokens and only reads Jira.

1. A Story is open on this machine, also a Blocked one or one that waits for a check after the
   merge: nothing happens, and Jira is not even asked.
2. Otherwise it takes the first Story in Ready, by rank, and checks it: a Delegation ID, not shared
   with another Story, never run before, no branch or pull request of an earlier run, no other
   Story already running in Jira.
3. It reads the Story once more, writes a claim to `state/dispatch/claims.json`, and puts one
   message into the running conductor's inbox.
4. The conductor reads the Story itself and opens its record. Only that counts as started; then
   the Story moves to In Progress.

The Delegation ID is unique in the claims, so a repeated or late message cannot start a second run.
When CAO's answer is lost, the next pass looks in the inbox before it sends again. A Story it
cannot take stays in Ready and you are told once, by the same alert pr-watch uses.

```sh
python3 jira-dispatch/dispatch.py once --dry-run    # what it would do; works while disabled
jira-dispatch/start.sh                              # or systemd/devloop-dispatch.service
python3 jira-dispatch/dispatch.py status            # claims and open Stories
```

It takes nothing until `jira_dispatch.enabled` is `true`. Setting it back to `false` (or `paused` to
`true`) stops new Stories within one interval and leaves the running one alone.

### Turning it on

1. Both `check` commands without errors.
2. `once --dry-run` with a Story in To Do (must say IDLE), then in Ready (must name it).
3. On a test repository: an ordinary merge, a pull request that needs a person, a Blocked Story
   resumed in each status, and a check after the merge. Start these by hand: give the conductor the
   key.
4. `enabled: true`, and one Story delegated from the person's board.
5. Then the next project.

### Repairing by hand

| You see | Do |
|---|---|
| The AI Story stays in To Do | look at the Jira rule's log; repair the link and Agent Key, then let the rule move it to Ready. Never create a second one |
| It stays in Ready | `dispatch.py status`: another Story is open here, the team is down, or an alert says why |
| "the conductor has not started K" | look at the conductor. If it never saw the message: `dispatch.py release --story K`, and it is sent again. Refused once the Story has a record |
| "K already has a branch or pull request" | an earlier run's record is missing here. Restore `state/stories/K.json`, or delegate a follow-up Story |
| Jira shows a running Story this machine does not know | as above, or correct its status by hand if it never ran |
| Done in the AI project, nothing on the original | repair and run only the report rule. Nothing is built again |
| Stop everything new | `jira_dispatch.enabled: false`. Keep `state/`: it holds the running Story |

## Upgrading from sub-tasks and AI statuses

Earlier versions used sub-tasks and the statuses AI Ready, AI In Progress, AI Review and Needs
Human. The two ways do not mix, and nothing converts a running Story.

1. Finish the open Story with the old version (`story.py list` shows none open).
2. Change the Jira workflow and fields as above.
3. Remove `require_ai_ready`, the old `statuses` and `task_type: Subtask` from
   `workplace.local.json`; `workplace.py check` names each leftover.
4. Update the kit, then have the conductor and the three others start with the new profiles and
   playbooks (`team.py install`; you decide when the sessions are restarted).

To go back, finish the open Story first, then restore the old version together with its statuses.
