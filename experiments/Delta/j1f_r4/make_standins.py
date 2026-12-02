"""Janus 1-F round 4 (Delta): a SegQueue14-shaped export built from 40 of the D45 training 620 (labels only), to
test the J1F-2 freeze without any pool read.

Per training case (ImageCAS-X segmentation -> the scorer of record's `stage1_labels`):
  - LM, LAD, LCx, RCA channels: the four-class collapse (parent u children), as a seeded four-class tree gives them;
  - D1, D2, D3, OM1, OM2, Ramus, PDA, PLB channels: the stage-1 branch labels (each inside its parent channel, as a
    seed copy cut down to the branch leaves it);
  - S1 (S2), SN, Conus, RMA: SYNTHETIC straight tubes (radius 0.6 mm) leaving the LAD trunk / RCA, drawn beyond the
    seed (D47 Q7). Lengths are drawn from fixed ranges by hash. No CT, no real septal: these are stand-ins.
Read forms by sha256('asclepius-j1f-r4-delta-form:' + id), pre-registered here:
  D54 full 55 %, D54 without stage-1 branches 10 %, D56 plaque only 10 %, D56 speck only 5 %, residue 5 %,
  four-class 10 %, D54 with a stray far island 5 %.
15 cases get a second read `__r2` (another "reader": lengths x0.7-1.1, radius 0.5/0.7, one tube dropped at random,
stage-1 branches dilated or eroded by one voxel). Pseudo-sources StandinA-D by hash. `completeGroups` ticks are written
on some reads only to show that the freeze ignores them for training (D54).
Usage: python make_standins.py <icx_seg_dir> <out_export_dir>
"""
import hashlib, json, os, sys
import numpy as np, nibabel as nb
from scipy import ndimage as ndi

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'trillium', 'janus1f', 'lib'))
import j1f_scorer as S  # noqa: E402  (the scorer of record; its import pins tf1.py and labels.py)

SPLIT = os.path.join(ROOT, 'experiments', 'Atlas', 'j1l', 'split_j1l.json')
FORMS = [('D54', 55), ('D54_nostage1', 10), ('D56_plaque', 10), ('D56_speck', 5), ('residue', 5), ('four', 10),
         ('D54_far', 5)]


def h(salt, s):
    return int(hashlib.sha256((salt + s).encode()).hexdigest(), 16)


def form_of(cid):
    r = h('asclepius-j1f-r4-delta-form:', cid) % 100
    for f, w in FORMS:
        if r < w:
            return f
        r -= w
    return FORMS[-1][0]


def u01(cid, k):
    return (h(f'asclepius-j1f-r4-delta-u{k}:', cid) % 10**6) / 1e6


def arc(mask, src, sp):
    """Geodesic arc (mm) inside `mask` from `src`, computed in the mask's bounding box."""
    box = ndi.find_objects(mask.astype(np.uint8))[0]
    off = np.array([b.start for b in box])
    out = np.full(mask.shape, np.inf)
    out[box] = S._geodesic(mask[box], np.asarray(src) - off, sp)
    return out


def ostium_end(mask, sp, near=None):
    pts = np.argwhere(mask)
    if near is not None and near.any():
        src = np.argwhere(mask & ndi.binary_dilation(near, iterations=2))
        if len(src):
            return src
    d1 = arc(mask, pts[:1], sp)
    a = np.unravel_index(np.argmax(np.where(np.isfinite(d1), d1, -1)), mask.shape)
    d2 = arc(mask, np.array([a]), sp)
    b = np.unravel_index(np.argmax(np.where(np.isfinite(d2), d2, -1)), mask.shape)
    e = ndi.distance_transform_edt(mask, sampling=sp)
    return np.array([a if e[a] >= e[b] else b])


def tube(shape, sp, p0, u, length, r):
    """Voxels within r of the segment p0 -> p0 + length*u (mm coordinates), in a window."""
    p1 = p0 + length * u
    lo = np.maximum(np.floor((np.minimum(p0, p1) - r - 1) / sp).astype(int), 0)
    hi = np.minimum(np.ceil((np.maximum(p0, p1) + r + 1) / sp).astype(int) + 1, shape)
    out = np.zeros(shape, bool)
    if np.any(hi <= lo):
        return out
    g = np.stack(np.meshgrid(*[np.arange(a, b) * z for a, b, z in zip(lo, hi, sp)], indexing='ij'), -1)
    v = g - p0; t = np.clip(v @ u, 0, length)
    out[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]] = np.linalg.norm(v - t[..., None] * u, axis=-1) <= r
    return out


def unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else np.array([0., 0., 1.])


def build(cid, path, reader=1):
    im = nb.load(path); sp = np.array(im.header.get_zooms()[:3], float)
    raw = np.asarray(im.dataobj).astype(np.uint8)
    mg = np.ceil(40 / sp).astype(int)
    sl0 = ndi.find_objects((raw > 0).astype(np.uint8))[0]
    sl = tuple(slice(max(s.start - m, 0), min(s.stop + m, n)) for s, m, n in zip(sl0, mg, raw.shape))
    lab, _ = S.stage1_labels(raw[sl], sp)
    four = S.collapse4(lab, sp)
    m = {n: four == i for i, n in enumerate(['bg', 'LM', 'LAD', 'LCx', 'RCA']) if i}
    sh = lab.shape
    for v in (5, 6, 7, 8, 9, 10, 11, 12):
        m[S.NAMES[v]] = lab == v
    tree = four > 0
    cen = np.argwhere(tree).mean(0) * sp
    k = 0 if reader == 1 else 10
    rad = 0.6 if reader == 1 else (0.5 if u01(cid, 90) < .5 else 0.7)
    scale = 1.0 if reader == 1 else 0.7 + 0.4 * u01(cid, 91)
    rng = np.random.default_rng(h('asclepius-j1f-r4-delta-rng:', cid + str(reader)) % 2**32)

    def jitter(u):
        return unit(u + (0 if reader == 1 else rng.normal(0, .08, 3)))
    trunk = lab == 2
    a_lad = arc(trunk, ostium_end(trunk, sp, lab == 1), sp)
    e_lad = ndi.distance_transform_edt(trunk, sampling=sp)
    La = float(np.nanmax(np.where(np.isfinite(a_lad), a_lad, np.nan)))
    pda = np.argwhere(lab == 11)
    tubes = {}
    for name, f, lo, hi in (('S1', .25, 12, 35), ('S2', .45, 10, 25)):
        if name == 'S2' and u01(cid, 3) < .5:
            continue
        cand = np.argwhere(trunk & (np.abs(a_lad - f * La) < 1.0))
        if not len(cand):
            continue
        p0 = cand[np.argmax(e_lad[tuple(cand.T)])] * sp          # on the trunk's centreline
        tgt = (pda[np.argmin(np.linalg.norm(pda * sp - p0, axis=1))] * sp) if len(pda) else cen
        L = (lo + (hi - lo) * u01(cid, 1 + k + len(tubes))) * scale
        tubes[name] = tube(sh, sp, p0, jitter(unit(tgt - p0)), L, rad)
    rca = lab == 4
    if rca.any():
        a_r = arc(rca, ostium_end(rca, sp), sp)
        e_rca = ndi.distance_transform_edt(rca, sampling=sp)
        Lr = float(np.nanmax(np.where(np.isfinite(a_r), a_r, np.nan)))
        for name, at, lo, hi, p in (('Conus', 8, 10, 25, .8), ('SN', 3, 15, 30, .4), ('RMA', .5, 25, 55, .9)):
            if u01(cid, 20 + len(name)) > p:
                continue
            a0 = at * Lr if at < 1 else at
            cand = np.argwhere(rca & (np.abs(a_r - a0) < 1.0))
            if not len(cand):
                continue
            p0 = cand[np.argmax(e_rca[tuple(cand.T)])] * sp      # on the RCA's centreline
            d = unit(p0 - cen) if name != 'SN' else unit(np.array([0., 0., 1.]) + .3 * unit(p0 - cen))
            L = (lo + (hi - lo) * u01(cid, 30 + k + len(name))) * scale
            tubes[name] = tube(sh, sp, p0, jitter(d), L, rad)
    if reader == 2 and tubes and u01(cid, 92) < .5:
        tubes.pop(sorted(tubes)[h('drop', cid) % len(tubes)])
    # tubes leave other vessels' voxels alone (only the ostium overlaps the host)
    for n, t in tubes.items():
        host = m['LAD'] if n.startswith('S') else m['RCA']
        tubes[n] = t & ~(tree & ~host)
    if reader == 2:
        for v in ('D1', 'D2', 'D3', 'OM1', 'OM2', 'Ramus', 'PDA', 'PLB'):
            if m[v].any():
                m[v] = (ndi.binary_dilation(m[v]) if u01(cid, 93) < .5 else ndi.binary_erosion(m[v])) & tree
    form = form_of(cid)
    classes = ['LM', 'LAD', 'LCx', 'RCA', 'Stent', 'Calcified plaque', 'Non-calcified plaque', 'D1', 'D2', 'D3',
               'S1', 'S2', 'S3', 'OM1', 'OM2', 'SN', 'Conus', 'RMA', 'PDA', 'PLB', 'Ramus']
    z = np.zeros(sh, bool)
    out = {c: m.get(c, z) for c in classes}
    for n, t in tubes.items():
        out[n] = t
    plaque = z.copy()
    pl = np.argwhere(m['LAD'])
    if len(pl):
        c0 = pl[len(pl) // 5]
        plaque[tuple(slice(max(c - 3, 0), c + 3) for c in c0)] = True
        plaque &= m['LAD']
    out['Calcified plaque'] = plaque
    if form == 'four':
        out = {c: out[c] for c in classes[:4]}
    elif form == 'D54_nostage1':
        for v in ('D1', 'D2', 'D3', 'OM1', 'OM2', 'Ramus', 'PDA', 'PLB'):
            out[v] = z
    elif form in ('D56_plaque', 'D56_speck'):
        for v in classes[7:]:
            out[v] = z
        if form == 'D56_speck':
            sk = z.copy(); p = np.argwhere(tree)[0]; sk[tuple(p)] = True; out['D2'] = sk
    elif form == 'residue':
        out['D1'] = m['LAD'] | m['LM'] | m['RCA']        # a seed copy cut only at the LCx
    elif form == 'D54_far':
        far = z.copy(); c = np.array(sh) - np.ceil(6 / sp).astype(int)
        far[c[0] - 4:c[0], c[1] - 4:c[1], c[2] - 4:c[2]] = True
        out['Conus'] = out['Conus'] | (far & ~tree)
    info = {'classes': list(out), 'extended': form != 'four', 'written': 'read', 'exportedRole': 'annotator',
            'submissionId': f'standin-{cid}-{reader}', 'revisionOf': None, 'defect': False, 'defectReason': None,
            'completeGroups': (['LAD branches'] if u01(cid, 94) < .2 else None), 'standin_form': form}
    return out, sp, info


def write(root, name, masks, sp, info):
    d = os.path.join(root, name, 'segmentations'); os.makedirs(d, exist_ok=True)
    aff = np.diag(list(sp) + [1.0])
    for c, v in masks.items():
        nb.save(nb.Nifti1Image(v.astype(np.uint8), aff), os.path.join(d, c.replace(' ', '_') + '.nii.gz'))
    json.dump(info, open(os.path.join(root, name, 'read.json'), 'w'), indent=1, sort_keys=True)


def _job(a):
    cid, p, r, nm, out = a
    masks, sp, info = build(cid, p, r)
    write(out, nm, masks, sp, info)
    return nm, info['standin_form']


def main(src, out, nproc=4):
    from multiprocessing import Pool
    split = json.load(open(SPLIT)); train = set(split['train620'])
    ids = json.load(open(os.path.join(src, 'standin_ids.json')))
    assert set(ids) <= train and len(ids) == 40
    os.makedirs(out, exist_ok=True)
    doubles = sorted(ids, key=lambda c: h('asclepius-j1f-r4-delta-double:', c))[:15]
    jobs, names = [], []
    for cid in ids:
        src_ = 'Standin' + 'ABCD'[h('asclepius-j1f-r4-delta-src:', cid) % 4]
        p = os.path.join(src, f'{int(cid[1:]) + 1}.coronary.nii.gz')
        for r in ((1, 2) if cid in doubles else (1,)):
            if r == 2 and form_of(cid) in ('four', 'D56_plaque', 'D56_speck', 'residue'):
                continue
            nm = f'{src_}__{cid}' + ('' if r == 1 else '__r2')
            if os.path.isfile(os.path.join(out, nm, 'read.json')):     # resume
                names.append(nm); continue
            jobs.append((cid, p, r, nm, out))
    with Pool(nproc, maxtasksperchild=1) as pool:
        for nm, f in pool.imap_unordered(_job, jobs):
            names.append(nm); print(nm, f, flush=True)
    json.dump({'source': {'kind': 'segqueue14-export', 'replicas': 'all', 'classes': 'read',
                          'pool_seal': {'mode': 'exclude', 'sha256': 'standin'}, 'standin': True},
               'cases': sorted(names)}, open(os.path.join(out, 'manifest.json'), 'w'), indent=1)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 4)
