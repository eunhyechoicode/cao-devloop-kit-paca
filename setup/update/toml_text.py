"""Settings as the text of a TOML file, for the command that brings the JSON file of an older kit over. Library only."""
import json

from shared.settings import toml_name


def by_path(settings, table=()):
    """{the keys that lead to it: value} of all settings; a table is among them only when it is empty."""
    out = {}
    for key, value in settings.items():
        path = (*table, key)
        out.update(by_path(value, path) if isinstance(value, dict) and value else {path: value})
    return out


def toml_text(settings, example=''):
    """`settings` as TOML. What `example`, a TOML file of this kit, has too comes in its order and with its comments,
    the rest after it. ValueError names the keys with a value of a kind that no setting has, such as null."""
    values = by_path(settings)
    if other := [toml_name(path) for path, value in values.items() if not (
            isinstance(value, (str, int, float)) or value == {}
            or isinstance(value, list) and all(isinstance(item, str) for item in value))]:
        raise ValueError(', '.join(other))
    tables = {}
    for path, value in values.items():
        if value == {}:
            tables[path] = {}
        else:
            tables.setdefault(path[:-1], {})[path[-1]] = value
    comments, above, table = {}, [], ()     # {path of a table or a setting: (the lines above it, the words beside it)}
    for line in example.splitlines():
        if line.startswith('#'):
            above.append(line)
            continue
        if line.startswith('['):
            table = tuple(line[1:-1].split('.'))
            comments[table] = above, ''
        elif line:
            comments[*table, line.partition(' = ')[0]] = above, line.partition('  # ')[2]
        above = []
    order = list(comments)

    def place(path):
        return order.index(path) if path in comments else len(order)

    lines = []
    for table in sorted(tables, key=lambda table: (table != (), place(table))):     # first what is in no table
        if table:
            lines += ['', *comments.get(table, ([], ''))[0], f'[{toml_name(table)}]']
        for key in sorted(tables[table], key=lambda key: place((*table, key))):
            above, beside = comments.get((*table, key), ([], ''))
            # TOML writes these values as JSON does.
            line = f'{toml_name([key])} = {json.dumps(tables[table][key], ensure_ascii=False)}'
            if beside and len(f'{line}  # {beside}') > 120:
                above, beside = [*above, f'# {beside}'], ''
            lines += [*above, f'{line}  # {beside}' if beside else line]
    return '\n'.join(lines).lstrip('\n') + '\n'
