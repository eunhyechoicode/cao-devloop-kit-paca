"""The end of a Story: the commands merged, result, reported and close of devloop story. Library only."""
import os
import sys

from commands.story_commands.board import give_up, reading, writing_first
from commands.story_commands.pull_request import refuse_without_pull_request
from commands.story_commands.pull_request_on_board import show_pull_request
from commands.story_commands.story_numbers_on_board import write_story_numbers
from commands.story_commands.story_table_on_board import post_story_table
from commands.story_commands.time_logs_on_board import write_time_logs
from shared.leaks import scan_text
from shared.paca.api import Paca
from shared.paca.links import for_github
from shared.paca.statuses import BoardStatus
from shared.settings import board_on
from shared.story.next_step import REPORT_STEPS
from shared.story.read_board import read_story
from shared.story.record_questions import open_human
from shared.story.records import add_to_history, not_recorded, now
from shared.story.result_summary import result_text, verify_rows
from shared.story.status import PullRequestStage, StopReason, StoryEnd, StoryState, Verdict
from shared.story.stops import begin_stop, end_stop, end_without_merge, stop_besides_refinement
from shared.story.story_on_board import status_name
from shared.story.write_board import due_writes
from shared.team.story_sessions import end_sessions


def github_pull(cfg, number):
    from shared.github.api import GitHubApp
    return GitHubApp(cfg).get(f'pulls/{number}')


def size_of(pull_request):
    """The lines added, the lines removed and the files changed, under GitHub's names."""
    size = {field: pull_request.get(field) for field in ('additions', 'deletions', 'changed_files')}
    return {field: not_recorded('GitHub left it out') if number is None else number for field, number in size.items()}


def do_merged(cfg, args, data):
    refuse_without_pull_request(args, data)
    pull_request = args.pull(data['pr'])
    if not pull_request.get('merged'):
        sys.exit(f"NOT_MERGED pr={data['pr']} state={pull_request.get('state')}")
    if not data.get('merged'):
        data['merged'] = {'head': pull_request['head']['sha'], 'commit': pull_request.get('merge_commit_sha'),
                          'at': pull_request.get('merged_at')}
        data['merged_size'] = size_of(pull_request)
        data['pr_head'] = pull_request['head']['sha']
        end_stop(cfg, data)
        add_to_history(data, 'merged', head=data['merged']['head'])
    waiting_for = [t['key'] for t in open_human(data)]
    # Run again it leaves another stop, or a question, as it is: the `resume` of that one leads to AFTER_MERGE.
    if waiting_for and (stop_besides_refinement(data) or {}).get('reason') in (None, StopReason.AFTER_MERGE):
        begin_stop(data, StopReason.AFTER_MERGE, 'after the merge: ' + ', '.join(waiting_for))
    return (f"MERGED {args.story} pr={data['pr']} commit={(data['merged']['commit'] or '')[:12]}"
            + (f" waiting_for={','.join(waiting_for)}" if waiting_for else '')), 0


def do_result(cfg, args, data):
    if not data.get('merged'):
        sys.exit(f"REFUSED {data['story']} is not merged: run devloop story merged first")
    waiting_for = [t['key'] for t in open_human(data)]
    if waiting_for:
        sys.exit(f"HUMAN_OPEN {','.join(waiting_for)}")
    tests = args.tests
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
    return f'RESULT {path}', 0


def do_reported(cfg, args, data):
    result = data.get('result')
    if not result:
        sys.exit('REFUSED run devloop story result first')
    result.setdefault('reported', {})[args.step] = now()
    if all(s in result['reported'] for s in REPORT_STEPS):
        data['board_status'] = BoardStatus.DONE
    add_to_history(data, 'reported', step=args.step)
    return f'REPORTED {args.story} {args.step}', 0


def close_merged(cfg, args, data):
    waiting_for = [t['key'] for t in open_human(data)]
    if waiting_for:
        print(f"HUMAN_OPEN {','.join(waiting_for)}")
        print('hint: the Story stays stopped (AFTER_MERGE) until the person has done these', file=sys.stderr)
        sys.exit(5)
    if board_on(cfg):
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
    show_pull_request(cfg, data, last_try=True)
    data.update(state=StoryState.MERGED, blocked=None)
    add_to_history(data, 'close', result=StoryState.MERGED)
    end_sessions(cfg, data)
    if board_on(cfg):
        write_story_numbers(cfg, data, post_story_table(cfg, data))
        write_time_logs(cfg, data)


def close_abandoned(cfg, args, data):
    if data.get('merged'):
        sys.exit(f'REFUSED {args.story} is merged: finish its report instead')
    if data.get('armed'):
        sys.exit(f'REFUSED auto-merge is on: run KIT/bin/devloop merge_gate --story {args.story} --disarm first')
    if not board_on(cfg):
        end_without_merge(cfg, data, StoryEnd.GIVEN_UP, (data.get('blocked') or {}).get('note'))
        return
    if not data.get('blocked'):
        sys.exit(f'REFUSED stop {args.story} first (block --reason HUMAN_DECISION): the note says why')
    give_up(cfg, data)


def do_close(cfg, args, data):
    if args.result == StoryState.MERGED:
        with writing_first(cfg, data):
            close_merged(cfg, args, data)
    else:
        close_abandoned(cfg, args, data)
    return f'CLOSED {args.story} {args.result}', 0
