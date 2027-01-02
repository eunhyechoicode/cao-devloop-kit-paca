"""Which of `full_test_commands` in the settings can never match a command. Library only."""
from shared.full_test_commands import can_match_a_command


def full_test_command_warnings(cfg):
    """One for each such text, with its place in the list and not the text itself."""
    return [f'full_test_commands number {number} can never match a command: it must be one command with all its words, '
            'without a cd before it, a pipe, a variable, or a pattern of file names that has no quotes'
            for number, command in enumerate(cfg['full_test_commands'], 1) if not can_match_a_command(command)]
