# The Paca roles of the kit's accounts

Paca limits an account by its roles. `bin/paca_mcp.py` stops the conductor's mistakes, not intent; these two roles are
the limit. The files here are templates, because a condition in Paca takes only literal ids.

| File | Role for | Allows |
|---|---|---|
| `conductor.json` | the conductor's account | reading the whole project, writing docs, and the changes listed below |
| `team.json` | the other six accounts | reading the team's work outside Refinement, and no write |

The kit reads and writes with one key, the conductor's (`paca.key_file`). The other six are only assignees. Paca wants
a role for every member of a project, so they get the smallest one.

## Put them into Paca

Only an administrator of the project can do this: it takes `roles:write` and `roles:assign`.

1. Fill `paca.project_id` and `paca.accounts` in `workplace.local.json`. An account's id is in the address of its page
   under Administration, Service accounts. It is **not** the id in `paca.members`, which is the account's place in this
   one project. `analyst` is the account that writes drafts for the team; leave it empty when there is none.
2. Run `python3 bin/workplace.py policies`. It writes both files into `state/paca-policies/` and sends nothing.
3. On the project's Roles page create two roles, open **Advanced (JSON)** in each, paste one file and save. Do not edit
   one of Paca's own roles.
4. On the project's Team page give the first role to the conductor's account and the second to the other six. Take
   every other role from them, there and under Administration: an account may do whatever any one of its roles allows.

Repeat steps 2 and 3 when an id changes.

## What the conductor may change

Paca looks at a change twice, at the task as it was and as it becomes. Both have to be one of these:

- **An unassigned draft** in Refinement whose reporter is the conductor or the Analyst.
- **A task that is assigned to the conductor**, also in Refinement: `story.py` leaves a Story there when the team gives
  it up.
- **A task outside Refinement with an account of the team among its assignees.** A person may be a second one.
- **A task outside Refinement that is assigned to nobody**: a subtask that the team has not started.

A new task is a draft, or starts in Todo with the conductor as its reporter; it may be assigned to a person, and is
then theirs. A draft of a person, and work that is assigned to people alone, fit none of these.

What the conditions of Paca cannot say:

- They do not know a task's parent. A person may add a subtask to a Story and assign nobody, so every unassigned task
  outside Refinement counts as the team's. Keep your own in Refinement, or assign them to yourself.
- They do not know the field. Who may change a task may change its title too, and `docs:write` also deletes docs.
  `bin/paca_mcp.py` refuses both to the conductor.

## Assumptions

Read in the source of Paca v0.24.0 and not tried. No Paca server has seen these files, the filled ones included.

- The form of a policy, its actions, operators and condition keys; that a role with conditions is edited as JSON.
- `task.assignee_id` and `task.reporter_id` hold ids of accounts, not of members. The reporter of a new task is the
  account that creates it, unless the request names another.
- `resource.id` is missing while a task is created. `StringNotLike "*"` on it means a new task, `StringLike "*"` one
  that exists.
- The project's status Refinement has the category `refinement` and Todo has `todo`, as in a new project, and no other
  status of the kit has `refinement`.
- The test, `tests/test_paca_policies.py`, judges the filled files with this reading of the source, not with Paca.
