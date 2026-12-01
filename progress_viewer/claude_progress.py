"""Record Claude terminal lifecycle events and read its progress checklists."""
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import time

from .progress import History


@dataclass(frozen=True)
class ClaudeSession:
    id: str
    cwd: str
    transcript: Path
    events: Path
    started: float


def record_hook(path, event):
    if event.get('agent_id'):
        return
    name = event['hook_event_name']
    record = {key: event[key] for key in ('session_id', 'transcript_path', 'cwd',
                                         'permission_mode', 'last_assistant_message', 'tool_name',
                                         'source')
              if key in event}
    record.update(name=name, time=time.time())
    with path.open('ab', buffering=0) as output:
        output.write((json.dumps(record) + '\n').encode())
    if name == 'SessionStart' and event.get('source') != 'compact':
        instructions = (Path(__file__).resolve().parents[1] / 'docs' / 'CLAUDE-REPORTING.md').read_text(encoding='utf-8')
        print(json.dumps({'hookSpecificOutput': {'hookEventName': name,
                                                  'additionalContext': instructions}}))


def read_events(path, offset=0):
    records = []
    try:
        with path.open('rb') as stream:
            stream.seek(offset)
            for line in stream:
                if not line.endswith(b'\n'):
                    break
                offset += len(line)
                try:
                    record = json.loads(line)
                    if isinstance(record, dict):
                        records.append(record)
                except (UnicodeError, ValueError):
                    continue
    except FileNotFoundError:
        pass
    return records, offset


def sessions(directory):
    import fcntl
    from .terminal import try_lock

    for path in directory.glob('*.jsonl'):
        try:
            with path.with_suffix('.lock').open('r') as lease:
                if try_lock(lease, fcntl.LOCK_EX):
                    path.unlink(missing_ok=True)
                    path.with_suffix('.lock').unlink(missing_ok=True)
                    continue
                records, _ = read_events(path)
        except FileNotFoundError:
            continue
        session = None
        for record in records:
            if record.get('name') == 'SessionStart':
                if session and record.get('source') == 'compact':
                    continue
                session = ClaudeSession(record['session_id'], record['cwd'],
                                        Path(record['transcript_path']), path, record['time'])
            elif (record.get('name') == 'SessionEnd' and session
                  and record.get('session_id') == session.id):
                session = None
        if session:
            yield session


class ClaudeRollout:
    def __init__(self, session):
        self.session = session
        self.path = session.transcript
        self.history = History()
        self.event_offset = 0
        self.transcript_offset = 0

    def read(self):
        records, self.event_offset = read_events(self.session.events, self.event_offset)
        messages, self.transcript_offset = read_events(self.path, self.transcript_offset)
        events = [(r['time'], r) for r in records
                  if r.get('session_id') == self.session.id and r['time'] >= self.session.started]
        for record in messages:
            if record.get('type') != 'assistant' or record.get('isSidechain'):
                continue
            try:
                timestamp = datetime.fromisoformat(record['timestamp']).timestamp()
                content = record['message']['content']
                text = '\n'.join(part['text'] for part in content
                                 if isinstance(part, dict) and part.get('type') == 'text')
            except (TypeError, ValueError, KeyError, AttributeError):
                continue
            if timestamp >= self.session.started and text:
                events.append((timestamp, {'name': 'assistant', 'text': text}))
        for timestamp, event in sorted(events, key=lambda pair: pair[0]):
            self.record(timestamp, event)
        return self.history

    def record(self, timestamp, event):
        history = self.history
        name = event['name']
        if name == 'UserPromptSubmit':
            turn = str(timestamp)
            history.record_turn('task_started', {'turn_id': turn,
                                'collaboration_mode_kind': event.get('permission_mode')}, timestamp)
        elif name == 'PostToolUse' and history.turn_id:
            history.plan_mode = event.get('tool_name') == 'EnterPlanMode'
            if history.plan_mode:
                history.tasks = {}
                history.snapshots.clear()
                history.last_report = None
                history.clock.finish(timestamp)
            else:
                history.job_started = timestamp
                history.clock.start(timestamp)
        elif history.turn_id and timestamp >= history.job_started:
            if name == 'assistant' and not history.plan_mode:
                history.record_report(timestamp, event['text'])
            elif name in ('Stop', 'StopFailure'):
                summary = event.get('last_assistant_message', '')
                if not history.plan_mode and summary:
                    history.record_report(timestamp, summary)
                history.record_turn('task_complete' if name == 'Stop' else 'task_failed',
                                    {'turn_id': history.turn_id, 'last_agent_message': summary},
                                    timestamp)


def main():
    record_hook(Path(sys.argv[1]), json.load(sys.stdin))
