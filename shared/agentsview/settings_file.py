"""AgentsView's own settings file, by the source of AgentsView 0.53.0. The kit only reads it. Library only."""
import ipaddress
import json
import tomllib
from contextlib import suppress
from pathlib import Path


def why_look_would_leave_machine(home):
    """What in the settings file of this home folder would lead a look elsewhere, as one sentence, or None."""
    try:
        settings = settings_in(Path(home, '.agentsview'))
        remote_hosts = values_of(settings, 'remote_hosts')
        # Both are addresses that its server listens on: its own one, and that of the proxy that it starts.
        listens_on = values_of(settings, 'host') + [host for proxy in values_of(settings, 'proxy')
                                                    for host in values_of(proxy, 'bind_host')]
    except (OSError, ValueError, RecursionError, AttributeError):       # the last one: no table where one belongs
        return "AgentsView's settings file could not be read, so it may lead the look to another machine"
    if any(remote_hosts):
        return "AgentsView's settings name remote hosts, and each sync would ask them"
    if not all(is_of_this_machine(host) for host in listens_on if host):
        return "AgentsView's settings have its server listen on an address that other machines can reach"
    return None


def settings_in(folder):
    """As AgentsView does, it looks at config.json, the file of its older versions, only without a config.toml."""
    for name, load in (('config.toml', tomllib.load), ('config.json', json.load)):
        with suppress(FileNotFoundError), open(folder / name, 'rb') as file:
            return load(file)
    return {}


def values_of(table, name):
    """What this setting has in each of its spellings: AgentsView takes its name in capital letters too."""
    return [value for spelling, value in table.items() if spelling.casefold() == name]


def is_of_this_machine(host):
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
