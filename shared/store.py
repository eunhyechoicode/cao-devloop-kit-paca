"""Where a program that runs all the time keeps its state. Library only."""
import json
import os

from shared.clock import utcnow


class Store:
    """The folder state/<program>/ of one program, with its small JSON records and its log."""

    def __init__(self, cfg, name):
        self.name = name
        self.dir = os.path.join(cfg['state_dir'], name)
        os.makedirs(self.dir, exist_ok=True)

    def path(self, name):
        return os.path.join(self.dir, name)

    def read(self, name, default):
        try:
            with open(self.path(name)) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return default

    def write(self, name, data):
        tmp = self.path(name) + '.tmp'
        with open(tmp, 'w') as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path(name))

    def log(self, line):
        with open(self.path('log.md'), 'a') as fh:
            fh.write(f"- {utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC {line}\n")
