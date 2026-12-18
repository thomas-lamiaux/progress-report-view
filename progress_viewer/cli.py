"""Desktop launcher and installation diagnostic for Codex Progress."""
import argparse
import json
import logging
import os
import shutil
import sys
from importlib import import_module
from logging.handlers import RotatingFileHandler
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
    from .progress import GoalSnapshot, Rollout
    from .steering import list_threads

    if sys.platform.startswith('linux') and os.environ.get('XDG_RUNTIME_DIR'):
        import fcntl
        from .terminal import runtime_directory, try_lock

        runtime = runtime_directory('codex')
        try:
            with (runtime / 'viewer.lock').open('r') as lock:
                running = not try_lock(lock, fcntl.LOCK_EX)
        except FileNotFoundError:
            running = False
        except OSError as exc:
            print(f'Viewer lock: {exc.strerror}')
            running = None
        if running is not None:
            print(f'Viewer lock: {"held" if running else "free"}')
        print(f'Viewer log: {runtime / "viewer.log"}')

    try:
        loaded = list_threads()
    except (OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        print(f'Error: local Codex connection failed ({exc}). Start Codex normally and check '
              'codex app-server daemon version from the same environment.', file=sys.stderr)
        return 1
    print(f'Local Codex daemon reachable ({len(loaded)} loaded sessions).')
    cwd = Path.cwd()
    sessions = sessions.resolve()
    project_threads = [thread for thread in loaded
                       if isinstance(thread.get('source'), str)
                       and not thread['source'].lower().startswith('subagent')
                       and not thread.get('parentThreadId') and thread.get('cwd')
                       and cwd.is_relative_to(Path(thread['cwd']).resolve())]
    if not project_threads:
        print('No loaded sessions for this directory.')
    for thread in project_threads:
        path = Path(thread['path']).resolve() if thread.get('path') else None
        if path is None or not path.is_relative_to(sessions):
            reason = 'no session log under the configured directory'
        else:
            rollout = Rollout(path)
            rollout.set_goal(GoalSnapshot.from_metadata(thread.get('progressGoal')))
            try:
                history = rollout.read()
            except OSError as exc:
                reason = f'unreadable log ({exc.strerror})'
            else:
                reason = session_report_status(history)
                if history.originator not in (None, 'codex-tui'):
                    reason += ', origin excluded by automatic terminal viewer'
        status = thread.get('status', {}).get('type', 'unknown')
        goal = thread.get('progressGoalStatus') or 'unknown'
        print(f'Session {thread["id"][:8]} ({status}, goal {goal}): {reason}')
    return 0


def session_report_status(history):
    prefix = 'Plan Mode, ' if history.plan_mode else ''
    history = history.report_view
    if history.report_rejection:
        return f'{prefix}latest checklist rejected ({history.report_rejection[1]})'
    if not history.tracked:
        return f'{prefix}no valid checklist for the current job'
    return f'{prefix}valid checklist ({len(history.tasks)} rows)'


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

    runtime = args.terminal_runtime
    if sys.platform.startswith('linux'):
        os.environ.setdefault('GDK_BACKEND', 'x11,wayland')
        if not args.demo and runtime is None and os.environ.get('XDG_RUNTIME_DIR'):
            from .terminal import runtime_directory

            runtime = runtime_directory(args.provider)
    if runtime is not None:
        try:
            runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
            with (runtime / 'viewer.lock').open('a') as lock:
                if args.terminal_runtime is None:
                    import fcntl
                    from .terminal import try_lock

                    if not try_lock(lock, fcntl.LOCK_EX):
                        parser.exit(0, f'Viewer already running for this profile. Log: {runtime / "viewer.log"}\n')
                    args.profile_lock = True
                handler = RotatingFileHandler(runtime / 'viewer.log', maxBytes=256 * 1024,
                                              backupCount=1, encoding='utf-8')
                logging.basicConfig(level=logging.INFO, handlers=[handler],
                                    format='%(asctime)s %(levelname)s %(message)s')
                logging.info('Starting %s viewer (PID %s)', args.provider, os.getpid())
                try:
                    return run_window(args, parser)
                finally:
                    logging.info('Viewer exited')
                    handler.close()
        except OSError as exc:
            parser.exit(1, f'Error preparing viewer runtime: {exc}\n')
    return run_window(args, parser)


def run_window(args, parser):
    try:
        load_dependencies(live=not args.demo and args.provider == 'codex')
        from .window import ProgressWindow
    except (ImportError, ValueError) as exc:
        logging.error('Unable to load desktop dependencies: %s', exc)
        parser.exit(1, f'Error: {exc}. See the platform setup in INSTALL.md.\n')
    app = ProgressWindow(args)
    if args.demo:
        app.set_application_id('local.codex.Progress.Demo')
    return app.run([])


if __name__ == '__main__':
    sys.exit(main())
