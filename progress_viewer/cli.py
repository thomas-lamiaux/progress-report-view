"""Desktop launcher and installation diagnostic for Codex Progress."""
import argparse
import json
import os
import shutil
import sys
from importlib import import_module
from pathlib import Path


def load_dependencies(live):
    import gi

    gi.require_version('Gtk', '4.0')
    gtk = import_module('gi.repository.Gtk')
    if live:
        if sys.platform == 'win32':
            import_module('wsproto')
        else:
            gi.require_version('Soup', '3.0')
            import_module('gi.repository.Soup')
    return gtk


def doctor(sessions):
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    print(f'Python: {sys.version.split()[0]} ({sys.executable})')
    print(f'Codex home: {home}')
    print(f'Session logs: {sessions}')
    try:
        gtk = load_dependencies(live=True)
        print(f'GTK: {gtk.get_major_version()}.{gtk.get_minor_version()}')
    except (ImportError, ValueError) as exc:
        print(f'Error: missing Python or GTK dependency ({exc}). See platform setup in INSTALL.md.',
              file=sys.stderr)
        return 1

    codex = shutil.which('codex.exe' if sys.platform == 'win32' else 'codex')
    if not codex:
        print('Error: Codex CLI is missing from PATH. See INSTALL.md.', file=sys.stderr)
        return 1
    print(f'Codex CLI: {codex}')
    from .steering import AppServer

    try:
        with AppServer() as client:
            loaded = client.request('thread/loaded/list', {})['data']
    except (OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        print(f'Error: local Codex connection failed ({exc}). Start Codex normally and check '
              'codex app-server daemon version from the same environment.', file=sys.stderr)
        return 1
    print(f'Local Codex daemon reachable ({len(loaded)} loaded sessions).')
    return 0


def main():
    parser = argparse.ArgumentParser(description='Watch local Codex task progress.')
    parser.add_argument('--sessions', type=Path,
                        default=Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'sessions')
    parser.add_argument('--check-after', type=int, default=900, metavar='SECONDS',
                        help='Time without a milestone before check-in (default: 900)')
    parser.add_argument('--read-only', action='store_true', help='Disable messages to Codex')
    parser.add_argument('--provider', choices=('codex', 'claude'), default='codex',
                        help=argparse.SUPPRESS)
    parser.add_argument('--terminal-runtime', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--viewer-lock', type=int, help=argparse.SUPPRESS)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--demo', action='store_true', help='Open a sample without connecting to Codex')
    modes.add_argument('--doctor', action='store_true', help='Check dependencies and daemon without opening a window')
    modes.add_argument('--policy', action='store_true', help='Print this Codex session’s pause settings as JSON')
    args = parser.parse_args()
    if not args.terminal_runtime and (args.provider == 'claude' or args.viewer_lock is not None):
        parser.error('terminal viewer arguments require a terminal runtime directory')
    if args.policy and args.provider == 'claude':
        parser.error('--policy applies to Codex sessions only')
    if args.check_after < 1:
        parser.error('--check-after must be positive')
    if args.doctor:
        return doctor(args.sessions)
    from .policy import Policies

    if args.demo or args.provider == 'claude':
        args.policies = None
    else:
        try:
            args.policies = Policies()
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            parser.exit(1, f'Error reading pause settings: {exc}\n')
    if args.policy:
        print(json.dumps(args.policies.effective(os.environ.get('CODEX_THREAD_ID'))))
        return 0

    if sys.platform.startswith('linux'):
        os.environ.setdefault('GDK_BACKEND', 'x11,wayland')
    try:
        load_dependencies(live=not args.demo and args.provider == 'codex')
        from .window import ProgressWindow
    except (ImportError, ValueError) as exc:
        parser.exit(1, f'Error: {exc}. See the platform setup in INSTALL.md.\n')
    app = ProgressWindow(args)
    if args.demo:
        app.set_application_id('local.codex.Progress.Demo')
    return app.run([])


if __name__ == '__main__':
    sys.exit(main())
