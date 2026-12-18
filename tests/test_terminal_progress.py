import json
import sys
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from progress_viewer.claude_progress import ClaudeRollout, ClaudeSession, sessions
from progress_viewer.terminal import ensure_viewer, interactive, options_for_claude, try_lock
from test_progress import report


def write_records(path, records):
    with path.open('a') as stream:
        for record in records:
            stream.write(json.dumps(record) + '\n')


class TerminalProgressTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith('linux'), 'requires terminal file locks')
    def test_terminal_launch_respects_existing_profile_lock_and_keeps_log(self):
        import fcntl
        with tempfile.TemporaryDirectory() as directory, patch('progress_viewer.terminal.subprocess.Popen') as spawn:
            root = Path(directory)
            log = root / 'viewer.log'
            log.write_text('previous startup\n')
            with (root / 'viewer.lock').open('a') as lock:
                self.assertTrue(try_lock(lock, fcntl.LOCK_EX))
                ensure_viewer('codex', root)
                spawn.assert_not_called()
            ensure_viewer('codex', root)
            spawn.assert_called_once()
            self.assertEqual(log.read_text(), 'previous startup\n')

    def test_launcher_selects_only_local_interactive_commands(self):
        for provider, arguments in (
            ('codex', ['exec', 'run']), ('codex', ['-C', 'directory', 'doctor']),
            ('codex', ['--remote=unix:///tmp/codex.sock']), ('claude', ['--print', 'run']),
            ('claude', ['-p', 'run']), ('claude', ['mcp', 'list']), ('claude', ['--version']),
        ):
            self.assertFalse(interactive(provider, arguments), (provider, arguments))
        self.assertTrue(interactive('codex', ['-m', 'model', 'resume']))
        self.assertTrue(interactive('claude', ['--resume', 'project']))
        self.assertTrue(interactive('claude', ['--', '--print']))
        self.assertTrue(interactive('codex', ['--', '--help']))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'requires terminal file locks')
    def test_discovery_tails_complete_records_and_forgets_closed_sessions(self):
        import fcntl
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'events.jsonl'
            start = {'name': 'SessionStart', 'time': 100, 'session_id': 'a',
                     'cwd': directory, 'transcript_path': str(root / 'transcript')}
            cache = {}
            with path.with_suffix('.lock').open('w') as lease:
                fcntl.flock(lease, fcntl.LOCK_EX)
                write_records(path, [start])
                self.assertEqual([s.id for s in sessions(root, cache)], ['a'])
                log, _ = cache[path]
                offset = log.offset
                with path.open('a') as stream:
                    stream.write('{"name":"SessionEnd","session_id":"a"}')
                self.assertEqual([s.id for s in sessions(root, cache)], ['a'])
                self.assertEqual(log.offset, offset)
                with path.open('a') as stream:
                    stream.write('\n')
                self.assertEqual(list(sessions(root, cache)), [])
                replacement = root / 'replacement'
                write_records(replacement, [dict(start, session_id='b')])
                replacement.replace(path)
                self.assertEqual([s.id for s in sessions(root, cache)], ['b'])
            self.assertEqual(list(sessions(root, cache)), [])
            self.assertFalse(cache)

    def test_replaced_transcript_replays_hooks_and_clears_old_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            watcher = ClaudeRollout(ClaudeSession('a', directory, root / 'log', root / 'events', 100))
            write_records(root / 'events', [{'name': 'UserPromptSubmit', 'session_id': 'a', 'time': 110}])
            record = {'type': 'assistant', 'timestamp': '1970-01-01T00:02:00+00:00',
                      'message': {'content': [{'type': 'text', 'text': report()}]}}
            write_records(root / 'log', [record])
            self.assertTrue(watcher.read().tracked)
            (root / 'replacement').touch()
            (root / 'replacement').replace(root / 'log')
            self.assertFalse(watcher.read().tracked)
            write_records(root / 'log', [record])
            self.assertTrue(watcher.read().tracked)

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
            write_records(transcript, [assistant(120.5, 'I am comparing the options.')])
            self.assertFalse(watcher.read().tracked)
            self.assertFalse(watcher.history.report_view.tracked)
            write_records(transcript, [assistant(121, report(title='Planning'))])
            self.assertTrue(watcher.read().report_view.tracked)
            self.assertEqual(watcher.history.report_view.tasks['T1'].title, 'Planning')
            write_records(events, [hook('PostToolUse', 122, tool_name='ExitPlanMode')])
            self.assertFalse(watcher.read().tracked)
            self.assertIs(watcher.history.report_view, watcher.history)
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
