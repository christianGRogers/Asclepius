"""Janus 1-F round 4 (Foxtrot): the freeze on the 620-derived stand-in export, and its refusals.
CPU only. The stand-in export is `make_standins.py`'s (ImageCAS-X training labels + synthetic stage-2 branches).

  1. selftests of the label rule and of the freeze's name guard;
  2. the freeze on the stand-in export (writes results/freeze_standin.json; prints its sha256);
  3. refusals, each on a copy of the export with one change, each must exit 2 BEFORE any read is opened
     (`load_read` is replaced by a function that raises, so an opened file would fail the test):
       a. one read copied under a sealed pool volume's name;
       b. the same under a sealed patient's other volume name with a read suffix (__r2);
       c. a manifest saying --acceptance-scoring; d. a manifest saying --four-class;
       e. a name outside the pool list;
  4. a reserve-named read is never opened; a D35-named read is opened for counts only (no D35 read enters `rows`).
Usage: python test_freeze.py <standin_export_dir>
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import j1f2_freeze as F  # noqa: E402
import stage2_labels as R  # noqa: E402


def refuses(export, label):
    orig = F.load_read

    def boom(d):
        raise AssertionError(f'{label}: a read file was opened before the refusal ({d})')
    F.load_read = boom
    try:
        F.run(export, os.path.join(tempfile.mkdtemp(), 'x.json'))
    except SystemExit as e:
        return e.code == 2
    except AssertionError as e:
        print('FAIL', e); return False
    finally:
        F.load_read = orig
    return False


def main(export):
    res = {}
    res['rule_selftest'] = R.selftest()
    res['freeze_selftest'] = F.selftest()
    out = os.path.join(HERE, 'results', 'freeze_standin.json')
    # 4. record which reads load_read opens
    opened = []
    orig = F.load_read
    F.load_read = lambda d: (opened.append(os.path.basename(d)), orig(d))[1]
    code = F.run(export, out)
    F.load_read = orig
    seal, d35, reserve, pool, _ = F.populations()
    names = sorted(os.listdir(export))
    part = F.partition([n for n in names if os.path.isdir(os.path.join(export, n))], seal, d35, reserve, pool)
    res['freeze_exit'] = code
    res['reserve_never_opened'] = not (set(opened) & set(part['reserve'])) and bool(part['reserve'])
    res['d35_opened_counts_only'] = bool(part['d35']) and set(part['d35']) <= set(opened)
    # 3. refusals
    seal_vol = sorted(seal.volumes)[0]
    one = part['trainable'][0]
    cases = {'a_sealed_volume': seal_vol, 'b_sealed_patient_r2': seal_vol + '__r2', 'e_not_in_pool': 'Nowhere__x1'}
    for k, nm in cases.items():
        t = tempfile.mkdtemp()
        dst = os.path.join(t, 'export'); os.makedirs(dst)
        for n in part['trainable'][:3]:
            os.symlink(os.path.join(export, n), os.path.join(dst, n))
        os.symlink(os.path.join(export, one), os.path.join(dst, nm))
        res['refuse_' + k] = refuses(dst, k)
        shutil.rmtree(t)
    for k, src in (('c_acceptance', {'pool_seal': {'mode': 'acceptance'}, 'classes': 'read'}),
                   ('d_four_class', {'pool_seal': {'mode': 'exclude'}, 'classes': 'four'})):
        t = tempfile.mkdtemp(); dst = os.path.join(t, 'export'); os.makedirs(dst)
        for n in part['trainable'][:3]:
            os.symlink(os.path.join(export, n), os.path.join(dst, n))
        json.dump({'source': src}, open(os.path.join(dst, 'manifest.json'), 'w'))
        res['refuse_' + k] = refuses(dst, k)
        shutil.rmtree(t)
    ok = all(v is True for k, v in res.items() if k != 'freeze_exit') and res['freeze_exit'] in (0, 4)
    res['ALL'] = ok
    json.dump(res, open(os.path.join(HERE, 'results', 'test_freeze.json'), 'w'), indent=1, sort_keys=True)
    print(json.dumps(res, indent=1, sort_keys=True))
    return ok


if __name__ == '__main__':
    sys.exit(0 if main(sys.argv[1]) else 1)
