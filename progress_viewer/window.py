"""Table-only GTK windows for local Codex sessions."""
import threading
import logging
import os
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from queue import SimpleQueue
from subprocess import TimeoutExpired

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from .checkout import DiffStats, Snapshot, SnapshotError, diff, snapshot
from .progress import GoalSnapshot, Rollout
from .policy import ISSUES, QUESTIONS
from .steering import list_threads, read_weekly_remaining, steer, steer_message
from .desktop import show_passively

TABLE_CSS = b"""
.progress-terminal { background-color: #380c2a; color: #ffffff; }
.progress-terminal label { font-family: monospace; font-size: 16px; }
.progress-terminal .table-header { color: #f9e2af; }
.progress-terminal .status-grid { border-bottom: 2px solid #593b4f; padding: 7px 11px; }
.progress-terminal .header-rule {
    background: #593b4f; min-height: 4px;
}
.progress-terminal .row-rule {
    background: #593b4f; min-height: 2px;
}
.progress-terminal .progress-changed { color: #f38ba8; }
.progress-completed { background: #0a6935; color: #ffffff; }
.progress-stopped { background: #704600; color: #ffffff; }
.progress-attention { background: #8b1e2d; color: #ffffff; }
.progress-completed label, .progress-stopped label, .progress-attention label {
    font-family: monospace; font-size: 20px; font-weight: bold;
}
"""


@dataclass(frozen=True)
class Session:
    id: str
    title: str
    log: Path
    active: bool
    goal_status: str | None
    loaded: bool = True
    waiting: bool = False
    goal: GoalSnapshot | None = None
    directory: Path | None = None
    source: str | None = None

    @classmethod
    def from_thread(cls, thread, sessions_dir):
        source = thread.get('source')
        if (not thread.get('path') or thread.get('parentThreadId')
                or (isinstance(source, dict) and any(key.lower() == 'subagent' for key in source))
                or (isinstance(source, str) and source.lower().startswith('subagent'))):
            return None
        path = Path(thread['path']).resolve()
        if not path.is_relative_to(sessions_dir):
            return None
        folder = Path(thread.get('cwd') or '/').name or '/'
        name = ' '.join((thread.get('name') or thread.get('preview') or '').split())
        if not name:
            name = f"Session {thread['id'][:8]}"
        if len(name) > 70:
            name = name[:69].rstrip() + '…'
        status = thread.get('status', {})
        waiting = bool({'waitingOnUserInput', 'waitingOnApproval'}.intersection(
            status.get('activeFlags') or []))
        return cls(thread['id'], f'{folder} - {name}', path, status.get('type') == 'active',
                   thread.get('progressGoalStatus'), waiting=waiting,
                   goal=GoalSnapshot.from_metadata(thread.get('progressGoal')),
                   directory=Path(thread['cwd']) if thread.get('cwd') else None, source=source)


@dataclass
class CheckoutRun:
    started: float
    before: Snapshot | None = None
    finished: bool = False
    stats: DiffStats | None = None


@dataclass
class PolicyChange:
    token: str
    policies: dict
    sent_turn: str | None = None
    retry_at: float = 0


class SessionWindow(Gtk.ApplicationWindow):
    def __init__(self, application, title):
        super().__init__(application=application, title=title)
        self.set_default_size(900, 280)
        self.last_render = None
        self.current_heading = None
        self.rendered_table_labels = None
        self.elapsed_minutes = None
        self.table_scroll = Gtk.ScrolledWindow(vexpand=True, focusable=True)
        self.table_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.rows.add_css_class('progress-terminal')
        self.table_scroll.set_child(self.rows)
        self.status_grid = Gtk.Grid(column_spacing=16, column_homogeneous=True)
        self.status_grid.add_css_class('status-grid')
        status_fields = []
        for column in range(3):
            label = Gtk.Label(xalign=0, selectable=True, wrap=True,
                              wrap_mode=Pango.WrapMode.WORD_CHAR, width_chars=1)
            self.status_grid.attach(label, column, 0, 1, 1)
            status_fields.append(label)
        self.status_time, self.status_model, self.status_budget = status_fields
        self.status_time.set_xalign(0.5)
        self.rows.append(self.status_grid)
        self.views = Gtk.Stack()
        self.views.add_named(self.table_scroll, 'table')
        self.result_view, labels = self.create_result_view('progress-completed', (1, 2, 1))
        self.result_title, self.result_summary, self.result_details = labels
        self.views.add_named(self.result_view, 'result')
        attention, labels = self.create_result_view('progress-attention', (2, 3, 1))
        self.attention_title, self.attention_summary, self.attention_count = labels
        self.views.add_named(attention, 'attention')
        self.set_child(self.views)
        self.auto_height = True
        self.setting_height = False
        self.height_layout_ready = False
        self.height_fit_pending = False
        self.connect('realize', self.watch_height_layout)
        self.connect('notify::default-height', self.height_changed)

    def watch_height_layout(self, _window):
        surface = self.get_surface()
        surface.connect('layout', self.queue_height_fit)
        surface.connect('enter-monitor', self.queue_height_fit)
        surface.connect('notify::state', self.queue_height_fit)

    def height_is_constrained(self):
        surface = self.get_surface()
        return surface is not None and bool(surface.get_state() & (
            Gdk.ToplevelState.MAXIMIZED | Gdk.ToplevelState.FULLSCREEN | Gdk.ToplevelState.TILED))

    def height_changed(self, _window, _property):
        if (self.height_layout_ready and self.get_mapped()
                and not self.setting_height and not self.height_is_constrained()):
            self.auto_height = False

    def queue_height_fit(self, *_):
        if self.auto_height and not self.height_fit_pending:
            self.height_fit_pending = True
            # Defer measurement until layout completes without waiting for scroll animations to idle.
            GLib.timeout_add(1, self.fit_after_layout)

    def fit_after_layout(self):
        self.height_fit_pending = False
        if self.get_mapped():
            self.fit_table_height()
            self.height_layout_ready = True
        return GLib.SOURCE_REMOVE

    def fit_table_height(self):
        if (not self.auto_height or self.height_is_constrained()
                or self.views.get_visible_child_name() != 'table'
                or self.rows.get_first_child() is None):
            return
        # GTK creates the client-side title bar when the window is realized.
        self.realize()
        width = self.table_scroll.get_width() or self.get_default_size().width
        vertical = Gtk.Orientation.VERTICAL
        if self.views.get_height() > 0:
            chrome = self.get_height() - self.views.get_height()
        else:
            chrome = self.measure(vertical, width).minimum - self.views.measure(vertical, width).minimum
        content = self.rows.measure(vertical, width).natural
        surface = self.get_surface()
        display = self.get_display()
        monitor = display.get_monitor_at_surface(surface) if surface is not None else None
        if monitor is None:
            monitor = display.get_monitors().get_item(0)
        cap = int(monitor.get_geometry().height * 0.8) if monitor is not None else 600
        height = min(content + max(0, chrome), cap)
        if height == self.get_default_size().height:
            return
        self.setting_height = True
        try:
            self.set_property('default-height', height)
        finally:
            self.setting_height = False

    @staticmethod
    def create_result_view(css_class, line_limits):
        scroll = Gtk.ScrolledWindow()
        scroll.add_css_class(css_class)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                          margin_top=12, margin_bottom=12, margin_start=16, margin_end=16,
                          valign=Gtk.Align.CENTER, vexpand=True)
        labels = []
        for max_lines in line_limits:
            label = Gtk.Label(justify=Gtk.Justification.CENTER)
            label.set_wrap(True)
            label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            label.set_width_chars(1)
            label.set_lines(max_lines)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            details.append(label)
            labels.append(label)
        page.append(details)
        scroll.set_child(page)
        return scroll, labels

    def show_result(self, successful, summary, elapsed, stats, stop_reason):
        name = self.get_title().partition(' - ')[2] or self.get_title()
        title = f'✔ {name} is done' if successful else 'Stopped'
        self.result_view.remove_css_class('progress-stopped' if successful else 'progress-completed')
        self.result_view.add_css_class('progress-completed' if successful else 'progress-stopped')
        self.result_title.set_text(title)
        self.result_title.set_tooltip_text(title)
        summary_text = ' '.join(summary.split())
        if stop_reason:
            summary_text = '\n'.join(filter(None, (stop_reason, summary_text)))
        self.result_summary.set_lines(2 if successful else 3)
        self.result_summary.set_text(summary_text)
        self.result_summary.set_tooltip_text(summary_text or None)
        self.result_summary.set_visible(bool(summary_text))
        details = f'{elapsed}min execution'
        if stats is not None:
            details += f' · {stats.text()}'
        self.result_details.set_text(details)
        tooltip = f'{details}\nCheckout changes observed during the job' if stats is not None else details
        self.result_details.set_tooltip_text(tooltip)
        self.elapsed_minutes = elapsed
        self.views.set_visible_child_name('result')

    def show_attention(self, tasks, status):
        task = tasks[0]
        icon = '❓' if task.assessment == 'Needs input' else '❌'
        title = f'{icon} {task.assessment} · {task.id} {task.title}'
        self.attention_title.set_text(title)
        self.attention_title.set_tooltip_text(title)
        self.attention_summary.set_text(task.work)
        self.attention_summary.set_tooltip_text(task.work)
        extra = len(tasks) - 1
        if extra:
            status += f' · +{extra} other alert' + ('s' if extra != 1 else '')
        self.attention_count.set_visible(True)
        self.attention_count.set_text(status)
        self.attention_count.set_tooltip_text(status)
        self.views.set_visible_child_name('attention')

    def render(self, history, now, error=None, result=None, stats=None, weekly_usage=None):
        elapsed = int(history.clock.total(result[0] if result else now) // 60)
        baseline = history.baseline(result[0] if result else now)
        attention = history.attention_tasks()
        current_heading = history.current_heading(result[0] if result else now)
        show_result = result is not None and (result[1] or not attention)
        stop_reason = history.stop_reason() if result and not result[1] else None
        signature = (history.tasks, baseline, history.pending.copy(), error, result,
                     self.get_title(), stats, attention, stop_reason)
        if show_result:
            if self.last_render != signature or elapsed != self.elapsed_minutes:
                self.show_result(result[1], result[2], elapsed, stats if result[1] else None,
                                 stop_reason)
            self.last_render = signature
            return
        if self.last_render == signature:
            if not attention:
                self.update_table_labels(elapsed, current_heading, weekly_usage,
                                         history.display_model_label)
            return
        self.last_render = signature
        if attention:
            if any(task.active for task in history.tasks.values()):
                status = 'Other steps continuing'
            elif any(task.status == 'In progress' for task in history.tasks.values()):
                status = 'Pausing'
            else:
                status = 'All work paused'
            self.show_attention(attention, status)
            return
        self.views.set_visible_child_name('table')
        table = Gtk.Grid(column_spacing=10, row_spacing=7, margin_top=8, margin_bottom=8,
                         margin_start=6, margin_end=6)
        for col, header in enumerate(('Task', '-15min', current_heading, 'Agents', 'Current work')):
            label = self.cell(table, col, 0, header, wrap_at=18 if col == 4 else 0,
                              bold=True, header=True)
            label.add_css_class('table-header')
            if col == 2:
                self.current_heading = label
        self.rendered_table_labels = None
        self.update_table_labels(elapsed, current_heading, weekly_usage, history.display_model_label)
        for row, task in enumerate(history.tasks.values(), 1):
            earlier = baseline.get(task.id)
            advanced = task.advanced_since(earlier)
            self.cell(table, 0, row, task.title, wrap_at=21)
            self.cell(table, 1, row, earlier.progress_text if earlier else '-')
            icon, description = {
                'Trouble': ('🟠', 'Having trouble'),
                'Issue': ('❌', 'Issue'),
                'Needs input': ('❓', 'Needs input'),
            }.get(task.assessment, ('', task.status))
            if task.status == 'Done':
                icon, description = '✔︎', 'Done'
            if task.id in history.pending and task.active:
                icon = icon or '…'
                description += ' · Check-in pending'
            if error and task.active:
                description += f' · Check-in unavailable ({error})'
            estimate = self.cell(table, 2, row, task.progress_text, bold=advanced,
                                 changed=advanced, icon=icon)
            estimate.set_tooltip_text(description)
            self.cell(table, 3, row, str(task.subagents_on_it))
            show_evidence = advanced and task.assessment == 'Normal' and task.evidence not in ('', '—')
            work = task.evidence if show_evidence else task.work
            label = self.cell(table, 4, row, work, wrap_at=51, bold=show_evidence,
                              changed=show_evidence)
            if advanced:
                label.set_tooltip_text(task.work if show_evidence else task.evidence)
            label.set_hexpand(True)
        focus = self.get_focus()
        # Focusing a selectable label can select its entire text on opening.
        if focus is None or focus.is_ancestor(self.rows):
            self.set_focus(self.table_scroll)
        if child := self.status_grid.get_next_sibling():
            self.rows.remove(child)
        self.rows.append(table)
        if self.get_mapped():
            self.queue_height_fit()
        else:
            self.fit_table_height()

    def update_table_labels(self, elapsed, current, weekly_usage, model_label):
        labels = (elapsed, current, weekly_usage, model_label)
        if labels == self.rendered_table_labels:
            return
        self.rendered_table_labels = labels
        self.elapsed_minutes = elapsed
        budget = '—'
        tooltip = None
        if weekly_usage is not None:
            remaining, fetched = weekly_usage
            budget = f'{remaining}%'
            checked = time.strftime('%Y-%m-%d %H:%M', time.localtime(fetched))
            tooltip = f'Codex weekly usage checked {checked}'
        fields = ((self.status_time, 'Time', f'{elapsed}min'),
                  (self.status_model, 'Model', model_label or '—'),
                  (self.status_budget, 'Weekly Budget Left', budget))
        for label, name, value in fields:
            label.set_markup(f'<span foreground="#f9e2af"><b>{name}:</b></span> '
                             f'{GLib.markup_escape_text(value)}')
        self.status_budget.set_tooltip_text(tooltip)
        self.current_heading.set_markup(f'<b>{current}</b>')
        if self.get_mapped():
            self.queue_height_fit()

    @staticmethod
    def cell(grid, col, row, text, wrap_at=0, bold=False, changed=False, icon='', header=False):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        alignment = 1 if col in (1, 2, 3) else 0
        label = Gtk.Label(xalign=alignment, yalign=0, selectable=True, vexpand=True,
                          margin_start=5, margin_end=5)
        if wrap_at:
            label.set_wrap(True)
            label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            label.set_width_chars(1)
            label.set_max_width_chars(wrap_at)
        value = GLib.markup_escape_text(text)
        if bold:
            value = f'<b>{value}</b>'
        if icon == '✔︎':
            value += ' <span foreground="#a6e3a1">✔︎</span>'
        elif icon:
            value += ' ' + GLib.markup_escape_text(icon)
        label.set_markup(value)
        if changed:
            label.add_css_class('progress-changed')
        rule = Gtk.Separator()
        rule.add_css_class('header-rule' if header else 'row-rule')
        box.append(label)
        box.append(rule)
        grid.attach(box, col, row, 1, 1)
        return label


class ProgressWindow(Gtk.Application):
    def __init__(self, args):
        super().__init__(application_id='local.codex.Progress')
        self.args = args
        self.provider = getattr(args, 'provider', 'codex')
        self.runtime = getattr(args, 'terminal_runtime', None)
        self.viewer_lock = getattr(args, 'viewer_lock', None)
        if self.runtime or getattr(args, 'profile_lock', False):
            self.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        self.discovery_error = None
        self.sessions_dir = args.sessions.resolve()
        self.session_windows = {}
        self.sessions = {}
        self.checkout_runs = {}
        self.checkout_updates = SimpleQueue()
        self.monitor_started = time.time()
        self.rollouts = {}
        self.replays = set()
        self.log_errors = {}
        self.report_rejections = {}
        self.claude_session_logs = {}
        self.dismissed = {}
        self.goal_states = {}
        self.retry_after = {}
        self.errors = {}
        self.policy_changes = {}
        self.refresh_in_progress = False
        self.weekly_usage = None
        self.weekly_usage_in_progress = False
        self.started = False
        self.stopping = False
        self.timers = []

    def do_activate(self):
        if self.started:
            for window in self.session_windows.values():
                window.set_visible(True)
            return
        self.started = True
        logging.info('Viewer activated (%s)', self.provider)
        css = Gtk.CssProvider()
        css.load_from_data(TABLE_CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        quit_action = Gio.SimpleAction.new('quit', None)
        quit_action.connect('activate', lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action('app.quit', ['<Control>q'])

        if self.args.demo:
            from .demo import example

            window = SessionWindow(self, 'Demo project - Sample session')
            now = time.time()
            window.render(example(now), now, weekly_usage=(41, now))
            show_passively(window)
            return
        self.hold()  # Keep discovering sessions even when all table windows are closed.
        if self.runtime:
            self.timers.append(GLib.timeout_add_seconds(1, self.check_terminal_lifetime))
        if self.args.policies and self.args.policies.defaults is None and not self.args.read_only and not self.runtime:
            self.edit_policies(first_run=True)
        else:
            self.start_monitoring()

    def start_monitoring(self):
        self.refresh()
        if self.provider == 'codex':
            self.refresh_weekly_usage()
            self.timers.append(GLib.timeout_add_seconds(5 * 60, self.refresh_weekly_usage))
        self.timers.append(GLib.timeout_add_seconds(2, self.refresh))
        self.timers.append(GLib.timeout_add_seconds(1, self.tick))

    def refresh_weekly_usage(self):
        if self.weekly_usage_in_progress:
            return True
        self.weekly_usage_in_progress = True

        def fetch():
            try:
                remaining = read_weekly_remaining()
            except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                GLib.idle_add(self.finish_weekly_usage, False, None)
            else:
                GLib.idle_add(self.finish_weekly_usage, True, remaining)

        threading.Thread(target=fetch, daemon=True).start()
        return True

    def finish_weekly_usage(self, fetched, remaining):
        self.weekly_usage_in_progress = False
        if not self.stopping and fetched:
            self.weekly_usage = (remaining, time.time()) if remaining is not None else None
        return False

    def check_terminal_lifetime(self):
        import fcntl
        from .terminal import try_lock

        with (self.runtime / 'clients.lock').open('a') as clients:
            if not try_lock(clients, fcntl.LOCK_EX):
                return True
            self.stopping = True
            if self.viewer_lock is not None:
                os.close(self.viewer_lock)
            self.quit()
            return False

    def edit_policies(self, parent=None, session_id=None, first_run=False):
        policies = self.args.policies
        title = 'Choose your pause defaults' if session_id is None else 'Pause settings for this session'
        dialog = Gtk.Dialog(title=title, transient_for=parent, modal=True, application=self)
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        if session_id is not None:
            dialog.add_button('Use defaults', Gtk.ResponseType.REJECT)
        dialog.add_button('Save', Gtk.ResponseType.ACCEPT)
        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        values = policies.effective(session_id)
        selectors = {}
        for key, label, choices in (('question', 'When Codex needs your input', QUESTIONS),
                                    ('issue', 'When Codex confirms an issue', ISSUES)):
            content.append(Gtk.Label(label=label, xalign=0))
            selector = Gtk.DropDown.new_from_strings(list(choices.values()))
            selector.set_selected(list(choices).index(values[key]))
            content.append(selector)
            selectors[key] = selector
        error = Gtk.Label(xalign=0, wrap=True)
        content.append(error)

        def finish(_, response):
            if response in (Gtk.ResponseType.ACCEPT, Gtk.ResponseType.REJECT):
                selection = {key: list(choices)[selectors[key].get_selected()]
                             for key, choices in (('question', QUESTIONS), ('issue', ISSUES))}
                try:
                    policies.save(selection if response == Gtk.ResponseType.ACCEPT else None,
                                  session_id)
                except (OSError, ValueError) as exc:
                    error.set_text(f'Could not save settings. {exc}')
                    return
                rollout = self.rollouts.get(session_id)
                if (rollout and rollout.history.turn_id and not rollout.history.plan_mode
                        and not self.args.read_only):
                    self.policy_changes[session_id] = PolicyChange(
                        uuid.uuid4().hex, policies.effective(session_id))
            dialog.destroy()
            if first_run:
                self.start_monitoring()

        dialog.connect('response', finish)
        dialog.present()

    def attach_policy_menu(self, window, session_id):
        gesture = Gtk.GestureClick(button=3)
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        def open_menu(_, _presses, x, y):
            popover = Gtk.Popover()
            popover.set_parent(window.views)
            popover.connect('closed', lambda menu: menu.unparent())
            values = self.args.policies.effective(session_id)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            pending = session_id in self.policy_changes
            heading = 'Pause settings · Pending' if pending else 'Pause settings'
            box.append(Gtk.Label(label=heading))
            for label in (f'Questions · {QUESTIONS[values["question"]]}',
                          f'Issues · {ISSUES[values["issue"]]}'):
                box.append(Gtk.Label(label=label, xalign=0))
            session_button = Gtk.Button(label='Change for this session')
            defaults_button = Gtk.Button(label='Change personal defaults')
            for button, target in ((session_button, session_id), (defaults_button, None)):
                def edit(_button, target=target):
                    popover.popdown()
                    self.edit_policies(window, target)

                button.connect('clicked', edit)
                box.append(button)
            popover.set_child(box)
            point = Gdk.Rectangle()
            point.x, point.y, point.width, point.height = int(x), int(y), 1, 1
            popover.set_pointing_to(point)
            popover.popup()
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)

        gesture.connect('pressed', open_menu)
        window.views.add_controller(gesture)

    def do_shutdown(self):
        self.stopping = True
        for source in self.timers:
            GLib.source_remove(source)
        self.timers.clear()
        Gtk.Application.do_shutdown(self)

    def refresh(self):
        if self.provider == 'claude':
            from .claude_progress import ClaudeRollout, sessions

            current = {}
            for terminal in sessions(self.runtime, self.claude_session_logs):
                rollout = self.rollouts.get(terminal.id)
                if not rollout or rollout.session != terminal:
                    self.rollouts[terminal.id] = ClaudeRollout(terminal)
                directory = Path(terminal.cwd)
                current[terminal.id] = Session(terminal.id, f'{directory.name} - Session {terminal.id[:8]}',
                                               terminal.transcript, False, None, directory=directory)
            self.remember_sessions(current)
            return True
        if self.refresh_in_progress:
            return True
        self.refresh_in_progress = True

        def discover():
            try:
                threads, error = list_threads(), None
            except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
                threads, error = None, str(exc)
            GLib.idle_add(self.update_sessions, threads, error)

        threading.Thread(target=discover).start()
        return True

    def update_sessions(self, threads, error=None):
        self.refresh_in_progress = False
        if self.stopping:
            return False
        if threads is None:
            if error and self.discovery_error is None:
                logging.warning('Waiting for local Codex daemon: %s', error)
            self.discovery_error = error
            return False
        if self.discovery_error is not None:
            logging.info('Local Codex daemon connection recovered')
        self.discovery_error = None
        sessions = {}
        for thread in threads:
            session = Session.from_thread(thread, self.sessions_dir)
            if session is None:
                continue
            if session.id in self.rollouts and self.rollouts[session.id].path != session.log:
                self.rollouts.pop(session.id)
            if session.id not in self.rollouts:
                self.rollouts[session.id] = Rollout(session.log, self.args.check_after)
            sessions[session.id] = session
            if session.goal is not None or session.goal_status == 'none':
                self.rollouts[session.id].set_goal(session.goal)
        self.remember_sessions(sessions)
        return False

    def remember_sessions(self, sessions):
        for session_id in self.sessions.keys() - sessions.keys():
            sessions[session_id] = replace(self.sessions[session_id], active=False, goal_status=None,
                                           loaded=False)
        self.sessions = sessions
        self.tick()

    def dismiss(self, _window, session_id):
        history = self.rollouts[session_id].history
        self.dismissed[session_id] = history.report_view.job_started
        self.session_windows.pop(session_id, None)
        if not history.plan_mode:
            self.checkout_runs.pop(session_id, None)
        return False

    def read(self, session_id, *, allow_replay=True):
        rollout = self.rollouts[session_id]
        try:
            history = rollout.read(incremental_only=True) if isinstance(rollout, Rollout) else rollout.read()
        except OSError as exc:
            self.log_read_error(session_id, exc)
            return None
        self.log_errors.pop(session_id, None)
        if history is None and allow_replay and session_id not in self.replays:
            self.replays.add(session_id)
            snapshot = rollout.goal_snapshot

            def replay():
                fresh = Rollout(rollout.path, rollout.interval)
                fresh.set_goal(snapshot)
                try:
                    fresh.read()
                except OSError as exc:
                    GLib.idle_add(self.finish_replay, session_id, rollout, fresh, exc)
                else:
                    GLib.idle_add(self.finish_replay, session_id, rollout, fresh)

            threading.Thread(target=replay, daemon=True).start()
        return history

    def finish_replay(self, session_id, original, fresh, error=None):
        self.replays.discard(session_id)
        if (self.stopping or self.rollouts.get(session_id) is not original
                or original.goal_snapshot != fresh.goal_snapshot):
            return False
        if error is not None:
            self.log_read_error(session_id, error)
        else:
            self.rollouts[session_id] = fresh
            self.tick()
        return False

    def log_read_error(self, session_id, error):
        reason = error.strerror or type(error).__name__
        if self.log_errors.get(session_id) != reason:
            logging.warning('Session %s: unreadable log (%s)', session_id[:8], reason)
            self.log_errors[session_id] = reason

    def tick(self):
        while not self.checkout_updates.empty():
            self.checkout_captured(*self.checkout_updates.get_nowait())
        now = time.time()
        for session_id, session in list(self.sessions.items()):
            history = self.read(session_id, allow_replay=session.loaded)
            if session.loaded:
                if history is None:
                    continue
                history.clock.wait('daemon', session.waiting, now)
                if history.job_is_goal and session.goal_status not in {None, 'none'}:
                    history.clock.wait('goal', session.goal_status != 'active', now)
            elif history is None:
                history = self.rollouts[session_id].history
            report_view = history.report_view
            rejection = report_view.report_rejection
            if rejection and self.report_rejections.get(session_id) != rejection:
                self.report_rejections[session_id] = rejection
                logging.warning('Session %s: rejected checklist (%s)', session_id[:8], rejection[1])
            terminal_thread = (not self.runtime or self.provider == 'claude'
                               or history.originator == 'codex-tui'
                               or (history.originator is None and session.source == 'cli'))
            if history.job_is_goal and session.goal_status not in {None, 'active'}:
                history.goal_status = session.goal_status
            goal_status = session.goal_status or history.goal_status
            if session.loaded and history.job_is_goal and not history.plan_mode:
                identity = session.goal.identity if session.goal else history.goal_identity
                previous = self.goal_states.get(session_id)
                self.goal_states[session_id] = (identity, goal_status)
                if (identity is not None and goal_status == 'active'
                        and previous == (identity, 'paused')
                        and self.dismissed.get(session_id) == history.job_started):
                    self.dismissed.pop(session_id)
            active_goal = session.loaded and goal_status == 'active'
            result = history.result(session.goal_status)
            attention_needed = session.loaded and bool(history.attention_tasks())
            window = self.session_windows.get(session_id)
            result = result if result and (window or result[0] >= self.monitor_started) else None
            active = session.loaded and (session.active or history.turn_id or active_goal)
            if history.plan_mode:
                visible = (terminal_thread and session.loaded and report_view.tracked
                           and (active or window or report_view.last_report >= self.monitor_started))
            else:
                visible = terminal_thread and history.tracked and (
                    active or attention_needed or result and (session.loaded or not self.runtime))
            stats = self.checkout_stats(session, history, result) if (
                terminal_thread and session.loaded and not history.plan_mode) else None
            if not visible or self.dismissed.get(session_id) == report_view.job_started:
                window = self.session_windows.pop(session_id, None)
                if window:
                    window.destroy()
                if not session.loaded:
                    self.sessions.pop(session_id)
                    self.rollouts.pop(session_id)
                    self.dismissed.pop(session_id, None)
                    self.goal_states.pop(session_id, None)
                    self.checkout_runs.pop(session_id, None)
                    self.policy_changes.pop(session_id, None)
                    self.log_errors.pop(session_id, None)
                    self.report_rejections.pop(session_id, None)
                continue
            window = self.session_windows.get(session_id)
            if window is None:
                window = SessionWindow(self, session.title)
                window.connect('close-request', self.dismiss, session_id)
                if self.provider == 'codex':
                    self.attach_policy_menu(window, session_id)
                self.session_windows[session_id] = window
            else:
                window.set_title(session.title)
            new_window = not window.get_visible()
            self.render(session_id, history, now, result, stats)
            if new_window:
                show_passively(window)
        return True

    def checkout_stats(self, session, history, result):
        run = self.checkout_runs.get(session.id)
        if run and run.started != history.job_started:
            self.checkout_runs.pop(session.id)
            run = None
        if not run and session.directory and history.turn_id and history.job_started >= self.monitor_started:
            run = CheckoutRun(history.job_started)
            self.checkout_runs[session.id] = run
            self.capture_checkout(session, run)
        if run and result and result[1] and not run.finished:
            run.finished = True
            if run.before is not None and session.directory is not None:
                self.capture_checkout(session, run, final=True)
        return run.stats if run else None

    def capture_checkout(self, session, run, final=False):
        def capture():
            try:
                current = snapshot(session.directory)
                data = diff(run.before, current) if final else current
            except (OSError, SnapshotError, TimeoutExpired, ValueError):
                data = None
            self.checkout_updates.put((session.id, run, final, data))
        threading.Thread(target=capture, daemon=True).start()

    def checkout_captured(self, session_id, run, final, data):
        if not self.stopping and self.checkout_runs.get(session_id) is run:
            if final:
                run.stats = data
                run.before = None
            elif not run.finished:
                run.before = data

    def render(self, session_id, history, now, result, stats):
        if self.provider == 'codex' and not self.args.read_only and not history.plan_mode:
            if not self.deliver_policy(session_id, history, now) and not result:
                self.check_due(session_id, history, now)
        error = None if result or history.plan_mode else self.errors.get((session_id, history.turn_id))
        report_view = history.report_view
        if report_view is not history:
            report_view.model_label = history.display_model_label
        self.session_windows[session_id].render(
            report_view, now, error, result, stats, weekly_usage=self.weekly_usage)

    def deliver_policy(self, session_id, history, now):
        change = self.policy_changes.get(session_id)
        if change is None:
            return False
        if history.policy_ack == change.token or history.turn_id is None:
            self.policy_changes.pop(session_id, None)
            return False
        if change.sent_turn == history.turn_id or now < change.retry_at:
            return False
        if self.sessions[session_id].waiting:
            return True
        turn = history.turn_id
        change.sent_turn = turn
        message = (
            f'[Codex Progress policy change {change.token}] The user set question policy '
            f'{change.policies["question"]} and issue policy {change.policies["issue"]} for '
            'this session. Read the saved policy and apply the latest choice at the next safe '
            'point under the reporting rules. '
            'This message is a settings change only. Keep required answers and resume decisions '
            'pending. After applying, append a blank line and '
            f'Policy applied: {change.token} after your complete Task progress checklist.'
        )

        def send():
            try:
                steer_message(session_id, turn, message)
            except (OSError, ValueError, RuntimeError):
                GLib.idle_add(self.retry_policy, session_id, change)

        threading.Thread(target=send, daemon=True).start()
        return True

    def retry_policy(self, session_id, change):
        if self.policy_changes.get(session_id) is change:
            change.sent_turn = None
            change.retry_at = time.time() + 5
        return False

    def check_due(self, session_id, history, now):
        keys = history.due(now)
        key = (session_id, history.turn_id)
        if not keys or now < self.retry_after.get(key, 0):
            return
        check = uuid.uuid4().hex
        previously_stalled = [task for task in keys if history.stall_checks.get(task)]
        history.mark_requested(keys, check)
        self.errors.pop(key, None)

        def ask():
            try:
                steer(*key, check, keys, previously_stalled)
            except (OSError, ValueError, RuntimeError) as exc:
                GLib.idle_add(self.check_failed, key, history, check, str(exc))

        threading.Thread(target=ask).start()

    def check_failed(self, key, history, check, error):
        if check in history.pending.values():
            history.pending = {task: token for task, token in history.pending.items() if token != check}
            self.retry_after[key] = time.time() + self.args.check_after
            self.errors[key] = error
        return False
