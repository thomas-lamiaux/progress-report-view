"""Discover and steer sessions on the local Codex daemon."""
import json
import os
import sys
import time
from collections import deque
from pathlib import Path


class RPCClient:
    def __init__(self, name):
        self.name = name
        self.messages = deque()
        self.error = None
        self.request_id = 0

    def initialize(self):
        self.request('initialize', {'clientInfo': {'name': self.name, 'version': '1.0'},
                                    'capabilities': {}})
        self.send({'method': 'initialized'})

    def request(self, method, params):
        self.request_id += 1
        request_id = self.request_id
        self.send({'id': request_id, 'method': method, 'params': params})
        self.wait_for(lambda: any(message.get('id') == request_id
                                  and ('result' in message or 'error' in message)
                                  for message in self.messages))
        reply = next(message for message in self.messages
                     if message.get('id') == request_id
                     and ('result' in message or 'error' in message))
        self.messages.remove(reply)
        if 'error' in reply:
            raise RuntimeError(reply['error'].get('message', 'Codex rejected the request'))
        return reply['result']


class UnixAppServer(RPCClient):
    def __init__(self, name):
        super().__init__(name)
        import gi

        gi.require_version('Soup', '3.0')
        from gi.repository import Gio, GLib, Soup
        self.Gio, self.GLib, self.Soup = Gio, GLib, Soup
        self.context = GLib.MainContext.new()
        self.connection = None
        self.connecting = False
        self.handlers = []
        self.session = None
        self.cancellable = None

    def __enter__(self):
        self.context.push_thread_default()
        try:
            home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
            address = self.Gio.UnixSocketAddress.new(str(home / 'app-server-control/app-server-control.sock'))
            self.session = self.Soup.Session(remote_connectable=address, timeout=8)
            self.cancellable = self.Gio.Cancellable()
            self.session.websocket_connect_async(
                self.Soup.Message.new('GET', 'http://localhost/'), None, None,
                self.GLib.PRIORITY_DEFAULT, self.cancellable, self.connected)
            self.connecting = True
            self.wait_for(lambda: self.connection is not None)
            self.initialize()
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        try:
            if self.connecting:
                self.cancellable.cancel()
                # Dispatch the cancelled handshake before leaving its private context.
                while self.connecting:
                    self.context.iteration(True)
            if self.connection is not None:
                for handler in self.handlers:
                    self.connection.disconnect(handler)
                if self.connection.get_state() == self.Soup.WebsocketState.OPEN:
                    self.connection.close(1000, None)
        finally:
            try:
                if self.cancellable is not None:
                    self.cancellable.cancel()
                if self.session is not None:
                    self.session.abort()
            finally:
                self.context.pop_thread_default()
                self.handlers.clear()
                self.connection = None
                self.cancellable = None
                self.session = None

    def connected(self, session, result):
        self.connecting = False
        try:
            self.connection = session.websocket_connect_finish(result)
            self.handlers.append(self.connection.connect('message', self.received))
            self.handlers.append(self.connection.connect('closed', self.closed))
        except self.GLib.Error as error:
            self.error = str(error)

    def received(self, _websocket, _kind, data):
        try:
            message = json.loads(data.get_data())
            if isinstance(message, dict):
                self.messages.append(message)
        except (ValueError, UnicodeError):
            pass

    def closed(self, _websocket):
        self.error = 'The local Codex daemon closed the connection'

    def wait_for(self, condition, timeout=8):
        timed_out = False

        def expire(*_):
            nonlocal timed_out
            timed_out = True
            return self.GLib.SOURCE_REMOVE

        timer = self.GLib.timeout_source_new(int(timeout * 1000))
        timer.set_callback(expire)
        timer.attach(self.context)
        try:
            while not condition():
                if self.error:
                    raise RuntimeError(self.error)
                if timed_out:
                    raise TimeoutError('The local Codex daemon did not respond')
                self.context.iteration(True)
        finally:
            timer.destroy()

    def send(self, message):
        self.connection.send_text(json.dumps(message))


class ProxyAppServer(RPCClient):
    def __init__(self, name='codex-progress', command=None):
        super().__init__(name)
        self.command = command

    def __enter__(self):
        from .proxy import ProxyTransport

        self.transport = ProxyTransport(self.command)
        try:
            self.initialize()
            return self
        except BaseException:
            self.transport.close()
            raise

    def __exit__(self, *_):
        self.transport.close()

    def send(self, message):
        self.transport.send(json.dumps(message))

    def wait_for(self, condition, timeout=8):
        deadline = time.monotonic() + timeout
        while not condition():
            try:
                text = self.transport.receive(deadline)
            except (OSError, RuntimeError) as exc:
                self.error = str(exc)
                raise
            try:
                message = json.loads(text)
            except ValueError:
                continue
            if isinstance(message, dict):
                self.messages.append(message)


def AppServer(name='codex-progress'):
    backend = ProxyAppServer if sys.platform == 'win32' else UnixAppServer
    return backend(name)


def weekly_remaining(response):
    if not isinstance(response, dict):
        raise ValueError('Invalid account rate limits response')
    limits = response.get('rateLimits')
    if not isinstance(limits, dict):
        return None
    for name in ('primary', 'secondary'):
        window = limits.get(name)
        if isinstance(window, dict) and window.get('windowDurationMins') == 7 * 24 * 60:
            used = window.get('usedPercent')
            if type(used) is int:
                return max(0, min(100, 100 - used))
    return None


def read_weekly_remaining():
    with AppServer() as client:
        response = client.request('account/rateLimits/read', {})
    return weekly_remaining(response)


def steer_message(thread_id, turn_id, message):
    with AppServer() as client:
        client.request('turn/steer', {'threadId': thread_id, 'expectedTurnId': turn_id,
                                      'input': [{'type': 'text', 'text': message}]})


def steer(thread_id, turn_id, check, tasks, previously_stalled=()):
    task_ids = ', '.join(tasks)
    message = (
        f'[Codex Progress check-in {check}: {task_ids}] '
        'At your next available step, assess those tasks. For delegated work, check the latest '
        'subagent evidence. Report Normal if work is progressing, Trouble if stalled with a '
        'reasonable in-scope path, Issue for a real blocker, or Needs input if I must decide. '
        'Count progress only after at least five accumulated percentage points backed by evidence '
        'or confirmed completion. Publish the full Task progress checklist with '
        f'a line Check-in: {check} directly below its heading. Explain the concrete situation '
        'in Current work. Apply the configured question and issue policies from AGENTS.md. '
        'Resolve routine choices within scope yourself. Use Needs input for a decision you '
        'are asking me to make even if there is also a blocker. Mark paused tasks Blocked '
        'and their subagents Waiting.'
    )
    if previously_stalled:
        message += (
            f" The last assessment for {', '.join(previously_stalled)} confirmed a stall. "
            'If still stalled, report Issue and apply the configured issue policy.'
        )
    steer_message(thread_id, turn_id, message)


def list_threads():
    """Read metadata for loaded threads without resuming or subscribing to them."""
    with AppServer() as client:
        threads = client.request('thread/loaded/list', {})['data']
        results = []
        for thread_id in threads:
            try:
                result = client.request('thread/read', {'threadId': thread_id, 'includeTurns': False})
            except RuntimeError:
                if client.error:
                    raise
                continue
            thread = result['thread']
            source = thread.get('source')
            if (thread.get('path') and not thread.get('parentThreadId')
                    and isinstance(source, str) and not source.lower().startswith('subagent')
                    and thread.get('status', {}).get('type') in {'active', 'idle'}):
                try:
                    goal = client.request('thread/goal/get', {'threadId': thread_id})['goal']
                    thread['progressGoalStatus'] = goal.get('status') if goal else 'none'
                    thread['progressGoal'] = goal
                except RuntimeError:
                    if client.error:
                        raise
            results.append(thread)
        return results
