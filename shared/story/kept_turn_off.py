"""Auto-merge that was turned off on GitHub without the lock on the records. The record cannot say so then, because the
command that has the lock would write over it. So the turn-off is kept in a file of its own for each Story,
state/turned-off/<KEY>.json, until a command that has the lock takes it over into the record. Library only.
"""
import json
import os

from shared.story.records import add_to_history, now, read_record, record_path, write_record
from shared.write_file import write_in_one_step


def kept_turn_off_path(cfg, key):
    return os.path.join(cfg['state_dir'], 'turned-off', os.path.basename(record_path(cfg, key)))


def keep_turn_off(cfg, key, head, why):
    """Auto-merge was turned off for this head. The caller has auto_merge_locked() since before it did that."""
    path = kept_turn_off_path(cfg, key)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_in_one_step(path, json.dumps({'head': head, 'at': now(), 'why': why}, indent=2, ensure_ascii=False))


def read_kept_turn_off(cfg, key):
    path = kept_turn_off_path(cfg, key)
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def put_turn_off_into(data, turn_off):
    """Changes only the record it is given, as a turn-off by --guard does, and says whether it did. A record that does
    not have this head as armed stays as it is: it knows of the turn-off already, or is about another head."""
    if not turn_off or (data.get('armed') or {}).get('head') != turn_off['head']:
        return False
    del data['armed']
    data['turned_off'] = turn_off
    add_to_history(data, 'disarmed', head=None)
    return True


def take_over_kept_turn_off(cfg, key):
    """The caller has both locks, records_locked() and auto_merge_locked(). The record is written before the file is
    removed: after a crash between the two the next call finds a head that is not armed any more, and only removes."""
    turn_off = read_kept_turn_off(cfg, key)
    if not turn_off:     # as before `devloop story open`, when there is no record either
        return
    data = read_record(cfg, key)
    if put_turn_off_into(data, turn_off):
        write_record(cfg, data)
    os.remove(kept_turn_off_path(cfg, key))
