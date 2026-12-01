"""WebSocket transport through the native Codex daemon's stdio proxy."""
import os
import queue
import shutil
import subprocess
import threading
import time

from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, CloseConnection, Ping, RejectConnection, Request, TextMessage
from wsproto.utilities import LocalProtocolError, RemoteProtocolError


class ProxyTransport:
    def __init__(self, command=None):
        if command is None:
            codex = shutil.which('codex.exe') or shutil.which('codex')
            if not codex:
                raise RuntimeError('Codex CLI is missing from PATH')
            command = [codex, 'app-server', 'proxy']
        self.protocol = WSConnection(ConnectionType.CLIENT)
        self.received = queue.Queue()
        self.events = iter(())
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, bufsize=0,
                                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.reader = threading.Thread(target=self.read_pipe, daemon=True)
        self.reader.start()
        try:
            self.send_event(Request(host='localhost', target='/'))
            if not isinstance(self.next_event(time.monotonic() + 8), AcceptConnection):
                raise RuntimeError('Codex did not accept the WebSocket upgrade')
        except BaseException:
            self.close()
            raise

    def read_pipe(self):
        try:
            while chunk := os.read(self.process.stdout.fileno(), 65536):
                self.received.put(chunk)
        except OSError:
            pass
        finally:
            self.received.put(None)

    def next_event(self, deadline):
        while True:
            event = next(self.events, None)
            if isinstance(event, RejectConnection):
                raise RuntimeError(f'Codex rejected the WebSocket upgrade ({event.status_code})')
            if isinstance(event, CloseConnection):
                raise RuntimeError('The Codex proxy closed the connection')
            if event is not None:
                return event
            try:
                chunk = self.received.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty as exc:
                raise TimeoutError('The Codex proxy did not respond') from exc
            if chunk is None:
                raise RuntimeError('Cannot reach the Codex daemon through its local proxy')
            try:
                self.protocol.receive_data(chunk)
                self.events = self.protocol.events()
            except (LocalProtocolError, RemoteProtocolError) as exc:
                raise RuntimeError('Invalid WebSocket data from the Codex proxy') from exc

    def send_event(self, event):
        try:
            pending = memoryview(self.protocol.send(event))
            while pending:
                written = self.process.stdin.write(pending)
                if not written:
                    raise RuntimeError('The Codex proxy stopped accepting input')
                pending = pending[written:]
        except LocalProtocolError as exc:
            raise RuntimeError('Cannot write to the Codex proxy WebSocket') from exc

    def send(self, text):
        self.send_event(TextMessage(data=text))

    def receive(self, deadline):
        chunks = []
        while time.monotonic() < deadline:
            event = self.next_event(deadline)
            if isinstance(event, Ping):
                self.send_event(event.response())
            elif isinstance(event, TextMessage):
                chunks.append(event.data)
                if event.message_finished:
                    return ''.join(chunks)
        raise TimeoutError('The Codex proxy did not send a complete response')

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join(timeout=1)
        self.process.stdout.close()
