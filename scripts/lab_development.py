#!/usr/bin/env python3
"""Run checks from an isolated snapshot of a local KubeLLM worktree on the lab."""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
import tempfile
import uuid

from lab_ops_native import HOST, SSH_KEY

ROOT = Path(__file__).resolve().parents[1]
JOB_RE = re.compile(r"^[0-9a-f]{32}$")

# User state and credentials are not part of a source snapshot, even if accidentally tracked.
DENY_PARTS = {'.git', '.local', '.venv', 'venv', 'node_modules', '__pycache__',
              '.pytest_cache', '.mypy_cache', '.ruff_cache'}
DENY_NAMES = {'.env', '.mcp.json', '.npmrc', '.pypirc', 'credentials', 'credentials.json', 'kubeconfig', 'id_rsa', 'id_ed25519', 'password.txt', 'config.json'}
DENY_SUFFIXES = {'.pem', '.key', '.p12', '.pfx', '.db', '.sqlite', '.sqlite3', '.log', '.token'}
SOURCE_SUFFIXES = {'.py', '.md', '.json', '.yaml', '.yml', '.toml', '.sh', '.txt',
                   '.tsx', '.ts', '.css', '.js', '.mjs', '.html', '.xml', '.ini',
                   '.cfg', '.lock', '.sql', '.csv'}
SOURCE_NAMES = {'.gitignore', '.gitattributes', 'Makefile', 'Dockerfile', 'LICENSE', 'NOTICE'}


def blocked(name: str) -> bool:
    p = PurePosixPath(name)
    return bool(set(p.parts) & DENY_PARTS or p.name.lower() in DENY_NAMES or
                p.name.lower().startswith('.env.') or '.log.' in p.name.lower() or p.suffix.lower() in DENY_SUFFIXES)


def sha256_stream(stream):
    """Hash an open binary stream without requiring Python 3.11."""
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(chunk)
    return digest.hexdigest()


def ssh_base():
    if not SSH_KEY.is_file():
        raise RuntimeError('The configured lab SSH identity is unavailable.')
    return ['ssh', '-T', '-i', str(SSH_KEY), '-o', 'IdentitiesOnly=yes', '-o',
            'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=30',
            '-o', 'ServerAliveCountMax=3', '-o', 'ControlMaster=auto', '-o',
            'ControlPersist=600', '-o', 'ControlPath=' + str(Path.home() / '.ssh' / 'kubellm-%C'), HOST]


def globalprotect_connected():
    """Recognize only a connected service explicitly named GlobalProtect."""
    try:
        p = subprocess.run(['scutil', '--nc', 'list'], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0 and any(
        '(Connected)' in line and re.search(r'globalprotect|palo alto', line, re.I)
        for line in p.stdout.splitlines()
    )


def ready():
    p = subprocess.run(ssh_base() + ['true'], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
    if p.returncode:
        raise RuntimeError('Lab SSH is unavailable. Connect GlobalProtect, complete any sign-in, '
                           'and check lab availability before retrying. No job was started.\n' +
                           p.stderr.decode(errors='replace').strip())


def git(*args: str) -> bytes:
    return subprocess.check_output(['git', '-C', str(ROOT), *args])


def audit_commit_range(head, base, allow_sanitized_data=False):
    """Reject unsafe paths and inspect every commit and blob included in the bundle."""
    if head == base:
        return
    # Traversal across merges can list base-reachable blobs again even with a
    # ^base exclusion. Subtract the complete base object set explicitly. A blob
    # already reachable from base is already present in the required lab object
    # database, whether Git redundantly packs it or omits it from the bundle.
    objects = git('rev-list', '--objects', head, '^' + base).splitlines()
    base_objects = git('rev-list', '--objects', base).splitlines()
    base_ids = {row.split(b' ', 1)[0].decode('ascii') for row in base_objects}
    object_ids = {row.split(b' ', 1)[0].decode('ascii') for row in objects} - base_ids
    ids = b''.join(oid.encode('ascii') + b'\n' for oid in sorted(object_ids))
    base_entries = {}
    for entry in filter(None, git('ls-tree', '-r', '-z', base).split(b'\0')):
        metadata, name = entry.split(b'\t', 1)
        base_entries[name] = metadata
    for commit in git('rev-list', head, '^' + base).decode().splitlines():
        changed = git('diff-tree', '--no-commit-id', '--name-only', '-r', '-m', '--root',
                      '--no-renames', '-z', commit).decode().split('\0')
        for name in filter(None, changed):
            entry = git('ls-tree', '-z', commit, '--', name)
            if not entry:
                continue  # Deletions introduce no object into the transfer.
            metadata, _ = entry.split(b'\t', 1)
            mode, object_type, oid = metadata.decode('ascii').split()
            if oid not in object_ids:
                if base_entries.get(name.encode()) == metadata:
                    continue  # The base already contains this identical path and object.
            path = PurePosixPath(name)
            if ((name.startswith('data/') and (not allow_sanitized_data or path.suffix.lower() not in {'.json', '.md', '.csv'}))
                    or blocked(name) or (path.suffix.lower() not in SOURCE_SUFFIXES and path.name not in SOURCE_NAMES)):
                raise RuntimeError(f'Committed transfer contains a disallowed changed path: {name}')
            if mode not in ('100644', '100755') or object_type != 'blob':
                raise RuntimeError(f'Committed transfer contains a symbolic link or unsupported file: {name}')
    process = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch-check=%(objectname) %(objecttype) %(objectsize)'],
                             input=ids, stdout=subprocess.PIPE, check=True)
    secret_pattern = re.compile(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9_-]{30,}')
    for line in process.stdout.splitlines():
        oid, kind, size = line.decode().split()
        if kind not in ('blob', 'commit'):
            continue
        if int(size) > 5 * 1024 * 1024:
            raise RuntimeError('Committed transfer contains an oversized Git object.')
        content = git('cat-file', kind, oid)
        if (kind == 'blob' and b'\0' in content) or secret_pattern.search(content):
            raise RuntimeError('Committed transfer contains binary or possible credential material.')


def make_committed_snapshot(output, allow_sanitized_data=False, with_data=False, keep_workspace=False):
    """Transfer an audited incremental bundle of commits newer than the shared base."""
    head = git('rev-parse', 'HEAD').decode().strip()
    base = git('merge-base', 'HEAD', 'origin/main').decode().strip()
    audit_commit_range(head, base, allow_sanitized_data)
    with tempfile.TemporaryDirectory() as directory:
        bundle = Path(directory) / 'candidate.bundle'
        if head != base:
            subprocess.run(['git', '-C', str(ROOT), 'bundle', 'create', str(bundle), 'HEAD', '^' + base], check=True)
        with tarfile.open(fileobj=output, mode='w:gz') as tar:
            if bundle.exists():
                tar.add(bundle, arcname='.kubellm-candidate.bundle')
            manifest = json.dumps({'head': head, 'base': base, 'mode': 'committed', 'with_data': with_data, 'keep_workspace': keep_workspace}, sort_keys=True).encode()
            info = tarfile.TarInfo('.kubellm-snapshot.json')
            info.size = len(manifest)
            info.mode = 0o600
            tar.addfile(info, io.BytesIO(manifest))


def make_snapshot(output, included=(), excluded=(), with_data=False, keep_workspace=False):
    tracked = set(git('ls-files', '-z').decode().split('\0')) - {''}
    untracked = set(git('ls-files', '--others', '--exclude-standard', '-z').decode().split('\0')) - {''}
    selected = set(included)
    skipped = set(excluded)
    if selected & skipped:
        raise RuntimeError('A path cannot be both included and excluded.')
    if not (selected | skipped) <= untracked:
        raise RuntimeError('Every explicitly selected or excluded path must be untracked and non-ignored.')
    omitted = sorted(untracked - selected - skipped)
    if omitted:
        raise RuntimeError('Untracked paths require --include or --exclude-untracked for each path: ' + ', '.join(omitted))
    changed = set(git('diff', '--name-only', '-z', 'HEAD').decode().split('\0')) - {''}
    changed.update(selected)
    if any(p.startswith('data/') for p in changed):
        raise RuntimeError('Changed benchmark data cannot be mirrored safely from the workstation; validate an exact committed candidate on the lab.')
    excluded = sorted(p for p in changed if blocked(p) or (p.startswith('data/') and p in untracked))
    if excluded:
        raise RuntimeError('Refusing to transfer excluded changed or untracked paths: ' + ', '.join(excluded))
    names = sorted(p for p in tracked | selected if not blocked(p) and not p.startswith('data/'))
    # Block obvious credential material in changed source; this is not a comprehensive secret scanner.
    secret_pattern = re.compile(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9_-]{30,}')
    for name in changed:
        path = ROOT / name
        if path.is_file() and not path.is_symlink():
            if path.suffix.lower() not in SOURCE_SUFFIXES and path.name not in SOURCE_NAMES:
                raise RuntimeError(f'Changed path is not an allowed source type: {name}')
            if path.stat().st_size > 5 * 1024 * 1024:
                raise RuntimeError(f'Changed file exceeds the source transfer size limit: {name}')
            content = path.read_bytes()
            if b'\0' in content or secret_pattern.search(content):
                raise RuntimeError(f'Changed path contains binary or possible credential material: {name}')
    data_base = git('merge-base', 'HEAD', 'origin/main').decode().strip()
    if with_data and git('diff', '--name-only', '-z', data_base, 'HEAD', '--', 'data'):
        raise RuntimeError('Committed benchmark data differs from the shared base; use separately reviewed exact-commit validation on the lab.')
    digest = hashlib.sha256()
    with tarfile.open(fileobj=output, mode='w:gz') as tar:
        for name in names:
            path = ROOT / name
            if not path.exists() and not path.is_symlink():
                continue  # A local deletion is reflected in the snapshot.
            if path.is_symlink():
                target = os.readlink(path)
                if os.path.isabs(target) or not (path.parent / target).resolve().is_relative_to(ROOT.resolve()):
                    raise RuntimeError(f'Unsafe symbolic link in snapshot: {name}')
            elif not path.is_file():
                raise RuntimeError(f'Unexpected non-file in snapshot: {name}')
            info = tar.gettarinfo(str(path), arcname=name)
            if info.isfile():
                with path.open('rb') as f:
                    tar.addfile(info, f)
            else:
                tar.addfile(info)
            digest.update(name.encode() + b'\0')
            if info.isfile():
                with path.open('rb') as f:
                    for chunk in iter(lambda: f.read(1048576), b''):
                        digest.update(chunk)
            elif info.issym():
                digest.update(info.linkname.encode())
            digest.update(b'\0')
        manifest = json.dumps({'head': git('rev-parse', 'HEAD').decode().strip(),
                               'file_count': len(names), 'content_digest': digest.hexdigest(), 'mode': 'working', 'with_data': with_data, 'data_base': data_base, 'keep_workspace': keep_workspace}, sort_keys=True).encode()
        info = tarfile.TarInfo('.kubellm-snapshot.json')
        info.size = len(manifest)
        info.mode = 0o600
        tar.addfile(info, io.BytesIO(manifest))


REMOTE_RUN = r"""
import base64, hashlib, json, os, pathlib, shutil, subprocess, sys, tarfile
job, command, expected = sys.argv[1], base64.b64decode(sys.argv[2]).decode(), sys.argv[3]
root = pathlib.Path.home() / '.local/state/kubellm-development/jobs'
root.mkdir(mode=0o700, parents=True, exist_ok=True)
os.chmod(root, 0o700)
d = root / job
d.mkdir(mode=0o700)
source = d / 'source'
archive = d / 'snapshot.tar.gz'
launched = False
reserve = 1024 * 1024 * 1024

def ensure_space(required):
    if shutil.disk_usage(d).free < reserve + required:
        raise RuntimeError('Insufficient lab disk space for this validation; no automatic cleanup of other jobs was attempted.')

def tree_size(repo, commit, data):
    rows = subprocess.check_output(['git', '-C', str(repo), 'ls-tree', '-rlz', commit])
    total = 0
    for row in rows.split(b'\0'):
        if not row: continue
        metadata, name = row.split(b'\t', 1)
        fields = metadata.split()
        if fields[1] != b'blob': continue
        if not data and (name == b'data' or name.startswith(b'data/')): continue
        if fields[3] != b'-': total += int(fields[3])
    return total

def remove_work():
    for name in ('source', 'transfer'):
        path = d / name
        if path.is_symlink(): path.unlink()
        elif path.exists(): shutil.rmtree(path)
    for name in ('snapshot.tar.gz', 'data.tar'):
        path = d / name
        if path.exists() or path.is_symlink(): path.unlink()

try:
    source.mkdir(mode=0o700)
    digest = hashlib.sha256()
    with archive.open('wb') as f:
        while True:
            chunk = sys.stdin.buffer.read(1048576)
            if not chunk: break
            ensure_space(len(chunk))
            f.write(chunk)
            digest.update(chunk)
    if digest.hexdigest() != expected: raise ValueError('snapshot checksum mismatch')
    (d / 'snapshot-sha256').write_text(expected + '\n')
    with tarfile.open(archive, 'r:gz') as tar:
        members = tar.getmembers()
        ensure_space(sum(m.size for m in members if m.isfile()))
        for m in members:
            p = pathlib.PurePosixPath(m.name)
            if p.is_absolute() or '..' in p.parts or not (m.isfile() or m.issym()):
                raise ValueError('unsafe snapshot member')
            if m.issym():
                target = pathlib.PurePosixPath(m.linkname)
                if target.is_absolute(): raise ValueError('unsafe snapshot link')
                resolved = (source / p.parent / target).resolve()
                if not resolved.is_relative_to(source.resolve()): raise ValueError('unsafe snapshot link')
        for m in members:
            if m.isfile():
                path = source / m.name
                path.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(m) as src, path.open('xb') as dst:
                    shutil.copyfileobj(src, dst)
                path.chmod(m.mode & 0o777)
        for m in members:
            if m.issym():
                path = source / m.name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.symlink_to(m.linkname)
    archive.unlink()
    manifest = json.loads((source / '.kubellm-snapshot.json').read_text())
    (d / 'manifest.json').write_text(json.dumps(manifest, sort_keys=True) + '\n')
    repo = pathlib.Path('/home/minh/KubeLLM')
    if manifest.get('mode') == 'working' and manifest.get('with_data'):
        ensure_space(tree_size(repo, manifest['data_base'], True) * 2)
        process = subprocess.Popen(['git', '-C', str(repo), 'archive', '--format=tar', manifest['data_base'], 'data'], stdout=subprocess.PIPE)
        try:
            with tarfile.open(fileobj=process.stdout, mode='r|') as tar:
                for m in tar:
                    p = pathlib.PurePosixPath(m.name)
                    if p.is_absolute() or '..' in p.parts or not p.parts or p.parts[0] != 'data':
                        raise ValueError('unsafe data archive path')
                    path = source / p
                    if m.isdir(): path.mkdir(parents=True, exist_ok=True)
                    elif m.isfile():
                        ensure_space(m.size)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with tar.extractfile(m) as src, path.open('xb') as dst:
                            shutil.copyfileobj(src, dst)
                        path.chmod(m.mode & 0o777)
                    else: raise ValueError('unsupported data archive member')
            if process.wait() != 0: raise RuntimeError('Could not stage benchmark data')
        finally:
            if process.poll() is None: process.kill(); process.wait()
    if manifest.get('mode') == 'committed':
        transfer = d / 'transfer'
        source.rename(transfer)
        subprocess.run(['git', '-C', str(repo), 'cat-file', '-e', manifest['base'] + '^{commit}'], check=True)
        subprocess.run(['git', 'clone', '--shared', '--no-checkout', str(repo), str(source)], check=True)
        bundle = transfer / '.kubellm-candidate.bundle'
        if bundle.exists():
            subprocess.run(['git', '-C', str(source), 'fetch', '--no-write-fetch-head', str(bundle), 'HEAD'], check=True)
        ensure_space(tree_size(source, manifest['head'], bool(manifest.get('with_data'))) * 2)
        if not manifest.get('with_data'):
            subprocess.run(['git', '-C', str(source), 'sparse-checkout', 'init', '--no-cone'], check=True)
            (source / '.git/info/sparse-checkout').write_text('/*\n!/data/\n')
        subprocess.run(['git', '-C', str(source), 'checkout', '--detach', manifest['head']], check=True)
        actual = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
        if actual != manifest['head']: raise ValueError('candidate commit does not match manifest')
        shutil.rmtree(transfer)
    (d / 'command.json').write_text(json.dumps({'command': command}) + '\n')
    runner = "import pathlib,shutil,subprocess,sys\nd=pathlib.Path(sys.argv[1])\nmax_log = 64 * 1024 * 1024\nreserve = 1024 * 1024 * 1024\nwritten=0\ntruncated=False\ntry:\n    process=subprocess.Popen(['bash','-lc',sys.argv[2]],cwd=d/'source',stdout=subprocess.PIPE,stderr=subprocess.STDOUT)\n    while True:\n        chunk=process.stdout.read1(65536)\n        if not chunk: break\n        available=max(0,min(max_log-written,shutil.disk_usage(d).free-reserve))\n        if available:\n            out=chunk[:available]\n            sys.stdout.buffer.write(out)\n            sys.stdout.buffer.flush()\n            written+=len(out)\n        if available<len(chunk): truncated=True\n    result=process.wait()\nexcept Exception as exc:\n    print('Job launch failed:',type(exc).__name__,flush=True)\n    result=1\nfinally:\n    if truncated: (d/'output-truncated').write_text('Output exceeded the log limit or disk reserve.\\n')\n    if sys.argv[3]=='0':\n        try: shutil.rmtree(d/'source')\n        except Exception as exc: print('Workspace cleanup failed:',type(exc).__name__,flush=True)\n(d/'exit-code').write_text(str(result)+'\\n')\n"
    with (d / 'output.log').open('ab', buffering=0) as log:
        process = subprocess.Popen([sys.executable, '-c', runner, str(d), command, '1' if manifest.get('keep_workspace') else '0'], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, close_fds=True)
    launched = True
    (d / 'pid').write_text(str(process.pid) + '\n')
    print(job, flush=True)
except BaseException:
    if not launched:
        try: remove_work()
        finally: (d / 'setup-failed').write_text('Job setup failed; no job was launched.\n')
    raise
"""
REMOTE_STATUS = r'''
import os, pathlib, sys
j = pathlib.Path.home()/'.local/state/kubellm-development/jobs'/sys.argv[1]
if not j.is_dir(): raise SystemExit('Unknown job')
print('job:', sys.argv[1])
if (j/'output-truncated').exists(): print('output: truncated at log limit or disk reserve')
e = j/'exit-code'
if (j/'setup-failed').exists(): print('state: setup failed; no job was launched')
elif e.exists(): print('exit code:', e.read_text().strip())
else:
    try: os.kill(int((j/'pid').read_text()), 0); print('state: running')
    except (ProcessLookupError, ValueError, FileNotFoundError): print('state: unknown; inspect lab job files')
p = j/'output.log'
if p.exists():
    with p.open('rb') as f:
        f.seek(0, 2); f.seek(max(0, f.tell()-32768)); sys.stdout.flush(); sys.stdout.buffer.write(f.read())
'''


REMOTE_CLEAN = r'''
import pathlib, shutil, sys
job = pathlib.Path.home()/'.local/state/kubellm-development/jobs'/sys.argv[1]
if not job.is_dir() or job.is_symlink(): raise SystemExit('Unknown job')
if not (job/'exit-code').is_file() and not (job/'setup-failed').is_file():
    raise SystemExit('Job is not known to be finished; workspace was preserved')
for name in ('source', 'transfer'):
    path = job/name
    if path.is_symlink(): path.unlink()
    elif path.exists(): shutil.rmtree(path)
for name in ('snapshot.tar.gz', 'data.tar'):
    path = job/name
    if path.exists() or path.is_symlink(): path.unlink()
print('Removed job workspace; log and status preserved')
'''


def remote_program(script):
    encoded = base64.b64encode(script.encode()).decode()
    return "python3 -c \"import base64;exec(base64.b64decode('" + encoded + "'))\""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--globalprotect-confirmed', action='store_true', help='Confirm GlobalProtect is connected after checking its app')
    sub = parser.add_subparsers(dest='action', required=True)
    run = sub.add_parser('run', help='Snapshot the current worktree and start one detached lab job')
    run.add_argument('--include', action='append', default=[], help='Include one explicitly selected untracked path')
    run.add_argument('--exclude-untracked', action='append', default=[], help='Explicitly omit one untracked path')
    run.add_argument('--allow-sanitized-data', action='store_true', help='Allow reviewed JSON, Markdown and CSV benchmark data commits')
    data_options = run.add_mutually_exclusive_group()
    data_options.add_argument('--with-data', action='store_true', help='Include benchmark data after checking lab capacity')
    data_options.add_argument('--without-data', action='store_true', help='Omit benchmark data (default)')
    run.add_argument('--keep-workspace', action='store_true', help='Keep the private lab workspace after the job completes')
    run.add_argument('--committed', action='store_true', help='Validate exact local HEAD in a separate Git checkout')
    run.add_argument('command', help='Shell command to run inside the lab snapshot')
    status = sub.add_parser('status', help='Read the status and latest output of an existing job')
    status.add_argument('job')
    clean = sub.add_parser('clean', help='Remove a finished job workspace while preserving its status and log')
    clean.add_argument('job')
    sub.add_parser('check', help='Check whether the lab accepts batch SSH')
    args = parser.parse_args()
    try:
        if sys.platform == 'darwin' and not (args.globalprotect_confirmed or globalprotect_connected()):
            raise RuntimeError('Check GlobalProtect and connect it first. Pass --globalprotect-confirmed only after verifying its Connected state.')
        if args.action == 'run' and args.allow_sanitized_data and not args.committed:
            raise RuntimeError('--allow-sanitized-data requires --committed.')
        if args.action == 'run' and args.committed and (args.include or args.exclude_untracked):
            raise RuntimeError('Untracked-path options cannot be combined with --committed.')
        if args.action in ('status', 'clean') and not JOB_RE.fullmatch(args.job):
            raise RuntimeError('Invalid job ID.')
        ready()
        if args.action == 'check':
            print('Lab SSH is available.')
        elif args.action == 'run':
            job = uuid.uuid4().hex
            print('Preparing job:', job, flush=True)
            command = base64.b64encode(args.command.encode()).decode()
            with tempfile.TemporaryFile() as archive:
                if args.committed:
                    make_committed_snapshot(archive, args.allow_sanitized_data, args.with_data, args.keep_workspace)
                else:
                    make_snapshot(archive, args.include, args.exclude_untracked, args.with_data, args.keep_workspace)
                archive.seek(0)
                checksum = sha256_stream(archive)
                archive.seek(0)
                p = subprocess.run(ssh_base() + [remote_program(REMOTE_RUN), job, command, checksum], stdin=archive)
            if p.returncode:
                raise RuntimeError(f'Transfer or launch failed. Job {job} may exist on the lab; check its status before retrying.')
        else:
            script = REMOTE_CLEAN if args.action == 'clean' else REMOTE_STATUS
            p = subprocess.run(ssh_base() + [remote_program(script), args.job], stdin=subprocess.DEVNULL)
            if p.returncode:
                raise RuntimeError('Could not clean job workspace.' if args.action == 'clean' else 'Could not read job status.')
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
