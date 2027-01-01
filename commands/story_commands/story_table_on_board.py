"""Posts what a merged Story took, the table of `devloop story stats`, as a comment on the Story when it is closed. Only
one request is ever sent for a Story: Paca has no key for one that is sent twice, and a look at the comments cannot
prove that one is absent. So the record is written as closed before the request, and a closed Story is refused before
it gets here. A command that is cut off between the two leaves the Story without the table. A failure here stops
nothing. Library only.

`table_on_board` in the record has the id of the `comment` once Paca confirmed it, and None while it is not confirmed.
"""
from commands.story_commands.story_table import build_story_table, story_values
from shared.paca.api import Paca, PacaError
from shared.story.records import write_record


def post_story_table(cfg, data):
    """`data` has the Story as closed already, and is written here before the request. The caller writes it after it.
    Returns the story_values() of which the table is made."""
    data['table_on_board'] = {'comment': None}
    write_record(cfg, data)
    values = story_values(cfg, data)
    text = f"What {data['story']} took:\n{build_story_table(cfg, values)}"
    try:
        data['table_on_board']['comment'] = Paca(cfg).add_comment(data['story_id'], text)
    except PacaError as exc:
        why = ' '.join(str(exc).split())        # Paca's answer may have several lines
        print(f"NOT_SHOWN the table of {data['story']} on the board: its comment is missing or not confirmed: {why} "
              '(no command tries again)')
    return values
