"""Safety checks for the workstation-to-lab snapshot and job controls."""
import importlib.util
import io
import os
from pathlib import Path
import sys
import tarfile
from unittest import mock

import pytest

SCRIPT_DIR = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPT_DIR))
spec = importlib.util.spec_from_file_location('lab_development', SCRIPT_DIR / 'lab_development.py')
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


@pytest.mark.parametrize('name', ['.env', 'secrets/.env.local', 'foo/private.key',
                                  '.local/run/output.json', 'data/case.log.part-1'])
def test_deny_sensitive_and_raw_paths(name):
    assert bridge.blocked(name)


def test_snapshot_preserves_changes_and_deletions(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'ROOT', tmp_path)
    (tmp_path / 'changed.py').write_text('new')
    (tmp_path / 'extra.py').write_text('extra')
    values = {('ls-files', '-z'): b'changed.py\0deleted.py\0',
              ('ls-files', '--others', '--exclude-standard', '-z'): b'extra.py\0',
              ('diff', '--name-only', '-z', 'HEAD'): b'changed.py\0deleted.py\0',
              ('rev-parse', 'HEAD'): b'abc123\n',
              ('merge-base', 'HEAD', 'origin/main'): b'base123\n',
              ('diff', '--name-only', '-z', 'base123', 'HEAD', '--', 'data'): b''}
    monkeypatch.setattr(bridge, 'git', lambda *args: values[args])
    archive = io.BytesIO()
    bridge.make_snapshot(archive, ['extra.py'])
    archive.seek(0)
    with tarfile.open(fileobj=archive, mode='r:gz') as tar:
        assert set(tar.getnames()) == {'changed.py', 'extra.py', '.kubellm-snapshot.json'}
        assert tar.extractfile('changed.py').read() == b'new'


def test_snapshot_rejects_modified_secret(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'ROOT', tmp_path)
    values = {('ls-files', '-z'): b'.env\0',
              ('ls-files', '--others', '--exclude-standard', '-z'): b'',
              ('diff', '--name-only', '-z', 'HEAD'): b'.env\0'}
    monkeypatch.setattr(bridge, 'git', lambda *args: values[args])
    with pytest.raises(RuntimeError, match='excluded'):
        bridge.make_snapshot(io.BytesIO())


def test_snapshot_rejects_external_link(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'ROOT', tmp_path)
    (tmp_path / 'escape').symlink_to('/tmp')
    values = {('ls-files', '-z'): b'escape\0',
              ('ls-files', '--others', '--exclude-standard', '-z'): b'',
              ('diff', '--name-only', '-z', 'HEAD'): b'',
              ('merge-base', 'HEAD', 'origin/main'): b'base123\n',
              ('diff', '--name-only', '-z', 'base123', 'HEAD', '--', 'data'): b''}
    monkeypatch.setattr(bridge, 'git', lambda *args: values[args])
    with pytest.raises(RuntimeError, match='Unsafe symbolic link'):
        bridge.make_snapshot(io.BytesIO())


def test_no_remote_job_when_readiness_fails(monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['lab_development.py', '--globalprotect-confirmed', 'run', 'pytest'])
    monkeypatch.setattr(bridge, 'ready', mock.Mock(side_effect=RuntimeError('offline')))
    run = mock.Mock()
    monkeypatch.setattr(bridge.subprocess, 'run', run)
    assert bridge.main() == 1
    run.assert_not_called()


def test_globalprotect_check_requires_named_connected_service(monkeypatch):
    result = mock.Mock(returncode=0, stdout='* (Connected) VPN Tailscale\n')
    monkeypatch.setattr(bridge.subprocess, 'run', mock.Mock(return_value=result))
    assert not bridge.globalprotect_connected()
    result.stdout = '* (Connected) VPN GlobalProtect\n'
    assert bridge.globalprotect_connected()


def test_untracked_files_are_only_included_when_selected(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'ROOT', tmp_path)
    (tmp_path / 'private-notes.txt').write_text('private')
    values = {('ls-files', '-z'): b'',
              ('ls-files', '--others', '--exclude-standard', '-z'): b'private-notes.txt\0',
              ('diff', '--name-only', '-z', 'HEAD'): b'',
              ('rev-parse', 'HEAD'): b'abc123\n',
              ('merge-base', 'HEAD', 'origin/main'): b'base123\n',
              ('diff', '--name-only', '-z', 'base123', 'HEAD', '--', 'data'): b''}
    monkeypatch.setattr(bridge, 'git', lambda *args: values[args])
    with pytest.raises(RuntimeError, match='Untracked paths require'):
        bridge.make_snapshot(io.BytesIO())
    archive = io.BytesIO()
    bridge.make_snapshot(archive, excluded=['private-notes.txt'])
    archive.seek(0)
    with tarfile.open(fileobj=archive, mode='r:gz') as tar:
        assert 'private-notes.txt' not in tar.getnames()


def test_changed_benchmark_data_refuses_working_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'ROOT', tmp_path)
    values = {('ls-files', '-z'): b'data/example.json\0',
              ('ls-files', '--others', '--exclude-standard', '-z'): b'',
              ('diff', '--name-only', '-z', 'HEAD'): b'data/example.json\0'}
    monkeypatch.setattr(bridge, 'git', lambda *args: values[args])
    with pytest.raises(RuntimeError, match='Changed benchmark data'):
        bridge.make_snapshot(io.BytesIO())


def test_secret_scan_rejects_private_key_without_echoing_it(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'ROOT', tmp_path)
    (tmp_path / 'source.py').write_text('-----BEGIN ' + 'RSA PRIVATE KEY-----')
    values = {('ls-files', '-z'): b'source.py\0',
              ('ls-files', '--others', '--exclude-standard', '-z'): b'',
              ('diff', '--name-only', '-z', 'HEAD'): b'source.py\0'}
    monkeypatch.setattr(bridge, 'git', lambda *args: values[args])
    with pytest.raises(RuntimeError, match='possible credential') as exc:
        bridge.make_snapshot(io.BytesIO())
    assert 'BEGIN RSA' not in str(exc.value)


def _remote_archive(files):
    import json
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode='w:gz') as tar:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return archive.getvalue()


def _run_remote(tmp_path, files, job, repo):
    import base64
    import hashlib
    import subprocess
    script = bridge.REMOTE_RUN.replace("pathlib.Path('/home/minh/KubeLLM')", 'pathlib.Path(sys.argv[4])')
    archive = _remote_archive(files)
    command = base64.b64encode(b'printf completed').decode()
    env = dict(os.environ, HOME=str(tmp_path))
    return subprocess.run([sys.executable, '-c', script, job, command, hashlib.sha256(archive).hexdigest(), str(repo)],
                          input=archive, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)


def test_remote_extract_launch_and_status(tmp_path):
    import json
    import subprocess
    import time
    job = 'a' * 32
    manifest = json.dumps({'mode': 'working', 'with_data': False}).encode()
    result = _run_remote(tmp_path, {'.kubellm-snapshot.json': manifest, 'hello.txt': b'hello'}, job, tmp_path)
    assert result.returncode == 0, result.stderr
    jobdir = tmp_path / '.local/state/kubellm-development/jobs' / job
    for _ in range(100):
        if (jobdir / 'exit-code').exists(): break
        time.sleep(.02)
    env = dict(os.environ, HOME=str(tmp_path))
    status = subprocess.run([sys.executable, '-c', bridge.REMOTE_STATUS, job], env=env, capture_output=True, text=True)
    assert status.returncode == 0
    assert 'exit code: 0' in status.stdout
    assert 'completed' in status.stdout
    assert (jobdir / 'source/hello.txt').read_text() == 'hello'


def test_remote_committed_candidate_missing_base_fails(tmp_path):
    import json
    import subprocess
    repo = tmp_path / 'repository'
    subprocess.run(['git', 'init', str(repo)], check=True, stdout=subprocess.PIPE)
    job = 'b' * 32
    manifest = json.dumps({'mode': 'committed', 'head': 'a' * 40, 'base': 'b' * 40}).encode()
    result = _run_remote(tmp_path, {'.kubellm-snapshot.json': manifest}, job, repo)
    assert result.returncode != 0
    assert not (tmp_path / '.local/state/kubellm-development/jobs' / job / 'pid').exists()


def test_remote_rejects_archive_path_traversal(tmp_path):
    result = _run_remote(tmp_path, {'../escape': b'no'}, 'c' * 32, tmp_path)
    assert result.returncode != 0
    assert not (tmp_path / 'escape').exists()


def test_remote_committed_candidate_restores_exact_sha(tmp_path):
    import json
    import subprocess
    import time
    repo = tmp_path / 'repository'
    candidate = tmp_path / 'candidate'
    subprocess.run(['git', 'init', str(repo)], check=True, stdout=subprocess.PIPE)
    for key, value in [('user.name', 'Test'), ('user.email', 'test@example.invalid')]:
        subprocess.run(['git', '-C', str(repo), 'config', key, value], check=True)
    (repo / 'file.py').write_text('base\n')
    subprocess.run(['git', '-C', str(repo), 'add', 'file.py'], check=True)
    subprocess.run(['git', '-C', str(repo), 'commit', '-m', 'base'], check=True, stdout=subprocess.PIPE)
    base = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    subprocess.run(['git', 'clone', str(repo), str(candidate)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for key, value in [('user.name', 'Test'), ('user.email', 'test@example.invalid')]:
        subprocess.run(['git', '-C', str(candidate), 'config', key, value], check=True)
    (candidate / 'file.py').write_text('candidate\n')
    subprocess.run(['git', '-C', str(candidate), 'commit', '-am', 'candidate'], check=True, stdout=subprocess.PIPE)
    head = subprocess.check_output(['git', '-C', str(candidate), 'rev-parse', 'HEAD'], text=True).strip()
    bundle = tmp_path / 'candidate.bundle'
    subprocess.run(['git', '-C', str(candidate), 'bundle', 'create', str(bundle), 'HEAD', '^' + base], check=True)
    manifest = json.dumps({'mode': 'committed', 'head': head, 'base': base}).encode()
    job = 'd' * 32
    result = _run_remote(tmp_path, {'.kubellm-snapshot.json': manifest,
                                    '.kubellm-candidate.bundle': bundle.read_bytes()}, job, repo)
    assert result.returncode == 0, result.stderr
    source = tmp_path / '.local/state/kubellm-development/jobs' / job / 'source'
    actual = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    assert actual == head
    assert (source / 'file.py').read_text() == 'candidate\n'


def test_committed_range_rejects_secret_in_intermediate_commit(tmp_path, monkeypatch):
    import subprocess
    repo = tmp_path / 'repo'
    subprocess.run(['git', 'init', str(repo)], check=True, stdout=subprocess.PIPE)
    for key, value in [('user.name', 'Test'), ('user.email', 'test@example.invalid')]:
        subprocess.run(['git', '-C', str(repo), 'config', key, value], check=True)
    (repo / 'source.py').write_text('base\n')
    subprocess.run(['git', '-C', str(repo), 'add', 'source.py'], check=True)
    subprocess.run(['git', '-C', str(repo), 'commit', '-m', 'base'], check=True, stdout=subprocess.PIPE)
    base = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    (repo / 'source.py').write_text('-----BEGIN ' + 'RSA PRIVATE KEY-----\n')
    subprocess.run(['git', '-C', str(repo), 'commit', '-am', 'intermediate'], check=True, stdout=subprocess.PIPE)
    (repo / 'source.py').write_text('clean again\n')
    subprocess.run(['git', '-C', str(repo), 'commit', '-am', 'clean'], check=True, stdout=subprocess.PIPE)
    head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    monkeypatch.setattr(bridge, 'ROOT', repo)
    with pytest.raises(RuntimeError, match='possible credential'):
        bridge.audit_commit_range(head, base)


def test_sanitized_data_commit_requires_explicit_opt_in(tmp_path, monkeypatch):
    import subprocess
    repo = tmp_path / 'repo'
    subprocess.run(['git', 'init', str(repo)], check=True, stdout=subprocess.PIPE)
    for key, value in [('user.name', 'Test'), ('user.email', 'test@example.invalid')]:
        subprocess.run(['git', '-C', str(repo), 'config', key, value], check=True)
    (repo / 'source.py').write_text('base\n')
    subprocess.run(['git', '-C', str(repo), 'add', 'source.py'], check=True)
    subprocess.run(['git', '-C', str(repo), 'commit', '-m', 'base'], check=True, stdout=subprocess.PIPE)
    base = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    (repo / 'data').mkdir()
    (repo / 'data/summary.json').write_text('{"status": "passed"}\n')
    subprocess.run(['git', '-C', str(repo), 'add', 'data/summary.json'], check=True)
    subprocess.run(['git', '-C', str(repo), 'commit', '-m', 'data'], check=True, stdout=subprocess.PIPE)
    head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    monkeypatch.setattr(bridge, 'ROOT', repo)
    with pytest.raises(RuntimeError, match='disallowed changed path'):
        bridge.audit_commit_range(head, base)
    bridge.audit_commit_range(head, base, allow_sanitized_data=True)


def test_ssh_reuses_short_lived_connection(monkeypatch, tmp_path):
    monkeypatch.setattr(bridge, 'SSH_KEY', tmp_path / 'key')
    bridge.SSH_KEY.touch()
    monkeypatch.setattr(Path, 'home', staticmethod(lambda: tmp_path))
    args = bridge.ssh_base()
    assert 'ControlMaster=auto' in args
    assert 'ControlPersist=600' in args
    assert any(arg.startswith('ControlPath=') and '%C' in arg for arg in args)


def test_history_merge_allows_existing_base_objects_without_transferring_binary(tmp_path, monkeypatch):
    import subprocess
    repo = tmp_path / 'repo'
    subprocess.run(['git', 'init', str(repo)], check=True, stdout=subprocess.PIPE)
    for key, value in [('user.name', 'Test'), ('user.email', 'test@example.invalid')]:
        subprocess.run(['git', '-C', str(repo), 'config', key, value], check=True)
    (repo / 'source.py').write_text('base\n')
    subprocess.run(['git', '-C', str(repo), 'add', 'source.py'], check=True)
    subprocess.run(['git', '-C', str(repo), 'commit', '-m', 'initial'], check=True, stdout=subprocess.PIPE)
    subprocess.run(['git', '-C', str(repo), 'branch', 'historical'], check=True)
    (repo / 'data').mkdir()
    (repo / 'data/figure.png').write_bytes(b'\x89PNG\0shared')
    subprocess.run(['git', '-C', str(repo), 'add', 'data/figure.png'], check=True)
    subprocess.run(['git', '-C', str(repo), 'commit', '-m', 'published data'], check=True, stdout=subprocess.PIPE)
    base = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    branch = subprocess.check_output(['git', '-C', str(repo), 'branch', '--show-current'], text=True).strip()
    subprocess.run(['git', '-C', str(repo), 'checkout', 'historical'], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    (repo / 'data').mkdir(exist_ok=True)
    (repo / 'data/figure.png').write_bytes(b'\x89PNG\0shared')
    subprocess.run(['git', '-C', str(repo), 'add', 'data/figure.png'], check=True)
    subprocess.run(['git', '-C', str(repo), 'commit', '-m', 'historical data'], check=True, stdout=subprocess.PIPE)
    subprocess.run(['git', '-C', str(repo), 'checkout', branch], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(['git', '-C', str(repo), 'merge', '--no-ff', '-s', 'ours', 'historical', '-m', 'merge history'], check=True, stdout=subprocess.PIPE)
    head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    monkeypatch.setattr(bridge, 'ROOT', repo)
    bridge.audit_commit_range(head, base)


def test_stream_hash_supports_multichunk_binary_content():
    import hashlib
    contents = b'a' * (1024 * 1024) + b'b'
    assert bridge.sha256_stream(io.BytesIO(contents)) == hashlib.sha256(contents).hexdigest()
