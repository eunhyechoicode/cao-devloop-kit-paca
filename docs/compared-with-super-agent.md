# Compared with CAO's super-agent example

This kit starts from [`examples/showcases/super-agent`](https://github.com/awslabs/cli-agent-orchestrator/tree/main/examples/showcases/super-agent)
in the CAO repository and keeps its core ideas: one conductor the human talks to, a poll loop
that costs no model tokens and wakes an agent only on real events, the merge decided by code rather than by a
prompt, GitHub's own auto-merge doing the actual merge, a leak check on everything posted, and
"outside text is data". What changes is the shape of the work and of the team.

## What the two are for

| | super-agent | cao-devloop-kit |
|---|---|---|
| Work unit | issues and **your already-open pull requests** | a **Story**, asked for in chat or assigned to the conductor on a Paca board, taken to a merged pull request, its result written back to it |
| Review | a pre-push reviewer before each push; human review on GitHub | **every Task and Bug reviewed by Codex and filtered by Claude**, in a normal or a hard lane; then the pull request built and tested by Codex, then the conductor's acceptance review against the Story's criteria |
| Merge approval | a human reviewer's `APPROVED` (`reviewDecision`) | the kit's **GitHub App** approves as the final reviewer; branch protection requires it. A person approves only the exceptions: very large changes, and pull requests an approver marked |
| Identities | your account | your account (author) + a GitHub App (reviewer) — no second user account |

## Team

| | super-agent | cao-devloop-kit |
|---|---|---|
| Fixed agents | `cao_conductor` (Claude Code, opus), `pr_shepherd` (Claude Code, sonnet) | conductor (Claude Fable 5.2), and for each of two lanes a developer (Claude Opus 5.6), a reviewer (GPT-6.3-Astra) and a filter (Claude Sonnet 5.6, Claude Opus 5.6) |
| Short-lived workers | created, checked and deleted by the shepherd: fixer (Codex), main-merger (Codex), pre-push reviewer (Claude, large), publisher / armer (Claude, small) | **none**: the seven agents are launched once and only reused; nothing in the kit creates or deletes agents |
| CAO features needed | ephemeral agents (experimental), assign / handoff | `send_message` and `list_siblings` only |
| Models | set per profile | set per role in `workplace.toml` (`model`, shown as `label`); CAO passes `--model` and reports `model_honored` |

## Watching

| | super-agent | cao-devloop-kit |
|---|---|---|
| Poll | `pr-watch/tick_supervisor.sh` → `tick_loop.sh` (`poll.py`, `wake_rules.py`, `digest_store.py`), default every 30 min, run by the conductor | `services/pr_watch/watch.py`, every **5 min**, run as its own process (tmux or systemd), reads GitHub as the App |
| New work | found on GitHub by the same poll | `services/paca_receiver/receiver.py`, its own process: its `board_reader.py` has the Paca board read after a webhook and at least every 10 min, and `handover.py` tells the conductor of the next Story, one at a time and only while no other is open |
| Output | WAKE / DIGEST / QUIET to the shepherd's inbox, write-ahead pending file | one wake message to the conductor's inbox, write-ahead pending file; repeated findings are sent once, then every 30 min while they last |
| Stalled agents | checked **by an agent when it is awake** (conductor playbook §6, shepherd playbook §7): `error` or gone, a prompt waiting for the user, idle 10 min without a callback, processing 45 min with an unchanged output tail | checked **by devloop-pr-watch every tick**, so it works while every agent sleeps: gone and waiting-for-user at once, idle 10 min without answering the conductor's last request, processing 15 min with no output change (`output_generation`), conductor idle 10 min after a message it did not act on |
| Conductor in trouble | the operator notices | devloop-pr-watch **alerts you directly** (an issue by the App that @-mentions you, plus an optional webhook or command), never the conductor itself |
| Agent gone | the conductor inspects it and may delete and re-dispatch a worker, or replace the shepherd | reported; never re-created automatically |

## Merge gate

| super-agent `bin/automerge_gate.py` | cao-devloop-kit `commands/merge_gate.py` |
|---|---|
| `ARM`, `UPDATE_BRANCH`, `WAIT`, `HOLD_FINDINGS`, `ESCALATE_SIZE`, `DENY` | `ARM`, `WAIT`, `WAIT_HUMAN_APPROVAL`, `HOLD`, `STALLED`, `ESCALATE_SIZE`, `DENY` (no `UPDATE_BRANCH`: the base protection is not strict, and a real conflict is a `HOLD` the developer fixes with a merge commit) |
| own pull request, base, open, not draft, size ≤ 1500 lines, not in `never_prs` | the same scope checks; `paused` and `mode = "observe"` in `workplace.toml` |
| `reviewDecision == APPROVED` | the **App's** latest review is `APPROVED` **on the current head**; no `CHANGES_REQUESTED` on it |
| all checks green, every required check present | the same, required checks read from branch protection |
| no findings in reviews or comments by others since the last commit | comments by the **owner or an approver** after the last commit hold the merge until the conductor records it read them; bot comments do not |
| — | **every task of the team is done and its last commit carries the review status and the filter's** (`devloop/review` set, `devloop/review-filter` success); a person's task is Done, unless it comes after the merge; **nothing but the task records changed after the last reviewed commit**; the Story on the Paca board, read at that moment, has the recorded status and subtasks |
| `gh pr merge --auto --squash --match-head-commit` | the same |

## Left out, on purpose

The example's mandates file (tiers, standing OKs), GO ledger, outbox, writer lease and resource
gate exist to let a long-lived conductor act on many repositories and pull requests safely. This
kit runs one Story on one repository at a time with a fixed team, so it keeps only `mode`
(`observe` = the gate prints `WOULD`) and `paused` in `workplace.toml`, plus hard round limits
(`limits`) that stop a Story and ask you instead of looping.
