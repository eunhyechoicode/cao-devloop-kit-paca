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
                         REPORT_PENDING, exit 9, until the result is saved and the Story is Done in Paca.
                         abandoned: only a stopped Story. Its note becomes a comment on the Story, which goes to
                         Refinement with the conductor alone. REPORT_PENDING, exit 9, until that is in Paca:
                         until then every command only tries it again)

Look
  devloop story human | show --story KEY,  devloop story list
  devloop story stats     --story KEY     (minutes by step, and which review sent a task back)

Every command that changes the record then brings Paca up to it: the question to a person, the status of
the Story and of each subtask that the team has started, and as its assignee the role that has it now (the
Story: the conductor, and a person who is asked). When Paca cannot be reached, it prints
BOARD_BEHIND and the next command repeats what is missing. When Paca refuses a write, or a person has
changed the task meanwhile, it prints BOARD_REFUSED, stops the Story and exits 11: the command itself is
recorded, and after the board is put right `resume` goes on. For a subtask that Paca itself refused with a 403,
putting it right is also to move it out of Refinement, or to take an account off it that is none of the team's.
When a person means their change to stay, `resume --keep` takes it over instead.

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
import os
import sys

from commands.story_commands.board import give_up, reading, write_first
from commands.story_commands.look import do_human, do_list, do_next, do_show, do_stats
from commands.story_commands.pull_request import (do_ack, do_docs, do_pr, do_pr_result, do_verify,
                                                  refuse_without_pull_request)
from commands.story_commands.run import (STEPS_BEFORE, finish_giving_up, refuse_closed, refusing_unknown_status,
                                         run_command, save)
from commands.story_commands.start import do_describe, do_open
from commands.story_commands.tasks import (do_add_task, do_drop_task, do_planned, do_review, do_sync, do_task,
                                           find_task)
from shared.leaks import scan_text
from shared.paca.api import Paca
from shared.paca.links import for_github
from shared.paca.statuses import BoardStatus
from shared.settings import board_on, load
from shared.story.flow import (REPORT_STEPS, classify, on_board, open_human, result_text, status_name, taken_by_person,
                               verify_rows)
from shared.story.read_board import TaskChanged, find_answer, names_of, read_before_write, read_story
from shared.story.records import add_to_history, now
from shared.story.status import (CLOSED, PullRequestStage, ReviewStage, StopReason, StoryEnd, StoryState, TaskOwner,
                                 TaskSource, TaskStatus, Verdict)
from shared.story.stops import begin_stop, end_stop, end_without_merge, open_question, stop_besides_refinement
from shared.story.write_board import due_writes, write_what_is_due
from shared.team.roles import Lane, TeamRole


# ---------------------------------------------------------------- what a person changed on the board

def take_repairs(cfg, data):
    """For `resume`: take over what a person changed on a subtask because Paca `refused` the write to it. Only two
    changes are that: its status, when that was Refinement, and its assignees, when an account was on it that is none
    of the team's. With any other change the record stays, and the look before the write names the difference."""
    team, done = set(cfg['paca']['members'].values()), status_name(cfg, BoardStatus.DONE)
    for key, board in [(t['key'], t['board']) for t in data['tasks']
                       if 'refused' in (t.get('board') or {}) and not t.get('detached')]:
        with reading(key):
            found, seen = on_board(Paca(cfg).task(key)), board['seen']
        moved = seen['status'] == status_name(cfg, BoardStatus.REFINEMENT) and found['status'] not in ('', done)
        freed = not team.issuperset(seen['assignees']) and team.issuperset(found['assignees'])
        if (moved or found['status'] == seen['status']) and (freed or found['assignees'] == seen['assignees']):
            board['seen'] = found


def change_to_keep(data, key):
    """How the task was found when the Story stopped over a person's change of it: as the stop has it, or a sync, when
    one found the subtask taken by a person first. Exits when the Story is not stopped over a change of this task."""
    changed, taken = stop_besides_refinement(data).get('changed') or {}, taken_by_person(data)
    if changed.get('key') == key:
        return changed['found']
    if key in taken:
        return taken[key]
    sys.exit(f"REFUSED {data['story']} is not stopped over a change of {key}\n"
             'hint: run devloop story sync, or devloop story resume without --keep: they name what is in the way')


def read_change(cfg, data, paca, key, board):
    """(how the task is now, or None when it is no work item any more; what is changed). Exits when it is as the team
    left it."""
    fields = {'assignees': [cfg['paca']['members'][TeamRole.CONDUCTOR]]} if 'asked' in board else {}
    try:
        read_before_write(cfg, data, paca, key, board, fields, 'status')
    except TaskChanged as exc:
        return exc.found, str(exc)
    sys.exit(f'REFUSED {key} is as the team left it: run devloop story resume without --keep')


def why_assignees_cannot_stay(cfg, paca, board, found, kinds, is_story):
    """Why the assignees are not those that the team left, or wanted by a write without an answer, or None."""
    sent = board.get('sent') or {}
    left = sent['value'] if sent.get('field') == 'assignees' else board['seen']['assignees']
    if found['assignees'] in (left, board['seen']['assignees'] if is_story else left):
        return None
    _, both = classify(cfg, {'assignees': {a: kinds.get(a) for a in found['assignees']}})
    return (f"it {both or 'has other assignees, and only one person alone on an unfinished subtask can stay'}; "
            f'set its assignees to {names_of(paca, left)}')


def why_status_cannot_stay(cfg, board, found, is_done, is_story, becomes_theirs):
    """Why the status that a person gave the task contradicts the record, or None."""
    done = status_name(cfg, BoardStatus.DONE)
    if not found['status']:
        return 'it has no status; give it one'
    if is_story and found['status'] == status_name(cfg, BoardStatus.REFINEMENT):
        return 'a Story in Refinement is stopped; devloop story sync ends that when a person has set the status back'
    if found['status'] == done and not is_done:
        return (f"Done comes from {'the merge' if is_story else 'the review and the filter of its commit'}; give it "
                'another status' + ('' if is_story else ', and Done again when it is their task in the record'
                                    if becomes_theirs else ', or take it off the Story when nobody wants it'))
    if is_done and found['status'] != done:
        return (f"its work is done, and the board has to say so; set it to {board['seen']['status']!r} again and run "
                'devloop story resume without --keep')
    return None


def hand_to_person(data, item, paca, found, word):
    """The subtask becomes the task of the person who took it. Its commits then count for no review, so the gate names
    them."""
    key = item['key']
    item.update(owner=TaskOwner.HUMAN, status=TaskStatus.TODO,
                board={'seen': found, 'taken': {'word': word, 'at': now()}})
    add_to_history(data, 'keep', task=key, field='assignees', value=found['assignees'], word=word)
    print(f"KEPT {key} owner=human assigned to {names_of(paca, found['assignees'])} word={word}")


def keep_status(data, key, board, found, step, word):
    """The status is then what the team left, and `kept` until the task's own status, or the Story's, changes in the
    record."""
    board['seen'].update(found)
    for mark in ('sent', 'refused'):
        board.pop(mark, None)
    board['kept'] = {'status': found['status'], 'word': word, 'at': now(), 'step': step}
    if key == data['story']:
        data['board_status'] = step
    add_to_history(data, 'keep', task=key, field='status', value=found['status'], word=word)
    print(f"KEPT {key} status={found['status']!r} word={word}")


def keep(cfg, data, key, word):
    """For `resume --keep`: the status that a person gave the Story or a subtask stays, on their `word`. Only the
    change that the Story stopped over. A subtask that is assigned to one person alone, and not done, becomes theirs, as
    a sync takes over one that was not started. Exits when it cannot stay. Returns None, or the line for a task that was
    changed again: the Story is then stopped over that."""
    stopped_over, is_story = change_to_keep(data, key), key == data['story']
    item, paca = data if is_story else find_task(data, key), Paca(cfg)
    board, step = item['board'], data['blocked']['resume'] if is_story else item['status']
    is_done = data['blocked']['resume'] == BoardStatus.DONE if is_story else item['status'] == TaskStatus.DONE
    with reading(key):
        found, change = read_change(cfg, data, paca, key, board)
        kinds = {m['id']: m['kind'] for m in paca.members()}
    if not found:
        sys.exit(f'REFUSED {key} cannot stay like this: {change}; undo that, or run devloop story drop-task when a '
                 'person says that it goes')
    becomes_theirs = not is_done and [kinds.get(a) for a in found['assignees']] == ['human']
    why_not = (None if becomes_theirs else why_assignees_cannot_stay(cfg, paca, board, found, kinds, is_story)) \
        or why_status_cannot_stay(cfg, board, found, is_done, is_story, becomes_theirs)
    if why_not:
        sys.exit(f'REFUSED {key} cannot stay like this: {why_not}')
    state = {'status': found['status']} if is_story else found     # the Story's assignees are the team's own here
    if state != stopped_over:
        end_stop(cfg, data)
        begin_stop(data, StopReason.HUMAN_DECISION, f'{key} was changed again: {change}')
        stop_besides_refinement(data)['changed'] = {'key': key, 'found': state}
        return f'NOT_KEPT {key} was changed again since the Story stopped: {change}'
    if becomes_theirs:
        hand_to_person(data, item, paca, found, word)
    else:
        keep_status(data, key, board, found, step, word)
    return None

# ---------------------------------------------------------------- command line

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
    for name in ('show', 'next', 'human', 'stats'):
        cmd(name)
    sub.add_parser('list')
    return ap


def github_pull(cfg, number):
    from shared.github.api import GitHubApp
    return GitHubApp(cfg).get(f'pulls/{number}')


def apply(cfg, args, data):
    """Change the record for a command without a function of its own yet. Returns (line to print, exit code)."""
    cmd = args.cmd
    if cmd == 'block':
        if args.ask and not board_on(cfg):
            sys.exit('REFUSED --ask needs the board')
        begin_stop(data, args.reason, args.note, args.ask)
        return f'BLOCKED {args.story} reason={args.reason}', 0

    if cmd == 'resume':
        blocked = stop_besides_refinement(data)
        if not blocked and data.get('blocked'):
            sys.exit(f"REFUSED {args.story} is stopped on the board: {data['blocked']['note']}\n"
                     'hint: devloop story sync ends this stop then')
        if not blocked:
            sys.exit(f'REFUSED {args.story} is not blocked')
        left = [t['key'] for t in open_human(data)] if data.get('merged') else []
        if blocked['reason'] == StopReason.AFTER_MERGE and left:
            sys.exit(f"HUMAN_OPEN {','.join(left)}")
        asked, answer = open_question(data), {}
        comment = args.keep[1] if args.keep and args.keep[1] != 'chat' else None
        if args.keep and not board_on(cfg):
            sys.exit('REFUSED --keep needs the board')
        if args.keep and not comment and (comment == '' or asked and not args.answered_in_chat):
            sys.exit("REFUSED --keep needs the person's word: the id of their comment, or `chat`, which needs "
                     '--answered-in-chat while a question waits')
        if comment and not asked:
            sys.exit(f'REFUSED comment {comment} answers no question: ask the person with devloop story block --ask '
                     'first, or in chat')
        if asked:
            with reading(args.story):
                answer = {'answer': 'in chat' if args.answered_in_chat and not comment else
                          find_answer(cfg, data, Paca(cfg), comment)[1]}
            if comment and not answer['answer']:
                sys.exit(f'REFUSED comment {comment} is none by a human member on {args.story} after the question')
            if not answer['answer']:
                trouble = write_what_is_due(cfg, data)       # the question itself may not be there yet
                print(f'REFUSED {args.story} waits for an answer: no human member commented on it after the '
                      f"question, and {asked['person']} did not leave it to the conductor\n"
                      'hint: --answered-in-chat when the answer came in chat', file=sys.stderr)
                sys.exit(11 if trouble == 'BOARD_REFUSED' else 1)
            if args.merge_allowed and not args.answered_in_chat:
                sys.exit('REFUSED --merge-allowed is the word of the user in chat: it needs --answered-in-chat')
        if args.keep:
            again = keep(cfg, data, args.keep[0], answer['answer'] if comment else 'the user in chat')
            if again:
                return again, 11
        if board_on(cfg):
            take_repairs(cfg, data)
        end_stop(cfg, data)
        data['extra_rounds'] = data.get('extra_rounds', 0) + max(0, args.more_rounds)
        add_to_history(data, 'resume', reason=blocked['reason'], note=args.note, **answer)
        if not data.get('merged'):
            data['sync_due'] = True          # the answer may have been given on the board
            data.pop('verify_sent', None)    # and the request may have died with its agent
            if args.merge_allowed:
                data.pop('auto_merge_off', None)
        elif left:
            begin_stop(data, StopReason.AFTER_MERGE, 'after the merge: ' + ', '.join(left))
        return (f"RESUMED {args.story} reason={blocked['reason']} step={blocked.get('step') or '-'}"
                + (f" answer={answer['answer']}" if answer else '')
                + (f" waiting_for={','.join(left)}" if left else '')), 0

    if cmd == 'merged':
        refuse_without_pull_request(args, data)
        seen = args.pull(data['pr'])
        if not seen.get('merged'):
            sys.exit(f"NOT_MERGED pr={data['pr']} state={seen.get('state')}")
        if not data.get('merged'):
            data['merged'] = {'head': seen['head']['sha'], 'commit': seen.get('merge_commit_sha'),
                              'at': seen.get('merged_at')}
            data['pr_head'] = seen['head']['sha']
            end_stop(cfg, data)
            add_to_history(data, 'merged', head=data['merged']['head'])
        left = open_human(data)
        # Run again it leaves another stop, or a question, as it is: the `resume` of that one leads to AFTER_MERGE.
        if left and (stop_besides_refinement(data) or {}).get('reason') in (None, StopReason.AFTER_MERGE):
            begin_stop(data, StopReason.AFTER_MERGE, 'after the merge: ' + ', '.join(t['key'] for t in left))
        return (f"MERGED {args.story} pr={data['pr']} commit={(data['merged']['commit'] or '')[:12]}"
                + (f" waiting_for={','.join(t['key'] for t in left)}" if left else '')), 0

    if cmd == 'result':
        return write_result(cfg, data, args.tests), 0

    if cmd == 'reported':
        result = data.get('result')
        if not result:
            sys.exit('REFUSED run devloop story result first')
        result.setdefault('reported', {})[args.step] = now()
        if all(s in result['reported'] for s in REPORT_STEPS):
            data['board_status'] = BoardStatus.DONE
        add_to_history(data, 'reported', step=args.step)
        return f'REPORTED {args.story} {args.step}', 0

    if cmd == 'close':
        if args.result == StoryState.MERGED:
            write_first(cfg, data)
        left = open_human(data)
        if args.result == StoryState.ABANDONED and data.get('merged'):
            sys.exit(f'REFUSED {args.story} is merged: finish its report instead')
        if args.result == StoryState.ABANDONED and data.get('armed'):
            sys.exit(f'REFUSED auto-merge is on: run KIT/bin/devloop merge_gate --story {args.story} --disarm first')
        if args.result == StoryState.ABANDONED and board_on(cfg) and not data.get('blocked'):
            sys.exit(f'REFUSED stop {args.story} first (block --reason HUMAN_DECISION): the note says why')
        if args.result == StoryState.MERGED and left:
            print(f"HUMAN_OPEN {','.join(t['key'] for t in left)}")
            print('hint: the Story stays stopped (AFTER_MERGE) until the person has done these', file=sys.stderr)
            sys.exit(5)
        if args.result == StoryState.MERGED and board_on(cfg):
            missing = [s for s in REPORT_STEPS if s not in ((data.get('result') or {}).get('reported') or {})]
            if not data.get('merged') or missing:
                print(f"REPORT_PENDING {','.join(missing) or 'merged'}")
                sys.exit(9)
            due = [key for key, *_ in due_writes(cfg, data)]
            if due:
                print(f"REPORT_PENDING {','.join(due)} not on the board yet")
                sys.exit(9)
            with reading(args.story):
                status = read_story(cfg, data, Paca(cfg))['status']
            if status != status_name(cfg, BoardStatus.DONE):
                print(f'REPORT_PENDING {args.story} is {status} on the board')
                sys.exit(9)
        if args.result == StoryState.MERGED:
            data.update(state=StoryState.MERGED, blocked=None)
            add_to_history(data, 'close', result=StoryState.MERGED)
        elif board_on(cfg):
            give_up(cfg, data)
        else:
            end_without_merge(data, StoryEnd.GIVEN_UP, (data.get('blocked') or {}).get('note'))
        return f'CLOSED {args.story} {args.result}', 0
    raise AssertionError(cmd)


def write_result(cfg, data, tests):
    if not data.get('merged'):
        sys.exit(f"REFUSED {data['story']} is not merged: run devloop story merged first")
    left = open_human(data)
    if left:
        sys.exit(f"HUMAN_OPEN {','.join(t['key'] for t in left)}")
    if not tests:
        passed = next((pr_result for pr_result in reversed(data['pr_results'])
                       if pr_result['stage'] == PullRequestStage.VERIFY and pr_result['verdict'] == Verdict.PASS), None)
        if passed and os.path.exists(passed['report']):
            with open(passed['report'], encoding='utf-8', errors='replace') as fh:
                tests = '; '.join(verify_rows(fh.read()))
    if not tests:
        sys.exit('REFUSED no test results found in the verify report: pass --tests "<what ran and how it ended>"')
    text = for_github(cfg, result_text(cfg, data, tests))   # it is posted on the pull request too
    hits = scan_text(text)
    if hits:
        sys.exit(f"REFUSED leak_check: {', '.join(sorted({k for k, _ in hits}))} in the result\n"
                 'hint: pass --tests without local paths, addresses, tokens or e-mail addresses')
    folder = os.path.join(cfg['state_dir'], 'reports', data['story'])
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, 'result-summary.md')
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(text)
    reported = (data.get('result') or {}).get('reported') or {}
    data['result'] = {'file': path, 'at': now(), 'reported': reported}
    add_to_history(data, 'result')
    return f'RESULT {path}'


# Each command's function, in the order of the arguments above.
COMMANDS = {
    'open': do_open, 'describe': do_describe,
    'add-task': do_add_task, 'sync': do_sync, 'planned': do_planned, 'drop-task': do_drop_task, 'task': do_task,
    'review': do_review,
    'pr': do_pr, 'docs': do_docs, 'verify': do_verify, 'pr-result': do_pr_result, 'ack': do_ack,
    'block': apply, 'resume': apply,
    'merged': apply, 'result': apply, 'reported': apply, 'close': apply,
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
