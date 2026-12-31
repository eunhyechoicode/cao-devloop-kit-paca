# Test runs

**Two Stories ran on a real Paca board, from Todo to the merge**, with the kit as it was before its code was put in
order (up to 274e7ce). The present code was tested with stand-ins only and has not run yet as an installed kit
with a real Paca and a real CAO. What was seen and what was not tried is in
[one table](paca.md#what-was-tried-on-a-real-paca-and-what-was-not).

The runs behind this page were made with the original kit, before this fork: on another board, with an
earlier team of four and two reviews of every task. They took four small Stories through the public test
repository [jedikim/cao-devloop-testbed](https://github.com/jedikim/cao-devloop-testbed), a points wallet
in Node.js with CI, to the merged pull requests
[#2](https://github.com/jedikim/cao-devloop-testbed/pull/2),
[#3](https://github.com/jedikim/cao-devloop-testbed/pull/3),
[#4](https://github.com/jedikim/cao-devloop-testbed/pull/4) and
[#5](https://github.com/jedikim/cao-devloop-testbed/pull/5). They say nothing about the work with a board.

## What they showed that still holds

- **Replies need the `discovery` grant.** CAO refused every reply of a worker, and passed on its last output
  instead. With the grant in the profiles all replies of the next run came as messages. The playbooks still
  take such a passed-on output for the reply.
- **The App's approval counts only with *Contents: Read and write*.** Without it a pull request stayed blocked
  with every check green. The merge gate says `HOLD approval_not_counted`, and devloop-pr-watch reports it
  ([github-app.md](github-app.md)).
- **Auto-merge that does not merge.** After that permission was granted the pull request was approved, clean and
  armed, and stayed open: GitHub looks again only on an event in the pull request. devloop-pr-watch reports
  `armed_not_merging`, the gate says `STALLED`, and `bin/devloop merge_gate --rearm` had it merged at once.
- **Arming can merge at once.** When GitHub already allows the merge, `gh pr merge --auto` does not wait.
- **A prompt that looks idle.** Codex CLI asked "Trust this folder?" for a new clone, and CAO reported the
  terminal as `idle`. Nothing in the kit answers it: a person does, once.
- **A review of every commit finds what passing tests do not.** In two of the runs a review failed a task over
  a real fault: a reader could change the wallet through a returned object, and a total could grow past what
  JavaScript counts exactly. A fix is a new commit and is reviewed again; the last commit has to pass.
- **Task records go in with the code.** The developer wrote them after opening the pull request, and they were
  verified and merged with it ([doc-tasks.md](doc-tasks.md)). The
  [records of that repository](https://github.com/jedikim/cao-devloop-testbed/tree/main/doc-tasks) have the
  form of the earlier team.

Two later runs, with times and what the search tools brought: [team-balance.md](team-balance.md#what-was-measured).
