"""User preferences shared by the viewer and Codex's read-only policy lookup."""
import json
import os
import tempfile
from pathlib import Path

QUESTIONS = {
    'all': 'Pause all work',
    'step': 'Pause affected step',
    'auto': 'Decide and continue',
}
ISSUES = {'all': 'Pause all work', 'step': 'Pause affected step'}
LEGACY = {'question': 'all', 'issue': 'step'}


def config_path():
    return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'progress-settings.json'


class Policies:
    def __init__(self, path=None):
        self.path = path if path is not None else config_path()
        self.defaults = None
        self.sessions = {}
        try:
            settings = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return
        self.defaults = self.validate(settings['defaults'])
        self.sessions = {key: self.validate(value) for key, value in settings.get('sessions', {}).items()}

    @staticmethod
    def validate(values):
        if values.get('question') not in QUESTIONS or values.get('issue') not in ISSUES:
            raise ValueError('Invalid question or issue policy')
        return {'question': values['question'], 'issue': values['issue']}

    def effective(self, session_id=None):
        return self.sessions.get(session_id, self.defaults or LEGACY).copy()

    def save(self, values, session_id=None):
        values = self.validate(values) if values is not None else None
        sessions = self.sessions.copy()
        defaults = self.defaults
        if session_id is None:
            defaults = values
        elif values is None:
            sessions.pop(session_id, None)
        else:
            sessions[session_id] = values
        defaults = defaults or LEGACY
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                         delete=False) as output:
            temporary = Path(output.name)
            try:
                json.dump({'defaults': defaults, 'sessions': sessions}, output, indent=2)
                output.write('\n')
                output.close()
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)
        self.defaults, self.sessions = defaults, sessions
