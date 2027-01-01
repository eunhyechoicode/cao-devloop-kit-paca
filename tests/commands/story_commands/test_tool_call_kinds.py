"""Which shell lines are known to only read."""
import unittest

from commands.story_commands.tool_call_kinds import is_reading_line


class ReadingLineTest(unittest.TestCase):
    def test_a_line_reads_when_each_of_its_commands_is_known_to(self):
        for line in ('cat a.md', "cat 'a $(b) > c' \"d; e\" f\\ g", 'ls -la *.py | head -n 5',
                     'pwd; ls && wc -l a || echo b',
                     'cat a 2>/dev/null | tail -3 2>&1\n\necho "a \\"b\\"" > /dev/null;\n', 'git status --short',
                     'git log --oneline -5 main..HEAD -- a.py', "git show HEAD:a 'b*'", 'git diff --cached --stat',
                     "grep -rn 'a|b' . --include='*.py'", 'grep -A3 -e a b', "grep '' a"):
            with self.subTest(line):
                self.assertTrue(is_reading_line(line))

    def test_every_other_line_may_have_changed_something(self):
        for line in (
                # another program, or one of the list in another form
                '', 'make', 'cat a; make', 'cat a | tee b', 'cat a\nmake', 'cat a & ls', 'cat a |& make', './cat a',
                '/bin/cat a', 'A=1 cat a', 'PATH=. ls', 'cd a', 'if cat a; then ls; fi', '! cat a', 'sed -i s/a/b/ c',
                'rg --pre make a', 'find . -delete',
                # a file, or a text that can be one
                'cat a > b', 'cat a >> b', 'cat a >| b', 'cat a 2> b', 'cat a &> b', 'cat a >/dev/null/../b',
                'cat a >/dev/nullb', 'cat < a', 'cat <<EOF\na\nEOF', 'cat a\\\n> b', 'cat "a', 'cat a # b',
                # what the line starts or puts in
                'cat <(make)', 'ls >(make)', 'cat $(make)', 'cat "$(make)"', 'cat `make`', 'cat "`make`"', 'cat $A',
                'cat "$A"', 'cat {a,b}', '(cat a)', 'cat() { make; }; cat',
                # git and grep
                'git', 'git stash', 'git branch -D a', 'git -c core.pager=make log', 'git -C a status',
                'git diff --output=a', 'git diff "--output=a"', "git diff --out'put'=a", 'git log --ext-diff', 'git show --show-signature',
                'git diff *', 'git grep -Omake a', 'grep --filter=make a b', 'grep --pager=make a b',
                'grep --save-config a', 'grep -Q a', 'grep a *'):
            with self.subTest(line):
                self.assertFalse(is_reading_line(line))


if __name__ == '__main__':
    unittest.main()
