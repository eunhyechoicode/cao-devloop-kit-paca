#!/usr/bin/env python3
"""The conductor's record of each Story: its tasks, every review result, the pull request, why it
is stopped and the round counters. Only the conductor writes it (the merge gate adds that it armed
auto-merge); the merge gate, devloop-pr-watch, devloop-paca-receiver, commands/verdict.py and
commands/story_doc.py read it.

Start
  devloop story open      --story KEY --summary TEXT --branch NAME --base-sha SHA [--why TEXT] [--criterion TEXT ...]
                        (takes the Story: refused unless Paca shows a Story in Backlog or Todo that is assigned
                         to the conductor and to no person, every task that blocks it is Done, and no other
                         Story is open. With paca.enabled false Paca is not asked, and such a Story is also
                         finished without the board. With a receiver in use a Story starts only when that has handed
                         it over, after the sessions were cleared)
  devloop story describe  --story KEY [--why TEXT] [--criterion TEXT ...]

Work items
  devloop story add-task  --story KEY --task KEY --summary TEXT [--type Task|Bug] [--source agent|manual]
                        [--owner ai|human] [--after-merge] [--lane normal|hard]
                        (record it right after creating it as a subtask of the Story. Adding a key twice
                         changes nothing. --after-merge: a person's task that can only happen after the merge.
                         --lane: which developer, reviewer and filter do an AI task)
  devloop story sync      --story KEY
                        (compare with the Task and Bug subtasks of the Story in Paca: takes over what a person
                         added or changed and lists what is wrong. One with a person among its assignees is that
                         person's, every other the team's)
  devloop story planned   --story KEY
                        (every task of the Story is recorded and a subtask; `next` says PLAN until then)
  devloop story drop-task --story KEY --task KEY --note TEXT
                        (a person decided against it, or deleted it in Paca: it leaves the record. A done one
                         stays, because its reviews cover its commits, and no longer has to be a subtask)
  devloop story next      --story KEY     (the one thing to do next, also after a restart)
  devloop story task      --story KEY --task KEY --status implementing|review|filter|fixing|done
                        [--head SHA] [--base SHA] [--lane normal|hard]
                        (implementing: the task has a lane, or --lane gives it one. One that a person gave
                         back after a FAIL uses a fix round. filter: the review is recorded on the task head.
                         done: the filter passed on that same base and head)
  devloop story review    --story KEY --task KEY --stage review|filter --verdict PASS|FAIL --head SHA --report FILE

Pull request
  devloop story pr        --story KEY --number N --head SHA
  devloop story docs      --story KEY --head SHA          (the task records were written again)
  devloop story verify    --story KEY --head SHA          (VERIFY is being sent for this head)
  devloop story pr-result --story KEY --stage verify|final --verdict PASS|FAIL|ENV_FAIL --head SHA --report FILE
                        (ENV_FAIL: the build machine failed, not the code; it counts no round)
  devloop story ack       --story KEY --note TEXT [--comment-id ID]
                        (a message needed no dispatch; with --comment-id, a person's comment or review on
                         the pull request was read and handled, so the gate stops holding)

Stop and go on
  devloop story block     --story KEY --reason REASON --note TEXT [--ask MEMBER-ID]
                        (HUMAN_DECISION, HUMAN_APPROVAL, DEPENDENCY, INFRASTRUCTURE, AGENT_FAILURE, RETRY_LIMIT.
                         --ask: a person of the project is asked. The reason and the note become a comment on
                         the Story, and the person an assignee beside the conductor. The question waits until
                         `resume`, also when the Story stops again, and no other one is asked meanwhile)
  devloop story resume    --story KEY --note TEXT [--more-rounds N] [--merge-allowed] [--answered-in-chat]
                        [--keep KEY WORD]
                        (back to the step it stopped at. While a question waits, only after an answer: a person
                         of the project commented on the Story after it, the asked person took themself off the
                         Story, or --answered-in-chat. --merge-allowed: the user said that a commit on which
                         a person switched auto-merge off may merge after all; no answer on the board says that.
                         --keep: the status that a person gave this task or the Story, and that the Story stopped
                         over, stays until the work takes its next step. WORD is where a person said so: `chat`
                         (while a question waits, with --answered-in-chat), or the id of their comment on the Story,
                         after the question that `block --ask` posted. A subtask that a person assigned to
                         themself alone becomes their task: the team does no more on it, and the merge waits for it)

Finish
  devloop story merged    --story KEY     (GitHub merged it; stops with AFTER_MERGE while a person's task is open:
                                     the `sync` that finds the last one Done ends that)
  devloop story result    --story KEY [--tests TEXT]      (writes the Result Summary)
  devloop story reported  --story KEY --step field|comment   (it is saved on the board / on the pull request)
  devloop story close     --story KEY --result merged|abandoned
                        (merged: refused with HUMAN_OPEN, exit 5, while a person's task is open, and with
                         REPORT_PENDING, exit 9, until the result is saved and the Story is Done in Paca. The
                         table of `stats` then becomes a comment on the Story. When Paca does not confirm it,
                         NOT_SHOWN says so, and no command tries again.
                         abandoned: only a stopped Story. Its note becomes a comment on the Story, which goes to
                         Refinement with the conductor alone. REPORT_PENDING, exit 9, until that is in Paca:
                         until then every command only tries it again)

Look
  devloop story human | show --story KEY,  devloop story list
  devloop story stats     --story KEY | --all [--json]
                        (minutes by step, and which review sent a task back; then the table of the whole Story: its
                         time, how often work came back, its size and its settings. --all: a line for each Story
                         that was closed as merged, and their times together. --json: only the values of the table,
                         for a program; with --all a list of them)

Every command that changes the record then brings Paca up to it: the question to a person, the status of
the Story and of each subtask that the team has started, and as its assignee the role that has it now (the
Story: the conductor, and a person who is asked). When Paca cannot be reached, it prints
BOARD_BEHIND and the next command repeats what is missing. When Paca refuses a write, or a person has
changed the task meanwhile, it prints BOARD_REFUSED, stops the Story and exits 11: the command itself is
recorded, and after the board is put right `resume` goes on. For a subtask that Paca itself refused with a 403,
putting it right is also to move it out of Refinement, or to take an account off it that is none of the team's.
When a person means their change to stay, `resume --keep` takes it over instead.

A Story that stops, by `block` or by a command itself, gets one comment with the reason and the note, which says that it
is no question. There is none for what `--ask` asks, for giving the Story up and for a person's Refinement. When the
comment does not get through, BOARD_BEHIND says so and the next command tries again: nothing else changes by that.

While the pull request is open, and once more after the merge, the same commands then link it in Paca to the Story
and to each subtask of the team. Without a linked repository the Story gets one comment with its address. What is
missing is named with NOT_SHOWN. That stops nothing: a later command tries again, the last one is `close`.

A command that finds the Story without the conductor among its assignees prints TAKEN_OVER, and one that
finds that Paca no longer has it prints DELETED. Both exit 12 and close the Story for good: nothing more is
written to it or to its subtasks.

A command that finds the Story in Refinement, and still the conductor's, stops it: a person did that. It prints
BLOCKED with the reason REFINEMENT and exits 11. Until the person sets the status back nothing is written to the
board, no command names a teammate to send work to, and only `sync` ends this stop, when it finds the status
back. Another stop that is open, such as a question, waits under it, and `resume` ends that one alone.

Every write to the record is atomic and locked, and appends to the Story's history. A round counter that
passes its limit (workplace.toml limits) prints LIMIT_EXCEEDED, stops the Story with RETRY_LIMIT in
the same write and exits 4: no further fix is recorded until a person allows more rounds. What is
left for the conductor is its final check for that person (FINAL_CHECK).
"""
import argparse

from commands.story_commands.finish import do_close, do_merged, do_reported, do_result, github_pull
from commands.story_commands.look import do_human, do_list, do_next, do_show, do_stats
from commands.story_commands.pull_request import do_ack, do_docs, do_pr, do_pr_result, do_verify
from commands.story_commands.run import (STEPS_BEFORE, finish_giving_up, refuse_closed, refusing_unknown_status,
                                         run_command, save)
from commands.story_commands.start import do_describe, do_open
from commands.story_commands.stops import do_block, do_resume
from commands.story_commands.tasks import do_add_task, do_drop_task, do_planned, do_review, do_sync, do_task
from shared.settings import load
from shared.story.next_step import REPORT_STEPS
from shared.story.status import (CLOSED, PullRequestStage, ReviewStage, StopReason, TaskOwner, TaskSource, TaskStatus,
                                 Verdict)
from shared.team.roles import Lane


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)

    def cmd(name, *required):
        p = sub.add_parser(name)
        for flag in ('--story',) + required:
            p.add_argument(flag, required=True)
        return p

    o = cmd('open', '--summary', '--branch', '--base-sha')
    o.add_argument('--why')
    o.add_argument('--criterion', action='append', default=[])
    ds = cmd('describe')
    ds.add_argument('--why')
    ds.add_argument('--criterion', action='append', default=[])
    a = cmd('add-task', '--task', '--summary')
    a.add_argument('--type', choices=['Task', 'Bug'], default='Task')
    a.add_argument('--source', choices=[source.value for source in TaskSource], default=TaskSource.AGENT.value)
    a.add_argument('--owner', choices=[owner.value for owner in TaskOwner], default=TaskOwner.AI.value)
    a.add_argument('--after-merge', action='store_true')
    a.add_argument('--lane', choices=[lane.value for lane in Lane])
    cmd('sync')
    cmd('planned')
    cmd('drop-task', '--task', '--note')
    t = cmd('task', '--task')
    t.add_argument('--status', required=True, choices=[status.value for status in TaskStatus])
    t.add_argument('--head')
    t.add_argument('--base')
    t.add_argument('--lane', choices=[lane.value for lane in Lane])
    r = cmd('review', '--task', '--head', '--report')
    r.add_argument('--stage', required=True, choices=[stage.value for stage in ReviewStage])
    r.add_argument('--verdict', required=True, choices=[
        verdict.value for verdict in Verdict if verdict != Verdict.ENV_FAIL])
    cmd('pr', '--head').add_argument('--number', required=True, type=int)
    cmd('docs', '--head')
    cmd('verify', '--head')
    pr = cmd('pr-result', '--head', '--report')
    pr.add_argument('--stage', required=True, choices=[stage.value for stage in PullRequestStage])
    pr.add_argument('--verdict', required=True, choices=[verdict.value for verdict in Verdict])
    cmd('ack', '--note').add_argument('--comment-id')
    b = cmd('block', '--note')
    b.add_argument('--reason', required=True, choices=[
        reason.value for reason in StopReason if reason not in (StopReason.AFTER_MERGE, StopReason.REFINEMENT)])
    b.add_argument('--ask')
    rs = cmd('resume', '--note')
    rs.add_argument('--more-rounds', type=int, default=0)
    rs.add_argument('--merge-allowed', action='store_true')
    rs.add_argument('--answered-in-chat', action='store_true')
    rs.add_argument('--keep', nargs=2, metavar=('KEY', 'WORD'))
    cmd('merged')
    cmd('result').add_argument('--tests')
    cmd('reported').add_argument('--step', required=True, choices=REPORT_STEPS)
    cmd('close').add_argument('--result', required=True, choices=[state.value for state in CLOSED])
    for name in ('show', 'next', 'human'):
        cmd(name)
    st = sub.add_parser('stats')
    which = st.add_mutually_exclusive_group(required=True)
    which.add_argument('--story')
    which.add_argument('--all', action='store_true')
    st.add_argument('--json', action='store_true')
    sub.add_parser('list')
    return ap


# Each command's function, in the order of the arguments above.
COMMANDS = {
    'open': do_open, 'describe': do_describe,
    'add-task': do_add_task, 'sync': do_sync, 'planned': do_planned, 'drop-task': do_drop_task, 'task': do_task,
    'review': do_review,
    'pr': do_pr, 'docs': do_docs, 'verify': do_verify, 'pr-result': do_pr_result, 'ack': do_ack,
    'block': do_block, 'resume': do_resume,
    'merged': do_merged, 'result': do_result, 'reported': do_reported, 'close': do_close,
    'show': do_show, 'next': do_next, 'human': do_human, 'stats': do_stats, 'list': do_list}
# These take no lock and write nothing. Every other one runs with the steps of run_command() around it.
ONLY_LOOK = ('show', 'next', 'human', 'stats', 'list')
# What run_command() leaves out: `open` makes the record and writes it itself, a closed Story still takes an `ack`, and
# `close` is what gives a Story up.
LEAVES_OUT = {'open': (*STEPS_BEFORE, save), 'ack': (refuse_closed,), 'close': (finish_giving_up,)}


def main(argv=None, cfg=None, pull=None):
    """`cfg` and `pull` are only passed by the tests; a real run reads the settings and GitHub."""
    args = parser().parse_args(argv)
    cfg, do = cfg or load(), COMMANDS[args.cmd]
    args.pull = pull or (lambda number: github_pull(cfg, number))
    if args.cmd in ONLY_LOOK:
        with refusing_unknown_status():
            do(cfg, args)
        return
    run_command(cfg, args, do, LEAVES_OUT.get(args.cmd, ()))
