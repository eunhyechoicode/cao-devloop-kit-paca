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
import fcntl
import json
import os
import sys
import time
from contextlib import contextmanager

from commands.clearing import drop as drop_clearing
from shared.settings import board_on, for_github, load, paca_problems, receiver_problems, require_valid
from shared.story.flow import (REPORT_STEPS, STATUS_JOB, STEPS, TASK_TO_BOARD, UnknownStatus, acting,
                               armed_on_head, classify, closed_as, compare_links, compare_story, is_human, next_step,
                               not_admitted, on_board, open_before_merge, open_human, relevant, result_text, status_of,
                               stopped_on_board, timing, verify_rows, work_snapshot)
from shared.paca.api import Paca, PacaError, WriteOutcome
from shared.paca.roles import check_roles
from shared.paca.statuses import BoardStatus
from shared.story.records import Claims, ClaimState, Refused, now
from shared.story.status import (CLOSED, PullRequestStage, ReviewStage, StopReason, StoryEnd, StoryState, TaskOwner,
                                 TaskSource, TaskStatus, Verdict)
from shared.team.roles import Job, Lane, TeamRole


def stories_dir(cfg):
    path = os.path.join(cfg['state_dir'], 'stories')
    os.makedirs(path, exist_ok=True)
    return path


def story_path(cfg, key):
    if not key or '/' in key or key.startswith('.'):
        sys.exit(f'bad story key {key!r}')
    return os.path.join(stories_dir(cfg), f'{key}.json')


class RecordInUse(Exception):
    """Another command has the lock, for longer than the caller waits."""


@contextmanager
def locked(cfg, limit=None):
    """Only one command at a time works with the records. Waits for the lock; with a limit, so many seconds."""
    end = None if limit is None else time.monotonic() + limit
    lock_path = os.path.join(stories_dir(cfg), '.lock')
    with open(lock_path, 'w') as fh:
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | (0 if limit is None else fcntl.LOCK_NB))
                break
            except BlockingIOError:     # only with a limit
                time.sleep(0.1)
                if time.monotonic() >= end:     # by the clock: on a loaded machine a sleep lasts longer
                    raise RecordInUse from None
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def read_story(cfg, key, must_exist=True):
    path = story_path(cfg, key)
    if not os.path.exists(path):
        if must_exist:
            sys.exit(f'NO_STORY {key}\nhint: run `devloop story open` first')
        return None
    with open(path) as fh:
        try:
            return json.load(fh)
        except ValueError as exc:
            sys.exit(f'state_corrupt:{path}:{exc}')


def write_story(cfg, data):
    path = story_path(cfg, data['story'])
    tmp = path + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def find_task(data, key):
    for task in data['tasks']:
        if task['key'] == key:
            return task
    sys.exit(f"NO_TASK {key} in {data['story']}\nhint: run `devloop story add-task` first")


def under_way(data):
    """The task that is being worked on, or None. Only an AI task is ever between todo and done."""
    return next((t for t in data['tasks'] if t['status'] not in (TaskStatus.TODO, TaskStatus.DONE)), None)


def on_task_commit(task, stage):
    """The stage's verdict was given on the task's present base and head."""
    seen = (task.get('reviews') or {}).get(stage)
    return bool(seen) and all(seen.get(k) == task.get(k) for k in ('base', 'head'))


def log(data, event, **fields):
    data.setdefault('history', []).append({'at': now(), 'event': event, **fields})
    data['updated_at'] = now()


def set_stage(data):
    """The status the work has reached, worked out from the record after every command. The Story is in
    Review when no task is under way and the last thing that counts is a verify, or a result that is
    no FAIL; what counts besides is an AI task that was done, because it brings new commits. Otherwise
    it is In Progress. A stopped Story keeps the status it has and remembers where it goes on. After
    the merge only `reported` moves it, and a closed one stays where it is."""
    if data.get('merged') or data['state'] in CLOSED:
        return
    last = next((e for e in reversed(data['history']) if e['event'] in ('verify', 'pr-result')
                 or e['event'] == 'task' and e['status'] == TaskStatus.DONE and e['owner'] == TaskOwner.AI),
                {'event': 'open'})
    checked = last['event'] in ('verify', 'pr-result') and last.get('verdict') != Verdict.FAIL
    board_status = BoardStatus.REVIEW if checked and not under_way(data) else BoardStatus.IN_PROGRESS
    if data.get('blocked'):
        data['blocked']['resume'] = board_status
    else:
        data['board_status'] = board_status


def limit_check(cfg, data, name, value):
    limit = cfg.get('limits', {}).get(name)
    if limit is None:
        return False
    limit += data.get('extra_rounds', 0)
    if value > limit:
        print(f'LIMIT_EXCEEDED {name}={value} limit={limit}')
        return True
    return False


def stop_at_limit(data, what):
    """Over a round limit the script stops the Story itself, so the loop cannot go on by oversight.
    The conductor adds its final check: `block` again with the same reason only replaces the note."""
    stop(data, StopReason.RETRY_LIMIT, f"{what} The conductor's final check is not written yet.")
    return (f"BLOCKED {data['story']} reason=RETRY_LIMIT\n"
            f"FINAL_CHECK no fix goes out without a person's word. Read the last reports and the change, then "
            f"KIT/bin/devloop story block --story {data['story']} --reason RETRY_LIMIT --note \"<your final check>\"")


def record_armed(cfg, key, head, why=None):
    """Called by commands/merge_gate.py once GitHub's auto-merge is on for this head (None: it is off). `why` is the
    decision for which --guard turned it off: `next` shows it, and devloop-pr-watch tells it. Like the next two it takes
    no lock: the gate has it for its whole run."""
    data = read_story(cfg, key)
    if (data.get('armed') or {}).get('head') == head:
        return   # known already (or off, and known to be off)
    if head:
        data['armed'] = {'head': head, 'at': now(), 'tasks': work_snapshot(data)}
        data['pr_head'] = head
        data.pop('turned_off', None)
    else:
        armed = data.pop('armed', None)
        if why:
            data['turned_off'] = {'head': armed['head'], 'at': now(), 'why': why}
    log(data, 'armed' if head else 'disarmed', head=head)
    write_story(cfg, data)


def record_switched_off(cfg, key, head):
    """Called by commands/merge_gate.py when GitHub shows auto-merge off although the gate had switched it on
    and did not switch it off: a person stopped this head. Only their word starts it again
    (`resume --merge-allowed`)."""
    data = read_story(cfg, key)
    armed = data.pop('armed', None)
    if not armed:
        return
    if armed.get('head') == head:
        data['auto_merge_off'] = {'head': head, 'at': now()}
    log(data, 'switched-off', head=head)
    write_story(cfg, data)


def record_gate_wait(cfg, key):
    """The gate said WAIT: devloop-pr-watch wakes the conductor once more when the pull request is ready."""
    data = read_story(cfg, key)
    data['gate_wait'] = now()
    write_story(cfg, data)


# ---------------------------------------------------------------- what is due on the board

def status_name(cfg, key):
    return cfg['paca']['statuses'][key]


def other_stop(data):
    """The stop that is no person's Refinement, also when one lies over it, or None."""
    return data['blocked']['under'] if stopped_on_board(data) else data.get('blocked')


def set_other_stop(data, blocked):
    if stopped_on_board(data):
        data['blocked']['under'] = blocked
    else:
        data['blocked'] = blocked


def asking(data):
    """The question to a person that waits for an answer, or None: the `person`, the `text`, the id of its
    `comment` and the time `at` which it was posted, and what `failed` when the last try to ask did.
    Without a person it asks nobody: it is the comment with which the team gives the Story up."""
    return (other_stop(data) or {}).get('question')


def giving_up(data):
    asked = asking(data)
    return bool(asked) and not asked['person']


def unposted(data):
    asked = asking(data)
    return bool(asked) and not asked['comment']


def missing(board, due):
    """The field to write next, or None, in the order of `due`."""
    return next((field for field in due if due[field] != board['seen'][field]), None)


def due_writes(cfg, data):
    """[(key, its `board`, what has to be there, the role that has it now or None)] where the board is not
    known to be up to the record. For a done task only the status counts. A person's task is never here,
    nor one that has not started or has left the Story; one that no sync has seen has no `board`, and
    `next` asks for the sync. The Story's assignees count from its first question on. It comes first, and
    they do: a question goes out, and the person is taken off again, also when a person changed a subtask or
    the Story's status. Only a write of that status without an answer, when somebody changed the Story since,
    holds them back. When the team gives the Story up, its subtasks stay as they are. A status that a person
    `kept` is due as it is."""
    asked, members = asking(data), cfg['paca']['members']
    items = [(t['key'], t, TASK_TO_BOARD[status_of(t)]) for t in data['tasks'] if not giving_up(data)
             and not is_human(t) and t['status'] != TaskStatus.TODO and t.get('board') and not t.get('detached')]
    rows = []
    for key, item, board_status in [(data['story'], data, data['board_status'])] + items:
        role, due = None, {'status': status_name(cfg, board_status)}
        if item is data and 'asked' in item['board']:
            who = [asked['person']] if asked and asked['person'] else []
            role = ' and '.join([TeamRole.CONDUCTOR] + who)
            due = {'assignees': sorted([members[TeamRole.CONDUCTOR]] + who), **due}
        elif item is not data and board_status != BoardStatus.DONE:
            role = acting(cfg, item, STATUS_JOB[item['status']])
            due['assignees'] = [members[role]]
        if 'kept' in item['board']:
            due['status'] = item['board']['seen']['status']
        if giving_up(data) or 'sent' in item['board'] or missing(item['board'], due) or item is data and unposted(data):
            rows.append((key, item['board'], due, role))
    return rows


def named(paca, ids):
    try:
        names = {m['id']: f"{m['name']} ({m['id']})" for m in paca.members()}
    except PacaError:
        names = {}      # what was found counts without the names too
    return ', '.join(names.get(i, i) for i in ids) or 'nobody'


class StoryLost(Exception):
    """The Story is no longer the team's: `how` it was lost, and what was `found`."""

    def __init__(self, how, found):
        super().__init__(found)
        self.how, self.found = how, found


class StoryStopped(StoryLost):
    """It is the team's still, but a person stopped it on the board, and the record does not know yet."""


class Changed(PacaError):
    """A person changed a task that the team was to write. `found` is how it is now, None when it is no work item of
    the Story any more."""

    def __init__(self, why, found):
        super().__init__(0, why, WriteOutcome.CONFLICT)
        self.found = found


def the_story(cfg, data, paca):
    """The Story as Paca has it now, for every read of it after `open`. Raises StoryLost when a person took
    the conductor off it, or when Paca does not have it any more. Any other 404 says nothing about the Story.
    Raises StoryStopped when it is in Refinement and neither the team's giving up nor a known stop explains that."""
    try:
        story = paca.task(data['story'])
    except PacaError as exc:
        if exc.status == 404 and 'TASK_NOT_FOUND' in str(exc):
            raise StoryLost(StoryEnd.DELETED, 'Paca has no such task any more') from None
        raise
    if cfg['paca']['members'][TeamRole.CONDUCTOR] not in story['assignees']:
        raise StoryLost(StoryEnd.TAKEN_OVER,
                        f"it is assigned to {named(paca, story['assignees'])}, no longer to the conductor")
    refinement = status_name(cfg, BoardStatus.REFINEMENT)
    if story['status'] == refinement and data['board_status'] != BoardStatus.REFINEMENT \
            and not stopped_on_board(data):
        raise StoryStopped(BoardStatus.REFINEMENT,
                           f'a person set it to {refinement!r} on the board; it goes on when a person '
                           f"sets it to {data['board']['seen']['status']!r} again")
    return story


def is_set_back(cfg, data, story):
    """Has the person who stopped the Story set its status back: to the one the team left, or the one it is due?"""
    return stopped_on_board(data) and story['status'] in (data['board']['seen']['status'],
                                                          status_name(cfg, data['board_status']))


def look_again(cfg, data, paca, key, board, due, field):
    """Read a task before a write to it, and return it: that write is then bound to its version. The
    task has to be as the team left it: as `seen`, or as the one write whose answer is missing (`sent`)
    leaves it, which is then taken over. As `seen`, but with another version than the kept one, that
    write may have been taken back: a conflict, like anything else. Changes that cancel out are none.
    Before a write to a subtask the Story is read too, because it has to be the team's still.

    On the Story a person may do two things: bring its assignees to what is due, and leave it to the
    conductor alone, as long as that can be no answer to the question: it is not posted, or the team did not
    try yet to add the person who is asked. And its status only has to be as the team left it for a write of
    the status; when the team gives the Story up, it may also be in Refinement already."""
    story, seen, sent = the_story(cfg, data, paca), board['seen'], board.get('sent')
    task = story if key == data['story'] else paca.task(key)
    found, why, left = on_board(task), None, seen
    if key == data['story']:
        asked, alone = asking(data), found['assignees'] == [cfg['paca']['members'][TeamRole.CONDUCTOR]]
        no_answer = asked and (unposted(data) or not sent and asked['person'] not in seen['assignees'])
        if found['assignees'] == due.get('assignees') or alone and no_answer:
            seen['assignees'] = found['assignees']
            if sent and sent['field'] == 'assignees':
                sent = None
        if giving_up(data) and found['status'] == due['status']:
            seen['status'] = found['status']
            if sent and sent['field'] == 'status':
                sent = None
        if field != 'status':
            left = dict(seen, status=found['status'])
    if key != data['story'] and task['parent'] != data['story_id']:
        why, found = f"it is no longer a subtask of {data['story']}", None
    elif key != data['story'] and not relevant(cfg, [task]):
        why, found = f"its type is {task['type'] or 'none'} now, so it is no work item", None
    elif sent and found == dict(left, **{sent['field']: sent['value']}):
        seen[sent['field']] = sent['value']
    elif found != left:
        why = (f"it has status {found['status']!r}, assigned to {named(paca, found['assignees'])}; the team left it "
               f"with status {seen['status']!r}, assigned to {named(paca, seen['assignees'])}")
    elif sent and sent['version'] != task['version']:
        right = (f"status to {sent['value']!r}" if sent['field'] == 'status' else
                 f"assignee to {named(paca, sent['value'])} alone")
        why = f'the last write to it has no answer, and the task was changed since; set its {right} to go on'
    if why:
        raise Changed(why, found)
    board.pop('sent', None)
    return task


def write_field(cfg, data, paca, key, board, field, value, task):
    """One write. The record holds it as `sent` from just before until its outcome is known, and a 403 as `refused`
    until the next try."""
    write = {'status': paca.set_status, 'assignees': paca.set_assignees}[field]
    board['sent'] = {'field': field, 'value': value, 'version': task['version']}
    board.pop('refused', None)
    write_story(cfg, data)
    try:
        write(key, value, task['status'], task['assignees'], task['version'])
        board['seen'][field] = value
    except PacaError as exc:
        if exc.outcome != WriteOutcome.UNKNOWN:
            del board['sent']
        if exc.status == 403:
            board['refused'] = True
        raise
    del board['sent']


def question_in(asked, comments):
    """The id of the question's comment, or None when it is not posted. After a lost answer it is the comment
    with its text that was not there `before` the first try."""
    return asked['comment'] or next((c['id'] for c in comments if 'before' in asked and
                                     c['id'] not in asked['before'] and c['content'] == {'text': asked['text']}), None)


def ask(cfg, data, paca, board, due):
    """Post the question on the Story, if it is not there yet. The person counts as on the Story only when
    they are added or found there after this: who left before has not answered it. An earlier try that gets
    through only after this look for its comment leaves the text there twice: Paca knows no key for one."""
    asked = asking(data)
    the_story(cfg, data, paca)      # before its comments: those of a deleted one cannot be read
    if asked['person'] and asked['person'] not in [m['id'] for m in paca.members() if m['kind'] == 'human']:
        raise PacaError(0, f"{asked['person']} is no human member of the project", WriteOutcome.CONFLICT)
    comments = paca.comments(data['story'])
    asked['comment'] = question_in(asked, comments)
    if not asked['comment']:
        look_again(cfg, data, paca, data['story'], board, due, 'question')
        asked['before'] = [c['id'] for c in comments]
        board['seen']['assignees'] = [a for a in board['seen']['assignees'] if a != asked['person']]
        write_story(cfg, data)
        asked['comment'] = paca.add_comment(data['story'], asked['text'])
    asked['at'] = now()


def find_answer(cfg, data, paca, named=None):
    """The id of the question's comment, and what answers it on the board, or None: a comment by a human member
    after that one (Paca lists the newest first), or that the asked person, once added, is off the Story. One
    without the conductor is taken over, whatever else was said. For `resume` and the receiver. With the id of a
    comment, `named`, only that one is an answer, and it says whose it is."""
    asked, people = asking(data), [m['id'] for m in paca.members() if m['kind'] == 'human']
    on_story, comments = the_story(cfg, data, paca)['assignees'], paca.comments(data['story'])
    ids, own = [c['id'] for c in comments], question_in(asked, comments)
    if own not in ids:
        return own, None
    for comment in comments[:ids.index(own)]:
        if comment['author'] in people and named in (None, comment['id']):
            whose = f" of {comment['author_name']} ({comment['author']})" if named else ''
            return own, f"comment {comment['id']}{whose}"
    if named:
        return own, None
    added = asked['person'] in data['board']['seen']['assignees']
    return own, 'left the Story' if added and asked['person'] not in on_story else None


def seen_taken(data):
    """{key: on_board()} of the subtasks that a sync found taken by a person, for the stop that is open. What was seen
    first stays until the stop ends, because a person's word is about that. {} without a stop."""
    return (data.get('links') or {}).get('taken', {}) if data.get('blocked') else {}


def write_board(cfg, data):
    """Write to Paca what is due by the record, which is saved already, one field at a time. The first write
    that fails ends it. Returns None, BOARD_BEHIND or BOARD_REFUSED.

    The way out of every stop here is to put the task right on the board, as the note says, and then
    `resume`. After a lost answer nothing tells a write that was taken back from one that was not done
    and an edit of, say, the title: then a person sets that one field by hand. While a person has the Story
    stopped on the board nothing is written; what is due then is made up after `sync` ended that stop."""
    if not board_on(cfg) or data['state'] in CLOSED or stopped_on_board(data):
        return None
    for item, step in [(data, data['board_status'])] + [(t, t['status']) for t in data['tasks']]:
        if (item.get('board') or {}).get('kept', {'step': step})['step'] != step:
            del item['board']['kept']       # the work took its next step
            write_story(cfg, data)
    for key, board, due, role in due_writes(cfg, data):
        asked = asking(data) if key == data['story'] else None
        last = giving_up(data)      # it is given up only when one more look finds nothing left to write
        while last or 'sent' in board or missing(board, due) or asked and unposted(data):
            field = 'question' if asked and unposted(data) else missing(board, due) or 'status'
            try:
                paca = Paca(cfg)
                if field == 'question':
                    ask(cfg, data, paca, board, due)
                else:
                    last = last and bool(missing(board, due))
                    task = look_again(cfg, data, paca, key, board, due, field)
                    if missing(board, due) == field:      # the look may have settled it
                        write_field(cfg, data, paca, key, board, field, due[field], task)
                if asked:
                    asked.pop('failed', None)
                write_story(cfg, data)
            except PacaError as exc:
                what = (f"the status {due['status']!r}" if field == 'status' else f'the assignee {role}'
                        if field == 'assignees' else f"the question to {asked['person']}" if asked['person']
                        else 'the comment that the team gives it up')
                note = f'{key} was to have {what}: {exc}'
                if asked and (field != 'status' or giving_up(data)):
                    asked['failed'] = note
                refused = exc.outcome == WriteOutcome.CONFLICT or 400 <= exc.status < 500
                print(f'BOARD_REFUSED {note}' if refused else
                      f'BOARD_BEHIND {note}\nhint: the next command tries again')
                first = seen_taken(data)
                # A stop that is there keeps its own question. Giving up asks none, so it says what is in the way.
                if refused and (not data.get('blocked') or giving_up(data)):
                    stop(data, StopReason.HUMAN_DECISION if exc.outcome else StopReason.INFRASTRUCTURE, note)
                    set_stage(data)
                    print(f"BLOCKED {data['story']} reason={data['blocked']['reason']}")
                if isinstance(exc, Changed):
                    found = first.get(key, exc.found)
                    if key == data['story'] and found['assignees'] == board['seen']['assignees']:
                        found = {'status': found['status']}     # the team changes the others itself, to ask a person
                    data['blocked'].setdefault('changed', {'key': key, 'found': found})
                write_story(cfg, data)
                return 'BOARD_REFUSED' if refused else 'BOARD_BEHIND'
    if giving_up(data):
        end(data, StoryEnd.GIVEN_UP, asking(data)['text'])
        write_story(cfg, data)
    return None


@contextmanager
def reading(key):
    """Around every read of the board: when it fails, the command ends before anything is recorded."""
    try:
        yield
    except PacaError as exc:
        sys.exit(f'PACA_UNREADABLE {key}: {exc}\nhint: nothing was recorded; try again')


@contextmanager
def refusing_unknown_status():
    """Around a command: a task whose status is none ends it with one line."""
    try:
        yield
    except UnknownStatus as exc:
        sys.exit(f'UNKNOWN_STATUS {exc}')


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


def keep(cfg, data, key, word):
    """For `resume --keep`: the status that a person gave the Story or a subtask stays, on their `word`. Only the
    change that the Story stopped over, as the stop has it, or a sync, when one found the subtask `taken` first.
    It is then what the team left, and `kept` until the task's own status, or the Story's, changes in the record. A
    subtask that is assigned to one person alone, and not done, becomes theirs, as a sync takes over one that was
    not started; its commits then count for no review, so the gate names them. Exits when it cannot stay. Returns
    None, or the line for a task that was changed again: the Story is then stopped over that."""
    stopped, whole = other_stop(data).get('changed') or {}, key == data['story']
    if stopped.get('key') != key and key in seen_taken(data):
        stopped = {'key': key, 'found': seen_taken(data)[key]}
    if stopped.get('key') != key:
        sys.exit(f"REFUSED {data['story']} is not stopped over a change of {key}\n"
                 'hint: run devloop story sync, or devloop story resume without --keep: they name what is in the way')
    item, paca = data if whole else find_task(data, key), Paca(cfg)
    board, step = item['board'], data['blocked']['resume'] if whole else item['status']
    done = data['blocked']['resume'] == BoardStatus.DONE if whole else item['status'] == TaskStatus.DONE
    due = {'assignees': [cfg['paca']['members'][TeamRole.CONDUCTOR]]} if 'asked' in board else {}
    with reading(key):
        try:
            look_again(cfg, data, paca, key, board, due, 'status')
            sys.exit(f'REFUSED {key} is as the team left it: run devloop story resume without --keep')
        except Changed as exc:
            found, why, no = exc.found, str(exc), None
        kinds, sent = {m['id']: m['kind'] for m in paca.members()}, board.get('sent') or {}
        left = sent['value'] if sent.get('field') == 'assignees' else board['seen']['assignees']
        takes = found and not done and [kinds.get(a) for a in found['assignees']] == ['human']
        if not found:
            no = f'{why}; undo that, or run devloop story drop-task when a person says that it goes'
        elif found['assignees'] not in (left, board['seen']['assignees'] if whole else left) and not takes:
            _, both = classify(cfg, {'assignees': {a: kinds.get(a) for a in found['assignees']}})
            no = (f"it {both or 'has other assignees, and only one person alone on an unfinished subtask can stay'}; "
                  f'set its assignees to {named(paca, left)}')
        elif not found['status']:
            no = 'it has no status; give it one'
        elif whole and found['status'] == status_name(cfg, BoardStatus.REFINEMENT):
            no = 'a Story in Refinement is stopped; devloop story sync ends that when a person has set the status back'
        elif found['status'] == status_name(cfg, BoardStatus.DONE) and not done:
            no = (f"Done comes from {'the merge' if whole else 'the review and the filter of its commit'}; give it "
                  'another status' + ('' if whole else ', and Done again when it is their task in the record' if takes
                                      else ', or take it off the Story when nobody wants it'))
        elif done and found['status'] != status_name(cfg, BoardStatus.DONE):
            no = (f"its work is done, and the board has to say so; set it to {board['seen']['status']!r} again and run "
                  'devloop story resume without --keep')
    if no:
        sys.exit(f'REFUSED {key} cannot stay like this: {no}')
    state = {'status': found['status']} if whole else found     # the Story's assignees are the team's own here
    if state != stopped['found']:
        end_stop(cfg, data)
        stop(data, StopReason.HUMAN_DECISION, f'{key} was changed again: {why}')
        other_stop(data)['changed'] = {'key': key, 'found': state}
        return f'NOT_KEPT {key} was changed again since the Story stopped: {why}'
    if takes:
        item.update(owner=TaskOwner.HUMAN, status=TaskStatus.TODO,
                    board={'seen': found, 'taken': {'word': word, 'at': now()}})
        log(data, 'keep', task=key, field='assignees', value=found['assignees'], word=word)
        print(f"KEPT {key} owner=human assigned to {named(paca, found['assignees'])} word={word}")
        return None
    board['seen'].update(found)
    for mark in ('sent', 'refused'):
        board.pop(mark, None)
    board['kept'] = {'status': found['status'], 'word': word, 'at': now(), 'step': step}
    if whole:
        data['board_status'] = step
    log(data, 'keep', task=key, field='status', value=found['status'], word=word)
    print(f"KEPT {key} status={found['status']!r} word={word}")
    return None


def end_refinement(cfg, data):
    """End the stop of a person who has set the status back. A stop under it is then the one that is open."""
    with reading(data['story']):
        story = the_story(cfg, data, Paca(cfg))
    if not is_set_back(cfg, data, story):
        return
    board = data['board']
    board['seen']['status'] = story['status']      # the person's word also settles a write of it without an answer
    if board.get('sent', {}).get('field') == 'status':
        del board['sent']
    data.update(blocked=other_stop(data), sync_due=True)
    log(data, 'resume', reason=StopReason.REFINEMENT, note=f"set to {story['status']!r} again")
    write_story(cfg, data)
    print(f"RESUMED {data['story']} reason=REFINEMENT")


# ---------------------------------------------------------------- taking a Story

def admitted(cfg, args):
    """The Story as Paca has it, after checking that it may start. Exits when it may not."""
    with reading(args.story):
        paca = Paca(cfg)
        members, story = paca.members(), paca.task(args.story)
        blockers = paca.blockers(story['id'])
    try:
        check_roles(cfg['paca']['members'], members)
    except PacaError as exc:
        sys.exit(f'configuration_error: {exc}')
    why = not_admitted(cfg, story, members, blockers)
    if why:
        claims = Claims(cfg)
        with claims.locked():
            claims.drop(args.story)   # nothing started, so it may be handed over again later
        sys.exit(f'NOT_ADMITTED {args.story} {why}')
    return story


def do_open(cfg, args):
    board = board_on(cfg)
    require_valid(cfg, board)
    unfinished = paca_problems(cfg)[1] if board else []
    if unfinished:   # an empty name would be the status of a blocker that the key may not read
        sys.exit(f'configuration_error: {unfinished[0]}')
    if read_story(cfg, args.story, must_exist=False):
        sys.exit(f'EXISTS {args.story}\nhint: use `devloop story next` to resume it')
    story = admitted(cfg, args) if board else None
    story_id, seen = (story['id'], on_board(story)) if story else (None, {})
    data = {'story': args.story, 'summary': args.summary, 'branch': args.branch,
            'base_sha': args.base_sha, 'state': StoryState.TASKS, 'tasks': [], 'pr': None,
            'pr_rounds': 0, 'final_rounds': 0, 'pr_results': [], 'created_at': now(),
            'why': args.why or '', 'criteria': list(args.criterion), 'board_status': BoardStatus.IN_PROGRESS,
            'sync_due': True, 'planned': False, 'story_id': story_id, 'board': {'seen': seen}}
    log(data, 'open')
    claims = Claims(cfg)
    with claims.locked():
        try:
            claims.check(args.story, story_id)
            if board and not any(receiver_problems(cfg)) and not claims.given():    # one of another Story is ACTIVE
                raise Refused(f'NOT_HANDED_OVER {args.story}: leave it on the board in Todo with you as its only '
                              'assignee and end your turn. The receiver hands it over with DEVLOOP DISPATCH after the '
                              'sessions are cleared. Only when a person says so, run '
                              '`KIT/bin/devloop clearing skip --by WHO` before that: then it comes without a clearing')
        except Refused as exc:
            sys.exit(f'REFUSED {exc}')
        drop_clearing(cfg)      # one that waits half-way must not go on after this Story
        write_story(cfg, data)
        claims.put(args.story, story_id, ClaimState.ACCEPTED)
    return data


# ---------------------------------------------------------------- the Story's subtasks

def subtasks(paca, story):
    """The Story's direct subtasks, each with the kinds of its assignees."""
    kinds = {m['id']: m['kind'] for m in paca.members()}
    return [dict(x, assignees={a: kinds.get(a) for a in x['assignees']}) for x in paca.subtasks(story['id'])]


def read_links(cfg, data):
    """(the Story's subtasks(); its own status)"""
    paca = Paca(cfg)
    story = the_story(cfg, data, paca)
    return subtasks(paca, story), story['status']


def new_task(key, summary, kind='Task', source=TaskSource.AGENT, owner=TaskOwner.AI, after_merge=False,
             status=TaskStatus.TODO, lane=None):
    return {'key': key, 'summary': summary, 'type': kind, 'source': source, 'status': status,
            'owner': owner, 'after_merge': bool(after_merge), 'lane': lane, 'base': None, 'head': None,
            'rounds': 0, 'reviews': {}}


def do_sync(cfg, data, linked, shown):
    found = compare_links(cfg, data, linked)
    problem, _ = compare_story(cfg, data, shown)
    kept = data['board'].get('kept')
    if kept and shown == status_name(cfg, data['board_status']):
        data['board']['seen']['status'] = shown      # a person gave it the status of the record after all
        del data['board']['kept']
    elif problem and not (kept and shown == kept['status']):
        found['problems'].append(problem)
    for item in found['new']:
        data['tasks'].append(new_task(item['key'], item['summary'], item['type'], TaskSource.MANUAL, item['owner'],
                                      status=item['status']))
        print(f"NEW {item['key']} {item['type']} owner={item['owner']} summary={item['summary']}")
    for key, change in found['changed'].items():
        find_task(data, key).update(change)
        print(f"CHANGED {key} " + ' '.join(f'{k}={v}' for k, v in change.items()))
    for key, state in found['seen'].items():
        find_task(data, key)['board'] = {'seen': state}
    for key in found['late']:
        print(f'LATE {key} was added after auto-merge was armed: it needs a follow-up Story')
    for line in found['problems']:
        print(line)
    data['sync_due'] = bool(found['problems'])
    data['links'] = {'at': now(), 'ok': not found['problems'], 'taken': {**found['taken'], **seen_taken(data)}}
    log(data, 'sync', new=[i['key'] for i in found['new']], problems=found['problems'])
    waits, left = data.get('blocked') or {}, [t['key'] for t in open_human(data)]
    if waits.get('reason') == StopReason.AFTER_MERGE and left:
        waits['note'] = 'after the merge: ' + ', '.join(left)
        print(f"HUMAN_OPEN {','.join(left)}")
    elif waits.get('reason') == StopReason.AFTER_MERGE:
        end_stop(cfg, data)
        log(data, 'resume', reason=StopReason.AFTER_MERGE, note="no person's task is open")
        print(f"RESUMED {data['story']} reason=AFTER_MERGE")
    return found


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


def look(cfg, args):
    if args.cmd == 'list':
        for name in sorted(os.listdir(stories_dir(cfg))):
            if name.endswith('.json'):
                d = read_story(cfg, name[:-5])
                done = sum(1 for t in d['tasks'] if t['status'] == TaskStatus.DONE)
                stopped = f" blocked={d['blocked']['reason']}" if d.get('blocked') else ''
                print(f"{d['story']} state={d['state']} tasks={done}/{len(d['tasks'])} pr={d.get('pr')} "
                      f"branch={d['branch']}{stopped}")
        return
    d = read_story(cfg, args.story)
    if args.cmd == 'show':
        print(json.dumps(d, indent=2, ensure_ascii=False))
    elif args.cmd == 'next':
        print(' '.join(x for x in next_step(cfg, d) if x))
    elif args.cmd == 'stats':
        minutes, rows = timing(d)
        steps = lambda row: ' '.join(f'{step}={row[step]:.1f}' for step in STEPS)
        print(f"STATS {d['story']} minutes={minutes:.1f} reviews_failed={sum(len(r['failed']) for r in rows)}")
        for r in rows:
            print(f"{r['key']} {steps(r)} failed={','.join(r['failed']) or '-'} summary={r['summary']}")
        print(f"TOTAL {steps({step: sum(r[step] for r in rows) for step in STEPS})}")
    else:
        rows = [t for t in d['tasks'] if is_human(t)]
        for t in rows:
            when = 'after-merge' if t.get('after_merge') else 'before-merge'
            print(f"HUMAN {t['key']} {when} status={t['status']} summary={t['summary']}")
        if not rows:
            print('NO_HUMAN_TASKS')


def github_pull(cfg, number):
    from shared.github.api import GitHubApp
    return GitHubApp(cfg).get(f'pulls/{number}')


def apply(cfg, args, data, pull):
    """Change the record for one command. Returns (line to print, exit code)."""
    cmd = args.cmd
    if cmd == 'add-task':
        if any(t['key'] == args.task for t in data['tasks']):
            return f'ALREADY_ADDED {args.task}', 0
        if args.after_merge and args.owner != TaskOwner.HUMAN:
            sys.exit('REFUSED --after-merge is only for --owner human')
        if armed_on_head(data) or data.get('merged'):
            sys.exit(f"REFUSED {args.story} is already armed or merged: make a follow-up Story\n"
                     'hint: for a defect in this pull request run devloop merge_gate --disarm first')
        if args.lane and args.owner == TaskOwner.HUMAN:
            sys.exit("REFUSED --lane is for an AI task: a person's task has no lane")
        data['tasks'].append(new_task(args.task, args.summary, args.type, args.source, args.owner, args.after_merge,
                                      lane=args.lane))
        data['sync_due'] = True
        log(data, 'add-task', task=args.task, type=args.type, source=args.source, owner=args.owner, lane=args.lane)
        return f'ADDED {args.task} (a subtask of {args.story})' if board_on(cfg) else f'ADDED {args.task}', 0

    if cmd == 'sync':
        if not board_on(cfg):
            return 'SYNC_SKIPPED the board is off', 0
        with reading(args.story):
            linked, shown = read_links(cfg, data)
        found = do_sync(cfg, data, linked, shown)
        if found['problems']:
            return f"SYNC_PROBLEMS {len(found['problems'])}", 10
        return f"SYNCED tasks={len(data['tasks'])} new={len(found['new'])}", 0

    if cmd == 'planned':
        if not data['tasks']:
            sys.exit(f'REFUSED {args.story} has no tasks yet')
        if board_on(cfg) and data.get('sync_due', True):
            sys.exit('REFUSED run devloop story sync first: every task has to be a subtask')
        data['planned'] = True
        log(data, 'planned')
        return f"PLANNED {args.story} tasks={len(data['tasks'])}", 0

    if cmd == 'drop-task':
        task = find_task(data, args.task)
        kept = task['status'] == TaskStatus.DONE
        if kept:
            task['detached'] = args.note
        else:
            data['tasks'].remove(task)   # commits it left behind are unreviewed: the gate names them
        data['sync_due'] = True
        log(data, 'drop-task', task=args.task, note=args.note, status=task['status'], head=task.get('head'))
        return f'DROPPED {args.task}' + (' (done: it stays in the record)' if kept else ''), 0

    if cmd == 'task':
        task, code = find_task(data, args.task), 0
        if is_human(task) and board_on(cfg):
            sys.exit(f"REFUSED {args.task} is a person's task: it follows the board, run devloop story sync\n"
                     'hint: hand nothing of it on. What the team has committed for it counts as unreviewed: the gate '
                     'names it (unreviewed_changes)')
        if is_human(task) and args.status not in (TaskStatus.TODO, TaskStatus.DONE):
            sys.exit(f"REFUSED {args.task} is a person's task: only todo or done")
        if not is_human(task) and args.status in (TaskStatus.IMPLEMENTING, TaskStatus.FIXING) and data.get('blocked'):
            sys.exit(f"REFUSED {args.story} is blocked ({data['blocked']['reason']}): see devloop story next")
        if args.lane:
            if is_human(task) or task['status'] != TaskStatus.TODO or args.status != TaskStatus.IMPLEMENTING:
                sys.exit('REFUSED --lane goes with --status implementing of an AI task that has not started')
            task['lane'] = args.lane
        if args.status == TaskStatus.IMPLEMENTING and not is_human(task) and not task.get('lane'):
            sys.exit(f'REFUSED {args.task} has no lane yet: add --lane normal or --lane hard')
        if args.status == TaskStatus.REVIEW and not is_human(task) \
                and not ((args.base or task.get('base')) and (args.head or task.get('head'))):
            sys.exit('REFUSED review needs --base and --head: what the reviewer and the filter look at')
        if (args.base or args.head) and args.status != TaskStatus.REVIEW:
            sys.exit('REFUSED --base and --head go with --status review: the review starts again on them')
        said = [task['reviews'][stage]['verdict'] for stage in (ReviewStage.FILTER, ReviewStage.REVIEW)
                if on_task_commit(task, stage)]
        if args.status == TaskStatus.FIXING or args.status == TaskStatus.IMPLEMENTING and (
                task['rounds'] or said[:1] == [Verdict.FAIL]):
            if limit_check(cfg, data, 'task_review_rounds', task['rounds'] + 1):
                return stop_at_limit(data, f"{args.task} was sent back {task['rounds']} times and is still "
                                           'not through the review.'), 4
            task['rounds'] += 1
        span = f"{(task.get('base') or '?')[:12]}..{(task.get('head') or '?')[:12]}"
        if args.status == TaskStatus.FILTER and not is_human(task) and not on_task_commit(task, ReviewStage.REVIEW):
            sys.exit(f'REFUSED the filter reads the review report: no review recorded on {span}')
        if args.status == TaskStatus.DONE and not is_human(task):
            missing = [] if on_task_commit(task, ReviewStage.REVIEW) else ['review']
            if not on_task_commit(task, ReviewStage.FILTER) \
                    or task['reviews'][ReviewStage.FILTER].get('verdict') != Verdict.PASS:
                missing.append('filter PASS')
            if missing:
                sys.exit(f"REFUSED {args.task} cannot be done: {', '.join(missing)} missing on {span}\n"
                         'hint: the review and then the filter, both on the same base and head; '
                         'the filter must pass')
        task['status'] = args.status
        if args.head:
            task['head'] = args.head
        if args.base:
            task['base'] = args.base
        if args.status == TaskStatus.DONE:
            data['sync_due'] = True
            if data.get('pr') and not is_human(task):
                data['pr_head'] = task['head']   # earlier verify and final results no longer count
        log(data, 'task', task=args.task, status=args.status, head=args.head, owner=task['owner'])
        to = '' if is_human(task) or args.status == TaskStatus.DONE else (
            f" to={acting(cfg, task, STATUS_JOB[args.status])}")
        return f"TASK {args.task} status={args.status} rounds={task['rounds']}{to}", code

    if cmd == 'review':
        task = find_task(data, args.task)
        if task.get('head') and args.head != task['head']:
            sys.exit(f"STALE review for {args.task}: head {args.head[:12]} != task head {task['head'][:12]}")
        by = acting(cfg, task, Job.REVIEWER if args.stage == ReviewStage.REVIEW else Job.FILTER)
        task['reviews'][args.stage] = {'verdict': args.verdict, 'base': task.get('base'), 'head': args.head,
                                       'report': args.report, 'by': by, 'at': now()}
        log(data, 'review', task=args.task, stage=args.stage, verdict=args.verdict, head=args.head, by=by)
        return f'REVIEW {args.task} {args.stage}={args.verdict}', 0

    if cmd == 'describe':
        if args.why is not None:
            data['why'] = args.why
        if args.criterion:
            data['criteria'] = list(args.criterion)
        log(data, 'describe')
        return f"DESCRIBED {args.story} criteria={len(data.get('criteria') or [])}", 0

    if cmd == 'pr':
        if data.get('pr') and data['pr'] != args.number:
            sys.exit(f"REFUSED {args.story} already has pull request #{data['pr']}")
        data.update(pr=args.number, state=StoryState.PULL_REQUEST, pr_head=args.head, docs_for=work_snapshot(data))
        log(data, 'pr', number=args.number, head=args.head)
        return f'PR {args.story} #{args.number}', 0

    if cmd in ('docs', 'verify', 'pr-result', 'merged') and not data.get('pr'):
        sys.exit(f'NO_PR {args.story}\nhint: run `devloop story pr` first')

    if cmd == 'docs':
        data.update(pr_head=args.head, docs_for=work_snapshot(data))
        log(data, 'docs', head=args.head)
        return f'DOCS {args.story} head={args.head}', 0

    if cmd == 'verify':
        left = [t['key'] for t in open_before_merge(data)]
        if left:
            sys.exit(f"REFUSED not done yet: {','.join(left)}")
        if data.get('blocked'):
            sys.exit(f"REFUSED {args.story} is blocked ({data['blocked']['reason']}): see devloop story next")
        if board_on(cfg) and data.get('sync_due', True):
            sys.exit('REFUSED run devloop story sync first: someone may have added more work')
        if (cfg.get('doc_tasks') or {}).get('enabled') and data.get('docs_for') != work_snapshot(data):
            sys.exit('REFUSED the task records are older than the tasks: send REFRESH_DOCS first')
        data.update(pr_head=args.head, verify_sent=args.head)
        log(data, 'verify', head=args.head)
        return f"VERIFY pr={data['pr']} story={args.story} head={args.head}", 0

    if cmd == 'pr-result':
        code, stopped = 0, ''
        if data.get('pr_head') and args.head != data['pr_head']:
            sys.exit(f"STALE {args.stage} result: head {args.head[:12]} != {data['pr_head'][:12]}")
        pr_result = {'stage': args.stage, 'verdict': args.verdict, 'head': args.head,
                     'report': args.report, 'at': now()}
        if pr_result['verdict'] == Verdict.ENV_FAIL and pr_result['stage'] != PullRequestStage.VERIFY:
            sys.exit('REFUSED ENV_FAIL is only for --stage verify')
        data['pr_results'].append(pr_result)
        if pr_result['stage'] == PullRequestStage.VERIFY:
            data.pop('verify_sent', None)
        if pr_result['verdict'] == Verdict.FAIL:
            key = 'pr_rounds' if pr_result['stage'] == PullRequestStage.VERIFY else 'final_rounds'
            data[key] += 1
            if limit_check(cfg, data, 'pr_fix_rounds' if key == 'pr_rounds' else 'final_review_rounds', data[key]):
                what = ('the build and test check' if pr_result['stage'] == PullRequestStage.VERIFY else
                        'the acceptance review')
                stopped, code = '\n' + stop_at_limit(data, f'The pull request failed {what} {data[key]} times.'), 4
        log(data, 'pr-result', stage=args.stage, verdict=args.verdict, head=args.head)
        return (f"PR_RESULT {args.stage}={args.verdict} pr_rounds={data['pr_rounds']} "
                f"final_rounds={data['final_rounds']}{stopped}"), code

    if cmd == 'ack':
        if args.comment_id:
            data.setdefault('acked_comments', []).append(str(args.comment_id))
        log(data, 'ack', note=args.note, comment_id=args.comment_id)
        return 'ACK', 0

    if cmd == 'block':
        if args.ask and not board_on(cfg):
            sys.exit('REFUSED --ask needs the board')
        stop(data, args.reason, args.note, args.ask)
        return f'BLOCKED {args.story} reason={args.reason}', 0

    if cmd == 'resume':
        blocked = other_stop(data)
        if not blocked and data.get('blocked'):
            sys.exit(f"REFUSED {args.story} is stopped on the board: {data['blocked']['note']}\n"
                     'hint: devloop story sync ends this stop then')
        if not blocked:
            sys.exit(f'REFUSED {args.story} is not blocked')
        left = [t['key'] for t in open_human(data)] if data.get('merged') else []
        if blocked['reason'] == StopReason.AFTER_MERGE and left:
            sys.exit(f"HUMAN_OPEN {','.join(left)}")
        asked, answer = asking(data), {}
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
                trouble = write_board(cfg, data)       # the question itself may not be there yet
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
        log(data, 'resume', reason=blocked['reason'], note=args.note, **answer)
        if not data.get('merged'):
            data['sync_due'] = True          # the answer may have been given on the board
            data.pop('verify_sent', None)    # and the request may have died with its agent
            if args.merge_allowed:
                data.pop('auto_merge_off', None)
        elif left:
            stop(data, StopReason.AFTER_MERGE, 'after the merge: ' + ', '.join(left))
        return (f"RESUMED {args.story} reason={blocked['reason']} step={blocked.get('step') or '-'}"
                + (f" answer={answer['answer']}" if answer else '')
                + (f" waiting_for={','.join(left)}" if left else '')), 0

    if cmd == 'merged':
        seen = pull(data['pr'])
        if not seen.get('merged'):
            sys.exit(f"NOT_MERGED pr={data['pr']} state={seen.get('state')}")
        if not data.get('merged'):
            data['merged'] = {'head': seen['head']['sha'], 'commit': seen.get('merge_commit_sha'),
                              'at': seen.get('merged_at')}
            data['pr_head'] = seen['head']['sha']
            end_stop(cfg, data)
            log(data, 'merged', head=data['merged']['head'])
        left = open_human(data)
        # Run again it leaves another stop, or a question, as it is: the `resume` of that one leads to AFTER_MERGE.
        if left and (other_stop(data) or {}).get('reason') in (None, StopReason.AFTER_MERGE):
            stop(data, StopReason.AFTER_MERGE, 'after the merge: ' + ', '.join(t['key'] for t in left))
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
        log(data, 'reported', step=args.step)
        return f'REPORTED {args.story} {args.step}', 0

    if cmd == 'close':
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
                status = the_story(cfg, data, Paca(cfg))['status']
            if status != status_name(cfg, BoardStatus.DONE):
                print(f'REPORT_PENDING {args.story} is {status} on the board')
                sys.exit(9)
        if args.result == StoryState.MERGED:
            data.update(state=StoryState.MERGED, blocked=None)
            log(data, 'close', result=StoryState.MERGED)
        elif board_on(cfg):
            give_up(cfg, data)
        else:
            end(data, StoryEnd.GIVEN_UP, (data.get('blocked') or {}).get('note'))
        return f'CLOSED {args.story} {args.result}', 0
    raise AssertionError(cmd)


def stop(data, reason, note, person=None):
    """Stop the Story. `state` stays as it is, so devloop-pr-watch keeps watching an open pull request. With a
    person, the note is a question to them. One that waits stays, and once its posting was tried no other
    one is asked."""
    prev = {} if reason == StopReason.REFINEMENT else other_stop(data) or {}
    asked, text = prev.get('question'), f'{reason}: {note}'
    if person and asked and 'before' in asked:
        if (asked['person'], asked['text']) != (person, text):
            sys.exit(f"REFUSED {data['story']} waits for an answer of {asked['person']} to {asked['text']!r}\n"
                     'hint: run devloop story resume with the answer first, or with --answered-in-chat when that '
                     'question is no longer wanted')
    elif person:
        asked = {'person': person, 'text': text, 'comment': None}
        data['board']['asked'] = True      # from now on the Story's assignees are due
    busy = under_way(data)
    # The same reason again is the same stop with a better note: devloop-pr-watch alerts once for each `at`.
    since = (prev.get('at') if prev.get('reason') == reason else None) or now()
    blocked = {
        'reason': reason, 'note': note, 'at': since,
        'resume': BoardStatus.DONE,   # after the merge nothing is built again; before it, set_stage says where
        'step': prev.get('step') or (f"{busy['key']}:{busy['status']}" if busy else
                                     ('after-merge' if data.get('merged') else 'pr' if data.get('pr') else 'tasks')),
        'task': busy['key'] if busy else None,
        'head': (busy or {}).get('head') or data.get('pr_head'), 'pr': data.get('pr'),
    }
    if asked:
        blocked['question'] = asked
    if prev.get('changed'):
        blocked['changed'] = prev['changed']
    if reason == StopReason.REFINEMENT:
        data['blocked'] = dict(blocked, under=data.get('blocked'))
    else:
        set_other_stop(data, blocked)
    log(data, 'block', reason=reason, note=note)


def end_stop(cfg, data):
    """Nothing is asked any more. The person may be on the Story although the team did not get to add them, so
    it is looked at once more when the conductor is all that is known to be there."""
    asked, seen, alone = asking(data), data['board']['seen'], [cfg['paca']['members'][TeamRole.CONDUCTOR]]
    if asked and seen['assignees'] == alone:
        seen['assignees'] = sorted(alone + [asked['person']])
    set_other_stop(data, None)


def end(data, how, found):
    """The Story ends without a merge: the team gave it up, a person took it over, or Paca no longer has it.
    `state` is `abandoned` for all three, the word that the merge gate, devloop-pr-watch and devloop-paca-receiver
    know."""
    data.update(state=StoryState.ABANDONED, blocked=None, ended={'how': how, 'found': found, 'at': now()})
    log(data, 'close', result=StoryState.ABANDONED, how=how)


def give_up(cfg, data):
    """Bring the end to the board, and exit when that is not through. Only then the Story is closed: until
    then it stays stopped, for a reason that no approval lifts at the merge gate."""
    if not giving_up(data):
        blocked = data['blocked'] = other_stop(data) or data['blocked']
        end_stop(cfg, data)
        text = f"The team gives this Story up. {blocked['reason']}: {blocked['note']}"
        data['blocked'] = dict(blocked, reason=StopReason.HUMAN_DECISION,
                               question={'person': None, 'text': text, 'comment': None})
        data['board']['asked'], data['board_status'] = True, BoardStatus.REFINEMENT
    trouble = write_board(cfg, data)
    if giving_up(data):
        print(f"REPORT_PENDING {data['story']} is not given up on the board yet")
        sys.exit(11 if trouble == 'BOARD_REFUSED' else 9)


def write_result(cfg, data, tests):
    from commands.leak_check import scan_text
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
    log(data, 'result')
    return f'RESULT {path}'


def main(argv=None, cfg=None, pull=None):
    """`cfg` and `pull` are only passed by the tests; a real run reads the settings and GitHub."""
    args = parser().parse_args(argv)
    cfg = cfg or load()
    if args.cmd in ('list', 'show', 'next', 'human', 'stats'):
        with refusing_unknown_status():
            look(cfg, args)
        return
    with locked(cfg), refusing_unknown_status():
        out = ''
        try:
            if args.cmd == 'open':
                data = do_open(cfg, args)
                out, code = f'OPENED {args.story} branch={args.branch}', 0
            else:
                data = read_story(cfg, args.story)
                if giving_up(data) and args.cmd != 'close':
                    give_up(cfg, data)
                if data.get('state') in CLOSED and args.cmd != 'ack':
                    sys.exit(f"REFUSED {args.story} is closed ({closed_as(data)}): new work is a new Story")
                if board_on(cfg) and not data.get('story_id') and data['state'] not in CLOSED:
                    sys.exit(f'REFUSED {args.story} was opened with the board off: Paca does not have it\n'
                             'hint: set paca.enabled to false until it is closed')
                if args.cmd == 'sync' and board_on(cfg) and stopped_on_board(data):
                    end_refinement(cfg, data)
                if args.cmd == 'sync' or args.cmd == 'close' and args.result == StoryState.MERGED:
                    # These look at the board: first what is missing there.
                    if write_board(cfg, data) == 'BOARD_REFUSED':
                        sys.exit(11)
                out, code = apply(cfg, args, data, pull or (lambda n: github_pull(cfg, n)))
                set_stage(data)
                write_story(cfg, data)
            trouble = write_board(cfg, data)
        except StoryStopped as stopped:
            stop(data, StopReason.REFINEMENT, stopped.found)
            if args.cmd == 'verify':
                data.pop('verify_sent', None)     # this request does not go out
            set_stage(data)
            write_story(cfg, data)
            code, trouble = 11, None
        except StoryLost as lost:
            end(data, lost.how, lost.found)
            write_story(cfg, data)
            out, code, trouble = f'{lost.how.upper()} {args.story} {lost.found}', 12, None
        if next_step(cfg, data)[0] == 'DISARM':
            print(f'DISARM run KIT/bin/devloop merge_gate --story {args.story} --disarm now: auto-merge is still on')
        if stopped_on_board(data):
            print(f"BLOCKED {args.story} reason=REFINEMENT {data['blocked']['note']}")
            if ' to=' in out or out.startswith('VERIFY '):
                out = f'RECORDED {args.story} hand nothing over now: `next` says what to send when the Story goes on'
        # The conductor's last action, for devloop-pr-watch's "conductor idle without acting" check.
        with open(os.path.join(cfg['state_dir'], 'conductor-last-action'), 'w') as fh:
            fh.write(now() + '\n')
    if out:     # not when the command was not done
        print(out)
    sys.exit(code or (11 if trouble == 'BOARD_REFUSED' else 0))
