"""Stands in for CAO, the agent server: one session, and an inbox that is a list."""


class Cao:
    """`before` and `after` are raised before and after a message is stored; `delivery` is what became of it."""

    def __init__(self):
        self.messages, self.terminals = [], ['c1']
        self.before = self.after = self.down = None
        self.session, self.status, self.status_of = 'detached', 'idle', {}      # status_of: of one terminal
        self.delivery, self.meanwhile = 'queued', lambda: None

    def get(self, path):
        if self.down:
            raise self.down
        return {'session': {'id': path.split('/sessions/')[1], 'status': self.session},
                'terminals': [{'id': i, 'status': self.status_of.get(i, self.status)} for i in self.terminals]}

    def session_terminals(self, session):
        return self.get(f'/sessions/{session}')['terminals']

    def terminal(self, terminal):
        return next(found for found in self.session_terminals('s') if found['id'] == terminal)

    def deliver(self, terminal, sender, message):
        if self.before:
            raise self.before
        failed = self.delivery in ('failed', 'uncertain')
        self.messages.insert(0, {'receiver': terminal, 'sender_id': sender, 'message': message,
                                 'status': 'failed' if failed else 'pending', 'id': len(self.messages) + 1})
        self.meanwhile()
        if self.after:
            raise self.after
        return not failed, {'success': not failed, 'delivery': self.delivery}

    def inbox(self, terminal, limit, sender_id=None):
        return [m for m in self.messages if m['receiver'] == terminal and sender_id in (None, m['sender_id'])][:limit]
