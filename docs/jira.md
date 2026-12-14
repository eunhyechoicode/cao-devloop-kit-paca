# Jira for a team of people and agents

The loop works on a Jira project whose board says, at a glance, what the AI team may start, what
it is doing, what it is waiting for and what people must do. People and agents share the same
Stories: a Story can hold sub-tasks for the AI team and sub-tasks only a person can do.

## Statuses

One set for every issue type. The names are the defaults in `workplace.json` (`jira.statuses`);
change them there if your project uses other names.

| Status | Category | Means |
|---|---|---|
| To Do | To do | written, not yet approved for the AI team |
| AI Ready | To do | a person approved this Story for the AI team: the only place the conductor starts from |
| In Progress | In progress | a person is working on it |
| AI In Progress | In progress | the AI team is building it (Story) or this sub-task (implementing or fixing) |
| AI Review | In progress | sub-task: in review 1 or review 2. Story: its pull request is open (Codex build and test, final review, merge gate) |
| Needs Human | In progress | the loop is waiting for a person; a comment on the issue says what for |
| Done | Done | finished: for a Story, merged and every person's sub-task done |

Board columns, left to right: To Do · AI Ready · In Progress · AI In Progress · AI Review ·
Needs Human · Done.

## Who does what

Every sub-task carries one owner label (`jira.labels`):

| Label | Done by | Moves |
|---|---|---|
| `ai` | the AI team | To Do → AI In Progress → AI Review → Done, all by the conductor (back to AI In Progress on a fix) |
| `human` | a person (assigned to them) | To Do → In Progress → Done, only by the person. The conductor never moves it and never gives it to an agent |
| `human` + `after-merge` | a person, after the merge | as above; it blocks closing the Story, not the pull request |

A Story moves like this:

```
person writes it ──▶ To Do ──(person approves)──▶ AI Ready
conductor starts it ──▶ AI In Progress ──(pull request opens)──▶ AI Review ──(merged)──▶ Done
any time the loop needs a person ──▶ Needs Human ──(the person answers)──▶ back where it was
merged, but a person's after-merge sub-task is open ──▶ Needs Human ──(done)──▶ Done
a person does it all themselves ──▶ In Progress ──▶ Done   (the loop never touches it)
```

The conductor moves a Story to **Needs Human**, with a comment, when:

- the next sub-task in order belongs to a person (`story.py next` prints `WAIT_HUMAN`);
- a round limit is hit (`LIMIT_EXCEEDED`), the merge gate says `ESCALATE_SIZE` or `DENY`, or a
  setup problem blocks it (for example `approval_not_counted`);
- a teammate is gone, stalled or waiting for a human answer;
- the Story is unclear, or reviewers disagree and advice does not settle it;
- it merged while a person's after-merge sub-task is still open.

## What only a person does

When the conductor splits a Story, work that needs a person becomes a `human` sub-task, assigned
to the user, in its place in the order. Typical cases: an account or a secret, a purchase, a
design, legal or product decision, a check on a real device, anything in production. The
conductor writes what is needed in the sub-task and waits; the person moves it to Done and tells
the conductor, which checks Jira and goes on.

## Starting work

- **A Story already in Jira:** a person moves it to AI Ready and gives the conductor its key.
  With `jira.require_ai_ready` true (default) the conductor refuses a Story in any other status.
- **A Story described in chat:** the user tells the conductor to run it. The conductor writes it
  in Jira, puts it in AI Ready (the user's message is the approval) and starts it.
- **A draft:** the user asks the conductor only to draft. It writes the Story and its sub-tasks
  in To Do and stops; a person reviews it and moves it to AI Ready when it is right.

Until the loop is stable, give the conductor one Story at a time.

## The kit's side

| Where | What |
|---|---|
| `story.py add-task --owner human [--after-merge]` | records a person's sub-task |
| `story.py next` | `NEXT` (AI), `WAIT_HUMAN` (a person's sub-task is next), `ALL_DONE` |
| `story.py human` | the person's sub-tasks and their state |
| `story.py close --result merged` | refused with `HUMAN_OPEN` while a person's sub-task is open |
| `merge_gate.py` | `HOLD human_task_open:<key>` for a person's sub-task due before the merge |
| `story_doc.py` | a short page for a person's sub-task (done by a person, when) in the task records |

pr-watch does not read Jira: the scoped Atlassian token used by the MCP server works only through
MCP. A person tells the conductor when their sub-task is done.

## Setting up the project

A team-managed software project with a Kanban board, set up once by a person in Jira (about five
minutes). The Atlassian MCP server can read a project's configuration but cannot create
projects, statuses or workflows.

1. Sidebar → **Spaces** → **+** (Create space) → **Kanban** → **Use template**.
2. Name the space, choose **Team-managed**, and set the key (the testbed uses `CDL`). **Next**.
3. On "Let's set up your space", open **Statuses**: keep To Do, In Progress and Done, **Add
   status** for AI Ready, AI In Progress, AI Review and Needs Human, and drag them into the order
   of the table above. The board columns follow this order. Work types can stay as they are
   (Epic, Story, Bug, Task, with Subtask added by Jira). **Next**, skip inviting people, **Done**.
4. New statuses start in the In progress category. Open **Space settings → Work types → Story →
   Edit workflow → Text**, click **AI Ready**, edit its **Category** to **To do**, then **Update
   workflow** and keep every work type selected when saving. One workflow serves all work types,
   and every status already has an "Any status" transition.
5. Check from the conductor, read-only: ask it to list the project's issue types and statuses with
   their categories and compare them with `workplace.py get jira.statuses` and `jira.task_type`.

Labels need no setup: Jira creates them the first time the conductor sets them. Set
`jira.project` in `workplace.local.json` to the new key.
