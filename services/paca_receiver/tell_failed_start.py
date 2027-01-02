"""Tells a person that their comment did not start a draft, or that nobody knows whether it did. Library only;
comment_reader.py calls tell_failed_start() once for a comment.

It writes one comment on the task. That speaks of the person's comment only and not of the draft: a start from the chat
may have started it meanwhile, and a task that could not be read may be no draft. When Paca does not take that comment,
the user gets one alert, with Paca's status for the start and for the comment. An alert can be an issue on GitHub, so it
has neither the text nor the author of the person's comment, and nothing else of Paca's answers. Nothing is tried again.
"""
from shared.alerts import notify_user
from shared.paca.api import Paca, PacaError
from services.paca_receiver.receiver_log import write_log

NOT_STARTED = 'The comment {comment_id} did not start it: the check "{point}" failed{status}.'
NOT_KNOWN = ('It is not known whether the comment {comment_id} started it: Paca did not confirm the change{status}. '
             'Look at the Story: while it is in Refinement, it is not started.')
WRITE_A_NEW_ONE = 'That comment starts nothing any more. To try again, write a new one.'
FORBIDDEN = ("403 means that the conductor's role in Paca may not write there: run `bin/devloop check`, and see "
             '`setup/paca_policies/README.md`.')


def tell_failed_start(cfg, store, comment_id, ended_start):
    """`ended_start` is what start_by_comment() returned, with any answer but `started`."""
    what_happened = words_for_person(comment_id, ended_start.answer)
    try:
        Paca(cfg).add_comment(ended_start.task_id, f'{what_happened} {WRITE_A_NEW_ONE}')
    except PacaError as exc:
        error = ' '.join(str(exc).split())      # in one line, also when Paca's answer has several
        write_log(store, f'the comment that tells what became of the comment {comment_id} is missing: {error}')
        alert_user(cfg, store, comment_id, ended_start, what_happened, exc.status)


def words_for_person(comment_id, answer):
    if answer['result'] == 'unknown':
        return NOT_KNOWN.format(comment_id=comment_id, status=paca_status(answer['http']))
    # A draft that was changed meanwhile is the reason itself, whatever the status with which that was noticed.
    has_status = 'http' in answer and answer['point'] != 'changed'
    return NOT_STARTED.format(comment_id=comment_id, point=answer['point'],
                              status=paca_status(answer['http']) if has_status else '')


def paca_status(status):
    return f" (Paca's status {status}{'' if status else ', no usable answer'})"


def alert_user(cfg, store, comment_id, ended_start, what_happened, comment_status):
    answer, name = ended_start.answer, ended_start.task_name
    title = (f'not known whether a comment started {name}' if answer['result'] == 'unknown' else
             f'a comment did not start {name}')
    body = f'{name}: {what_happened} The comment that should say so there failed{paca_status(comment_status)}.'
    if 403 in (answer.get('http'), comment_status):
        body += f' {FORBIDDEN}'
    if not notify_user(cfg, store, f'[devloop] {title}', body):
        write_log(store, f'no channel took the alert about the comment {comment_id}, and it is not sent again')
