"""Which Story may go to the conductor now, and why each other one may not. Library only.

choose() looks at the board in Paca, at this machine's records and list of Stories, and at GitHub. It writes
nothing and takes no lock: whoever hands the Story over checks the list again, under its lock (Claims.check).

It looks at the Stories in Backlog and Todo that are assigned to the conductor. Who created or changed one plays no
part. A Story is chosen when it may start (flow.not_admitted(), the rule of `story.py open`), has no record, branch
or pull request yet, and no other Story is open here or was handed over. Of several, the one with the highest
importance is chosen, then the one with the lowest number. In Paca v0.24.0 a higher importance is more important.

Paca refuses a link that would close a circle of blockers. One that is there all the same is found through any
unfinished blockers, waiting Stories or not, because no Story in it would ever start.
"""
import os
import sys
from collections import namedtuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from flow import STARTS, hops, not_admitted, unfinished  # noqa: E402
from paca_api import PacaError, check_roles  # noqa: E402
from story_store import Claims, Refused, record_of, records  # noqa: E402
from workplace import paca_problems  # noqa: E402

# `story` as bin/paca_api.py gives it, or None; `passed` holds a Passed for each other waiting Story. A `problem`
# says what could not be read: then there is no story, and nothing is known about the others.
Choice = namedtuple('Choice', 'story passed problem')
Passed = namedtuple('Passed', 'key why person')     # person: a person has to act; else the Story only waits


def choose(cfg, paca, gh):
    """The Choice of this moment. `paca` is a Paca, `gh` a GitHubApp."""
    conf, passed, chosen, free = cfg['paca'], [], None, []
    unset = paca_problems(cfg)[1]
    if unset:   # an empty name for Done would be the status of a blocker that the key may not read
        return Choice(None, [], unset[0])

    def skip(story, why, person):
        passed.append(Passed(story['key'], why, person))

    try:
        members = paca.members()
        check_roles(conf['members'], members)
        stories = paca.tasks([conf['statuses'][k] for k in STARTS], [conf['members']['conductor']],
                             [conf['types']['story']])
        stories.sort(key=lambda s: (-s['importance'], s['number']))
        found, busy = records(cfg), Claims(cfg).busy()
        for story in stories:
            record, why = record_of(found, story['key'], story['id']), not_admitted(cfg, story, members, [])
            if record in busy:
                skip(story, f'it is open here as {record}', False)
            elif record:
                skip(story, f'it already ran here as {record}: new work needs a new Story', True)
            elif why:
                skip(story, why, True)
            else:
                free.append(story)
        blockers = paca.blockers_through([s['id'] for s in free], conf['statuses']['done'])
    except (PacaError, Refused) as exc:
        return Choice(None, [], str(exc))

    keys = {t['id']: t['key'] for tasks in (free, *blockers.values()) for t in tasks}
    waits_for = {i: [b['id'] for b in unfinished(cfg, tasks)] for i, tasks in blockers.items()}
    for story in free:
        why, ring = not_admitted(cfg, story, members, blockers[story['id']]), circle(waits_for, story['id'])
        if ring:
            skip(story, f"its blockers form a circle: {' waits for '.join(keys[i] for i in ring)}", True)
        elif why:   # a blocker that the key may not read never becomes Done here
            skip(story, why, any(not keys[i] for i in waits_for[story['id']]))
        elif busy:
            skip(story, f"{', '.join(busy)} is open here or was handed over: one Story at a time", False)
        elif chosen:
            skip(story, f"{chosen['key']} comes first", False)
        else:
            try:
                work = existing_work(gh, story['key'])
            except Exception as exc:  # noqa: BLE001 - whatever it is, GitHub was not read
                return Choice(None, [], f'GitHub cannot be read: {type(exc).__name__}: {exc}')
            if work:
                skip(story, f'GitHub already has {work} for it', True)
            else:
                chosen = story
    return Choice(chosen, passed, '')


def circle(waits_for, start):
    """The way from a task through its blockers back to itself, with both ends, or None."""
    for blocker in waits_for[start]:
        way = hops(waits_for, blocker, start)
        if way is not None:
            return [start, blocker, *way]
    return None


def existing_work(gh, key):
    """A branch or a pull request, of any state, that this Story already has on GitHub, or None."""
    refs = gh.get(f'git/matching-refs/heads/story/{key}-')
    if not isinstance(refs, list):   # an answer without a body is None, and not the empty list of GitHub
        raise ValueError('no list of branches')
    if refs:
        return 'the branch ' + refs[0]['ref'].split('refs/heads/', 1)[-1]
    for pr in gh.get('pulls?state=all&per_page=100', paginate=True):
        if pr['head']['ref'].startswith(f'story/{key}-'):
            return f"pull request #{pr['number']}"
    return None
