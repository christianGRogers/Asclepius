"""Crucible, Janus 1-L round 3: the volume ratio that L-A23's grid row reads ("Dice at t* more than 0.03 below 0.934,
with volume ratio >= 0.95"). No Job 0 output holds it: neither the r9 scorer nor decide.py writes a volume.

Per tuning-60 case: predicted vessel voxels (any label > 0) of Janus 0's export at t, over the reference's (the
ImageCAS-X mask, any label > 0), as in r10_dice_check.measure() (Janus 0 at argmax: 0.867 on 140 train labels). Prints
the mean of the per-case ratios and the pooled ratio, at every t given. The tuning 60 ONLY: any other id is refused,
so no locked-100 or sealed label is opened. CPU, login node, a few minutes.

  python vol60.py --thr $W0/thr --icx $J0/icx --t 0.50 $T --out $W0/scores/vol60.json
  python vol60.py --selftest
"""
import argparse
import json
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
LISTS = os.path.join(HERE, '..', 'j1l_r1', 'lists.json')


def nvox(path):
    import nibabel as nib
    return int((np.asarray(nib.load(path).dataobj) > 0).sum())


def run(thr, icx, ts, tuning):
    out = {}
    for t in ts:
        d = os.path.join(thr, f't{t:.2f}')
        ids = sorted(f[:-7] for f in os.listdir(d) if f.endswith('.nii.gz') and f[:-7] in tuning)
        if len(ids) != len(tuning):
            sys.exit(f'[vol60] REFUSING: {len(ids)} of the {len(tuning)} tuning cases in {d}')
        r = []; P = G = 0
        for c in ids:
            p = nvox(os.path.join(d, c + '.nii.gz')); g = nvox(os.path.join(icx, f'{int(c[1:]) + 1}.coronary.nii.gz'))
            r.append(p / g); P += p; G += g
        out[f'{t:.2f}'] = {'n': len(ids), 'mean_case_ratio': round(float(np.mean(r)), 4),
                           'pooled_ratio': round(P / G, 4)}
    return out


def selftest():
    import nibabel as nib
    with tempfile.TemporaryDirectory() as W:
        os.makedirs(f'{W}/thr/t0.50'); os.makedirs(f'{W}/icx')
        g = np.zeros((10, 10, 10), np.uint8); g[:, :, :4] = 1
        p = np.zeros_like(g); p[:, :, :3] = 2
        tun = ['c0005', 'c0007']
        for c in tun:
            nib.save(nib.Nifti1Image(g, np.eye(4)), f'{W}/icx/{int(c[1:]) + 1}.coronary.nii.gz')
            nib.save(nib.Nifti1Image(p, np.eye(4)), f'{W}/thr/t0.50/{c}.nii.gz')
        r = run(f'{W}/thr', f'{W}/icx', [0.5], set(tun))
        assert r['0.50']['pooled_ratio'] == 0.75 and r['0.50']['mean_case_ratio'] == 0.75, r
        try:
            run(f'{W}/thr', f'{W}/icx', [0.5], set(tun + ['c0009'])); raise RuntimeError('missing case not refused')
        except SystemExit as e:
            assert 'REFUSING' in str(e)
    print('[vol60] self-test passed: ratio 0.75 on a 3/4 phantom; an incomplete set refused')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--thr'); ap.add_argument('--icx'); ap.add_argument('--t', type=float, nargs='+')
    ap.add_argument('--out'); ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    tuning = set(json.load(open(LISTS))['tuning60'])
    r = run(a.thr, a.icx, a.t, tuning)
    if a.out:
        json.dump(r, open(a.out, 'w'), indent=1)
    print(json.dumps(r, indent=1))


if __name__ == '__main__':
    main()
