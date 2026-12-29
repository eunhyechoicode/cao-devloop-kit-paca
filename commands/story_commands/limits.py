"""The limits of the fix rounds, for the commands of devloop story that count one. Library only."""
from shared.story.status import StopReason
from shared.story.stops import begin_stop


def limit_check(cfg, data, name, value):
    limit = cfg.get('limits', {}).get(name)
    if limit is None:
        return False
    limit += data.get('extra_rounds', 0)
    if value > limit:
        print(f'LIMIT_EXCEEDED {name}={value} limit={limit}')
        return True
    return False


def stop_at_limit(data, what):
    """Over a round limit the script stops the Story itself, so the loop cannot go on by oversight.
    The conductor adds its final check: `block` again with the same reason only replaces the note."""
    begin_stop(data, StopReason.RETRY_LIMIT, f"{what} The conductor's final check is not written yet.")
    return (f"BLOCKED {data['story']} reason=RETRY_LIMIT\n"
            f"FINAL_CHECK no fix goes out without a person's word. Read the last reports and the change, then "
            f"KIT/bin/devloop story block --story {data['story']} --reason RETRY_LIMIT --note \"<your final check>\"")
