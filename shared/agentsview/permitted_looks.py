"""Which looks the kit permits into AgentsView, and the form of their answers: four subcommands that only read, each
with a fixed list of options, as AgentsView 0.53.0 has them. Library only."""
import json
from collections import namedtuple

# The words that the subcommand takes besides its options, the options with a value and those without one, and a field
# that each of its answers has, with the type of that field.
PermittedLook = namedtuple('PermittedLook', 'words options_with_value options_without_value answer_field field_type')
PERMITTED_LOOKS = {
    'search': PermittedLook(['PATTERN'], ['--since', '--in', '--limit', '--project'],
                            ['--regex', '--failed', '--json'], 'matches', list),
    'list': PermittedLook([], ['--since', '--limit', '--project'], ['--json'], 'sessions', list),
    'get': PermittedLook(['ID'], [], ['--json'], 'id', str),
    'messages': PermittedLook(['ID'], ['--around', '--before', '--after'], ['--json'], 'messages', list),
}


def is_permitted_look(arguments):
    """Whether AgentsView may be started with these arguments, such as ['session', 'get', ID]. What begins with a `-`
    is an option, or nothing that is permitted: AgentsView would take it for one too."""
    if arguments[:1] != ['session'] or len(arguments) < 2 or arguments[1] not in PERMITTED_LOOKS:
        return False
    look, words, rest = PERMITTED_LOOKS[arguments[1]], [], iter(arguments[2:])
    for argument in rest:
        option, equals_sign, _ = argument.partition('=')
        if not argument.startswith('-'):
            words.append(argument)
            continue
        if argument in look.options_without_value or (equals_sign and option in look.options_with_value):
            continue
        if argument not in look.options_with_value or next(rest, '-').startswith('-'):
            return False
    return len(words) == len(look.words)


def permitted_forms():
    """The permitted looks in words, for the one who asked for another one."""
    return '; '.join(' '.join(['session', subcommand, *look.words, 'with',
                               ', '.join([*look.options_with_value, *look.options_without_value])])
                     for subcommand, look in PERMITTED_LOOKS.items())


def is_answer_of(subcommand, printed):
    """Whether this is the JSON form of that subcommand. A list of results may be empty, and has only objects."""
    look = PERMITTED_LOOKS[subcommand]
    try:
        answer = json.loads(printed, parse_constant=refuse_constant)
    except (ValueError, RecursionError):
        return False
    found = answer.get(look.answer_field) if isinstance(answer, dict) else None
    results = found if isinstance(found, list) else []
    return isinstance(found, look.field_type) and all(isinstance(result, dict) for result in results)


def refuse_constant(constant):
    raise ValueError(f'{constant} is no JSON')      # NaN, Infinity or -Infinity, which json.loads() would take
