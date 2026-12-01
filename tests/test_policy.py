import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from progress_viewer.policy import LEGACY, Policies


class PolicyTest(unittest.TestCase):
    def test_preference_round_trip_and_session_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'progress-settings.json'
            policies = Policies(path)
            self.assertIsNone(policies.defaults)
            self.assertEqual(policies.effective(), LEGACY)
            policies.save({'question': 'all', 'issue': 'all'})
            for question in ('all', 'step', 'auto'):
                for issue in ('all', 'step'):
                    override = {'question': question, 'issue': issue}
                    policies.save(override, 'selected')
                    stored = Policies(path)
                    self.assertEqual(stored.effective('selected'), override)
                    self.assertEqual(stored.effective('other'), {'question': 'all', 'issue': 'all'})
            launcher = Path(__file__).resolve().parents[1] / 'codex-progress'
            result = subprocess.check_output(
                [sys.executable, str(launcher), '--policy'],
                env={**os.environ, 'CODEX_HOME': directory, 'CODEX_THREAD_ID': 'selected'},
            )
            self.assertEqual(json.loads(result), override)
            stored.save(None, 'selected')
            self.assertEqual(Policies(path).effective('selected'), stored.defaults)
