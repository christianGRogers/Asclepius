"""Janus 1-F round 4 (Delta): test the J1F-2 freeze on the 620-derived stand-in export (make_standins.py).

Checks:
  1. the freeze's self-test (rules, run length, gaps, and the sealed / locked-id / acceptance refusals, D35 excluded);
  2. every stand-in read gets the trained form its generator meant (D54, D56, four, quarantine);
  3. the freeze runs end to end on the stand-in export and writes the frozen block;
  4. it is deterministic: a second run writes a byte-identical output file;
  4b. without the planted far islands, L2d holds at 30 mm (with them, it must STOP);
  5. a copy of the export with one sealed-pool name added is refused (exit 3) before any mask is read;
  6. a copy with one locked-100 id added is refused (exit 3).
Usage: python test_freeze.py <standin_export_dir> <workdir>
"""
import json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import j1f2_freeze as F  # noqa: E402

EXPECT = {'D54': 'D54', 'D54_nostage1': 'D54', 'D54_far': 'D54', 'D56_plaque': 'D56', 'D56_speck': 'D56',
          'residue': 'quarantine', 'four': 'four'}


def run(export, out):
    p = subprocess.run([sys.executable, os.path.join(HERE, 'j1f2_freeze.py'), '--export', export, '--out', out,
                        '--np', '3'], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def main(export, work):
    os.makedirs(work, exist_ok=True)
    F.selftest()
    o1, o2 = os.path.join(work, 'freeze_a.json'), os.path.join(work, 'freeze_b.json')
    rc, txt = run(export, o1)
    print(txt)
    assert rc == 0, txt
    assert json.load(open(o1))['frozen']['L2d_mm'] is None, 'planted far islands in 5 of 40 D54 reads must STOP L2d'
    rows = [json.loads(l) for l in open(o1 + '.reads.jsonl')]
    bad = []
    for r in rows:
        want = EXPECT[json.load(open(os.path.join(export, r['read'], 'read.json')))['standin_form']]
        if r['form'] != want:
            bad.append((r['read'], r['form'], want))
    print(f'forms: {len(rows) - len(bad)} of {len(rows)} as generated; mismatches {bad}')
    assert not bad
    rc, _ = run(export, o2)
    assert rc == 0
    same = open(o1, 'rb').read() == open(o2, 'rb').read()
    print('deterministic (byte-identical second run):', same)
    assert same
    # 4b. the same export without the reads with a planted far island: L2d must hold at 30 mm
    clean = os.path.join(work, 'export_clean')
    shutil.rmtree(clean, ignore_errors=True); os.makedirs(clean)
    shutil.copy(os.path.join(export, 'manifest.json'), clean)
    nfar = 0
    for n in sorted(os.listdir(export)):
        if not os.path.isdir(os.path.join(export, n)):
            continue
        if json.load(open(os.path.join(export, n, 'read.json')))['standin_form'] == 'D54_far':
            nfar += 1; continue
        os.symlink(os.path.join(export, n), os.path.join(clean, n))
    rc, txt = run(clean, os.path.join(work, 'freeze_clean.json'))
    print(f'--- without the {nfar} planted-far-island reads ---'); print(txt)
    fz = json.load(open(os.path.join(work, 'freeze_clean.json')))['frozen']
    assert rc == 0 and fz['L2d_mm'] == 30, fz
    shutil.rmtree(clean)
    from segtrain import pool_seal
    import janus1f.split as J1S
    for what, name in (('sealed', sorted(pool_seal.load_pool_seal().volumes)[0]),
                       ('locked', 'Standin__' + J1S.load()['locked100'][0])):
        cp = os.path.join(work, f'export_{what}')
        shutil.rmtree(cp, ignore_errors=True)
        os.makedirs(cp)
        shutil.copy(os.path.join(export, 'manifest.json'), cp)
        for n in sorted(os.listdir(export))[:3]:
            if os.path.isdir(os.path.join(export, n)):
                os.symlink(os.path.join(export, n), os.path.join(cp, n))
        os.makedirs(os.path.join(cp, name, 'segmentations'))          # empty: refused before any mask is opened
        rc, txt = run(cp, os.path.join(work, f'freeze_{what}.json'))
        print(f'{what}: exit {rc}: {txt.strip().splitlines()[-1]}')
        assert rc == 3 and 'REFUSE' in txt
        shutil.rmtree(cp)
    print('test_freeze: ALL PASS')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
