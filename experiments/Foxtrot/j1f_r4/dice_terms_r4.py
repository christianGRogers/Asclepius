"""Janus 1-F round 4 (Foxtrot): `j1f_r2/dice_terms.py` re-run with D54's and D56's label sets in place of D47 Q3's
"complete" flag (which D54 removed). CPU; D45's 620 TRAINING labels only.

Round 2 built its extended-read sample WITHOUT a complete flag, so the LAD group's voxels were the set
{LAD-group, S1}. That rule no longer exists. The same sample now takes one of two forms:
  D54  the read draws S1 (a branch class), so every undrawn branch is absent: the LAD group is the singleton
       LAD-group, the drawn tube is the singleton S1;
  D56  the read is extended but draws no branch: the septal stays in the LAD channel, so tube and LAD group are both
       the set {LAD-group, S1} (four-class treatment of the branch labels).
The ImageCAS-X sample is unchanged (F-A21's band set {bg, S1} near the LAD). Scenarios and channels are round 2's:
A right, B miss, C sprawl (S1 at 0.5 on every LAD-group voxel), D intrude (OM1 at 0.5 there).
Usage: python dice_terms_r4.py <icx620_dir> <out.json> [n_cases]
"""
import json
import os
import sys

import numpy as np
import nibabel as nb
from scipy import ndimage as ndi

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '../j1f_r2')]
import dice_terms as DT  # noqa: E402
import labels_r2 as L  # noqa: E402
from pass1 import TRAIN  # noqa: E402

C, W = DT.C, DT.W


def case(path):
    cid = 'c%04d' % (int(os.path.basename(path).split('.')[0]) - 1); assert cid in TRAIN
    im = nb.load(path); z = np.array(im.header.get_zooms()[:3], float)
    raw = np.asarray(im.dataobj).astype(np.uint8)
    lab, _ = L.map13(raw[L.crop(raw, 4)], z)
    lad = lab == 2
    pts = np.argwhere(lad); c0 = pts[len(pts) // 3]
    h = np.round(32 / z).astype(int)
    sl = tuple(slice(max(c - hh, 0), c + hh) for c, hh in zip(c0, h))
    lab = lab[sl]; lad = lab == 2
    grp = np.isin(lab, [2, 5, 6, 7]); om1 = lab == 8; oth = (lab > 0) & ~grp & ~om1 & (lab != 255)
    dS = ndi.distance_transform_edt(~lad, sampling=z)
    p0 = np.argwhere(lad)[np.argmin(np.linalg.norm((np.argwhere(lad) - np.array(lab.shape) / 2) * z, axis=1))] * z
    u = -(np.argwhere(lab > 0).mean(0) * z - p0); u = u / (np.linalg.norm(u) + 1e-9)
    grid = np.stack(np.meshgrid(*[np.arange(s) * zz for s, zz in zip(lab.shape, z)], indexing='ij'), -1)
    v = grid - p0; t = np.clip(v @ u, 0, 30)
    tube = (np.linalg.norm(v - t[..., None] * u, axis=-1) <= .6) & (lab == 0) & ((v @ u) > 0) & ((v @ u) <= 30)
    n = lab.size
    f = lambda m: m.reshape(-1)  # noqa: E731
    base = np.zeros((C, n)); base[0] = 1 - 4e-4; base[1:] = 1e-4

    def put(P, m, k, val):
        mm = f(m); P[:, mm] = (1 - val) / (C - 1); P[k, mm] = val
    P0 = base.copy(); put(P0, grp, 1, .9); put(P0, om1, 3, .9); put(P0, oth, 4, .9)
    S_icx = np.zeros((C, n), bool)
    S_icx[0] = f(lab == 0); S_icx[2] |= f((lab == 0) & (dS <= W))
    S_icx[1] = f(grp); S_icx[3] = f(om1); S_icx[4] = f(oth); S_icx[:, f(lab == 255)] = True
    # round 2 (no flag): tube singleton S1, LAD group {LAD-group, S1}
    S_v2 = S_icx.copy(); S_v2[:, f(tube)] = False; S_v2[2, f(tube)] = True; S_v2[2, f(grp)] = True
    # D54: tube singleton S1, LAD group singleton (S1 confirmed absent elsewhere; other branches likewise)
    S_54 = S_icx.copy(); S_54[:, f(tube)] = False; S_54[2, f(tube)] = True
    # D56: no branch drawn -> the septal is inside the LAD channel; tube and LAD group are {LAD-group, S1}
    S_56 = S_icx.copy(); S_56[:, f(tube)] = False; S_56[1, f(tube)] = True; S_56[2, f(tube)] = True
    S_56[2, f(grp)] = True
    PA = P0.copy(); put(PA, tube, 2, .9)
    PB = P0.copy(); put(PB, tube, 1, .9)
    g = f(grp)
    PC = P0.copy(); PC[2, g] = .5; PC[1, g] = .4; PC[0, g] = .1 / 3; PC[3, g] = .1 / 3; PC[4, g] = .1 / 3; put(PC, tube, 2, .9)
    PD = P0.copy(); PD[3, g] = .5; PD[1, g] = .4; PD[0, g] = .1 / 3; PD[2, g] = .1 / 3; PD[4, g] = .1 / 3; put(PD, tube, 2, .9)
    sc = (('A_right', PA), ('B_miss', PB), ('C_sprawl', PC), ('D_intrude', PD))
    return {'case': cid, 'tube_vox': int(tube.sum()),
            **{k: {s: DT.terms(P, Sx) for s, P in sc} for k, Sx in (('v2_unflagged', S_v2), ('D54', S_54),
                                                                    ('D56', S_56))}}


if __name__ == '__main__':
    d, outp = sys.argv[1], sys.argv[2]; k = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    files = sorted((x for x in os.listdir(d) if x.endswith('.coronary.nii.gz')), key=lambda s: int(s.split('.')[0]))
    files = [x for x in files if 'c%04d' % (int(x.split('.')[0]) - 1) in TRAIN][:k]
    res = [case(os.path.join(d, x)) for x in files]
    names = ['LADgrp', 'S1', 'OM1', 'other']
    summ = {}
    for smp in ('v2_unflagged', 'D54', 'D56'):
        for s in res[0][smp]:
            summ[f'{smp}:{s}'] = {opt: dict(zip(names, np.mean([r[smp][s][opt] for r in res], 0).round(4).tolist()))
                                  for opt in ('leaf', 'ignore', 'merged')}
            summ[f'{smp}:{s}']['ce'] = round(float(np.mean([r[smp][s]['ce'] for r in res])), 5)
    json.dump({'cases': res, 'mean': summ}, open(outp, 'w'), indent=1)
    for k2, v in summ.items():
        print(k2, 'leaf S1 loss', v['leaf']['S1'], 'leaf LADgrp', v['leaf']['LADgrp'], 'ce', v['ce'])
