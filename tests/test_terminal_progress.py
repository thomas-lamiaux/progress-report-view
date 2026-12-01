import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from progress_viewer.claude_progress import ClaudeRollout, ClaudeSession
from progress_viewer.terminal import interactive, options_for_claude
from test_progress import report


def write_records(path, records):
    with path.open('a') as stream:
        for record in records:
            stream.write(json.dumps(record) + '\n')


class TerminalProgressTest(unittest.TestCase):
    def test_launcher_selects_only_local_interactive_commands(self):
        for provider, arguments in (
            ('codex', ['exec', 'run']), ('codex', ['-C', 'directory', 'doctor']),
            ('codex', ['--remote=unix:///tmp/codex.sock']), ('claude', ['--print', 'run']),
            ('claude', ['-p', 'run']), ('claude', ['mcp', 'list']), ('claude', ['--version']),
        ):
            self.assertFalse(interactive(provider, arguments), (provider, arguments))
        self.assertTrue(interactive('codex', ['-m', 'model', 'resume']))
        self.assertTrue(interactive('claude', ['--resume', 'project']))

    def test_claude_settings_keep_existing_hooks_and_options(self):
        previous = {'other': 4, 'hooks': {'Stop': [{'matcher': 'old'}]}}
        result = options_for_claude(['--settings=' + json.dumps(previous), '--resume', 'project'],
                                    Path('/tmp/events'))
        merged = json.loads(result[1])
        self.assertEqual(merged['other'], 4)
        self.assertEqual(merged['hooks']['Stop'][0], previous['hooks']['Stop'][0])
        self.assertEqual(len(merged['hooks']['Stop']), 2)
        self.assertEqual(result[2:], ['--resume', 'project'])

    def test_claude_quick_plan_late_opt_in_and_fast_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            transcript = Path(directory) / 'transcript.jsonl'
            events = Path(directory) / 'events.jsonl'
            watcher = ClaudeRollout(ClaudeSession('session', directory, transcript, events, 100))

            def hook(name, time, **fields):
                return {'session_id': 'session', 'name': name, 'time': time, **fields}

            def assistant(time, text):
                return {'type': 'assistant',
                        'timestamp': datetime.fromtimestamp(time, timezone.utc).isoformat(),
                        'message': {'content': [{'type': 'text', 'text': text}]}}

            write_records(events, [hook('UserPromptSubmit', 110), hook('Stop', 112)])
            write_records(transcript, [assistant(111, 'Committed.')])
            self.assertFalse(watcher.read().tracked)

            write_records(events, [hook('UserPromptSubmit', 120, permission_mode='plan')])
            write_records(transcript, [assistant(121, report())])
            self.assertFalse(watcher.read().tracked)
            write_records(events, [hook('PostToolUse', 122, tool_name='ExitPlanMode')])
            self.assertFalse(watcher.read().tracked)
            write_records(transcript, [assistant(140, report())])
            self.assertTrue(watcher.read().tracked)
            self.assertEqual(watcher.history.job_started, 122)
            write_records(events, [hook('Stop', 141, last_assistant_message=report(
                1, status='Done', percent=100))])
            self.assertTrue(watcher.read().result()[1])

            write_records(events, [hook('UserPromptSubmit', 150),
                                    hook('Stop', 153, last_assistant_message=report(
                                        1, status='Done', percent=100))])
            write_records(transcript, [assistant(151, report())])
            self.assertTrue(watcher.read().result()[1])
            write_records(events, [hook('UserPromptSubmit', 160)])
            self.assertFalse(watcher.read().tracked)


if __name__ == '__main__':
    unittest.main()
