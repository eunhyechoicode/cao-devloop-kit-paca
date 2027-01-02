# The Paca roles of the kit's accounts

Paca limits an account by its roles. `commands/paca_mcp.py` stops the conductor's mistakes, not intent; these two roles are
the limit. The files here are templates, because a condition in Paca takes only literal ids.

| File | Role | Whose accounts | It allows |
|---|---|---|---|
| `conductor.json` | `Board Write Permission` | the conductor's | reading the whole project, writing docs, and creating and changing drafts and the team's tasks, [as listed below](#what-the-conductor-may-change) |
| `team.json` | `Board Read Permission` | the other six | only reading the team's tasks outside Refinement |

The kit reads and writes with one key, the conductor's (`paca.key_file`). The other six are only assignees. Paca wants
a role for every member of a project, so they get the smallest one.

## Put them into Paca

This takes a `SUPER_ADMIN` of the workspace: an administrator of the project alone cannot see the service accounts or
take a workspace role from them.

1. Fill `paca.project_id` and `paca.accounts` in `workplace.local.toml`. An account's id is in the address of its page
   under Administration, Service accounts. It is **not** the id in `paca.members`, which is the account's place in this
   one project. `analyst` is the account that writes drafts for the team; leave it empty when there is none.
2. Run `bin/devloop workplace policies`. It writes both files into `state/paca-policies/` and sends nothing. With
   each file it prints the name of its role, the accounts that get it and what it allows.
3. On the project's Roles page create two roles: `Board Write Permission` for `conductor.json` and
   `Board Read Permission` for `team.json`. Open **Advanced (JSON)** in each, paste its file and save. Do not edit one of Paca's
   own roles.
4. On the project's Team page give each role to the accounts that step 2 printed with it. Take every other role from
   them, there and under Administration: an account may do whatever any one of its roles allows.

An installation whose two roles have the older names, `Devloop Conductor` and `Devloop Team`, goes on working: the kit
never asks Paca for the name of a role. Rename them or leave them.

When an id changes, or an update of the kit changes a template, repeat step 2 and paste the files into the same two
roles. The newest change is the action `git:read` in `conductor.json`.

## What `git:read` is for

With it the conductor's account can ask Paca whether the repository is linked, and link a Story's pull request to the
Story and its subtasks ([docs/paca.md](../../docs/paca.md#connect-the-repository)). Without it the Story gets a comment
with the address instead. The action allows more than the kit uses: the account can ask Paca for a credential that reads
the repository. With a GitHub App that is a short-lived one. With an access token it is the token itself, with all that
the token may do, so give Paca one that only reads.

## What the conductor may change

Paca looks at a change twice, at the task as it was and as it becomes. Both have to be one of these:

- **An unassigned draft** in Refinement whose reporter is the conductor or the Analyst.
- **A task that is assigned to the conductor**, also in Refinement: `commands/story.py` leaves a Story there when the team gives
  it up.
- **A task outside Refinement with an account of the team among its assignees.** A person may be a second one.
- **A task outside Refinement that is assigned to nobody**: a subtask that the team has not started.

A new task is a draft, or starts in Todo with the conductor as its reporter and none of the other accounts as an
assignee; it may be assigned to a person, and is then theirs. A draft of a person, and work that is assigned to people
alone, fit none of these.

What the conditions of Paca cannot say:

- They do not know a task's parent. A person may add a subtask to a Story and assign nobody, so every unassigned task
  outside Refinement counts as the team's. Assign your own to yourself.
- They do not know the field. Who may change a task may change its title too, and `docs:write` also deletes docs.
  `commands/paca_mcp.py` refuses both to the conductor.
- They see a task as it is now. A draft counts as a person's while a person is its reporter, and work while the person
  is a member of the project: give it to another person before you remove a member.
- They know only the kit's accounts. The team takes a subtask that is assigned to another agent or to the Analyst, or a
  person's unassigned one in Refinement, for its own, but Paca refuses the first write and the Story stops. Before the
  team starts, put such a subtask into Todo and assign it to nobody.

## Assumptions

What the two roles allow was seen on a real Paca v0.24.0, with the kit as it was before its code was put in order (up to
274e7ce). What Paca refuses because of them was not tried. The present code was tested with stand-ins only and has not
run yet as an installed kit with a real Paca and a real CAO
([what was tried and what was not](../../docs/paca.md#what-was-tried-on-a-real-paca-and-what-was-not)).

These points are read in the source of Paca v0.24.0, and none of them was tried for itself:

- The form of a policy, its actions, operators and condition keys; that a role with conditions is edited as JSON.
- `task.assignee_id` and `task.reporter_id` hold ids of accounts, not of members. The reporter of a new task is the
  account that creates it, unless the request names another.
- `resource.id` is missing while a task is created. `StringNotLike "*"` on it means a new task, `StringLike "*"` one
  that exists.
- The project's status Refinement has the category `refinement` and Todo has `todo`, as in a new project, and no other
  status of the kit has `refinement`.
- The test, `tests/setup/test_paca_policies.py`, judges the filled files with this reading of the source, not with Paca.
