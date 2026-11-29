"""Janus 1-F round 4 (Delta): Foxtrot's round-2 Dice-term test (experiments/Foxtrot/j1f_r2/dice_terms.py) with D47 Q3's
"complete" flag replaced by D54 and D56 (CPU; 620 training labels only, scripted predictions, no network).

Foxtrot's extended-read sample assumed an UNMARKED group: the LAD group's voxels were the set {LAD-group, S1}. Under
D54 there is no unmarked group. Three pool-read samples replace it, on the same 64 mm patch and the same 30 mm,
0.6 mm synthetic septal:
  D54      the septal drawn: tube = {S1}; LAD group = {LAD-group}; background = {bg} (S1-S3 confirmed absent; no band);
  D54miss  a D54 read whose annotator drew another branch but not this visible septal: tube = {bg} (confirmed absent);
  D56      an extended read with no branch drawn: LAD group = {LAD-group, S1}; background within W of the LAD =
           {bg, S1} (the band), tube included (not drawn).
ImageCAS-X's sample is Foxtrot's, unchanged (LAD group singleton; background within W = {bg, S1}).
Channels: 0 bg, 1 LAD-group, 2 S1, 3 OM1, 4 other traced. Scenarios as Foxtrot's: A right, B miss, C sprawl, D intrude.
Reported per sample and scenario: the leaf / ignore / merged Dice loss per class and the marginal CE (Foxtrot's
`terms`, imported unchanged).
Usage: python dice_terms_r4.py <icx_seg_dir> <out.json> [n_cases=10]
"""
import json, os, sys
import numpy as np, nibabel as nb
from scipy import ndimage as ndi

HERE = os.path.dirname(os.path.abspath(__file__))
FOX = os.path.join(HERE, '..', '..', 'Foxtrot', 'j1f_r2')
sys.path.insert(0, FOX)
import labels_r2 as L  # noqa: E402
from pass1 import TRAIN  # noqa: E402  (pin-checked 620)
from dice_terms import terms, C, W  # noqa: E402  Foxtrot's own functions and constants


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
    f = lambda m: m.reshape(-1)
    base = np.zeros((C, n)); base[0] = 1 - 4e-4; base[1:] = 1e-4

    def put(P, m, k, val):
        mm = f(m); P[:, mm] = (1 - val) / (C - 1); P[k, mm] = val
    P0 = base.copy(); put(P0, grp, 1, .9); put(P0, om1, 3, .9); put(P0, oth, 4, .9)
    single = np.zeros((C, n), bool)
    single[0] = f(lab == 0); single[1] = f(grp); single[3] = f(om1); single[4] = f(oth); single[:, f(lab == 255)] = True
    S_icx = single.copy(); S_icx[2] |= f((lab == 0) & (dS <= W))
    S_d54 = single.copy(); S_d54[:, f(tube)] = False; S_d54[2, f(tube)] = True
    S_miss = single.copy()                                  # tube stays {bg}: confirmed absent
    S_d56 = S_icx.copy(); S_d56[2, f(grp)] = True           # parent = {LAD-group, S1}; band {bg, S1}
    PA = P0.copy(); put(PA, tube, 2, .9)
    PB = P0.copy(); put(PB, tube, 1, .9)
    g = f(grp)
    PC = P0.copy(); PC[2, g] = .5; PC[1, g] = .4; PC[0, g] = .1 / 3; PC[3, g] = .1 / 3; PC[4, g] = .1 / 3; put(PC, tube, 2, .9)
    PD = P0.copy(); PD[3, g] = .5; PD[1, g] = .4; PD[0, g] = .1 / 3; PD[2, g] = .1 / 3; PD[4, g] = .1 / 3; put(PD, tube, 2, .9)
    sc = (('A_right', PA), ('B_miss', PB), ('C_sprawl', PC), ('D_intrude', PD))
    out = {'case': cid, 'tube_vox': int(tube.sum()), 'n': n}
    for nm, S in (('D54', S_d54), ('D54miss', S_miss), ('D56', S_d56), ('icx', S_icx)):
        out[nm] = {k: terms(P, S) for k, P in sc}
    return out


if __name__ == '__main__':
    d, outp = sys.argv[1], sys.argv[2]; k = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    files = sorted((f for f in os.listdir(d) if f.endswith('.coronary.nii.gz')), key=lambda s: int(s.split('.')[0]))
    files = [f for f in files if 'c%04d' % (int(f.split('.')[0]) - 1) in TRAIN][:k]
    res = [case(os.path.join(d, f)) for f in files]
    names = ['LADgrp', 'S1', 'OM1', 'other']
    summ = {}
    for smp in ('D54', 'D54miss', 'D56', 'icx'):
        for scn in res[0][smp]:
            summ[f'{smp}:{scn}'] = {opt: dict(zip(names, np.mean([r[smp][scn][opt] for r in res], 0).round(4).tolist()))
                                    for opt in ('leaf',)}
            summ[f'{smp}:{scn}']['ce'] = round(float(np.mean([r[smp][scn]['ce'] for r in res])), 5)
    json.dump({'cases': res, 'mean': summ}, open(outp, 'w'), indent=1)
    for k2, v in summ.items():
        print(k2, v)
