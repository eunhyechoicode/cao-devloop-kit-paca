"""The plain form of a shell line, and which texts of `full_test_commands` in the settings can match a command in it.
Library only."""
import re

NO_OUTPUT = r'(?:2>&1|[12]?>[ \t]?/dev/null)'      # output that is thrown away
# Commands of a bare program name and plain or quoted words, with one sign or a new line between two of them.
PLAIN_WORD = r"""(?:[\w./:=@%+,~^*?[\]-]|'[^']*'|"[^"$`\\]*")++"""
PLAIN_COMMAND = re.compile(rf'[\w./][\w./+-]*+(?:[ \t]+(?:{NO_OUTPUT}|{PLAIN_WORD}))*+')
PLAIN_LINE = re.compile(rf'[ \t\n]*{PLAIN_COMMAND.pattern}(?:[ \t]*(?:&&|\|\|?|[;\n])[ \t\n]*{PLAIN_COMMAND.pattern})*+'
                        r'[ \t]*;?[ \t\n]*')
WORD_OR_NO_OUTPUT = re.compile(rf'{NO_OUTPUT}|{PLAIN_WORD}')
# A word that is no pattern of file names. With one that no file fits zsh does not start the command.
WORD_WITHOUT_PATTERN = re.compile(r"""(?!=)(?:[\w./:=@%+,-]|'[^']*'|"[^"]*")+""")


def can_match_a_command(full_test_command):
    """Only a text that is one command of the plain form, without a pattern, ever can."""
    commands = plain_commands(full_test_command)
    return len(commands) == 1 and all(map(WORD_WITHOUT_PATTERN.fullmatch, words_of_command(*commands)))


def plain_commands(shell_line):
    """The text of each command, or none when the line is not of the plain form."""
    return PLAIN_COMMAND.findall(shell_line) if PLAIN_LINE.fullmatch(shell_line) else []


def words_of_command(command):
    """Without the output that is thrown away, which is no word."""
    return [word for word in WORD_OR_NO_OUTPUT.findall(command) if not re.fullmatch(NO_OUTPUT, word)]
