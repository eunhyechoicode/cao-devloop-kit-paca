"""The pull request of a Story: the commands pr, docs, verify, pr-result and ack of devloop story. Library only."""
import sys

from commands.story_commands.limits import limit_check, stop_at_limit
from shared.settings import board_on
from shared.story.record_questions import open_before_merge, work_snapshot
from shared.story.records import add_to_history, now
from shared.story.status import PullRequestStage, StoryState, Verdict


def do_pr(cfg, args, data):
    if data.get('pr') and data['pr'] != args.number:
        sys.exit(f"REFUSED {args.story} already has pull request #{data['pr']}")
    data.update(pr=args.number, state=StoryState.PULL_REQUEST, pr_head=args.head, docs_for=work_snapshot(data))
    add_to_history(data, 'pr', number=args.number, head=args.head)
    return f'PR {args.story} #{args.number}', 0


def refuse_without_pull_request(args, data):
    if not data.get('pr'):
        sys.exit(f"NO_PR {args.story}\nhint: run `devloop story pr` first")


def do_docs(cfg, args, data):
    refuse_without_pull_request(args, data)
    data.update(pr_head=args.head, docs_for=work_snapshot(data))
    add_to_history(data, 'docs', head=args.head)
    return f'DOCS {args.story} head={args.head}', 0


def do_verify(cfg, args, data):
    refuse_without_pull_request(args, data)
    not_done = [t['key'] for t in open_before_merge(data)]
    if not_done:
        sys.exit(f"REFUSED not done yet: {','.join(not_done)}")
    if data.get('blocked'):
        sys.exit(f"REFUSED {args.story} is blocked ({data['blocked']['reason']}): see devloop story next")
    if board_on(cfg) and data.get('sync_due', True):
        sys.exit('REFUSED run devloop story sync first: someone may have added more work')
    if (cfg.get('doc_tasks') or {}).get('enabled') and data.get('docs_for') != work_snapshot(data):
        sys.exit('REFUSED the task records are older than the tasks: send REFRESH_DOCS first')
    data.update(pr_head=args.head, verify_sent=args.head)
    add_to_history(data, 'verify', head=args.head)
    return f"VERIFY pr={data['pr']} story={args.story} head={args.head}", 0


def do_pr_result(cfg, args, data):
    refuse_without_pull_request(args, data)
    if data.get('pr_head') and args.head != data['pr_head']:
        sys.exit(f"STALE {args.stage} result: head {args.head[:12]} != {data['pr_head'][:12]}")
    pr_result = {'stage': args.stage, 'verdict': args.verdict, 'head': args.head,
                 'report': args.report, 'at': now()}
    if pr_result['verdict'] == Verdict.ENV_FAIL and pr_result['stage'] != PullRequestStage.VERIFY:
        sys.exit('REFUSED ENV_FAIL is only for --stage verify')
    data['pr_results'].append(pr_result)
    if pr_result['stage'] == PullRequestStage.VERIFY:
        data.pop('verify_sent', None)
    code, stop_lines = 0, ''
    if pr_result['verdict'] == Verdict.FAIL:
        is_verify = pr_result['stage'] == PullRequestStage.VERIFY
        counter, limit_name, what = (
            ('pr_rounds', 'pr_fix_rounds', 'the build and test check') if is_verify else
            ('final_rounds', 'final_review_rounds', 'the acceptance review'))
        data[counter] += 1
        if limit_check(cfg, data, limit_name, data[counter]):
            code = 4
            stop_lines = '\n' + stop_at_limit(data, f'The pull request failed {what} {data[counter]} times.')
    add_to_history(data, 'pr-result', stage=args.stage, verdict=args.verdict, head=args.head)
    return (f"PR_RESULT {args.stage}={args.verdict} pr_rounds={data['pr_rounds']} "
            f"final_rounds={data['final_rounds']}{stop_lines}"), code


def do_ack(cfg, args, data):
    if args.comment_id:
        data.setdefault('acked_comments', []).append(str(args.comment_id))
    add_to_history(data, 'ack', note=args.note, comment_id=args.comment_id)
    return 'ACK', 0
