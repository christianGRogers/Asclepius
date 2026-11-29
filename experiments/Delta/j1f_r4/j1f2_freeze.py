"""Janus 1-F round 4 (Delta): the J1F-2 freeze, as one frozen script (Round 3 §5 items 1-3; F-A21, F-A23, F-A30;
D54, D55, D56).

From ONE SegQueue14 export (`segqueue14-export --out DIR --replicas all`, no `--four-class`, no
`--acceptance-scoring`) it computes, and prints with a sha256:
  - each read's trained form (D54 / D56 / four-class / quarantine; j1f2_labels.classify), the number of branchless
    extended reads (D56) and the absent share of every branch class among D54 reads, D1, OM1 and PDA first, beside
    ImageCAS-X's own absent share on the 620 (D56 asks for these to be visible);
  - the band per class group (F-A21): the 95th percentile of the distance from its host of the drawn voxels of the
    group, over D54 reads (>= 10 reads drawing the group), rounded up to 0.5 mm, clamped to [8, 25] mm;
  - L1r's run length (F-A30; 3 mm as ruled): the 99th percentile of the reads' own ostium runs over the parent's
    centreline; 3 mm stays if it is <= 3 mm, else it rises to that percentile rounded up to 0.5 mm; above 6 mm, STOP;
  - L1r's and K1r's line (0.02 as ruled): the reads drawn as a "prediction" against their own trunk (a reader-level
    model). L1r: 2000 draws of 100 reads, the one-sided 1.25 % upper bound by 500 inner resamples, any parent group
    above the line = a false fail; K1r: 2000 draws of 20 reads, pooled share above the line = a false LEAK. The line is
    the first of 0.02, 0.025, 0.03, 0.035, 0.04 where both false-fail rates are <= 0.05; none: STOP;
  - L2d's distance (30 mm as ruled): per D54 read, the largest gap from a stage-2 26-component (>= 20 voxels) to every
    other coronary voxel; with p(D) the share of reads with a gap > D, D is the first of 30, 35, 40, 45, 50 with
    P(Binomial(100, p(D)) > 5) <= 0.05; none: STOP. Septal lengths are printed (Round 3 §7's 40 mm trigger);
  - each stage-2 class's read count (F-A23: >= 30 patients with the class drawn in a D54 read, from >= 3 sources with
    >= 5 each; 45 for a class named in --raised) and inter-read floor (detection x naming >= 0.6 on >= 10 patients
    with two D54 reads of one volume, by the scorer of record, reader against reader, both directions);
  - which stage-2 classes J1F-2 trains (count and floor both met).

Refusals, before any mask is opened (exit 3): a read of a D27 sealed pool patient (segtrain.pool_seal, hash-checked;
D55 Q-F2-1: the band and floor scripts refuse a sealed-pool patient); a name holding a locked-100, sealed ImageCAS-X or
quality-0 id (the D45 split, pinned, through trillium/janus1f's own loader); a manifest written with
`--acceptance-scoring` or `--four-class`; a manifest that is not a segqueue14-export's. Excluded and counted, also
before any mask is opened: D35 decision patients (never trained on), A34 reserve patients, the annotator benchmark.

Output: <out> (the frozen numbers and every aggregate; no per-read rows, no image data) and <out>.reads.jsonl (per
read, kept local, never posted). The lead posts the printed block and <out>'s sha256.
Usage: python j1f2_freeze.py --export DIR --out j1f2_freeze.json [--raised S1,RMA] [--np 8]
       python j1f2_freeze.py --selftest
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys

import numpy as np
import nibabel as nb
from scipy import ndimage as ndi
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from scipy.stats import binom

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'trillium', 'janus1f', 'lib'), os.path.join(ROOT, 'src')]
import j1f_scorer as SC  # noqa: E402  the scorer of record; importing it asserts tf1.py and labels.py
import j1f2_labels as LB  # noqa: E402
from segtrain import pool_seal  # noqa: E402

SCORER_SHA256 = '5221032f3dc086d686b63fa946149a215ac00738a87fd9669d7faa15962b2e5b'      # F-A28
D35_FILES = (os.path.join(ROOT, 'configs', 'segqueue14', 'decision-set-2026-10.json'),   # A33, once #116 freezes it
             os.path.join(ROOT, 'experiments', 'Delta', 'r10', 'd35_decision_set_proposal.json'))
# ImageCAS-X's own absent share on the 620 (no 26-piece >= 20 voxels; experiments/Delta/j1f_r3/census620.jsonl.gz)
ICX_ABSENT = {'D1': 0.015, 'D2': 0.421, 'OM1': 0.129, 'OM2': 0.631, 'Ramus': 0.760, 'PDA': 0.019, 'PLB': 0.016}
GROUP_OF = {'S1': 'LAD', 'S2': 'LAD', 'S3': 'LAD', 'Conus': 'RCA', 'RMA': 'RCA', 'SN': None}  # SN: by overlap
SLOT = {'S1': 5, 'S2': 6, 'S3': 7, 'SN': 8, 'Conus': 9, 'RMA': 10}   # scorer-of-record slots for the floor
BAND_CLAMP = (8.0, 25.0)
LINES = (0.02, 0.025, 0.03, 0.035, 0.04)
L2D = (30, 35, 40, 45, 50)
RUN_MAX = 6.0
COUNT, COUNT_RAISED, SOURCES, PER_SOURCE, FLOOR, FLOOR_N, BAND_N = 30, 45, 3, 5, 0.6, 10, 10
SALT = 'asclepius-j1f2-freeze:'
ICX_ID = re.compile(r'(?<![0-9a-z])c\d{4}(?![0-9])')
BAND_WIN = 26.0           # > the band's 25 mm clamp


class Refuse(RuntimeError):
    pass


def sha256_file(p):
    return hashlib.sha256(open(p, 'rb').read()).hexdigest()


# ----------------------------------------------------------------------------------------------- guards
def read_suffixless(name):
    return re.sub(r'__r\d+$', '', name)


def patient_of(name):
    stem = read_suffixless(name)
    return pool_seal.ingest_patient(stem) or pool_seal._patient_key(stem) or stem


def source_of(name):
    return read_suffixless(name).split('__')[0]


def load_d35():
    for p in D35_FILES:
        if os.path.isfile(p):
            d = json.load(open(p))
            return p, sha256_file(p), set(d['patients'])
    raise Refuse('no D35 decision-set file; refusing (D35 patients are never trained on)')


def guard(export, seal=None):
    """Names of the reads that may be used, and the counts of what was left out. Opens no mask."""
    man = os.path.join(export, 'manifest.json')
    if not os.path.isfile(man):
        raise Refuse(f'{man} missing: not a segqueue14-export directory')
    src = json.load(open(man)).get('source', {})
    if src.get('kind') != 'segqueue14-export':
        raise Refuse(f"manifest source kind {src.get('kind')!r} is not segqueue14-export")
    if src.get('classes') != 'read':
        raise Refuse('the export was written with --four-class; the freeze needs each read\'s own classes')
    mode = (src.get('pool_seal') or {}).get('mode')
    if mode != 'exclude':
        raise Refuse(f'the export\'s pool-seal mode is {mode!r}: an --acceptance-scoring export may not be frozen '
                     'on (D27, D55 Q-F2-1)')
    names = sorted(n for n in os.listdir(export) if os.path.isdir(os.path.join(export, n)))
    seal = seal or pool_seal.load_pool_seal()
    _, sealed = seal.split(names)
    if sealed:
        raise Refuse(f'{len(sealed)} read(s) of D27 sealed pool patients in the export, e.g. {sealed[0]}; refusing '
                     '(D55 Q-F2-1: the band and floor are never set from the seal)')
    import janus1f.split as J1S
    sp = J1S.load()
    banned = set(sp['locked100']) | sp['sealed']
    hits = [n for n in names for m in ICX_ID.findall(n) if m in banned]
    if hits:
        raise Refuse(f'{len(hits)} read name(s) hold a locked-100, sealed or quality-0 ImageCAS-X id, e.g. '
                     f'{hits[0]}; refusing (D45)')
    d35_path, d35_sha, d35 = load_d35()
    reserve = set(seal.extension_order) - d35
    keep, left = [], {'d35': 0, 'reserve': 0, 'benchmark': 0}
    for n in names:
        p = patient_of(n)
        if n.startswith('annotator_benchmark'):
            left['benchmark'] += 1
        elif p in d35 or read_suffixless(n) in d35:
            left['d35'] += 1
        elif p in reserve or read_suffixless(n) in reserve:
            left['reserve'] += 1
        else:
            keep.append(n)
    info = {'seal_sha256': seal.sha256, 'd35_file': os.path.relpath(d35_path, ROOT), 'd35_sha256': d35_sha,
            'reserve_patients': len(reserve), 'replicas': src.get('replicas'), 'left_out': left,
            'reads_in_export': len(names), 'reads_used': len(keep)}
    return keep, info


# ----------------------------------------------------------------------------------------------- geometry
def _files(export, name):
    d = os.path.join(export, name, 'segmentations')
    known = {n.replace(' ', '_'): n for n in LB.VESSELS + LB.BRANCHES + LB.MATERIALS}
    return [(known[f[:-7]], os.path.join(d, f)) for f in sorted(os.listdir(d))
            if f.endswith('.nii.gz') and f[:-7] in known]


def read_box(export, name):
    """(shape, the bounding box of every voxel of the read): one channel in memory at a time."""
    lo, hi, shape = None, None, None
    for _, p in _files(export, name):
        m = np.asarray(nb.load(p).dataobj) != 0
        shape = m.shape
        sl = ndi.find_objects(m.astype(np.uint8))
        if sl:
            a = np.array([s.start for s in sl[0]]); b = np.array([s.stop for s in sl[0]])
            lo = a if lo is None else np.minimum(lo, a); hi = b if hi is None else np.maximum(hi, b)
    return shape, lo, hi


def load_read(export, name, box=None):
    """The read's masks cropped to `box` (default: its own bounding box + 2 voxels; every voxel of the read lies
    inside it, so nothing outside is measured), its spacing and read.json. One full channel in memory at a time."""
    info = json.load(open(os.path.join(export, name, 'read.json')))
    if box is None:
        shape, lo, hi = read_box(export, name)
        if lo is None:
            lo, hi = np.zeros(3, int), np.array(shape)
        box = tuple(slice(max(int(a) - 2, 0), int(b) + 2) for a, b in zip(lo, hi))
    masks, sp = {}, None
    for c, p in _files(export, name):
        im = nb.load(p)
        masks[c] = (np.asarray(im.dataobj) != 0)[box].copy()
        sp = np.array(im.header.get_zooms()[:3], float)
    return masks, sp, info


def _graph(pts, sp):
    """26-neighbour graph on pts (N, 3) with mm edge weights (csr)."""
    n = len(pts)
    if n < 2:
        return coo_matrix((n, n)).tocsr()
    tree = cKDTree(pts * sp)
    pairs = tree.query_pairs(r=float(np.linalg.norm(sp)) + 1e-6, output_type='ndarray')
    if len(pairs):
        pairs = pairs[(np.abs(pts[pairs[:, 0]] - pts[pairs[:, 1]]) <= 1).all(1)]
    if not len(pairs):
        return coo_matrix((n, n)).tocsr()
    w = np.linalg.norm((pts[pairs[:, 0]] - pts[pairs[:, 1]]) * sp, axis=1)
    g = coo_matrix((np.r_[w, w], (np.r_[pairs[:, 0], pairs[:, 1]], np.r_[pairs[:, 1], pairs[:, 0]])), shape=(n, n))
    return g.tocsr()


def ostium_runs(skel, territory, child, sp):
    """Runs of the parent's centreline that lie inside `child` (a branch drawn over its parent's ostium).
    A run is a 26-component R of skel & child that is entered from >= 2 components of the trunk outside the child;
    its length is the longest of the shortest paths through R between two such entries (mm). A run entered from one
    side only (a child at the trunk's end) is not a run. Returns the list of run lengths."""
    inside = skel & child
    outside = skel & territory & ~child
    if not inside.any() or not outside.any():
        return []
    rl, nr = ndi.label(inside, LB.S26)
    ol, _ = ndi.label(outside, LB.S26)
    runs = []
    for i, sl in enumerate(ndi.find_objects(rl), 1):
        win = tuple(slice(max(s.start - 1, 0), s.stop + 1) for s in sl)
        r = rl[win] == i
        ring = ndi.binary_dilation(r, LB.S26) & (ol[win] > 0)
        labs = np.unique(ol[win][ring])
        if len(labs) < 2:
            continue
        off = np.array([s.start for s in win])
        rp = np.argwhere(r) + off
        ent = [np.argwhere(ring & (ol[win] == k)) + off for k in labs]
        pts = np.concatenate([rp] + ent)
        g = _graph(pts, sp)
        starts, k0 = [], len(rp)
        for e in ent:
            starts.append(np.arange(k0, k0 + len(e))); k0 += len(e)
        best = 0.0
        for a in range(len(starts)):
            d = dijkstra(g, indices=starts[a], min_only=True)
            for b in range(a + 1, len(starts)):
                v = float(np.min(d[starts[b]]))
                if np.isfinite(v):
                    best = max(best, v)
        if best > 0:
            runs.append(round(best, 3))
    return runs


def gaps(stage2, others, sp, cap=51.0):
    """Per 26-component (>= 20 voxels) of `stage2`: its gap (mm) to every other coronary voxel (`others` and the
    other stage-2 components, minus the component). Exact below `cap`; `cap` when nothing lies within it."""
    out = []
    comp, n = ndi.label(stage2, LB.S26)
    mg = np.ceil(cap / sp).astype(int) + 1
    sizes = np.bincount(comp.ravel(), minlength=n + 1)
    for i, sl in enumerate(ndi.find_objects(comp), 1):
        if sizes[i] < LB.MIN_DRAWN_VOX:
            continue
        win = tuple(slice(max(s.start - m, 0), s.stop + m) for s, m in zip(sl, mg))
        c = comp[win] == i
        o = (others[win] | stage2[win]) & ~c
        if not o.any():
            out.append(cap); continue
        ob = np.argwhere(o & ~ndi.binary_erosion(o)) * sp       # the nearest voxel of a set is on its surface
        cb = np.argwhere(c & ~ndi.binary_erosion(c)) * sp
        d, _ = cKDTree(ob).query(cb, distance_upper_bound=cap)
        out.append(round(min(float(d.min()), cap), 3))
    return out


def length_mm(mask, sp):
    sk = SC._skeleton(mask)
    pts = np.argwhere(sk & mask)
    return SC._graph_length(pts, sp) if len(pts) else 0.0


def analyse(args):
    export, name = args
    masks, sp, info = load_read(export, name)
    cls = LB.classify(masks, sp)
    row = {'read': name, 'patient': patient_of(name), 'source': source_of(name), 'form': cls['form'],
           'drawn': cls['drawn'], 'specks': cls['specks'], 'residue': cls['residue'],
           'ticks': info.get('completeGroups'), 'spacing': [round(float(z), 5) for z in sp]}
    if cls['form'] != 'D54':
        return row
    shape = next(iter(masks.values())).shape
    z = np.zeros(shape, bool)
    vessel = {v: masks.get(v, z) for v in LB.VESSELS}
    clean = cls['clean']
    tree = np.logical_or.reduce(list(vessel.values()) + list(clean.values()))
    # SN's group: the vessel its channel overlaps or touches more
    group = dict(GROUP_OF)
    if 'SN' in clean:
        g = ndi.binary_dilation(clean['SN'], LB.S26)
        group['SN'] = 'LCx' if (g & vessel['LCx']).sum() > (g & vessel['RCA']).sum() else 'RCA'
    # band: distances of the group's drawn voxels from its host
    row['band'] = {}
    for g, names in LB.BAND_GROUPS.items():
        drawn = [clean[n] for n in names if n in clean]
        if not drawn:
            continue
        host = np.logical_or.reduce([vessel[h] if h in vessel else clean.get(h, z) for h in LB.BAND_HOSTS[g]])
        if not host.any():
            continue
        dm = np.logical_or.reduce(drawn)
        # exact below BAND_WIN mm: a host voxel outside the window is >= BAND_WIN mm from every drawn voxel
        mg = np.ceil(BAND_WIN / sp).astype(int) + 1
        win = tuple(slice(max(a.start - m, 0), a.stop + m) for a, m in zip(ndi.find_objects(dm.astype(np.uint8))[0], mg))
        hw = host[win]
        d = ndi.distance_transform_edt(~hw, sampling=sp) if hw.any() else np.full(hw.shape, BAND_WIN)
        v = np.minimum(d[dm[win] & ~hw], BAND_WIN)
        row['band'][g] = np.bincount(np.minimum((v / 0.25).astype(int), 400), minlength=401).tolist()
    # L1r: ostium runs and trunk length per parent group
    skel = SC._skeleton(tree) & tree
    row['l1r'] = {}
    for P in ('LAD', 'LCx', 'RCA'):
        kids = [n for n in LB.BRANCHES if n in clean and (group.get(n) == P if n in LB.STAGE2 else P in LB.OWN[n])]
        terr = vessel[P] | np.logical_or.reduce([clean[k] for k in kids] + [z])
        s2 = [k for k in kids if k in LB.STAGE2]
        runs = []
        for k in s2:
            runs += [(k, r) for r in ostium_runs(skel, terr, clean[k], sp)]
        allkids = np.logical_or.reduce([clean[k] for k in kids] + [z])
        trunk = float(SC._graph_length(np.argwhere(skel & vessel[P] & ~allkids), sp)) + sum(r for _, r in runs)
        row['l1r'][P] = {'trunk_mm': round(trunk, 2), 'runs': runs}
    # L2d gaps and lengths
    s2mask = np.logical_or.reduce([clean[k] for k in LB.STAGE2 if k in clean] + [z])
    row['gaps'] = gaps(s2mask, tree, sp) if s2mask.any() else []
    row['len_mm'] = {k: round(length_mm(clean[k], sp), 2) for k in LB.STAGE2 if k in clean}
    return row


def score_map(masks, cls):
    """A scorer-of-record map for the floor: vessels 1-4, stage-1 branches folded into their vessel, stage-2 classes
    in slots 5-10 (S1, S2, S3, SN, Conus, RMA)."""
    shape = next(iter(masks.values())).shape
    out = np.zeros(shape, np.uint8)
    for i, v in enumerate(LB.VESSELS, 1):
        if v in masks:
            out[masks[v]] = i
    for k, slot in SLOT.items():
        if k in cls['clean']:
            out[cls['clean'][k]] = slot
    return out


def pair_scores(args):
    export, a, b = args
    (sa, la, ha), (sb, lb, hb) = read_box(export, a), read_box(export, b)
    if sa != sb or la is None or lb is None:
        return None
    box = tuple(slice(max(int(x) - 2, 0), int(y) + 2) for x, y in zip(np.minimum(la, lb), np.maximum(ha, hb)))
    ma, sp, _ = load_read(export, a, box)      # both reads on one grid, one box
    mb, spb, _ = load_read(export, b, box)
    if not np.allclose(sp, spb):
        return None
    ca, cb = LB.classify(ma, sp), LB.classify(mb, sp)
    ra, rb = score_map(ma, ca), score_map(mb, cb)
    out = {}
    for ref, pred in ((ra, rb), (rb, ra)):
        s = SC.score_case(ref, pred, sp, with_tf1=False)
        for k, slot in SLOT.items():
            r = s[SC.NAMES[slot]]
            o = out.setdefault(k, {'pieces': 0, 'detected': 0, 'named': 0})
            o['pieces'] += len(r['pieces']); o['detected'] += sum(p['detected'] for p in r['pieces'])
            o['named'] += sum(p['named'] for p in r['pieces'])
    return out


# ----------------------------------------------------------------------------------------------- rules
def round_up(x, step):
    return math.ceil(x / step - 1e-9) * step


def band_rule(hist, nreads):
    if nreads < BAND_N or not sum(hist):
        return None, None
    c = np.cumsum(hist) / sum(hist)
    p95 = (int(np.searchsorted(c, 0.95)) + 1) * 0.25
    return p95, float(min(max(round_up(p95, 0.5), BAND_CLAMP[0]), BAND_CLAMP[1]))


def run_rule(runs):
    if not runs:
        return None, 3.0, 'no ostium runs in the reads: 3 mm kept'
    p99 = float(np.percentile(runs, 99))
    if p99 <= 3.0:
        return p99, 3.0, 'kept'
    r = round_up(p99, 0.5)
    return p99, (r if r <= RUN_MAX else None), ('raised' if r <= RUN_MAX else 'STOP: ostium runs above 6 mm')


def line_rule(rows, R, rng):
    """rows: per D54 read, {P: (stolen_mm with runs > R, trunk_mm)}. Returns the false-fail rates per line and the
    frozen line."""
    G = ('LAD', 'LCx', 'RCA')
    st = np.array([[r[P][0] for P in G] for r in rows]); tr = np.array([[r[P][1] for P in G] for r in rows])
    n = len(rows)
    res = {}
    if n < 20:
        return res, None, f'only {n} D54 reads: line not re-checked'
    i100 = rng.integers(0, n, (2000, 100)); i20 = rng.integers(0, n, (2000, 20))
    inner = rng.integers(0, 100, (500, 100))
    ub = np.empty((2000, 3))
    for j in range(2000):
        s, t = st[i100[j]], tr[i100[j]]
        boot = s[inner].sum(1) / np.maximum(t[inner].sum(1), 1e-9)
        ub[j] = np.quantile(boot, 1 - 0.0125, axis=0)
    k20 = st[i20].sum(1) / np.maximum(tr[i20].sum(1), 1e-9)
    frozen = None
    for L in LINES:
        f1 = float(np.mean((ub > L).any(1))); fk = float(np.mean((k20 > L).any(1)))
        res[str(L)] = {'L1r_false_fail': round(f1, 4), 'K1r_false_leak': round(fk, 4)}
        if frozen is None and f1 <= 0.05 and fk <= 0.05:
            frozen = L
    return res, frozen, ('kept' if frozen == 0.02 else ('raised' if frozen else 'STOP: no line up to 0.04 passes'))


def l2d_rule(maxgap):
    n = len(maxgap)
    res, frozen = {}, None
    for D in L2D:
        p = float(np.mean(np.array(maxgap) > D)) if n else 0.0
        ff = float(binom.sf(5, 100, p))
        res[str(D)] = {'dirty_share': round(p, 4), 'false_fail': round(ff, 4)}
        if frozen is None and ff <= 0.05:
            frozen = D
    return res, frozen, ('kept' if frozen == 30 else ('raised' if frozen else 'STOP: no distance up to 50 mm passes'))


# ----------------------------------------------------------------------------------------------- main
def freeze(export, out, raised=(), nproc=1):
    keep, ginfo = guard(export)
    from multiprocessing import Pool
    with Pool(nproc, maxtasksperchild=4) as pool:
        rows = pool.map(analyse, [(export, n) for n in keep])
    rows.sort(key=lambda r: r['read'])
    with open(out + '.reads.jsonl', 'w') as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + '\n')
    forms = {k: sum(r['form'] == k for r in rows) for k in ('D54', 'D56', 'four', 'quarantine')}
    d54 = [r for r in rows if r['form'] == 'D54']
    absent = {b: round(sum(b not in r['drawn'] for r in d54) / len(d54), 4) if d54 else None for b in LB.BRANCHES}
    # counts per class (patients with the class drawn in a D54 read)
    counts = {}
    for k in LB.STAGE2:
        pats = {}
        for r in d54:
            if k in r['drawn']:
                pats.setdefault(r['patient'], r['source'])
        by = {}
        for s in pats.values():
            by[s] = by.get(s, 0) + 1
        need = COUNT_RAISED if k in raised else COUNT
        ok = len(pats) >= need and sum(v >= PER_SOURCE for v in by.values()) >= SOURCES
        counts[k] = {'patients': len(pats), 'by_source': dict(sorted(by.items())), 'need': need, 'met': ok}
    # floor: two D54 reads of one volume
    byvol = {}
    for r in d54:
        byvol.setdefault(read_suffixless(r['read']), []).append(r['read'])
    pairs = [(export, *sorted(v)[:2]) for v in byvol.values() if len(v) >= 2]
    with Pool(nproc, maxtasksperchild=2) as pool:
        ps = [p for p in pool.map(pair_scores, pairs) if p]
    floor = {}
    for k in LB.STAGE2:
        rows_k = [p[k] for p in ps if p[k]['pieces']]
        pc = sum(p['pieces'] for p in rows_k); nm = sum(p['named'] for p in rows_k)
        val = nm / pc if pc else None
        floor[k] = {'patients': len(rows_k), 'pieces': pc, 'named': nm,
                    'detection_x_naming': round(val, 4) if val is not None else None,
                    'met': len(rows_k) >= FLOOR_N and val is not None and val >= FLOOR}
    trained = [k for k in LB.STAGE2 if counts[k]['met'] and floor[k]['met']]
    # band
    band = {}
    for g in LB.BAND_GROUPS:
        hs = [r['band'][g] for r in d54 if g in r.get('band', {})]
        hist = np.sum(hs, 0).tolist() if hs else [0] * 401
        p95, w = band_rule(hist, len(hs))
        if not any(k in trained for k in LB.BAND_GROUPS[g]):
            w = None
        band[g] = {'reads': len(hs), 'p95_mm': p95, 'width_mm': w, 'classes': list(LB.BAND_GROUPS[g])}
    # L1r run length and the line
    runs = [x for r in d54 for P in r['l1r'].values() for _, x in P['runs']]
    p99, R, rmsg = run_rule(runs)
    rng = np.random.default_rng(int(hashlib.sha256(SALT.encode()).hexdigest(), 16) % 2**32)
    lrows = [{P: (sum(x for _, x in r['l1r'][P]['runs'] if x > (R or 3.0)), r['l1r'][P]['trunk_mm'])
              for P in ('LAD', 'LCx', 'RCA')} for r in d54]
    lres, line, lmsg = line_rule(lrows, R or 3.0, rng)
    maxgap = [max(r['gaps']) if r['gaps'] else 0.0 for r in d54]
    gres, D, gmsg = l2d_rule(maxgap)
    slen = [v for r in d54 for k, v in r['len_mm'].items() if k.startswith('S')]
    stop = [m for m in (rmsg, lmsg, gmsg) if m.startswith('STOP')]
    frozen = {'band_mm': {g: band[g]['width_mm'] for g in band}, 'L1r_run_mm': R, 'L1r_line': line,
              'K1r_line': line, 'L2d_mm': D, 'trained': trained,
              'read_thresholds': {k: counts[k]['need'] for k in LB.STAGE2}, 'stop': stop}
    res = {'what': 'J1F-2 freeze (Delta v4 §3)', 'script_sha256': sha256_file(os.path.abspath(__file__)),
           'labels_sha256': sha256_file(LB.__file__), 'scorer_sha256': SC.scorer_sha256(), 'guard': ginfo,
           'forms': forms, 'ticks_seen_ignored': sum(bool(r['ticks']) for r in rows),
           'speck_reads': sum(bool(r['specks']) for r in rows), 'quarantine_reasons': [r['residue'] for r in rows if r['residue']][:20],
           'absent_share_D54': absent, 'icx620_absent_share': ICX_ABSENT,
           'counts': counts, 'floor': floor, 'band': band,
           'l1r_runs': {'n': len(runs), 'p99_mm': p99, 'max_mm': max(runs) if runs else None, 'rule': rmsg},
           'lines': {'false_fail': lres, 'rule': lmsg},
           'l2d': {'reads': len(maxgap), 'p95_gap_mm': float(np.percentile(maxgap, 95)) if maxgap else None,
                   'table': gres, 'rule': gmsg},
           'septal_len_mm': {'n': len(slen), 'p95': float(np.percentile(slen, 95)) if slen else None,
                             'max': max(slen) if slen else None, 'over_40': sum(v > 40 for v in slen)},
           'frozen': frozen}
    res['frozen_sha256'] = hashlib.sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest()
    with open(out, 'w') as f:
        json.dump(res, f, indent=1, sort_keys=True)
    sha = sha256_file(out)
    print(f"J1F-2 FREEZE  script {res['script_sha256'][:12]}  scorer {res['scorer_sha256'][:12]}  "
          f"seal {ginfo['seal_sha256'][:12]}  d35 {ginfo['d35_sha256'][:12]}")
    print(f"reads: export {ginfo['reads_in_export']}, used {ginfo['reads_used']}, left out {ginfo['left_out']}")
    print(f"forms: {forms}  (D56 branchless extended reads: {forms['D56']}; ticks seen and ignored: "
          f"{res['ticks_seen_ignored']}; reads with specks: {res['speck_reads']})")
    print('absent share among D54 reads (ImageCAS-X 620): ' + ', '.join(
        f"{b} {absent[b]} ({ICX_ABSENT[b]})" for b in ('D1', 'OM1', 'PDA')))
    for k in LB.STAGE2:
        print(f"  {k:5s} patients {counts[k]['patients']:3d}/{counts[k]['need']} sources {counts[k]['by_source']} "
              f"floor {floor[k]['detection_x_naming']} on {floor[k]['patients']}  -> "
              f"{'TRAIN' if k in trained else 'not trained'}")
    for g in band:
        print(f"  band {g} {band[g]['classes']}: reads {band[g]['reads']}, p95 {band[g]['p95_mm']} -> {band[g]['width_mm']}")
    print(f"  L1r run: {len(runs)} runs, p99 {p99}, max {res['l1r_runs']['max_mm']} -> {R} mm ({rmsg})")
    print(f"  L1r/K1r line -> {line} ({lmsg}); false fails {lres.get('0.02')}")
    print(f"  L2d -> {D} mm ({gmsg}); at 30 mm {gres['30']}; septal length p95 {res['septal_len_mm']['p95']}, "
          f"max {res['septal_len_mm']['max']}")
    print(f"frozen {json.dumps(frozen, sort_keys=True)}")
    print(f"frozen_sha256 {res['frozen_sha256']}")
    print(f"sha256 {sha}  {os.path.basename(out)}")
    return res


def selftest():
    LB.selftest()
    sp = np.array([.5, .5, .5])
    z = np.zeros((60, 40, 40), bool)
    trunk = z.copy(); trunk[2:58, 20, 20] = True
    # a child drawn over 4 mm (8 voxels) of the trunk's centreline, then away from it
    child = z.copy(); child[26:34, 19:22, 19:22] = True; child[30, 21:38, 20] = True
    skel = trunk | (child & (np.indices(z.shape)[1] > 20) & (np.indices(z.shape)[0] == 30))
    runs = ostium_runs(skel, trunk | child, child, sp)
    assert len(runs) == 1 and abs(runs[0] - 4.5) < 0.6, runs
    assert ostium_runs(skel, trunk | child, z, sp) == []
    # gap: a 20-voxel island 31 mm away is > 30; one next to the tree is ~0
    isl = z.copy(); isl[40:43, 2:5, 2:5] = True
    tree = trunk.copy()
    g = gaps(isl, tree, sp)
    assert len(g) == 1 and g[0] > 7, g
    near = z.copy(); near[10:13, 21:24, 20:23] = True
    assert gaps(near, tree, sp)[0] < 1.0
    # rules
    assert run_rule([1.0] * 100)[1] == 3.0 and run_rule([3.2] * 100)[1] == 3.5 and run_rule([7.0] * 100)[1] is None
    assert band_rule([0] * 20 + [10] + [0] * 380, 12)[1] == 8.0 and band_rule([10] + [0] * 400, 5)[1] is None
    assert l2d_rule([0.0] * 100)[1] == 30 and l2d_rule([40.0] * 6 + [0.0] * 94)[1] == 40
    rng = np.random.default_rng(0)
    ok = [{P: (0.0, 100.0) for P in ('LAD', 'LCx', 'RCA')} for _ in range(50)]
    assert line_rule(ok, 3.0, rng)[1] == 0.02
    thief = [{P: (10.0, 100.0) for P in ('LAD', 'LCx', 'RCA')} for _ in range(50)]
    assert line_rule(thief, 3.0, rng)[1] is None
    # refusals: a sealed name, a locked id, an acceptance export
    import tempfile
    seal = pool_seal.load_pool_seal()
    with tempfile.TemporaryDirectory() as t:
        json.dump({'source': {'kind': 'segqueue14-export', 'classes': 'read', 'pool_seal': {'mode': 'exclude'}}},
                  open(os.path.join(t, 'manifest.json'), 'w'))
        os.makedirs(os.path.join(t, 'X__fine'))
        sealed = sorted(seal.volumes)[0]
        os.makedirs(os.path.join(t, sealed))
        try:
            guard(t, seal); raise AssertionError('a sealed read was not refused')
        except Refuse as e:
            assert 'sealed pool' in str(e)
        os.rmdir(os.path.join(t, sealed))
        import janus1f.split as J1S
        lk = J1S.load()['locked100'][0]
        os.makedirs(os.path.join(t, f'Standin__{lk}'))
        try:
            guard(t, seal); raise AssertionError('a locked id was not refused')
        except Refuse as e:
            assert 'locked-100' in str(e)
        os.rmdir(os.path.join(t, f'Standin__{lk}'))
        json.dump({'source': {'kind': 'segqueue14-export', 'classes': 'read', 'pool_seal': {'mode': 'acceptance'}}},
                  open(os.path.join(t, 'manifest.json'), 'w'))
        try:
            guard(t, seal); raise AssertionError('an acceptance export was not refused')
        except Refuse as e:
            assert 'acceptance' in str(e)
        json.dump({'source': {'kind': 'segqueue14-export', 'classes': 'read', 'pool_seal': {'mode': 'exclude'}}},
                  open(os.path.join(t, 'manifest.json'), 'w'))
        d35p = sorted(load_d35()[2])[0]
        os.makedirs(os.path.join(t, d35p))
        keep, info = guard(t, seal)
        assert keep == ['X__fine'] and info['left_out']['d35'] == 1, (keep, info)
    print('j1f2_freeze selftest ok')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--export'); ap.add_argument('--out', default='j1f2_freeze.json')
    ap.add_argument('--raised', default='', help='stage-2 classes whose read threshold rose to 1.5x (F-A23)')
    ap.add_argument('--np', type=int, default=1); ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        selftest(); sys.exit(0)
    assert SC.scorer_sha256() == SCORER_SHA256, 'the scorer is not the scorer of record (F-A28)'
    try:
        freeze(a.export, a.out, tuple(x for x in a.raised.split(',') if x), a.np)
    except Refuse as e:
        print('REFUSE:', e); sys.exit(3)
