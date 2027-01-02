"""The code takes the value of an enum from the enum, and from the right one: two enums may have the same word.

Looked at are the places whose meaning is known from the text alone, by a name that is in one of the four tables below:
what is compared with, given to or looped over for one of the FIELDS, the keys and values of one of the TABLES, an
argument of one of the CALLS, and what one of the RETURNS gives back.

Not seen, and left to the review, is a word that is compared with a variable of another name or with a part of a list,
one in a table or a list without a name of its own, one after an `or`, one inside a text, and one that is given to a
command as `choices` or `default`: many of these words also mean something else, such as a command. In a dictionary that
is written out and gets no name there nothing says what has the field, so its `stage` is always taken for a
ReviewStage; so is that of one made with `dict(stage=...)`, also when it gets a name.

Eighteen members in the code stand in such places: in commands/story.py the defaults of --source and --owner; in
commands/story_commands/tasks.py the FAIL that `said` is compared with; in shared/story/write_board.py the conductor in
`role`; in commands/task_records/pages.py the two keys of `outcome`; in
commands/agent_tools.py the conductor in `places`; in shared/team/clear_sessions.py the ASKED of
take_conductor_answer(); in commands/merge_gate.py the HOLD of record_in_use; in
commands/paca_mcp.py the conductor in board_ids(); in services/paca_receiver/conductor_messages.py the conductor in
`terminal`; in services/pr_watch/github_poll.py the failure that `before` is compared with; in
services/pr_watch/health.py the UNKNOWN
of a terminal without a status; in shared/story/task_status.py the normal lane of acting(); in
shared/story/story_on_board.py BoardStatus.REFINEMENT, compared with `seen`; in shared/story/admission.py,
shared/story/compare_subtasks.py and services/paca_receiver/start_by_comment.py the three MemberType.HUMAN: `kind` is
in none of the tables, as other files still have its words typed."""
import ast
import subprocess
import unittest

from services.paca_receiver.clearing_before_story import ClearingWaitsFor
from shared.cao.api import TerminalStatus
from shared.connections import ConnectionWay
from shared.github.checks import CheckResult
from shared.github.merge_decision import Decision
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.paca.api import WriteOutcome
from shared.paca.statuses import BoardStatus
from shared.program_state import ProgramState
from shared.story.claims import ClaimState
from shared.story.next_step import NextStep
from shared.story.status import (PullRequestStage, ReviewStage, StopReason, StoryEnd, StoryState, TaskOwner, TaskSource,
                                 TaskStatus, Verdict)
from shared.story.timing import StoryPart
from shared.team.clearing_state import ClearingState, SessionStep
from shared.settings import GateMode
from shared.team.roles import Job, Lane, Provider, TeamRole

# The name of a field of a record, of an argument, a variable or a list -> the enum of what it holds. Where two enums
# share the name of a field, the name of what has the field stands before it, or of the function that is given it. For a
# new enum it is enough to add its names here.
FIELDS = {
    'status': TaskStatus, 'task_status': TaskStatus, 'STEPS': TaskStatus,
    'state': StoryState, 'result': StoryState, 'CLOSED': StoryState,
    'clearing.state': ClearingState, 'last_clearing.state': ClearingState,
    'change_running_clearing.state': ClearingState, 'take_answer_or_exit.state': ClearingState,
    'RUNNING_STATES': ClearingState,
    'step': SessionStep, 'waits_for': ClearingWaitsFor, 'claim.state': ClaimState, 'notice.state': ClaimState,
    'outcome': WriteOutcome, 'maybe_done': WriteOutcome,
    'reason': StopReason, 'stop_reason': StopReason, 'how': StoryEnd, 'owner': TaskOwner, 'source': TaskSource,
    'board_status': BoardStatus, 'resume': BoardStatus, 'statusId': BoardStatus, 'statuses': BoardStatus,
    'STARTS': BoardStatus,
    'stage': ReviewStage, 'STAGES': ReviewStage, 'pr_result.stage': PullRequestStage,
    'verdict': Verdict, 'verify_verdict': Verdict, 'final_verdict': Verdict,
    'lane': Lane, 'job': Job, 'role': TeamRole, 'roles': TeamRole, 'conductor_role': TeamRole, 'assigneeId': TeamRole,
    'mode': GateMode, 'provider': Provider, 'terminal_status': TerminalStatus, 'READY': TerminalStatus,
    'decision': Decision, 'STOPS': Decision, 'check_result': CheckResult, 'commit_state': CheckResult,
    'word': NextStep, 'Connection.way': ConnectionWay, 'part': StoryPart, 'program_state': ProgramState}
# The name of a table -> (the enum of its keys, the enum of its values); None where they are no enum.
TABLES = {'TASK_TO_BOARD': (TaskStatus, BoardStatus), 'STATUS_JOB': (TaskStatus, Job),
          'STORY_MOVES': (BoardStatus, BoardStatus), 'statuses': (BoardStatus, None), 'reviews': (ReviewStage, None),
          'labels': (ReviewStage, None), 'verdicts': (ReviewStage, Verdict),
          'team': (TeamRole, None), 'members': (TeamRole, None), 'roles': (TeamRole, None),
          'ROLE_NAMES': (TeamRole, None), 'TOOL_ROLES': (None, TeamRole),
          'CONDUCTOR_FILE': (Provider, None), 'CLEAR_COMMANDS': (Provider, None),
          'EXIT_CODES': (Decision, None), 'commit_states': (None, CheckResult), 'checks': (None, CheckResult),
          'check_results': (None, CheckResult), 'WORDS': (WriteOutcome, None),
          'PART_FROM_EVENT': (None, StoryPart), 'ROLE_OF_PART': (StoryPart, TeamRole),
          'part_seconds': (StoryPart, None)}
# A function -> (the position of the argument, its enum), such as begin_stop(data, reason, ...).
CALLS = {'begin_stop': (1, StopReason), 'end_without_merge': (2, StoryEnd), 'StoryLost': (0, StoryEnd),
         'StoryStopped': (0, BoardStatus),
         'status_name': (1, BoardStatus), 'last_result': (1, PullRequestStage), 'on_task_commit': (1, ReviewStage),
         'new_task': (3, TaskSource), 'acting': (2, Job), 'name_of': (1, TeamRole), 'accounts': (0, TeamRole),
         'render': (2, TeamRole), 'tools_for': (1, TeamRole), 'section': (1, TeamRole),
         'write_session_step': (3, SessionStep), 'claims.put': (2, ClaimState), 'PacaError': (2, WriteOutcome),
         'super().__init__': (2, WriteOutcome)}
# A function -> the enum of what it returns, alone or with something else.
RETURNS = {'decide': Decision, 'fetch_and_decide': Decision, 'result_of_run': CheckResult,
           'result_of_commit_status': CheckResult, 'lane_of': Lane, 'take_next_clearing_step': ClearingWaitsFor,
           **dict.fromkeys(('next_step', 'story_is_stopped', 'story_is_closed', 'story_is_merged', 'sync_is_due',
                            'tasks_are_not_planned', 'task_is_open', 'pull_request_is_missing',
                            'task_records_are_outdated', 'verify_has_not_passed', 'final_review_has_not_passed',
                            'auto_merge_is_on_for_this_head', 'merge_gate_is_next'), NextStep)}

listed = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '*.py', 'bin/devloop'],
                        cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
CODE = [name for name in listed if not name.startswith('tests/') and (ROOT / name).exists()]


def parts(node):
    """(what has the field, the field) of task['status'], task.get('status') and args.status; of a variable its name."""
    if isinstance(node, ast.Subscript):
        return node.value, node.slice
    if isinstance(node, ast.Call) and node.args and ast.unparse(node.func).endswith('.get'):
        return node.func.value, node.args[0]
    if isinstance(node, ast.Attribute):
        return node.value, ast.Constant(node.attr)
    return None, ast.Constant(node.id) if isinstance(node, ast.Name) else None


def name_of(node):
    return getattr(parts(node)[1], 'value', None)


def enum_of_field(holder, name):
    return FIELDS.get(f'{holder}.{name}', FIELDS.get(name))


def enum_of(node):
    """The enum of what is read or written there, or None."""
    holder, name = name_of(parts(node)[0]), name_of(node)
    return TABLES[holder][1] if holder in TABLES else enum_of_field(holder, name)


def places(tree):
    """(the enum that belongs there or None, what stands there)"""
    holders = {node.value: name_of(node.targets[0]) for node in ast.walk(tree) if isinstance(node, ast.Assign)}
    for node in ast.walk(tree):
        holder, field = parts(node)
        if name_of(holder) in TABLES:
            yield TABLES[name_of(holder)][0], field
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            yield from ((enum_of(side), other) for side in sides for other in sides)
        if isinstance(node, (ast.For, ast.comprehension)):
            yield enum_of(node.target), node.iter
        if isinstance(node, ast.Assign):
            target, value = node.targets[0], node.value
            several = isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple)       # a, b = 1, 2
            for one, given in zip(target.elts, value.elts) if several else [(target, value)]:
                yield enum_of(one), given
            if name_of(target) in TABLES and isinstance(value, ast.Dict):
                keys, held = TABLES[name_of(target)]
                yield from [(keys, key) for key in value.keys] + [(held, one) for one in value.values]
        if isinstance(node, ast.Dict):
            yield from ((enum_of_field(holders.get(node), getattr(key, 'value', None)), value)
                        for key, value in zip(node.keys, node.values))
        if isinstance(node, ast.FunctionDef):
            yield from ((RETURNS.get(node.name), part.value) for part in ast.walk(node) if isinstance(part, ast.Return))
        if isinstance(node, ast.arguments):
            yield from ((FIELDS.get(arg.arg), value) for arg, value in zip(node.args[::-1], node.defaults[::-1]))
        if isinstance(node, ast.Call):
            function = name_of(node.func)
            given_to = name_of(parts(node.func)[0]) if function == 'update' else function      # row.update(state=...)
            yield from ((enum_of_field(given_to, keyword.arg), keyword.value) for keyword in node.keywords)
            position, enum = CALLS.get(ast.unparse(node.func), (0, None))
            yield from ((enum, value) for value in node.args[position:position + 1])
            yield from ((enum_of(node), default) for default in node.args[1:2])     # task.get('owner', 'ai')


def values(node):
    """Each value of a list, and both of `x if y else z`."""
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [value for part in node.elts for value in values(part)]
    return values(node.body) + values(node.orelse) if isinstance(node, ast.IfExp) else [node]


def words_for(enum):
    """The words of the enum, and of one that shares the name of a field with it, as the two of `stage`."""
    names = {name.rpartition('.')[2] for name, of_name in FIELDS.items() if of_name is enum}
    return {word for name, of_name in FIELDS.items() if name.rpartition('.')[2] in names for word in of_name}


def wrong_values(source):
    """(line, value) of each word that is typed although an enum has it, and of each member of another enum."""
    enums, found = {enum.__name__ for enum in FIELDS.values()}, set()
    for enum, value in [(enum, value) for enum, place in places(ast.parse(source)) if enum for value in values(place)]:
        typed = isinstance(value, ast.Constant) and value.value in words_for(enum)
        if typed or isinstance(value, ast.Attribute) and ast.unparse(value.value) in enums - {enum.__name__}:
            found.add((value.lineno, value.col_offset, ast.unparse(value)))
    return [(line, value) for line, _, value in sorted(found)]


class EnumTest(unittest.TestCase):
    def test_the_code_takes_each_value_from_its_enum(self):
        self.assertEqual([f'{name}:{line} {value}' for name in CODE
                          for line, value in wrong_values((ROOT / name).read_text(encoding='utf-8'))], [])

    def test_what_is_found_and_what_means_something_else(self):
        for source in ("task['status'] == 'done'", "task.get('status') not in ('todo', 'x')", "args.status == 'review'",
                       "data['state'] = 'pr'", "data.update(state='pr')", "{'state': 'tasks' if x else y}",
                       "STATUS_JOB = {'filter': x}", "begin_stop(data, 'DEPENDENCY', note)", "reason == 'REFINEMENT'",
                       "def new_task(key, status='todo'): pass", "task['status'] == StoryState.MERGED",
                       "statuses['done']", "data['board_status'] = 'done'", "asked, board_status = True, 'done'",
                       "task.get('owner', 'ai')", "STARTS = ('todo', x)", "STORY_MOVES = {x: ('review',)}",
                       "[stage for stage in ('review', x)]", "STATUS_JOB = {x: 'filter'}", "args.lane == 'hard'",
                       "conf['members']['conductor']", "acting(cfg, task, 'filter')",
                       "acting(cfg, task, ReviewStage.FILTER)",
                       "EXIT_CODES['HOLD']", "def decide(): return 'DENY', 'paused'",
                       "cur['checks'].get(name) == 'success'", "decision == Verdict.PASS",
                       "exc.outcome != 'unknown'", "raise PacaError(0, why, 'conflict')",
                       "cfg.get('mode') == 'observe'", "spec['provider'] == 'codex'", "CLEAR_COMMANDS = {'codex': x}",
                       "terminal_status == 'error'", "READY = ('idle', x)",
                       "waits_for == 'safe'", "def take_next_clearing_step(cfg): return 'mark'",
                       "program_state == 'dead'"):
            self.assertEqual(len(wrong_values(source)), 1, source)
        for source in ("task['status'] == TaskStatus.DONE", "pull['state'] == 'open'", "cmd == 'review'",
                       "log(data, 'pr')", "{'pr': number}", "m['kind'] == 'human'", "queue.get() == 'done'",
                       "body.update(status='completed', conclusion='success')", "got['status'] == 'failed'",
                       "run.get('status') != 'completed'", "answer.get('delivery') == 'failed'",
                       "{'result': 'unknown'}", "update(record)"):
            self.assertEqual(wrong_values(source), [], source)

    def test_two_enums_for_a_field_of_one_name_are_told_apart(self):
        for right in ("args.stage == ReviewStage.FILTER", "pr_result['stage'] == PullRequestStage.VERIFY",
                      "task['status'] = TaskStatus.TODO", "data['board_status'] = BoardStatus.TODO",
                      "data['clearing'] = {'state': ClearingState.ASKED}", "clearing.update(state=ClearingState.SAVED)",
                      "write_session_step(cfg, clearing, role, SessionStep.CLEARED)",
                      "claim['state'] == ClaimState.SENDING"):
            self.assertEqual(wrong_values(right), [], right)
        for wrong in ("args.stage == PullRequestStage.VERIFY", "pr_result.get('stage') == ReviewStage.FILTER",
                      "args.stage == 'verify'", "pr_result['stage'] == 'filter'",
                      "task['status'] = BoardStatus.TODO", "data['board_status'] = TaskStatus.TODO",
                      "data['clearing'] = {'state': 'asked'}",
                      "change_running_clearing(cfg, state=SessionStep.CLEARED)",
                      "write_session_step(cfg, clearing, role, ClearingState.CLEARED)",
                      "claim['state'] == SessionStep.SENDING",
                      "claims.put(key, story_id, 'sending')", "claim.update(state=ClearingState.CLEARED)"):
            self.assertEqual(len(wrong_values(wrong)), 1, wrong)


if __name__ == '__main__':
    unittest.main()
