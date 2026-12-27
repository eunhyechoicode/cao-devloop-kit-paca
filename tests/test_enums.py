"""The code takes the value of an enum from the enum, and from the right one: two enums may have the same word.

Looked at are the places whose meaning is known from the text alone: a comparison with one of the FIELDS or with the
variable `reason`, a value given to a field, a key of one of the TABLES, an argument of one of the CALLS.

Not seen, and left to the review, is a word that is compared with any other variable, given to one, or typed into a
list, also into that of `choices`: many of these words also mean something else, such as a status of the board.
Nine members in the code stand in such places: the two of CLOSED in shared/story/status.py; StopReason.HUMAN_APPROVAL,
compared with `blocked` in commands/merge_gate.py; the four of STEPS and the two that compare_links() gives to
`status`, both in shared/story/flow.py."""
import ast
import subprocess
import unittest

from shared.kit_folder import KIT_FOLDER as ROOT
from shared.story.status import StopReason, StoryState, TaskStatus

# The fields of a record and the arguments of commands and functions that hold a value of an enum. For a new enum it is
# enough to add its fields here.
FIELDS = {'status': TaskStatus, 'state': StoryState, 'result': StoryState, 'reason': StopReason}
TABLES = {'TASK_TO_BOARD': TaskStatus, 'STATUS_JOB': TaskStatus}
CALLS = {'stop': (1, StopReason)}       # stop(data, reason, ...)

listed = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '*.py', 'bin/devloop'],
                        cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
CODE = [name for name in listed if not name.startswith('tests/') and (ROOT / name).exists()]


def enum_of(node):
    """The enum of what is read or written: task['status'], task.get('status'), args.status or the variable `reason`."""
    if isinstance(node, ast.Subscript):
        return FIELDS.get(getattr(node.slice, 'value', None))
    if isinstance(node, ast.Call) and node.args and ast.unparse(node.func).endswith('.get'):
        return FIELDS.get(getattr(node.args[0], 'value', None))
    if isinstance(node, ast.Attribute):
        return FIELDS.get(node.attr)
    return StopReason if isinstance(node, ast.Name) and node.id == 'reason' else None


def places(tree):
    """(the enum that belongs there or None, what stands there)"""
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            yield from ((enum_of(side), other) for side in sides for other in sides)
        if isinstance(node, ast.Assign):
            target = node.targets[0]
            yield enum_of(target), node.value
            if ast.unparse(target) in TABLES:
                yield from ((TABLES[ast.unparse(target)], key) for key in node.value.keys)
        if isinstance(node, ast.Dict):
            yield from ((FIELDS.get(getattr(key, 'value', None)), value) for key, value in zip(node.keys, node.values))
        if isinstance(node, ast.arguments):
            yield from ((FIELDS.get(arg.arg), value) for arg, value in zip(node.args[::-1], node.defaults[::-1]))
        if isinstance(node, ast.Call):
            yield from ((FIELDS.get(keyword.arg), keyword.value) for keyword in node.keywords)
            position, enum = CALLS.get(ast.unparse(node.func), (0, None))
            yield from ((enum, value) for value in node.args[position:position + 1])


def values(node):
    """Each value of a list, and both of `x if y else z`."""
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [value for part in node.elts for value in values(part)]
    return values(node.body) + values(node.orelse) if isinstance(node, ast.IfExp) else [node]


def wrong_values(source):
    """(line, value) of each word that is typed although an enum has it, and of each member of another enum."""
    enums, found = {enum.__name__ for enum in FIELDS.values()}, set()
    for enum, value in [(enum, value) for enum, place in places(ast.parse(source)) if enum for value in values(place)]:
        typed = isinstance(value, ast.Constant) and value.value in list(enum)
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
                       "STATUS_JOB = {'filter': 'filter'}", "stop(data, 'DEPENDENCY', note)", "reason == 'REFINEMENT'",
                       "def new_task(key, status='todo'): pass", "task['status'] == StoryState.MERGED"):
            self.assertEqual(len(wrong_values(source)), 1, source)
        for source in ("task['status'] == TaskStatus.DONE", "pull['state'] == 'open'", "cmd == 'review'",
                       "log(data, 'pr')", "{'pr': number}", "statuses['done']", "data['board_status'] = 'done'",
                       "queue.get() == 'done'"):
            self.assertEqual(wrong_values(source), [], source)


if __name__ == '__main__':
    unittest.main()
