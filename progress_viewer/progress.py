"""Read the Codex progress checklist and reduce it to dashboard state."""
import json
import os
import re
from dataclasses import dataclass, replace
from datetime import datetime

STATES = {'Pending', 'In progress', 'Blocked', 'Done', 'Cancelled'}
ASSESSMENTS = {'Normal', 'Trouble', 'Issue', 'Needs input'}
ROW = re.compile(r'^- \[[ xX]\] (.+)$')
TASK_ID = re.compile(r'T[1-9][0-9]*(?:[A-Za-z][A-Za-z0-9]*)?')
CHECK = re.compile(r'Check-in: ([a-f0-9]{32})')
CHECK_REQUEST = re.compile(
    rf'^\[Codex Progress check-in ([a-f0-9]{{32}}): ({TASK_ID.pattern}(?:, {TASK_ID.pattern})*)\]'
)
POLICY_ACK = re.compile(r'^Policy applied: ([a-f0-9]{32})$', re.MULTILINE)
PROGRESS_THRESHOLD = 5


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    status: str
    milestone: int
    assessment: str
    agents: str
    evidence: str
    work: str
    percent: int | None = None

    @property
    def active(self):
        return self.status == 'In progress' and self.assessment in {'Normal', 'Trouble'}

    @property
    def subagents_on_it(self):
        return sum(agent.strip().endswith(('(On it)', ' On it')) for agent in self.agents.split(','))

    @property
    def progress_text(self):
        if self.status == 'Pending':
            return '-'
        if self.status == 'Done':
            return '100%'
        return f'{self.percent}%' if self.percent is not None else '?'

    def advanced_since(self, earlier):
        if earlier is None:
            return False
        if self.status == 'Done':
            return earlier.status != 'Done'
        return (self.percent is not None and earlier.percent is not None
                and self.percent - earlier.percent >= PROGRESS_THRESHOLD
                and self.milestone > earlier.milestone)

    def accepted_after(self, earlier):
        # Keep the accepted milestone and estimate through small increases.
        if earlier is None or earlier.percent is None or self.advanced_since(earlier):
            return self
        percent = self.percent
        if earlier.percent is not None and (percent is None or percent > earlier.percent):
            percent = earlier.percent
        return replace(self, percent=percent, milestone=earlier.milestone, evidence=earlier.evidence)


def parse_report(message):
    return report_details(message)[0]


def report_details(message):
    lines = iter(message.splitlines())
    for line in lines:
        if line.strip() == '**Task progress**':
            break
    else:
        return None, None
    tasks = {}
    check = None
    for line in lines:
        if not line.strip():
            if tasks:
                break
            continue
        reply = CHECK.fullmatch(line.strip())
        if reply and not tasks and check is None:
            check = reply[1]
            continue
        row = ROW.fullmatch(line)
        if not row:
            break
        raw_fields = row[1].split(' | ')
        fields = list(map(str.strip, raw_fields))
        percent = None
        if len(fields) == 9:
            estimate = fields.pop(3).replace('\u200c', '').removesuffix('%')
            if not re.fullmatch(r'[0-9]{1,3}', estimate) or int(estimate) > 100:
                return None, 'invalid progress percentage'
            percent = int(estimate)
        if len(fields) != 8:
            return None, 'incorrect number of checklist fields'
        key, title, status, count, assessment, agents, evidence, work = fields
        if raw_fields[1].startswith('  ↳ '):
            title = '  ' + title
        if (not TASK_ID.fullmatch(key) or key in tasks or not title or status not in STATES
                or assessment not in ASSESSMENTS or not re.fullmatch(r'[0-9]{1,9}', count)
                or (int(count) and evidence in {'', '—'}) or not work):
            return None, 'invalid task ID, status, assessment, milestone, or required field'
        tasks[key] = Task(key, title, status, int(count), assessment, agents, evidence, work,
                          percent)
    return ((tasks, check), None) if tasks else (None, 'no checklist rows after the heading')


class ExecutionClock:
    """Count turn time minus the union of timestamped waits."""
    def __init__(self):
        self.seconds = 0
        self.started = None
        self.waits = {}
        self.intervals = []

    def start(self, now):
        self.finish(now)
        self.started = now

    def wait(self, source, paused, now):
        if self.started is None:
            return
        if paused:
            self.waits.setdefault(source, max(self.started, now))
        elif source in self.waits:
            start = self.waits.pop(source)
            self.intervals.append((start, max(start, now)))

    def total(self, now):
        if self.started is None:
            return self.seconds
        intervals = self.intervals + [(start, now) for start in self.waits.values()]
        cursor = self.started
        excluded = 0
        for start, end in sorted(intervals):
            end = min(end, now)
            if end > max(start, cursor):
                excluded += end - max(start, cursor)
                cursor = end
        return self.seconds + max(0, now - self.started - excluded)

    def finish(self, now):
        self.seconds = self.total(now)
        self.started = None
        self.waits.clear()
        self.intervals.clear()


@dataclass(frozen=True)
class GoalSnapshot:
    identity: tuple
    status: str
    ended_at: int | None

    @classmethod
    def from_metadata(cls, goal):
        if not goal or not isinstance(goal.get('createdAt'), int) or not goal.get('status'):
            return None
        status = goal['status']
        ended_at = goal.get('updatedAt') if status != 'active' else None
        return cls((goal['createdAt'], goal.get('objective')), status, ended_at)


def format_model_label(model, effort):
    if not isinstance(model, str) or not model.strip():
        return None
    model = model.strip()
    match = re.fullmatch(r'gpt-(6(?:\.\d+)?)-(sol|astra|terra|luna)', model)
    if match:
        version, family = match.groups()
        model = family.title()
        if version != '6':
            model += f' {version}'
    if isinstance(effort, str) and effort.strip():
        effort = effort.strip()
        model += ' ' + {'xhigh': 'Extra High', 'none': 'No reasoning'}.get(effort, effort.title())
    return model


class History:
    def __init__(self, interval=900, goal_snapshot=None):
        self.interval = interval
        self.snapshots = []
        self.tasks = {}
        self.turn_id = None
        self.turn_started = 0
        self.job_started = 0
        self.job_is_goal = False
        self.turn_end = None
        self.final_message = ''
        self.plan_mode = False
        self.planning = None
        self.goal_continuation = False
        self.goal_status = None
        self.goal_identity = None
        self.goal_snapshot = goal_snapshot
        self.goal_tracking_since = 0
        self.last_activity = {}
        self.pending = {}
        self.replies = {}
        self.stall_checks = {}
        self.last_report = None
        self.report_rejection = None
        self.policy_ack = None
        self.originator = None
        self.model_label = None
        self.selected_model_label = None
        self.model_selection_updated = False
        self.selected_fast = None
        self.turn_fast = None
        self.speed_selection_updated = False
        self.clock = ExecutionClock()

    @property
    def display_model_label(self):
        model = (self.selected_model_label if self.model_selection_updated
                 else self.model_label or self.selected_model_label)
        if model is None:
            return None
        fast = self.turn_fast
        if self.speed_selection_updated or self.model_selection_updated or fast is None:
            if self.selected_fast is not None:
                fast = self.selected_fast
        if fast:
            model += ' · Fast'
        model_pending = self.model_selection_updated and self.model_label
        if self.turn_id and (model_pending or self.speed_selection_updated):
            model += ' (next turn)'
        return model

    @property
    def report_view(self):
        return self.planning if self.plan_mode and self.planning is not None else self

    def start_planning(self, timestamp):
        self.plan_mode = True
        self.clock.finish(timestamp)
        self.planning = History(self.interval)
        self.planning.job_started = timestamp
        self.planning.clock.start(timestamp)

    def record(self, event):
        try:
            timestamp = datetime.fromisoformat(event['timestamp']).timestamp()
            payload = event['payload']
            kind = payload.get('type')
            if event['type'] == 'session_meta':
                self.originator = payload.get('originator')
            elif event['type'] == 'turn_context':
                context_turn = payload.get('turn_id')
                if self.turn_id and (context_turn is None or context_turn == self.turn_id):
                    self.model_label = format_model_label(payload.get('model'), payload.get('effort'))
                    if self.model_label == self.selected_model_label:
                        self.model_selection_updated = False
                    if 'service_tier' in payload:
                        tier = payload['service_tier']
                        if isinstance(tier, str) or tier is None:
                            self.turn_fast = tier in ('fast', 'priority')
                            if self.turn_fast == self.selected_fast:
                                self.speed_selection_updated = False
            elif event['type'] == 'event_msg':
                self.record_turn(kind, payload, timestamp)
            elif event['type'] == 'response_item' and (not self.plan_mode or kind == 'message'):
                self.record_response(kind, payload, timestamp)
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            return

    def record_response(self, kind, payload, timestamp):
        call_id = payload.get('call_id')
        if call_id and kind in {'function_call_output', 'custom_tool_call_output'}:
            self.clock.wait(('tool', call_id), False, timestamp)
        elif (call_id and kind in {'function_call', 'custom_tool_call'}
              and payload.get('name') in {'request_user_input', 'request_permissions'}):
            self.clock.wait(('tool', call_id), True, timestamp)
        elif kind == 'message':
            message = '\n'.join(item['text'] for item in payload.get('content', [])
                                if isinstance(item, dict) and isinstance(item.get('text'), str))
            if payload.get('role') == 'assistant' and payload.get('phase') in {'commentary', 'final_answer'}:
                self.record_report(timestamp, message)
                if payload.get('phase') == 'final_answer' and self.turn_id and not self.plan_mode:
                    self.final_message = message
            elif payload.get('role') == 'user' and self.turn_id and not self.plan_mode:
                marker = CHECK_REQUEST.match(message)
                if marker and marker[1] not in self.replies:
                    self.mark_requested(marker[2].split(', '), marker[1])

    def record_turn(self, kind, payload, timestamp):
        if kind == 'thread_settings_applied':
            settings = payload.get('thread_settings')
            if not isinstance(settings, dict):
                return
            if 'service_tier' in settings:
                tier = settings['service_tier']
                if isinstance(tier, str) or tier is None:
                    self.selected_fast = tier in ('fast', 'priority')
                    if self.turn_id and self.turn_fast is None:
                        self.turn_fast = self.selected_fast
                    self.speed_selection_updated = self.selected_fast != self.turn_fast
            effort = settings.get('reasoning_effort')
            if effort is not None and (not isinstance(effort, str) or not effort.strip()):
                return
            if label := format_model_label(settings.get('model'), effort):
                self.selected_model_label = label
                self.model_selection_updated = label != self.model_label
            return
        if kind in {'thread_goal_updated', 'thread_goal_cleared'}:
            goal = payload.get('goal') or {}
            identity = (goal.get('createdAt'), goal.get('objective')) if goal else None
            status = goal.get('status')
            if identity != self.goal_identity or (status == 'active' and self.goal_status != 'active'):
                self.goal_tracking_since = timestamp
                self.last_activity.clear()
                self.pending.clear()
                if identity != self.goal_identity:
                    self.stall_checks.clear()
                    if status == 'active':
                        if not self.turn_id:
                            self.clock = ExecutionClock()
                        elif self.job_is_goal and self.goal_identity is not None:
                            self.clock = ExecutionClock()
                            self.clock.start(timestamp)
                        if self.turn_end is not None:
                            self.tasks = {}
                            self.snapshots.clear()
                            self.last_report = None
                            self.turn_end = None
                            self.final_message = ''
                        self.job_is_goal = True
                        self.job_started = self.turn_started if self.turn_id else timestamp
            self.goal_identity = identity
            self.goal_status = status
            self.clock.wait('goal', status != 'active' and self.job_is_goal, timestamp)
            return
        turn_id = payload.get('turn_id')
        if kind == 'task_started' and turn_id and turn_id != self.turn_id:
            self.turn_id = turn_id
            self.report_rejection = None
            self.model_label = None
            self.model_selection_updated = False
            self.turn_fast = self.selected_fast
            self.speed_selection_updated = False
            self.turn_started = timestamp
            self.plan_mode = payload.get('collaboration_mode_kind') == 'plan'
            if not self.plan_mode:
                self.planning = None
            attribution = payload.get('turn_attribution') or {}
            self.goal_continuation = attribution.get('turn_trigger') == 'goal'
            if not self.plan_mode:
                goal = self.goal_snapshot
                confirmed_goal = (goal is not None and goal.identity == self.goal_identity
                                  and self.goal_status == 'active')
                if confirmed_goal and goal.ended_at is not None and timestamp >= goal.ended_at:
                    self.goal_status = goal.status
                    confirmed_goal = False
                    self.goal_continuation = False
                continuing_goal = self.goal_continuation or confirmed_goal
                if not continuing_goal or not self.job_started:
                    self.clock = ExecutionClock()
                    self.tasks = {}
                    self.snapshots.clear()
                    self.last_report = None
                    self.stall_checks.clear()
                    self.job_started = timestamp
                self.job_is_goal = continuing_goal
                self.turn_end = None
                self.final_message = ''
                self.clock.start(timestamp)
            else:
                self.start_planning(timestamp)
            self.pending.clear()
            if not self.goal_continuation:
                self.last_activity.clear()
                if not self.plan_mode:
                    self.stall_checks = {key: count for key, count in self.stall_checks.items()
                                         if count < 2}
        elif kind in {'task_complete', 'turn_aborted', 'task_failed'} and turn_id == self.turn_id:
            self.clock.finish(timestamp)
            if self.plan_mode and self.planning is not None:
                self.planning.clock.finish(timestamp)
            elif not self.plan_mode:
                self.turn_end = (timestamp, kind)
                final = payload.get('last_agent_message')
                if isinstance(final, str) and not self.final_message:
                    self.final_message = final
            self.turn_id = None
            self.pending.clear()

    @property
    def tracked(self):
        return (not self.plan_mode and bool(self.tasks) and self.last_report is not None
                and self.last_report >= self.job_started)

    def attention_tasks(self):
        """Return unresolved alerts for this job in display priority order."""
        if self.plan_mode or self.last_report is None or self.last_report < self.job_started:
            return ()
        return tuple(task for assessment in ('Needs input', 'Issue')
                     for task in self.tasks.values()
                     if task.assessment == assessment and task.status not in {'Done', 'Cancelled'})

    def result(self, goal_status=None):
        """Return the end time, success flag and summary for the current job."""
        if self.plan_mode or self.turn_id or self.turn_end is None or not self.tasks:
            return None
        ended, ending = self.turn_end
        successful = ending == 'task_complete'
        if self.last_report is None or self.last_report < self.job_started:
            return None
        if self.job_is_goal:
            status = goal_status if goal_status is not None else self.goal_status
            if status in {None, 'active'}:
                return None
            successful = status == 'complete'
        else:
            successful = (successful and any(task.status == 'Done' for task in self.tasks.values())
                          and all(task.status in {'Done', 'Cancelled'}
                                  for task in self.tasks.values()))
        successful = successful and all(task.assessment not in {'Issue', 'Needs input'}
                                        for task in self.tasks.values())
        lines = (line.strip() for line in
                 self.final_message.split('**Task progress**', 1)[0].splitlines())
        summary = '\n'.join([line for line in lines
                             if line and not line.startswith(('#', '```', '|'))][:2])
        if not summary and not successful:
            tasks = self.tasks.values()
            task = next((task for task in tasks if task.assessment == 'Trouble'
                         or task.status == 'Blocked'), None)
            if task is None:
                task = next((task for task in tasks if task.status == 'In progress'), None)
            if task is None:
                task = next((task for task in tasks if task.status == 'Pending'), None)
            if task is not None:
                summary = f'{task.title.strip()} · {task.work}'
        if not summary:
            summary = next((task.evidence for task in reversed(self.tasks.values())
                            if task.status == 'Done' and task.evidence not in {'', '—'}), '')
        return ended, successful, summary

    def stop_reason(self):
        if self.job_is_goal and self.goal_status == 'paused':
            return 'Goal paused'
        if self.turn_end is not None:
            ending = self.turn_end[1]
            if ending == 'turn_aborted':
                return 'Run interrupted'
            if ending == 'task_failed':
                return 'Run failed'
        return 'Work remains unfinished'

    def record_report(self, timestamp, message):
        if self.plan_mode:
            if self.planning is not None and timestamp >= self.planning.job_started:
                self.planning.record_report(timestamp, message)
            return
        parsed, rejection = report_details(message)
        if parsed is None:
            if rejection:
                self.report_rejection = (timestamp, rejection)
            return
        self.report_rejection = None
        tasks, check = parsed
        if acknowledgement := POLICY_ACK.search(message):
            self.policy_ack = acknowledgement[1]
        self.last_report = timestamp
        self.pending = {key: token for key, token in self.pending.items() if key in tasks}
        self.stall_checks = {key: count for key, count in self.stall_checks.items() if key in tasks}
        for key, reported in tasks.items():
            previous = self.tasks.get(key)
            task = reported.accepted_after(previous)
            advanced = task.advanced_since(previous)
            answered = bool(check and check not in self.replies and self.pending.get(key) == check)
            if advanced or (answered and task.assessment == 'Normal'):
                self.stall_checks.pop(key, None)
            elif answered and task.assessment == 'Trouble':
                self.stall_checks[key] = self.stall_checks.get(key, 0) + 1
            elif answered and task.assessment == 'Issue' and self.stall_checks.get(key):
                self.stall_checks[key] = 2
            if self.stall_checks.get(key, 0) >= 2 and (task.active or task.assessment == 'Trouble'):
                task = replace(task, status='Blocked', assessment='Issue')
            tasks[key] = task
            if task.active and (key not in self.last_activity or previous is None
                                or not previous.active or advanced or answered):
                self.last_activity[key] = timestamp
                self.pending.pop(key, None)
            if not task.active:
                self.pending.pop(key, None)
        if check:
            self.replies[check] = timestamp
        self.clock.wait('report', any(task.assessment in {'Needs input', 'Issue'}
                                     and task.status == 'Blocked' for task in tasks.values())
                        and not any(task.status == 'In progress' for task in tasks.values()), timestamp)
        if tasks != self.tasks:
            self.snapshots.append((timestamp, tasks))
            self.tasks = tasks

    def baseline(self, now):
        return next((tasks for timestamp, tasks in reversed(self.snapshots)
                     if timestamp <= now - 15 * 60), {})

    def current_heading(self, now):
        minutes = int((now - self.last_report) // 60) if self.last_report is not None else 0
        return f'-{minutes}min' if minutes >= 3 else 'Now'

    def due(self, now):
        if self.plan_mode or not self.turn_id or self.last_report is None:
            return []
        if self.goal_continuation and self.goal_status not in {None, 'active'}:
            return []
        since = self.goal_tracking_since if self.goal_continuation else self.turn_started
        if self.last_report < since:
            return []
        return [key for key, task in self.tasks.items()
                if task.active and key not in self.pending
                and now >= max(since, self.last_activity.get(key, self.last_report)) + self.interval]

    def mark_requested(self, keys, check):
        for key in keys:
            if key in self.tasks and self.tasks[key].active:
                self.pending[key] = check


class Rollout:
    def __init__(self, path, interval=900):
        self.path = path
        self.interval = interval
        self.history = History(interval)
        self.offset = 0
        self.identity = None
        self.goal_snapshot = None

    def set_goal(self, snapshot):
        if snapshot != self.goal_snapshot:
            self.goal_snapshot = snapshot
            self.identity = None  # Replay with the authoritative job boundary.

    def read(self, *, incremental_only=False):
        with self.path.open('rb') as log:
            stat = os.fstat(log.fileno())
            identity = (stat.st_dev, stat.st_ino)
            if identity != self.identity or stat.st_size < self.offset:
                if incremental_only:
                    return None
                self.history = History(self.interval, self.goal_snapshot)
                self.offset = 0
                self.identity = identity
            log.seek(self.offset)
            while self.offset < stat.st_size:
                entry = log.readline(stat.st_size - self.offset)
                if not entry.endswith(b'\n'):
                    break
                self.offset += len(entry)
                try:
                    self.history.record(json.loads(entry))
                except (UnicodeError, ValueError, TypeError):
                    continue
        return self.history
