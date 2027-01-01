"""The model tokens that each role used for a Story, and what they cost by `model_prices` in the settings: an estimate.
Library only."""
from commands.story_commands.model_tokens import ModelTokens, count_model_tokens
from shared.settings_check import errors_and_empty
from shared.story.records import not_recorded
from shared.story.timing import NotMeasured
from shared.team.story_sessions import used_nothing

MODEL_TOKENS_OF_A_PRICE = 1_000_000


def model_tokens_by_role(cfg, data):
    """{role: {each field of ModelTokens: their number, 'estimated_cost': a number}} of the record's `sessions`. What is
    not measured is a not_recorded(): the whole role when one of its sessions is not. One in which it used_nothing()
    counts as 0."""
    counts = {}
    for session in data['sessions']:
        counts.setdefault(session['role'], []).append(count_or_say_why_not(cfg, data, session))
    return {role: add_up_role(cfg, of_role) for role, of_role in counts.items()}


def count_or_say_why_not(cfg, data, session):
    try:
        return {} if used_nothing(cfg, data, session) else count_model_tokens(cfg, session)
    except Exception as exc:  # noqa: BLE001 - the files are not the kit's; the text of the error can have a path
        return not_recorded(f'a conversation file could not be read: {type(exc).__name__}')


def add_up_role(cfg, counts):
    if why_not := next((count for count in counts if NotMeasured.NOT_RECORDED in count), None):
        return why_not
    usages = [(model, usage) for count in counts for model, usage in count.items()]
    return {**{kind: sum(getattr(usage, kind) for _, usage in usages) for kind in ModelTokens._fields},
            'estimated_cost': estimate_cost(cfg, usages)}


def estimate_cost(cfg, usages):
    """Of these (model, ModelTokens), in the money of the prices. No part of it is given when a price is missing."""
    if errors_and_empty(cfg, 'model_prices')[0]:       # a person may have changed them since the Story was opened
        return not_recorded('model_prices in the settings is wrong: `bin/devloop workplace check` says where')
    prices = {price['model']: price for price in cfg['model_prices']}
    missing = {model: [kind for kind in ModelTokens._fields if kind not in prices.get(model, {})]
               for model, usage in usages if any(usage)}
    if any(missing.values()):
        return not_recorded('no price in the settings for ' + '; '.join(
            f"{model}: {', '.join(kinds)}" for model, kinds in missing.items() if kinds))
    return sum(getattr(usage, kind) * prices[model][kind] for model, usage in usages if any(usage)
               for kind in ModelTokens._fields) / MODEL_TOKENS_OF_A_PRICE
