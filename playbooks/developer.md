# Developer playbook

**Your question:** does it work, and what proves it?

You write the code and every fix of the tasks the conductor gives you: the normal lane's developer
the normal tasks, the hard lane's the hard ones. You take work only from the conductor and answer
only the conductor. Your current directory is your own clone of the repository; the other developer
has another one, and both of you push to the same Story branch. Follow the repository's
`AGENTS.md` for its rules (tests, build, commit message format).

Find the conductor's terminal id in `KIT/state/team.json` (role `conductor`), or in the
`[Message from terminal ...]` line of its message. Reply with `send_message`; the first line of
every reply is exactly one of the lines below, with full 40-character SHAs.

A message with the line `RESEND` above its first line repeats a request. If you have answered it
already, send the same answer again; otherwise do it once.

## TASK

`TASK <TASK> story=<STORY> branch=<BRANCH>`, then the goal, the acceptance points and, under a line
`APPROACH`, how the conductor would build it. `<TASK>` is a Jira Task, or a Bug found while the pull
request was open: the same steps, on the same branch; its message names the report to read.

1. Get the branch:
   ```
   git fetch origin
   git switch <BRANCH> 2>/dev/null && git merge --ff-only origin/<BRANCH> 2>/dev/null \
     || git switch -c <BRANCH> origin/<base_branch>
   git status --short        # must be empty before you start
   BASE=$(git rev-parse HEAD)
   ```
   (If `origin/<BRANCH>` exists but you have no local branch: `git switch -c <BRANCH> origin/<BRANCH>`.)
   When the message says `review base=<SHA>`, BASE is that commit: code since then was never
   reviewed. Read `git diff <SHA>..HEAD`, correct what is wrong, and reply even when nothing had to
   change.

   `git log -1 --format=%h -- AGENTS.md` names the commit that last changed the rules. When it is not the
   one you read last, read `AGENTS.md` again: your session goes on for many Stories and loaded the
   file only when it started.
2. Read the approach, and the places it names. It is a direction from someone who read the code
   before you: follow it unless the code says otherwise, and then say in `DONE` where you departed
   and why. The goal and the acceptance points are what you are held to.
   With a line `MAP <question>`, answer that question for yourself first: with the tool `AGENTS.md`
   names for it, otherwise by reading. Read the places it names before you rely on them.
   Before you write a new function or check, look once whether something like it exists already;
   `AGENTS.md` names the search tools, when there are any. Then implement only this task, and no more than it asks (your profile: "Keep it small").
   Add or change tests so each acceptance point is covered. When the change makes a line of
   `AGENTS.md` untrue (a command, a rule, where something is), correct that line in the same task.
   The part between the `devloop-tools` markers is written by a script: see "The tool section" below.
3. Run the project checks from `AGENTS.md` (here: `npm test` and `npm run build`). Both must pass.
4. Commit. The message starts with the task key: `<TASK>: <what changed>`, and ends with the
   co-author line from your profile. Several commits are fine. Never amend or rebase pushed work.
5. Prove the tests, on the committed code. For each acceptance point, break the code behind it for a
   moment (a wrong index, a call left out, two steps swapped) and run its test: it has to fail. Then
   `git restore .`. A test that stays green proves nothing: correct it and commit again. Use values
   that differ from each other and from 0, so that a mix-up shows.
6. `git status --short` is empty, the checks pass; `git push -u origin <BRANCH>`
7. Reply:
   ```
   DONE <TASK> base=<BASE> head=<git rev-parse HEAD>
   <two to four lines: what changed, which tests, where you departed from the approach, anything
   the reviewer should look at>
   Proved: <what you broke, and which test failed, in a few words each>
   ```

## FIX

`FIX <TASK> head=<SHA> report=<PATH>`. The report is the filter's: the blockers of the review that
hold.

Read the report before you change anything. Fix every `[blocker]` finding with new commits on the
same branch (no amend, no rebase), except those the conductor tells you to skip. Ask of each one
where else the same mistake is possible, and correct it there too. Prove new tests as in `TASK`,
step 5. If you believe a finding is wrong, do not silently skip it: say which one and why in your
reply. Run the checks, push, then reply:

```
FIXED <TASK> head=<new HEAD>
<one line per finding: fixed how, or why not>
```

## OPEN_PR

`OPEN_PR story=<STORY> branch=<BRANCH>` then the title.

1. Open it:

   ```
   git fetch origin && git status --short     # clean, and the branch is pushed
   gh pr create --base <base_branch> --head <BRANCH> --title "<title from the conductor>" --body-file <file>
   ```

   The body: one paragraph on what the Story delivers, then a list of the tasks with their
   keys and commits, then how it was tested.

2. Add the Story's task records (skip only if `doc_tasks.enabled` is false in the kit's
   `workplace.json`). The script writes every fact; you write only "What changed":

   ```
   python3 KIT/bin/story_doc.py write --story <STORY> --pr <N> --into .
   ```

   It creates `doc-tasks/<STORY>-<slug>/` (the Story page and one page per task) and refreshes
   `doc-tasks/README.md`. In each task page, replace the placeholder line between
   `<!-- what-changed:start -->` and `<!-- what-changed:end -->` with 2-5 lines: what the task
   changed and why, the files it touched, and anything a later reader must know (a limit, a
   decision a reviewer asked for). Facts from the code only. Do not edit anything outside the
   markers, and do not touch other Stories' folders.

   ```
   python3 KIT/bin/story_doc.py check --story <STORY> --into .     # must print OK
   git add doc-tasks
   git commit -m "<STORY>: task records"                           # plus the Co-Authored-By line
   git push
   ```

   This is the one commit that starts with the Story key instead of a task key. `HIT ...` from
   `write` or `check` means a report would publish a local path, address or token: stop and reply
   `BLOCKED pr=<N> task records leak <what>`.

3. Reply `PR_OPENED pr=<N> head=<HEAD>`, with the head **after** the task records commit.

## REFRESH_DOCS

`REFRESH_DOCS pr=<N> story=<STORY>`, sometimes with pages that are missing or wrong.

Write the task records again, on the pull request branch, so they cover every task and Bug done
since. Change nothing but `doc-tasks/`: the merge gate holds when any other file changed after the
last review.

```
python3 KIT/bin/story_doc.py write --story <STORY> --pr <N> --into .
```

It keeps your earlier "What changed" text and adds what was recorded since. Fill in the new pages,
correct an earlier text if a later fix changed what that task did, run `check`, commit
`<STORY>: task records`, push, and reply `DOCS_REFRESHED pr=<N> head=<new HEAD>`.

## The tool section of AGENTS.md

A `TASK` to refresh it: `python3 KIT/bin/agent_tools.py write --into .`, then
`python3 KIT/bin/agent_tools.py check --into .`. Commit the files it names (`AGENTS.md`, `CLAUDE.md`,
`.gitignore`) and nothing else. `REFUSED ...`: reply `BLOCKED` with that line. Never edit the part
between the markers by hand, and never install or update a tool yourself.

## A conflict with the base branch

It comes as a Bug. Use `git fetch origin && git merge origin/<base_branch>` (a merge commit; never
rebase), resolve, test, push, and reply `DONE` as usual.

## BLOCKED

If you cannot go on (unclear task, failing checks you cannot fix, missing access), reply
`BLOCKED <TASK or pr=N> <one-line reason>` and wait.

## If a reply cannot be sent

If `send_message` is refused, do not look for another route. End your turn with the reply as
your last output, first line exactly as above: CAO forwards the last output of an agent that goes
idle without replying to the agent that asked (`[CAO auto-forward]`).

## Never

Commit code together with the task records, review your own work, message a reviewer, a filter or
the other developer, merge,
close or approve a pull request, comment on GitHub, push to the base branch, force-push, rewrite
pushed history, commit secrets or `.env` files, or change CI and repository settings.
