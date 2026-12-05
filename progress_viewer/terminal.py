"""Start a desktop viewer alongside a local interactive terminal client."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import uuid

if os.name == 'posix':
    import fcntl

PROJECT = Path(__file__).resolve().parents[1]
PROFILE = {'codex': ('CODEX_HOME', '.codex'), 'claude': ('CLAUDE_CONFIG_DIR', '.claude')}
VALUE_OPTIONS = {
    '-c', '--config', '-C', '--cd', '-m', '--model', '-i', '--image', '-p', '--profile',
    '-s', '--sandbox', '-a', '--ask-for-approval', '--enable', '--disable',
    '--local-provider', '--permissions-profile',
}
CODEX_COMMANDS = set('exec e review login logout mcp plugin app-server remote-control completion '
                     'update doctor sandbox debug apply a queue archive delete migrate-rollouts '
                     'migrate-nfs-db unarchive cloud exec-server features help'.split())
CLAUDE_COMMANDS = set('auth doctor update upgrade install setup-token mcp plugin agents auto-mode '
                      'remote-control rc cowork help config'.split())


def interactive(provider, args):
    skip = {'--help', '-h', '--version', '-V', '--remote', '--cloud', '--teleport',
            '--remote-control', '--rc', '--safe-mode'}
    if provider == 'claude':
        skip.update({'-p', '--print'})
    options = args[:args.index('--')] if '--' in args else args
    if any(arg.split('=', 1)[0] in skip or (provider == 'claude' and arg.startswith('-p')
                                           and not arg.startswith('--')) for arg in options):
        return False
    if provider == 'claude':
        return not args or args[0] not in CLAUDE_COMMANDS
    arguments = iter(args)
    for arg in arguments:
        if arg == '--':
            return True
        if arg in VALUE_OPTIONS:
            next(arguments, None)
        elif not arg.startswith('-'):
            return arg not in CODEX_COMMANDS
    return True


def runtime_directory(provider):
    variable, default = PROFILE[provider]
    profile = Path(os.environ.get(variable) or Path.home() / default).resolve()
    key = hashlib.sha256(os.fsencode(profile)).hexdigest()[:16]
    return Path(os.environ['XDG_RUNTIME_DIR']) / 'agent-progress' / f'{provider}-{key}'


def try_lock(file, operation):
    try:
        fcntl.flock(file, operation | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def ensure_viewer(provider, directory):
    with (directory / 'viewer.lock').open('a') as lock:
        if not try_lock(lock, fcntl.LOCK_EX):
            return
        with (directory / 'viewer.log').open('w') as output:
            subprocess.Popen(
                [sys.executable, str(PROJECT / 'codex-progress'), '--provider', provider,
                 '--terminal-runtime', str(directory), '--viewer-lock', str(lock.fileno())],
                stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                start_new_session=True, pass_fds=(lock.fileno(),),
            )


def options_for_claude(args, events):
    args = args.copy()
    settings = {}
    # Apply the hooks to this process only and preserve explicitly supplied settings.
    for index, argument in enumerate(args):
        if argument == '--':
            break
        if argument == '--settings' or argument.startswith('--settings='):
            inline = '=' in argument
            value = argument.split('=', 1)[1] if inline else args[index + 1]
            settings = json.loads(value if value.lstrip().startswith('{') else
                                  Path(value).expanduser().read_text(encoding='utf-8'))
            del args[index:index + (1 if inline else 2)]
            break
    command = shlex.join((sys.executable, str(PROJECT / 'claude_progress.py'), str(events)))
    for event in ('SessionStart', 'SessionEnd', 'UserPromptSubmit', 'Stop', 'StopFailure',
                  'PostToolUse'):
        rule = {'hooks': [{'type': 'command', 'command': command, 'timeout': 2}]}
        if event == 'PostToolUse':
            rule['matcher'] = 'EnterPlanMode|ExitPlanMode'
        settings.setdefault('hooks', {}).setdefault(event, []).append(rule)
    return ['--settings', json.dumps(settings), *args]


def launch(provider, binary, args):
    if (os.name != 'posix' or not sys.stdin.isatty() or not interactive(provider, args)
            or not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))
            or not os.environ.get('XDG_RUNTIME_DIR')):
        os.execv(binary, [binary, *args])
    try:
        directory = runtime_directory(provider)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        client = (directory / 'clients.lock').open('a')
        fcntl.flock(client, fcntl.LOCK_SH)
    except OSError:
        os.execv(binary, [binary, *args])
    with client:
        lease = None
        try:
            if provider == 'claude':
                events = directory / f'{uuid.uuid4().hex}.jsonl'
                args = options_for_claude(args, events)
                lease = events.with_suffix('.lock').open('a')
                fcntl.flock(lease, fcntl.LOCK_EX)
            ensure_viewer(provider, directory)
        except (OSError, ValueError, AttributeError, IndexError, TypeError) as exc:
            print(f'Progress viewer setup: {exc}', file=sys.stderr)
        try:
            with subprocess.Popen([binary, *args]) as terminal:
                while True:
                    try:
                        status = terminal.wait()
                        return status if status >= 0 else 128 - status
                    except KeyboardInterrupt:
                        # The foreground terminal client receives the same interrupt.
                        continue
        finally:
            if lease is not None:
                events.unlink(missing_ok=True)
                events.with_suffix('.lock').unlink(missing_ok=True)
                lease.close()


def main():
    return launch(sys.argv[1], sys.argv[2], sys.argv[3:])
