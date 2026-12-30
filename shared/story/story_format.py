"""The form of a Story's text that agents/analyst/story-format.md describes: reads the goal and the criteria from it and
says what is wrong with the form. Without any I/O. Library only."""
import re

PARTS = GOAL, CRITERIA, OUT = 'Goal', 'Acceptance criteria', 'Out of scope'
HEADING = re.compile(r'(#{1,6})\s+(.*?)\s*$')
FENCE = re.compile(r'(?:\s|[-*+]\s|\d+[.)]\s)*(`{3,}(?=[^`]*$)|~{3,})(.*)')      # opens or closes a code block
ITEM = re.compile(r'(\s*)(?:[-*+]|\d+[.)])(?:\s+(.*))?$')


def lines_under_heading(text, name):
    """The lines under every heading `name`, with those of headings below it. None when there is no such heading.
    Nothing in a code block is a heading."""
    lines, level, block = None, 0, ''   # level: of the heading `name` while its lines are read; block: the open fence
    for line in text.splitlines():
        heading, fence = not block and HEADING.match(line), FENCE.match(line)
        if fence and not block:
            block = fence[1]
        elif fence and fence[1].startswith(block) and not fence[2].strip():
            block = ''
        if heading and (not level or len(heading[1]) <= level):
            level = len(heading[1]) if heading[2].lower() == name.lower() else 0
            lines = lines or [] if level else lines
        elif level:
            lines.append(line)
    return lines


def read_points_and_errors(lines):
    """(the points of a Markdown list, what is wrong with it). A line that carries a point on is joined to it."""
    found, wrong, indent, gap = [], [], 0, True     # gap: an empty line came before this one
    for line in lines:
        item = ITEM.match(line)
        if HEADING.match(line) or FENCE.match(line):
            wrong.append(f'this is not in the list: {line.strip()}')
        elif item and found and len(item[1]) > indent:
            wrong.append(f'this point has a list of its own: {found[-1]}')
        elif item:
            found.append(item[2] or '')
            indent = len(item[1])
        elif line.strip() and found and (not gap or line[0].isspace()):
            found[-1] += ' ' + line.strip()
        elif line.strip():
            wrong.append(f'this is not in the list: {line.strip()}')
        gap = not line.strip()
    return found, wrong + ['a point is empty' for p in found if not p.strip()]


def read_goal_criteria_and_errors(text):
    """(the goal in one line, the criteria, what is wrong)"""
    found = {name: lines_under_heading(text, name) for name in PARTS}
    wrong = [f'{name}: ' + ('there is no heading with this name' if lines is None else 'nothing stands under it')
             for name, lines in found.items() if not ''.join(lines or []).strip()]
    criteria, bad = read_points_and_errors(found[CRITERIA] or [])
    return ' '.join(' '.join(found[GOAL] or []).split()), criteria, wrong + [f'{CRITERIA}: {what}' for what in bad]
