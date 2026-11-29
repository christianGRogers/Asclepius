"""Janus 1-F round 4 (Foxtrot): a 620-derived stand-in for a SegQueue14 training export, to test the J1F-2 freeze.
CPU; D45's 620 TRAINING labels only (shard 0/8 of `j1f_r3/fetch_620.py`, 78 cases; as many are used as there are
names below, 55 with seed 4). No pool read exists here.

Each ImageCAS-X training case becomes one or two "reads" in the export layout (`<name>/segmentations/<class>.nii.gz`,
`<name>/read.json`; no CT is written, the freeze never opens one):
  * vessels and stage-1 branches from the scorer of record's `stage1_labels` (D1-D3, OM1, OM2, Ramus, PDA, PLB);
  * synthetic stage-2 branches: S1-S3 leave the LAD at 15/30/45 % of its arc towards the nearest PDA voxel
    (15-45 mm, r 0.6-0.9 mm); Conus off the proximal RCA (15-30 mm), RMA off the mid RCA (20-40 mm), SN off the
    proximal RCA (70 %) or proximal LCx (15-25 mm), each aimed away from the tree's centroid. Half the reads paint the
    ostium over the parent as well (D47 Q4);
  * reader 1: D54 (70 %, each branch drawn with p = 0.92), D56 (15 %: only a calcified-plaque stroke) or four-class
    (15 %); 3 % carry a seed copy in D2, 5 % a 3-voxel OM2 speck, 20 % legacy D47 Q3 ticks (ignored by D54);
  * reader 2 on 45 % of cases (D54): each branch dropped with p = 0.10, S1/S2 swapped with p = 0.08, each synthetic
    branch re-drawn with its length x U(0.7, 1.1).
Names are trainable SegQueue14 pool volumes (not sealed, not D35, not reserve; one patient each, spread over sources),
so the freeze's guards run unmodified; 4 cases are written under D35 names and 2 under reserve names, and one ImageCHD
name tests the D29 geometry exclusion. The labels are ImageCAS-X's: nothing here is a pool read.
Usage: python make_standins.py <icx620_dir> <out_export_dir> [seed] [n_proc]
"""
import json
import os
import sys

import nibabel as nib
import numpy as np
from scipy import ndimage as ndi

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '../j1f_r3'), os.path.join(HERE, '../j1f_r2')]
import j1f2_freeze as F  # noqa: E402
import stage2_labels as R  # noqa: E402
S = R.S
from segtrain import pool_seal  # noqa: E402
import labels_r2 as L  # noqa: E402  (crop only)
from stage2_falsefail import arc_from, ostium_end, tube_voxels, inside  # noqa: E402
from segqueue14 import labels as SQ  # noqa: E402

SPLIT = os.path.join(F.ROOT, 'configs', 'janus1', 'split-2026-11.json')


def names_for(n, seed):
    seal, d35, reserve, pool, suspect = F.populations()
    free = sorted(s for s in pool if not seal.is_sealed(s) and pool_seal.ingest_patient(s) not in d35
                  and pool_seal.ingest_patient(s) not in reserve and s not in suspect
                  and not s.startswith(F.D29_SOURCES))
    one, seen = [], set()
    rng = np.random.default_rng(seed)
    for s in rng.permutation(free):
        p = pool_seal.ingest_patient(s)
        if p not in seen:
            seen.add(p); one.append(str(s))
    chd = sorted(s for s in pool if s.startswith('ImageCHD') and not seal.is_sealed(s)
                 and pool_seal.ingest_patient(s) not in d35 and pool_seal.ingest_patient(s) not in reserve)[:1]
    d35v = sorted({min(s for s in pool if pool_seal.ingest_patient(s) == p) for p in d35})[:4]
    resv = sorted(s for s in pool if pool_seal.ingest_patient(s) in reserve and not seal.is_sealed(s))[:2]
    return one[:n - 7] + chd + d35v + resv


def unit_away(p0, tree_pts):
    u = p0 - tree_pts.mean(0)
    return u / (np.linalg.norm(u) + 1e-9)


def synth_branches(lab, z, rng):
    """{class: (p0, u, length, r)} for the synthetic stage-2 branches of one case (mm geometry)."""
    tree = (lab > 0) & (lab != S.IGNORE)
    tp = np.argwhere(tree) * z
    skel = S._skeleton(tree)
    out = {}
    lad, lm = lab == 2, lab == 1
    contact = lad & ndi.binary_dilation(lm, iterations=2)
    if lad.sum() > 50:
        arc = arc_from(lad, z, np.argwhere(contact) if contact.any() else [ostium_end(lad, z)])
        La = float(np.max(arc[np.isfinite(arc)]))
        pda = np.argwhere(lab == 11) * z
        for f, c in zip((.15, .30, .45), ('S1', 'S2', 'S3')):
            cand = np.argwhere(lad & skel & (np.abs(arc - f * La) < 1.5))
            if not len(cand):
                continue
            p0 = cand[0] * z
            if len(pda):
                u = pda[np.argmin(np.linalg.norm(pda - p0, axis=1))] - p0
                u = u / (np.linalg.norm(u) + 1e-9)
            else:
                u = -unit_away(p0, tp)
            out[c] = (p0, u, rng.uniform(15, 45), rng.uniform(.6, .9))
    rca = lab == 4
    if rca.sum() > 50:
        o = ostium_end(rca, z)
        arc = arc_from(rca, z, [o]); Lr = float(np.max(arc[np.isfinite(arc)]))
        for c, (a0, a1), (l0, l1) in (('Conus', (5, 10), (15, 30)), ('RMA', (.45 * Lr, .55 * Lr), (20, 40)),
                                      ('SN', (10, 15), (15, 25))):
            cand = np.argwhere(rca & skel & (arc >= a0) & (arc <= a1))
            if len(cand):
                p0 = cand[len(cand) // 2] * z
                out[c] = (p0, unit_away(p0, tp), rng.uniform(l0, l1), rng.uniform(.6, .9))
    if 'SN' in out and rng.random() < .3 and (lab == 3).sum() > 50:
        lcx = lab == 3
        cl = lcx & ndi.binary_dilation(lm, iterations=2)
        arc = arc_from(lcx, z, np.argwhere(cl) if cl.any() else [ostium_end(lcx, z)])
        cand = np.argwhere(lcx & skel & (arc >= 5) & (arc <= 12))
        if len(cand):
            p0 = cand[len(cand) // 2] * z
            out['SN'] = (p0, unit_away(p0, tp), rng.uniform(15, 25), rng.uniform(.6, .9))
    return out


def paint(lab, z, geo, ostium_over, scale=None):
    tree = (lab > 0) & (lab != S.IGNORE)
    m = {}
    for c, (p0, u, Ln, r) in geo.items():
        Ln = Ln * (scale[c] if scale else 1.0)
        v = inside(tube_voxels(p0, u, Ln, r, z, lab.shape), lab.shape)
        t = np.zeros(lab.shape, bool); t[tuple(v.T)] = True
        m[c] = t & (~tree | ostium_over)
    return m


def write_read(out, name, lab, z, ch, extended, ticks=None):
    d = os.path.join(out, name, 'segmentations'); os.makedirs(d, exist_ok=True)
    aff = np.diag(list(z) + [1.0])
    classes = SQ.ALL_NAMES if extended else SQ.NAMES
    for c in classes:
        a = ch.get(c)
        a = np.zeros(lab.shape, np.uint8) if a is None else a.astype(np.uint8)
        nib.save(nib.Nifti1Image(a, aff), os.path.join(d, c.replace(' ', '_') + '.nii.gz'))
    json.dump({'classes': list(classes), 'extended': extended, 'completeGroups': ticks, 'written': 'read',
               'standin': 'ImageCAS-X 620 training label + synthetic stage-2 branches (Foxtrot j1f_r4)'},
              open(os.path.join(out, name, 'read.json'), 'w'), indent=1)


def one(job):
    src, out, f, name, seed, i = job
    rng = np.random.default_rng([seed, i])
    log = []
    if True:
        im = nib.load(os.path.join(src, f)); z = np.array(im.header.get_zooms()[:3], float)
        icx = np.asarray(im.dataobj).astype(np.uint8); icx = icx[L.crop(icx, 30)]
        lab, _ = S.stage1_labels(icx, z)
        base = {n: lab == v for n, v in (('LM', 1), ('LAD', 2), ('LCx', 3), ('RCA', 4), ('D1', 5), ('D2', 6), ('D3', 7),
                                         ('OM1', 8), ('OM2', 9), ('Ramus', 10), ('PDA', 11), ('PLB', 12))}
        geo = synth_branches(lab, z, rng)
        over = rng.random() < .5
        s2 = paint(lab, z, geo, over)
        u = rng.random()
        kind = 'D54' if u < .70 else 'D56' if u < .85 else 'four'
        ticks = ['LAD branches'] if rng.random() < .2 else []
        if kind == 'four':
            ch = {v: base[v].copy() for v in R.VESSELS}
            for b in R.STAGE1_BRANCHES:
                ch['LAD' if b in ('D1', 'D2', 'D3') else 'LCx' if b in ('OM1', 'OM2', 'Ramus') else 'RCA'] |= base[b]
            for c, m in s2.items():
                ch[R.FIXED_PARENT.get(c, 'RCA')] |= m
            write_read(out, name, lab, z, ch, False)
        else:
            ch = {k: v.copy() for k, v in base.items()}
            if kind == 'D54':
                ch.update(s2)
                for b in list(R.BRANCHES):
                    if b in ch and ch[b].any() and rng.random() > .92:
                        ch[R.FIXED_PARENT.get(b, 'RCA')] |= ch[b]; ch[b] = np.zeros_like(ch[b])
                if rng.random() < .03:
                    ch['D2'] = np.logical_or.reduce([ch[v] for v in R.VESSELS])
                if rng.random() < .05:
                    p = np.argwhere(lab == 0)[0]; ch['OM2'] = ch.get('OM2', np.zeros_like(ch['LM'])).copy()
                    ch['OM2'][tuple(p)] = True
            else:
                for b in R.STAGE1_BRANCHES:
                    ch[R.FIXED_PARENT.get(b, 'RCA')] |= ch.pop(b)
                for c, m in s2.items():
                    ch[R.FIXED_PARENT.get(c, 'RCA')] |= m
                lad = np.argwhere(base['LAD'])
                if len(lad):
                    ch['Calcified plaque'] = np.zeros(lab.shape, bool); ch['Calcified plaque'][tuple(lad[len(lad) // 2])] = True
            write_read(out, name, lab, z, ch, True, ticks)
        log.append({'case': f, 'name': name, 'kind': kind, 'synthetic': sorted(geo), 'ostium_over': bool(over)})
        if rng.random() < .45:
            sc = {c: rng.uniform(.7, 1.1) for c in geo}
            s2b = paint(lab, z, geo, over, sc)
            ch2 = {k: v.copy() for k, v in base.items()}
            ch2.update(s2b)
            for b in list(R.BRANCHES):
                if b in ch2 and ch2[b].any() and rng.random() < .10:
                    ch2[R.FIXED_PARENT.get(b, 'RCA')] |= ch2[b]; ch2[b] = np.zeros_like(ch2[b])
            if rng.random() < .08 and 'S1' in ch2 and 'S2' in ch2:
                ch2['S1'], ch2['S2'] = ch2['S2'], ch2['S1']
            write_read(out, name + '__r2', lab, z, ch2, True, [])
            log[-1]['second'] = True
    return log[0]


def main(src, out, seed=4, nproc=4):
    from multiprocessing import Pool
    split = json.load(open(SPLIT))
    train = set(split['train620'])
    files = sorted(f for f in os.listdir(src) if f.endswith('.coronary.nii.gz'))
    files = [f for f in files if 'c%04d' % (int(f.split('.')[0]) - 1) in train]
    assert files and all('c%04d' % (int(f.split('.')[0]) - 1) in train for f in files)
    names = names_for(len(files), seed)
    jobs = [(src, out, f, n, seed, i) for i, (f, n) in enumerate(zip(files, names))]
    log = []
    with Pool(nproc) as pool:
        for r in pool.imap(one, jobs):
            log.append(r); print(len(log), r['name'], r['kind'], flush=True)
    json.dump(log, open(os.path.join(out, '..', 'standin_log.json'), 'w'), indent=1)


if __name__ == '__main__':
    a = sys.argv[1:]
    main(a[0], a[1], int(a[2]) if len(a) > 2 else 4, int(a[3]) if len(a) > 3 else 4)
