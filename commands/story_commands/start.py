"""How a Story starts: the commands open and describe of devloop story. Library only."""
import sys

from commands.story_commands.board import reading
from commands.story_commands.settings_at_open import settings_at_open
from shared.paca.api import Paca, PacaError
from shared.paca.roles import check_roles
from shared.paca.statuses import BoardStatus
from shared.settings import board_on
from shared.settings_check import check_paca, check_receiver, require_valid
from shared.story.admission import not_admitted
from shared.story.claims import Claims, ClaimState, Refused
from shared.story.compare_subtasks import on_board
from shared.story.records import add_to_history, now, read_record, write_record
from shared.story.status import StoryState
from shared.team.clear_sessions import forget_last_clearing
from shared.team.clearing_state import read_clearing_file
from shared.team.story_sessions import sessions_at_open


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


def last_clearing(cfg):
    """What measure_story() reads of it: a skipped one has no `asked_at`. None when there was none."""
    clearing = read_clearing_file(cfg).get('clearing')
    return {field: clearing[field] for field in ('state', 'asked_at') if field in clearing} if clearing else None


def do_open(cfg, args, data):
    """The record is written here, before the claim that names it, so run_command() does not write it again."""
    board = board_on(cfg)
    require_valid(cfg, board)
    unfinished = check_paca(cfg)[1] if board else []
    if unfinished:   # an empty name would be the status of a blocker that the key may not read
        sys.exit(f'configuration_error: {unfinished[0]}')
    if read_record(cfg, args.story, must_exist=False):
        sys.exit(f'EXISTS {args.story}\nhint: use `devloop story next` to resume it')
    story = admitted(cfg, args) if board else None
    story_id, seen = (story['id'], on_board(story)) if story else (None, {})
    data.update({
        'story': args.story, 'summary': args.summary, 'branch': args.branch,
        'base_sha': args.base_sha, 'state': StoryState.TASKS, 'tasks': [], 'pr': None,
        'pr_rounds': 0, 'final_rounds': 0, 'pr_results': [], 'created_at': now(),
        'why': args.why or '', 'criteria': list(args.criterion), 'board_status': BoardStatus.IN_PROGRESS,
        'sync_due': True, 'planned': False, 'story_id': story_id, 'board': {'seen': seen},
        'settings': settings_at_open(cfg)})
    add_to_history(data, 'open')
    claims = Claims(cfg)
    with claims.locked():
        try:
            claims.check(args.story, story_id)
            if board and not any(check_receiver(cfg)) and not claims.given():    # one of another Story is ACTIVE
                raise Refused(f'NOT_HANDED_OVER {args.story}: leave it on the board in Todo with you as its only '
                              'assignee and end your turn. The receiver hands it over with DEVLOOP DISPATCH after the '
                              'sessions are cleared. Only when a person says so, run '
                              '`KIT/bin/devloop clearing skip --by WHO` before that: then it comes without a clearing')
        except Refused as exc:
            sys.exit(f'REFUSED {exc}')
        data['clearing'], data['sessions'] = last_clearing(cfg), sessions_at_open(cfg, args.story)
        forget_last_clearing(cfg)       # one that waits half-way must not go on after this Story
        write_record(cfg, data)
        claims.put(args.story, story_id, ClaimState.ACCEPTED)
    return f'OPENED {args.story} branch={args.branch}', 0


def do_describe(cfg, args, data):
    if args.why is not None:
        data['why'] = args.why
    if args.criterion:
        data['criteria'] = list(args.criterion)
    add_to_history(data, 'describe')
    return f"DESCRIBED {args.story} criteria={len(data.get('criteria') or [])}", 0
