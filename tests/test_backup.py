"""The hourly janus backup (D42, issue #283): deploy/backup/ and its systemd units.

D61 (issue #422): every snapshot is kept (no forget, no prune anywhere), and an
hour in which nothing changed adds no snapshot.

Unit tests run everywhere. The rest need a MongoDB (SEGQUEUE_TEST_MONGO) and,
for the round trip, restic; the restore drill's scratch database is a second
MongoDB (SEGQUEUE_TEST_SCRATCH_MONGO), because the drill refuses to load a
restore into the server it was taken from. Synthetic data only.
"""

import datetime
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKUP = os.path.join(ROOT, 'deploy', 'backup')
SCRIPT = os.path.join(BACKUP, 'segqueue-backup.sh')
SYSTEMD = os.path.join(ROOT, 'deploy', 'systemd')
WORKFLOW = os.path.join(ROOT, '.github', 'workflows', 'segqueue14-janus.yml')

_spec = importlib.util.spec_from_file_location(
    'segqueue_backup', os.path.join(BACKUP, 'segqueue_backup.py'))
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)

MONGO = os.environ.get('SEGQUEUE_TEST_MONGO', '')
SCRATCH_MONGO = os.environ.get('SEGQUEUE_TEST_SCRATCH_MONGO', '')
RESTIC = shutil.which('restic')
needs_flock = pytest.mark.skipif(not shutil.which('flock'), reason='no flock(1)')


def _run(cmd, env, timeout=300):
    full = dict(os.environ, **env)
    return subprocess.run(['bash', SCRIPT, cmd], env=full, capture_output=True,
                          text=True, timeout=timeout)


def _shell_env(tmp_path, **extra):
    conf = tmp_path / 'conf'
    conf.mkdir(exist_ok=True)
    env = {
        'BACKUP_CONF_DIR': str(conf),
        'BACKUP_ENV': str(conf / 'backup.env'),   # absent: no janus settings leak in
        'BACKUP_STATE': str(tmp_path / 'state'),
        'BACKUP_PYTHON': sys.executable,
        'RESTIC_REPOSITORY': str(tmp_path / 'repo'),
        'RESTIC_CACHE_DIR': str(tmp_path / 'cache'),
        'BACKUP_MIN_FREE_MB': '1',
        'BACKUP_MONGOD': '',
    }
    env.update(extra)
    return env


# ---------------------------------------------------------------- unit: the guard

def test_guard_refuses_below_the_floor():
    usage = lambda path: SimpleNamespace(free=100 * 1024 * 1024)  # noqa: E731
    assert sb.short_of_space(['/a', '/b'], 50, usage=usage) == []
    assert sb.short_of_space(['/a'], 200, usage=usage) == [('/a', 100)]


def test_guard_checks_the_parent_of_a_directory_not_made_yet(tmp_path):
    seen = []

    def usage(path):
        seen.append(path)
        return SimpleNamespace(free=10 ** 12)
    sb.short_of_space([str(tmp_path / 'not' / 'yet')], 1, usage=usage)
    assert seen == [str(tmp_path)]


def test_run_refuses_below_the_floor_before_touching_anything(tmp_path):
    env = _shell_env(tmp_path, BACKUP_MIN_FREE_MB=str(10 ** 12),
                     GIRDER_MONGO_URI='mongodb://127.0.0.1:1/never')
    out = _run('run', env)
    assert out.returncode == 3, out.stdout + out.stderr
    assert 'REFUSED' in out.stdout and 'below the' in out.stdout
    assert not (tmp_path / 'state' / 'dump').exists()
    assert not (tmp_path / 'state' / 'dump.tmp').exists()


@needs_flock
def test_a_run_that_would_overlap_is_skipped(tmp_path):
    env = _shell_env(tmp_path, GIRDER_MONGO_URI='mongodb://127.0.0.1:1/never')
    state = tmp_path / 'state'
    state.mkdir()
    with open(state / 'run.lock', 'w') as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        out = _run('run', env, timeout=30)
    assert out.returncode == 0, out.stdout + out.stderr
    assert 'skipped: another backup job is still running' in out.stdout
    assert not (state / 'dump').exists()


def test_the_job_never_asks_for_or_passes_a_password():
    with open(SCRIPT) as handle:
        script = handle.read()
    # Every restic call goes through restic_(), which adds --insecure-no-password.
    assert '--insecure-no-password' in script
    calls = re.findall(r'^\s*(?:"\$RESTIC_BIN"|restic)\s[^\n]*', script, re.M)
    assert calls == ['    "$RESTIC_BIN" "${args[@]}" "$@"'], calls   # restic_() itself
    assert 'restic-password' not in script


def test_a_password_in_the_environment_is_ignored(tmp_path):
    env = _shell_env(tmp_path, RESTIC_PASSWORD='should-not-be-used', RESTIC_REPOSITORY='',
                     GIRDER_MONGO_URI='mongodb://127.0.0.1:1/never')
    out = _run('run', env)
    assert 'should-not-be-used' not in out.stdout + out.stderr


def test_run_refuses_without_a_repository(tmp_path):
    env = _shell_env(tmp_path, RESTIC_REPOSITORY='')
    out = _run('run', env)
    assert out.returncode != 0
    assert 'no RESTIC_REPOSITORY' in out.stderr


# ---------------------------------------------------------------- unit: snapshot age

def test_snapshot_age_reads_restics_nanosecond_times():
    now = datetime.datetime(2026, 11, 5, 12, 0, tzinfo=datetime.timezone.utc)
    snaps = json.dumps([{'time': '2026-11-05T06:30:00.123456789-05:00', 'id': 'a'},
                        {'time': '2026-11-05T09:00:00Z', 'id': 'b'}])
    assert sb.snapshot_age_hours(snaps, now=now) == pytest.approx(0.5, abs=1e-3)
    assert sb.snapshot_age_hours('[]', now=now) is None
    assert sb.snapshot_age_hours('null', now=now) is None


UTC = datetime.timezone.utc


def _iso(dt):
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')


def test_health_fails_on_the_last_run_not_the_newest_snapshot(tmp_path, capsys):
    # D61: a quiet night adds no snapshot, so an old snapshot alone is not a failure.
    now = datetime.datetime(2026, 12, 7, 8, 0, tzinfo=UTC)
    snaps = json.dumps([{'time': _iso(now - datetime.timedelta(hours=9)), 'id': 'a'}])
    last = str(tmp_path / 'last-run.json')
    sb.write_last_run(last, 'unchanged', 'a', now=now - datetime.timedelta(minutes=50))
    assert sb.health(snaps, last, 2.0, now=now) == 0
    out = capsys.readouterr().out
    assert 'newest snapshot is 9.0 hours old' in out
    assert 'last successful run is 0.8 hours old' in out
    sb.write_last_run(last, 'snapshot', 'b', now=now - datetime.timedelta(hours=3))
    assert sb.health(snaps, last, 2.0, now=now) == 1


def test_health_fails_without_a_record_of_a_run(tmp_path):
    now = datetime.datetime(2026, 12, 7, 8, 0, tzinfo=UTC)
    snaps = json.dumps([{'time': _iso(now), 'id': 'a'}])
    assert sb.health(snaps, str(tmp_path / 'none.json'), 2.0, now=now) == 1


def test_newest_snapshot_gives_its_fingerprint_tag():
    snaps = json.dumps([
        {'time': '2026-12-07T05:00:00Z', 'id': 'new', 'tags': ['segqueue14', 'content-abc']},
        {'time': '2026-12-07T04:00:00Z', 'id': 'old', 'tags': ['segqueue14', 'content-def']},
    ])
    assert sb.newest_snapshot(snaps) == ('new', 'abc')
    assert sb.newest_snapshot(json.dumps([{'time': '2026-12-07T05:00:00Z', 'id': 'x',
                                           'tags': ['segqueue14']}])) == ('x', '')
    assert sb.newest_snapshot('[]') == ('', '')


def test_history_lists_count_first_last_and_every_gap():
    t0 = datetime.datetime(2026, 12, 6, 20, 3, tzinfo=UTC)
    hours = [0, 1, 2, 7, 8, 8.5]   # a 5 h quiet stretch, otherwise hourly
    snaps = json.dumps([{'time': _iso(t0 + datetime.timedelta(hours=h)), 'id': str(i)}
                        for i, h in enumerate(reversed(hours))])
    lines = sb.history(snaps)
    assert lines[0] == 'snapshots: 6'
    assert lines[1] == 'first: 2026-12-06 20:03 UTC'
    assert lines[2] == 'last:  2026-12-07 04:33 UTC'
    assert lines[3] == 'gaps longer than 1 h between consecutive snapshots: 1'
    assert lines[4] == '  2026-12-06 22:03 UTC -> 2026-12-07 03:03 UTC  (5.0 h)'
    assert sb.history('[]') == ['snapshots: 0']


# ---------------------------------------------------------------- unit: the fingerprint (D61)

def _fake_dump(tmp_path, name='dump'):
    dump = tmp_path / name
    (dump / 'girder').mkdir(parents=True)
    (dump / 'girder' / 'submission.bson').write_bytes(b'doc-1doc-2')
    (dump / 'girder' / 'submission.metadata.json').write_text('{"indexes": []}')
    return dump


def _file(tmp_path, name, data):
    path = tmp_path / 'store' / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    return {'path': str(path), 'size': len(data)}


def test_fingerprint_ignores_the_run_time_but_not_the_content(tmp_path):
    a = _fake_dump(tmp_path, 'a')
    files = [_file(tmp_path, 'sub0', b'zero'), _file(tmp_path, 'sub1', b'one')]
    (a / 'manifest.json').write_text('{"created": "2026-12-07T01:00:00"}')
    fp = sb.fingerprint(str(a), files)
    # Next hour: a new run time in the manifest, same database, same files.
    b = _fake_dump(tmp_path, 'b')
    (b / 'manifest.json').write_text('{"created": "2026-12-07T02:00:00"}')
    assert sb.fingerprint(str(b), list(reversed(files))) == fp
    # A document changed.
    (b / 'girder' / 'submission.bson').write_bytes(b'doc-1doc-X')
    assert sb.fingerprint(str(b), files) != fp
    # A file added.
    more = files + [_file(tmp_path, 'sub2', b'two')]
    assert sb.fingerprint(str(a), more) != fp
    # A file's contents changed in place (same path, same size).
    with open(files[0]['path'], 'wb') as handle:
        handle.write(b'ZERO')
    assert sb.fingerprint(str(a), files) != fp


def test_the_hash_cache_is_reused_until_the_file_changes(tmp_path, monkeypatch):
    f = _file(tmp_path, 'sub0', b'zero')
    cache = {}
    first = sb.file_sha256(f['path'], cache)
    assert first == hashlib.sha256(b'zero').hexdigest()
    reads = []
    real = sb._sha256
    monkeypatch.setattr(sb, '_sha256', lambda p: reads.append(p) or real(p))
    assert sb.file_sha256(f['path'], cache) == first and reads == []
    st = os.stat(f['path'])
    with open(f['path'], 'wb') as handle:
        handle.write(b'ZERO')
    os.utime(f['path'], ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))
    assert sb.file_sha256(f['path'], cache) == hashlib.sha256(b'ZERO').hexdigest()
    assert reads == [f['path']]


def test_same_server_is_recognised_whatever_the_spelling():
    assert sb._same_server('mongodb://localhost/girder', 'mongodb://127.0.0.1:27017/x')
    assert sb._same_server('mongodb://u:p@127.0.0.1:27017/a', 'mongodb://127.0.0.1:27017')
    assert not sb._same_server('mongodb://127.0.0.1:27199', 'mongodb://127.0.0.1:27017/girder')


# ---------------------------------------------------------------- unit: units and workflow

def _unit(name):
    with open(os.path.join(SYSTEMD, name)) as handle:
        return handle.read()


def test_the_timer_is_hourly_and_persistent():
    timer = _unit('segqueue-backup.timer')
    assert re.search(r'^OnCalendar=hourly$', timer, re.M)
    assert re.search(r'^Persistent=true$', timer, re.M)
    assert re.search(r'^RandomizedDelaySec=', timer, re.M)
    assert re.search(r'^Unit=segqueue-backup\.service$', timer, re.M)
    check = _unit('segqueue-backup-check.timer')
    assert re.search(r'^Persistent=true$', check, re.M)


@pytest.mark.parametrize('name', ['segqueue-backup.service', 'segqueue-backup-check.service'])
def test_the_units_run_at_idle_priority_with_a_timeout_and_never_restart(name):
    unit = _unit(name)
    assert re.search(r'^Nice=19$', unit, re.M)
    assert re.search(r'^IOSchedulingClass=idle$', unit, re.M)   # ionice -c3
    assert re.search(r'^TimeoutStartSec=\d+(min|h)$', unit, re.M)
    assert re.search(r'^Type=oneshot$', unit, re.M)
    assert not re.search(r'^Restart=', unit, re.M)
    # Never pulls the database or Girder up or down with it.
    assert not re.search(r'^(Requires|BindsTo|PartOf|Conflicts)=', unit, re.M)
    assert re.search(r'^ProtectHome=read-only$', unit, re.M)


def test_the_job_never_restarts_or_locks_girder_or_mongo():
    with open(SCRIPT) as handle:
        script = handle.read()
    with open(os.path.join(BACKUP, 'segqueue_backup.py')) as handle:
        code = handle.read()
    for forbidden in ('fsyncLock', 'segqueue-girder', 'segqueue-mongod', 'segqueue.sh restart'):
        assert forbidden not in script and forbidden not in code
    # Only its own units are ever started or stopped.
    for line in re.findall(r'systemctl\s+(?:start|stop|restart|enable|disable)[^\n]*', script):
        assert 'segqueue-backup' in line, line
    assert 'StrictHostKeyChecking no' not in script
    assert 'StrictHostKeyChecking=no' not in script


def test_the_workflow_offers_the_backup_steps_and_checks_their_secrets():
    with open(WORKFLOW) as handle:
        wf = handle.read()
    for step in ('backup-install', 'backup-status', 'backup-list', 'backup-restore-test',
                 'backup-off'):
        assert step in wf
    with open(os.path.join(BACKUP, 'workflow-backup.sh')) as handle:
        assert 'backup-list) on_janus backup-list' in handle.read()
    with open(os.path.join(ROOT, 'deploy', 'segqueue14-deploy.sh')) as handle:
        assert '|backup-list|' in handle.read()
    assert 'SSH_PORT_SFTP_SERVER' in wf
    # No repository password (lead, #283): no secret for it, and nothing refuses without one.
    assert 'BACKUP_RESTIC_PASSWORD' not in wf
    assert 'StrictHostKeyChecking=no' not in wf


# ---------------------------------------------------------------- D61: nothing deletes a snapshot

_NO_DELETE_FILES = [
    SCRIPT,
    os.path.join(BACKUP, 'segqueue_backup.py'),
    os.path.join(BACKUP, 'workflow-backup.sh'),
    os.path.join(SYSTEMD, 'segqueue-backup.service'),
    os.path.join(SYSTEMD, 'segqueue-backup-check.service'),
]
_GUARD_LINE = 'forget|prune) die "refused: restic $a would delete snapshots'


def _code_lines(path):
    """Every line but blank lines and comments."""
    with open(path) as handle:
        for n, line in enumerate(handle, 1):
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            yield n, line


def test_no_forget_or_prune_is_reachable():
    word = re.compile(r'\b(forget|prune|--keep-\w+|BACKUP_KEEP)\b')
    found = []
    for path in _NO_DELETE_FILES:
        for n, line in _code_lines(path):
            if _GUARD_LINE in line:
                continue
            if word.search(line):
                found.append(f'{os.path.basename(path)}:{n}: {line.strip()}')
    assert found == []
    with open(SCRIPT) as handle:
        assert _GUARD_LINE in handle.read()


def _restic_wrapper(tmp_path):
    """restic_() and die() from the script, with a fake restic that logs its calls."""
    log = tmp_path / 'restic.log'
    fake = tmp_path / 'fake-restic'
    fake.write_text('#!/bin/bash\necho "$@" >> %s\necho "[]"\n' % log)
    fake.chmod(0o755)
    with open(SCRIPT) as handle:
        script = handle.read()
    die = re.search(r'^die\(\) \{[^\n]*\}$', script, re.M).group(0)
    wrapper = re.search(r'^restic_\(\) \{.*?^\}', script, re.M | re.S).group(0)
    return log, fake, die, wrapper


@pytest.mark.parametrize('call', ['forget --keep-last 1', '--no-lock forget', 'prune',
                                  '--no-lock prune --dry-run'])
def test_the_restic_wrapper_refuses_forget_and_prune(tmp_path, call):
    log, fake, die_, restic_ = _restic_wrapper(tmp_path)
    prog = '\n'.join([
        'BACKUP_LIMIT_UPLOAD_KIB=1 BACKUP_LIMIT_DOWNLOAD_KIB=1 BACKUP_SFTP_COMMAND=',
        f'RESTIC_BIN={fake}', die_, restic_, f'restic_ {call}', 'echo reached'])
    out = subprocess.run(['bash', '-c', prog], capture_output=True, text=True, timeout=30)
    assert out.returncode != 0
    assert 'would delete snapshots' in out.stderr
    assert 'reached' not in out.stdout
    assert not log.exists()
    # Anything else passes through.
    prog = prog.replace(f'restic_ {call}', 'restic_ --no-lock snapshots --json')
    out = subprocess.run(['bash', '-c', prog], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0 and 'reached' in out.stdout
    assert 'snapshots --json' in log.read_text()


@needs_flock
def test_the_daily_check_only_checks(tmp_path):
    log, fake, _, _ = _restic_wrapper(tmp_path)
    env = _shell_env(tmp_path, RESTIC_BIN=str(fake))
    out = _run('check', env, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    calls = log.read_text().splitlines()
    assert len(calls) == 1 and ' check --read-data-subset=1%' in calls[0], calls


def test_list_reads_only(tmp_path):
    log, fake, _, _ = _restic_wrapper(tmp_path)
    out = _run('list', _shell_env(tmp_path, RESTIC_BIN=str(fake)), timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    assert 'snapshots: 0' in out.stdout
    calls = log.read_text().splitlines()
    assert len(calls) == 1 and '--no-lock snapshots' in calls[0], calls


# ---------------------------------------------------------------- against MongoDB

needs_mongo = pytest.mark.needs_mongo
_skip_mongo = pytest.mark.skipif(not MONGO, reason='SEGQUEUE_TEST_MONGO is not set')


def _sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def girder(tmp_path):
    """A synthetic Girder database and filesystem assetstore."""
    pymongo = pytest.importorskip('pymongo')
    from bson import ObjectId

    name = 'segqueue_backup_test_' + uuid.uuid4().hex[:8]
    uri = MONGO.rstrip('/') + '/' + name
    client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=5000)
    db = client[name]
    store_root = tmp_path / 'assetstore'
    store_root.mkdir()
    store_id = ObjectId()
    db['assetstore'].insert_one({'_id': store_id, 'name': 'store', 'type': 0,
                                 'root': str(store_root)})
    pool = ObjectId()
    db['collection'].insert_many([{'_id': pool, 'name': 'CCTA-Pool'},
                                  {'_id': ObjectId(), 'name': 'SegQueue'}])
    made = {}

    def add_file(label, data, base=None, write=True):
        fid, item = ObjectId(), ObjectId()
        rel = '%s/%s/%s' % (fid.binary.hex()[:2], fid.binary.hex()[2:4], fid.binary.hex())
        if write:
            os.makedirs(os.path.dirname(store_root / rel), exist_ok=True)
            (store_root / rel).write_bytes(data)
        db['item'].insert_one({'_id': item, 'name': label,
                               'baseParentType': 'collection', 'baseParentId': base})
        db['file'].insert_one({'_id': fid, 'itemId': item, 'assetstoreId': store_id,
                               'path': rel, 'size': len(data), 'name': label})
        made[label] = SimpleNamespace(id=fid, path=str(store_root / rel), data=data)
        return fid

    ct = add_file('ct.nii.gz', b'CT' * 4096)
    region = add_file('region.nii.gz', b'RG' * 2048)
    seed = add_file('seed.seg.nrrd', b'seed-bytes')
    prelabel = add_file('prelabel.seg.nrrd', b'prelabel-bytes')
    old_prelabel = add_file('prelabel-v0.seg.nrrd', b'older-prelabel')
    big_prelabel = add_file('big-prelabel.seg.nrrd', b'x' * (2 * 1024 * 1024))
    pooled_seed = add_file('pool-seed.seg.nrrd', b'in-the-pool', base=pool)
    case1, case2 = ObjectId(), ObjectId()
    db['segqueue14_case'].insert_many([
        {'_id': case1, 'name': 'c1', 'fileId': ct, 'regionFileId': region,
         'seedFileId': seed, 'prelabelFileId': prelabel,
         'prelabelHistory': [{'prelabelFileId': old_prelabel}]},
        {'_id': case2, 'name': 'c2', 'fileId': ObjectId(), 'seedFileId': pooled_seed,
         'prelabelFileId': big_prelabel},
    ])
    subs = []
    for i, role in enumerate(['annotator', 'annotator', 'reviewer']):
        data = ('submission-%d' % i).encode() * 100
        fid = add_file('sub%d.seg.nrrd' % i, data)
        subs.append({'_id': ObjectId(), 'assignmentId': ObjectId(), 'caseId': case1,
                     'fileId': fid, 'checksum': _sha(data), 'authorRole': role})
    db['segqueue14_submission'].insert_many(subs)
    old = add_file('old-sub.seg.nrrd', b'old-queue')
    db['segqueue_submission'].insert_one({'_id': ObjectId(), 'assignmentId': ObjectId(),
                                          'fileId': old, 'checksum': _sha(b'old-queue')})
    yield SimpleNamespace(uri=uri, db=db, files=made, store=store_root, add_file=add_file,
                          case=case1, client=client)
    client.drop_database(name)


@needs_mongo
@_skip_mongo
def test_dump_takes_submissions_and_small_labels_but_never_ct(girder, tmp_path):
    out = tmp_path / 'dump'
    assert sb.dump(girder.uri, str(out), max_extra_bytes=1024 * 1024) == 0
    manifest = json.loads((out / 'manifest.json').read_text())
    kinds = sorted(f['kind'] for f in manifest['files'])
    assert kinds == ['old-submission', 'prelabel', 'prelabel', 'revision', 'seed',
                     'submission', 'submission']
    listed = (out / 'files.txt').read_text().split('\n')
    f = girder.files
    for label in ('ct.nii.gz', 'region.nii.gz', 'pool-seed.seg.nrrd', 'big-prelabel.seg.nrrd'):
        assert f[label].path not in listed, label
    for label in ('sub0.seg.nrrd', 'sub2.seg.nrrd', 'old-sub.seg.nrrd', 'seed.seg.nrrd',
                  'prelabel-v0.seg.nrrd'):
        assert f[label].path in listed, label
    assert manifest['excludedCt'] == 1           # the seed filed under CCTA-Pool
    assert [s['kind'] for s in manifest['skipped']] == ['prelabel']
    assert manifest['missing'] == []
    # The database: every collection, uncompressed BSON, mongodump's layout.
    from bson import decode_file_iter
    with open(out / manifest['database'] / 'segqueue14_submission.bson', 'rb') as handle:
        assert len(list(decode_file_iter(handle))) == 3
    assert manifest['documents'] == sum(manifest['collections'].values())
    assert not (tmp_path / 'dump.tmp').exists()


@needs_mongo
@_skip_mongo
def test_a_ct_is_excluded_even_when_a_submission_points_at_it(girder, tmp_path):
    from bson import ObjectId
    girder.db['segqueue14_submission'].insert_one(
        {'_id': ObjectId(), 'assignmentId': ObjectId(), 'authorRole': 'annotator',
         'fileId': girder.files['ct.nii.gz'].id, 'checksum': ''})
    sb.dump(girder.uri, str(tmp_path / 'dump'), None)
    manifest = json.loads((tmp_path / 'dump' / 'manifest.json').read_text())
    assert girder.files['ct.nii.gz'].path not in {f['path'] for f in manifest['files']}
    assert manifest['excludedCt'] == 2


@needs_mongo
@_skip_mongo
def test_dump_can_leave_seeds_and_prelabels_out(girder, tmp_path):
    sb.dump(girder.uri, str(tmp_path / 'dump'), max_extra_bytes=0)
    manifest = json.loads((tmp_path / 'dump' / 'manifest.json').read_text())
    assert {f['kind'] for f in manifest['files']} == {'submission', 'revision', 'old-submission'}


@needs_mongo
@_skip_mongo
def test_dump_is_deterministic_so_restic_deduplicates_it(girder, tmp_path):
    sb.dump(girder.uri, str(tmp_path / 'a'), None)
    sb.dump(girder.uri, str(tmp_path / 'b'), None)
    db = json.loads((tmp_path / 'a' / 'manifest.json').read_text())['database']
    for name in os.listdir(tmp_path / 'a' / db):
        a, b = tmp_path / 'a' / db / name, tmp_path / 'b' / db / name
        assert a.read_bytes() == b.read_bytes()


@needs_mongo
@_skip_mongo
def test_a_missing_submission_file_is_reported_and_the_rest_still_dumped(girder, tmp_path):
    from bson import ObjectId
    fid = girder.add_file('lost.seg.nrrd', b'lost', write=False)
    girder.db['segqueue14_submission'].insert_one(
        {'_id': ObjectId(), 'assignmentId': ObjectId(), 'fileId': fid, 'checksum': _sha(b'lost')})
    assert sb.dump(girder.uri, str(tmp_path / 'dump'), None) == sb.EXIT_MISSING
    manifest = json.loads((tmp_path / 'dump' / 'manifest.json').read_text())
    assert [m['reason'] for m in manifest['missing']] == ['not on disk']
    assert len([f for f in manifest['files'] if f['kind'] == 'submission']) == 2


def _fake_restore(girder, tmp_path):
    """A dump plus copies of its files laid out the way `restic restore` lays them out."""
    dump = tmp_path / 'dump'
    sb.dump(girder.uri, str(dump), None)
    restored = tmp_path / 'restored'
    for f in json.loads((dump / 'manifest.json').read_text())['files']:
        copy = restored / f['path'].lstrip('/')
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f['path'], copy)
    return dump, restored


@needs_mongo
@_skip_mongo
def test_verify_finds_every_submission_and_catches_a_bad_copy(girder, tmp_path):
    dump, restored = _fake_restore(girder, tmp_path)
    assert sb.verify(str(dump), str(restored)) == 0
    victim = restored / girder.files['sub1.seg.nrrd'].path.lstrip('/')
    victim.write_bytes(b'corrupted')
    assert sb.verify(str(dump), str(restored)) == 1
    victim.unlink()
    assert sb.verify(str(dump), str(restored)) == 1


@needs_mongo
@_skip_mongo
def test_verify_refuses_to_load_into_the_live_server(girder, tmp_path):
    dump, restored = _fake_restore(girder, tmp_path)
    with pytest.raises(SystemExit, match='live server'):
        sb.verify(str(dump), str(restored), scratch_uri=MONGO, live_uri=girder.uri)


# ---------------------------------------------------------------- the round trip, with restic

def _restic_version():
    if not RESTIC:
        return (0,)
    out = subprocess.run([RESTIC, 'version'], capture_output=True, text=True).stdout
    m = re.match(r'restic (\d+)\.(\d+)', out)
    return (int(m.group(1)), int(m.group(2))) if m else (0,)


_skip_restic = pytest.mark.skipif(_restic_version() < (0, 17),
                                  reason='restic >= 0.17 (--insecure-no-password) is not installed')


def _restic(env, *args):
    # No password: the repository is unencrypted by the lead's decision on #283.
    return subprocess.run([RESTIC, '--insecure-no-password', *args],
                          env=dict(os.environ, **env), capture_output=True, text=True, timeout=120)


@needs_mongo
@_skip_mongo
@_skip_restic
@pytest.mark.parametrize('scratch', ['bson', 'mongo'])
def test_round_trip_dump_snapshot_restore_and_check(girder, tmp_path, scratch):
    if scratch == 'mongo' and not SCRATCH_MONGO:
        pytest.skip('SEGQUEUE_TEST_SCRATCH_MONGO is not set')
    env = _shell_env(tmp_path, GIRDER_MONGO_URI=girder.uri,
                     BACKUP_SCRATCH_MONGO=SCRATCH_MONGO if scratch == 'mongo' else '')
    assert _restic(env, 'init').returncode == 0

    first = _run('run', env)
    assert first.returncode == 0, first.stdout + first.stderr
    assert not (tmp_path / 'state' / 'dump').exists()      # removed once shipped

    # An hour later: one more submission. Only it is new.
    from bson import ObjectId
    data = b'the next hour' * 50
    fid = girder.add_file('sub3.seg.nrrd', data)
    girder.db['segqueue14_submission'].insert_one(
        {'_id': ObjectId(), 'assignmentId': ObjectId(), 'fileId': fid, 'checksum': _sha(data)})
    second = _run('run', env)
    assert second.returncode == 0, second.stdout + second.stderr
    assert '(parent ' in second.stdout

    snaps = json.loads(_restic(env, 'snapshots', '--json').stdout)
    assert len(snaps) == 2
    listing = _restic(env, 'ls', 'latest').stdout
    assert girder.files['sub0.seg.nrrd'].path in listing
    assert girder.files['ct.nii.gz'].path not in listing
    assert girder.files['region.nii.gz'].path not in listing

    drill = _run('restore-test', env)
    assert drill.returncode == 0, drill.stdout + drill.stderr
    assert '5 of 5 submission files present with matching checksums' in drill.stdout
    assert 'restore test passed' in drill.stdout
    if scratch == 'mongo':
        assert 'loaded' in drill.stdout and 'scratch database' in drill.stdout
    assert not (tmp_path / 'state' / 'restore-test').exists()   # scratch copy removed

    status = _run('status', env)
    assert status.returncode == 0, status.stdout + status.stderr
    assert 'snapshots: 2' in status.stdout
    assert 'newest snapshot is 0.0 hours old' in status.stdout
    assert 'last successful run is 0.0 hours old' in status.stdout

    listed = _run('list', env)
    assert listed.returncode == 0, listed.stdout + listed.stderr
    assert 'snapshots: 2' in listed.stdout
    assert 'gaps longer than 1 h between consecutive snapshots: 0' in listed.stdout

    check = _run('check', env)
    assert check.returncode == 0, check.stdout + check.stderr
    assert len(json.loads(_restic(env, 'snapshots', '--json').stdout)) == 2   # none deleted


@needs_mongo
@_skip_mongo
@_skip_restic
def test_status_fails_when_the_last_successful_run_is_too_old(girder, tmp_path):
    env = _shell_env(tmp_path, GIRDER_MONGO_URI=girder.uri, BACKUP_MAX_AGE_HOURS='0')
    assert _restic(env, 'init').returncode == 0
    assert _run('run', env).returncode == 0
    status = _run('status', env)
    assert status.returncode != 0
    assert 'the last successful run is older than 0 h' in status.stderr


def _snapshots(env):
    return json.loads(_restic(env, 'snapshots', '--json').stdout) or []


@needs_mongo
@_skip_mongo
@_skip_restic
def test_an_unchanged_hour_adds_no_snapshot_and_any_change_does(girder, tmp_path):
    """D61: unchanged -> no snapshot; a document changed, a file added or a file's
    contents changed -> a snapshot. Nothing is ever deleted."""
    from bson import ObjectId
    env = _shell_env(tmp_path, GIRDER_MONGO_URI=girder.uri)
    assert _restic(env, 'init').returncode == 0
    last_run = tmp_path / 'state' / 'last-run.json'

    first = _run('run', env)
    assert first.returncode == 0, first.stdout + first.stderr
    assert len(_snapshots(env)) == 1
    assert json.loads(last_run.read_text())['result'] == 'snapshot'

    # 1. Unchanged (the manifest's run time differs, nothing else).
    same = _run('run', env)
    assert same.returncode == 0, same.stdout + same.stderr
    assert 'unchanged, no snapshot' in same.stdout
    assert len(_snapshots(env)) == 1
    assert json.loads(last_run.read_text())['result'] == 'unchanged'
    assert not (tmp_path / 'state' / 'dump').exists()

    # 2. A document changed (no file involved).
    girder.db['segqueue14_case'].update_one({'_id': girder.case}, {'$set': {'name': 'c1-renamed'}})
    changed = _run('run', env)
    assert changed.returncode == 0, changed.stdout + changed.stderr
    assert 'unchanged' not in changed.stdout
    assert len(_snapshots(env)) == 2
    assert _run('run', env).returncode == 0 and len(_snapshots(env)) == 2

    # 3. A file added (a new submission).
    data = b'added later' * 40
    fid = girder.add_file('sub-new.seg.nrrd', data)
    girder.db['segqueue14_submission'].insert_one(
        {'_id': ObjectId(), 'assignmentId': ObjectId(), 'fileId': fid, 'checksum': _sha(data)})
    added = _run('run', env)
    assert added.returncode == 0, added.stdout + added.stderr
    assert len(_snapshots(env)) == 3
    assert girder.files['sub-new.seg.nrrd'].path in _restic(env, 'ls', 'latest').stdout

    # 4. A backed-up file's contents changed in place, database untouched.
    seed = girder.files['seed.seg.nrrd'].path
    with open(seed, 'wb') as handle:
        handle.write(b'SEED-BYTES')                    # same size, new bytes
    st = os.stat(seed)
    os.utime(seed, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))
    rewritten = _run('run', env)
    assert rewritten.returncode == 0, rewritten.stdout + rewritten.stderr
    assert len(_snapshots(env)) == 4

    # And quiet again.
    assert 'unchanged, no snapshot' in _run('run', env).stdout
    assert len(_snapshots(env)) == 4
    tags = [t for s in _snapshots(env) for t in s.get('tags', []) if t.startswith('content-')]
    assert len(set(tags)) == 4
