"""Read-only snapshots for the checkout summary on the Done screen."""
import os
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

LIMIT = 32 * 1024 * 1024


class SnapshotError(RuntimeError):
    pass


@dataclass(frozen=True)
class File:
    mode: bytes
    data: bytes


@dataclass(frozen=True)
class Snapshot:
    root: Path
    head: str
    changed: dict


@dataclass(frozen=True)
class DiffStats:
    files: int
    added: int
    removed: int

    def text(self):
        if not self.files:
            return 'No file changes'
        label = 'file' if self.files == 1 else 'files'
        return f'{self.files} {label} · +{self.added} −{self.removed}'


def git(cwd, *args, allowed=(0,)):
    env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0', 'GIT_LITERAL_PATHSPECS': '1',
           'GIT_NO_LAZY_FETCH': '1'}
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
                'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_PREFIX'):
        env.pop(key, None)
    command = ['git', '-c', 'core.fsmonitor=false', '-C', str(cwd), *args]
    result = subprocess.run(command, env=env, capture_output=True, timeout=8,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode not in allowed:
        raise SnapshotError(f'Git {args[0]} failed')
    return result.stdout


def snapshot(directory):
    root = Path(os.fsdecode(git(directory, 'rev-parse', '--show-toplevel').rstrip(b'\r\n'))).resolve()
    head = git(root, 'rev-parse', '--verify', 'HEAD').strip().decode('ascii')
    status_args = ('status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames',
                   '--ignore-submodules=dirty')
    status = git(root, *status_args)
    filemode = git(root, 'config', '--bool', 'core.filemode', allowed=(0, 1)).strip() != b'false'
    changed = {}
    budget = LIMIT
    for row in status.split(b'\0'):
        if not row:
            continue
        name = os.fsdecode(row[3:])
        path = root / name
        if not path.parent.resolve().is_relative_to(root):
            raise SnapshotError('Checkout path points outside the repository')
        try:
            info = path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            changed[name] = None
            continue
        if stat.S_ISLNK(info.st_mode):
            file = File(b'120000', os.fsencode(os.readlink(path)))
        elif stat.S_ISREG(info.st_mode):
            if info.st_size > budget:
                raise SnapshotError('Changes exceed the snapshot size limit')
            with path.open('rb') as stream:
                data = stream.read(budget + 1)
            mode = b'100755' if info.st_mode & stat.S_IXUSR else b'100644'
            if not filemode:
                index = git(root, 'ls-files', '--stage', '-z', '--', name)
                mode = index.partition(b' ')[0] if index else b'100644'
            file = File(mode, data)
        elif stat.S_ISDIR(info.st_mode) and (path / '.git').exists():
            file = File(b'160000', git(path, 'rev-parse', '--verify', 'HEAD').strip())
        elif stat.S_ISDIR(info.st_mode):
            # Git reports the old file as deleted and lists the new children separately.
            changed[name] = None
            continue
        else:
            raise SnapshotError('Unsupported file in checkout snapshot')
        budget -= len(file.data)
        if budget < 0:
            raise SnapshotError('Changes exceed the snapshot size limit')
        changed[name] = file
    if status != git(root, *status_args) or head != git(root, 'rev-parse', '--verify', 'HEAD').strip().decode('ascii'):
        raise SnapshotError('Checkout changed while it was being read')
    return Snapshot(root, head, changed)


def entry(tree, name):
    if name in tree.changed:
        return tree.changed[name]
    row = git(tree.root, 'ls-tree', '-z', tree.head, '--', name)
    if not row:
        return None
    mode, kind, oid = row.partition(b'\t')[0].split()
    if kind == b'tree':
        return None
    if kind == b'commit':
        return File(mode, oid)
    if kind != b'blob' or int(git(tree.root, 'cat-file', '-s', oid.decode('ascii'))) > LIMIT:
        raise SnapshotError('Committed file exceeds the snapshot size limit')
    return File(mode, git(tree.root, 'cat-file', 'blob', oid.decode('ascii')))


def diff(before, after):
    if before.root != after.root:
        raise SnapshotError('The working directory changed')
    names = before.changed.keys() | after.changed.keys()
    if before.head != after.head:
        paths = git(before.root, 'diff', '--name-only', '-z', '--no-renames',
                    '--no-ext-diff', '--no-textconv', before.head, after.head, '--')
        names.update(os.fsdecode(name) for name in paths.split(b'\0') if name)

    files = added = removed = 0
    with tempfile.TemporaryDirectory(prefix='codex-progress-diff-') as tmp:
        directory = Path(tmp)
        left, right = directory / 'before', directory / 'after'
        for name in names:
            old, new = entry(before, name), entry(after, name)
            if old == new:
                continue
            files += 1
            if any(file and file.mode == b'160000' for file in (old, new)):
                continue
            left.write_bytes(old.data if old else b'')
            right.write_bytes(new.data if new else b'')
            output = git(directory, 'diff', '--no-index', '--numstat', '-z', '--no-renames',
                         '--no-ext-diff', '--no-textconv', '--', left.name, right.name, allowed=(0, 1))
            if output:
                plus, minus, _ = output.split(b'\t', 2)
                if plus != b'-':
                    added += int(plus)
                    removed += int(minus)
    return DiffStats(files, added, removed)
