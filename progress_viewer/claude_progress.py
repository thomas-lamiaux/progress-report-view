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


class EventLog:
    """Tail complete JSON records and detect when their history needs replaying."""

    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.identity = None

    def read(self):
        try:
            stream = self.path.open('rb')
        except FileNotFoundError:
            return [], False
        with stream:
            stat = os.fstat(stream.fileno())
            identity = (stat.st_dev, stat.st_ino)
            reset = self.identity is not None and (identity != self.identity or stat.st_size < self.offset)
            if reset:
                self.offset = 0
            self.identity = identity
            stream.seek(self.offset)
            records = []
            for line in stream:
                if not line.endswith(b'\n'):
                    break
                self.offset += len(line)
                try:
                    record = json.loads(line)
                except (UnicodeError, ValueError):
                    continue
                if isinstance(record, dict):
                    records.append(record)
            return records, reset


def sessions(directory, cache):
    import fcntl
    from .terminal import try_lock

    paths = set(directory.glob('*.jsonl'))
    for path in cache.keys() - paths:
        del cache[path]
    for path in paths:
        try:
            with path.with_suffix('.lock').open('r') as lease:
                if try_lock(lease, fcntl.LOCK_EX):
                    path.unlink(missing_ok=True)
                    path.with_suffix('.lock').unlink(missing_ok=True)
                    cache.pop(path, None)
                    continue
                log, session = cache[path] if path in cache else (EventLog(path), None)
                records, reset = log.read()
        except FileNotFoundError:
            cache.pop(path, None)
            continue
        if reset:
            session = None
        for record in records:
            if record.get('name') == 'SessionStart':
                if session and record.get('source') == 'compact':
                    continue
                if (not all(isinstance(record.get(key), str) and record[key]
                            for key in ('session_id', 'cwd', 'transcript_path'))
                        or not isinstance(record.get('time'), (float, int))):
                    continue
                session = ClaudeSession(record['session_id'], record['cwd'],
                                        Path(record['transcript_path']), path, record['time'])
            elif (record.get('name') == 'SessionEnd' and session
                  and record.get('session_id') == session.id):
                session = None
        cache[path] = log, session
        if session:
            yield session


class ClaudeRollout:
    def __init__(self, session):
        self.session = session
        self.path = session.transcript
        self.history = History()
        self.events = EventLog(session.events)
        self.transcript = EventLog(self.path)

    def read(self):
        records, events_reset = self.events.read()
        messages, transcript_reset = self.transcript.read()
        if events_reset or transcript_reset:
            # Both streams contribute to one timeline. Replay the unchanged one too.
            self.history = History()
            if not events_reset:
                self.events.offset = 0
                records, _ = self.events.read()
            if not transcript_reset:
                self.transcript.offset = 0
                messages, _ = self.transcript.read()
        events = [(r['time'], r) for r in records
                  if r.get('session_id') == self.session.id and isinstance(r.get('name'), str)
                  and isinstance(r.get('time'), (float, int)) and r['time'] >= self.session.started]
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
            if event.get('tool_name') == 'EnterPlanMode':
                history.start_planning(timestamp)
            else:
                history.plan_mode = False
                history.planning = None
                history.tasks = {}
                history.snapshots.clear()
                history.last_report = None
                history.report_rejection = None
                history.job_started = timestamp
                history.clock.start(timestamp)
        elif history.turn_id and timestamp >= history.job_started:
            if name == 'assistant':
                history.record_report(timestamp, event['text'])
            elif name in ('Stop', 'StopFailure'):
                summary = event.get('last_assistant_message', '')
                if summary:
                    history.record_report(timestamp, summary)
                history.record_turn('task_complete' if name == 'Stop' else 'task_failed',
                                    {'turn_id': history.turn_id, 'last_agent_message': summary},
                                    timestamp)


def main():
    record_hook(Path(sys.argv[1]), json.load(sys.stdin))
