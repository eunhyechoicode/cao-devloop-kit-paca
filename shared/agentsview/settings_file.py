"""AgentsView's own settings file, by the source of AgentsView 0.53.0. The kit only reads it. Library only."""
import ipaddress
import tomllib
from pathlib import Path


def why_look_would_leave_machine(home):
    """What in the settings file of this home folder would lead a look elsewhere, as one sentence, or None."""
    try:
        with open(Path(home, '.agentsview', 'config.toml'), 'rb') as file:
            settings = tomllib.load(file)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return "AgentsView's settings file could not be read, so it may lead the look to another machine"
    if settings.get('remote_hosts'):
        return "AgentsView's settings name remote hosts, and each sync would ask them"
    # Both are addresses that its server listens on: its own one, and that of the proxy that it starts.
    listens_on = settings.get('host'), settings.get('proxy', {}).get('bind_host')
    if not all(is_of_this_machine(host) for host in listens_on if host):
        return "AgentsView's settings have its server listen on an address that other machines can reach"
    return None


def is_of_this_machine(host):
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
