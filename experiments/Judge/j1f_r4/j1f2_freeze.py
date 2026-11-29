"""Janus 1-F round 4, the J1F-2 freeze of record (judge, F-A38; Foxtrot v4's script with three changes, below):
the J1F-2 freeze (Round 3 §5 items 1-3; F-A21, F-A23, F-A30; D54, D55, D56).

The lead runs this once, on CPU, on a SegQueue14 training export, before J1F-2 is submitted. It prints and writes the
numbers J1F-2 is frozen on, and the sha256 of the file it wrote. Nobody else sees the reads; the PM posts the file.

    segqueue14-export --out $EXP --replicas all            # default mode: sealed pool left out; NOT --four-class,
                                                           # NOT --acceptance-scoring
    python experiments/Foxtrot/j1f_r4/j1f2_freeze.py --export $EXP --out j1f2_freeze.json

**What it refuses (exit 2), before it opens any read file:**
  * any case whose name the D27/D32 guard (`segtrain.pool_seal`, pinned seal e71141b4...0690) calls sealed, by
    volume or by patient (D55 Q-F2-1: the band and floor scripts refuse a sealed-pool patient);
  * an export whose manifest says the seal was bypassed (`--acceptance-scoring`), or which was written `--four-class`;
  * a name not in the D23 pool list, the annotator benchmark, an ImageCAS case;
  * a scorer of record, stage-2 label rule, `labels.py`, seal or D35 file that is not the pinned one.
**What it never opens:** a reserve patient's read (A34: the seal's extension order skipping D35; excluded unopened,
counted) and any CT (`ct.nii.gz`). **D35 reads** (A33) are opened for counts only (the S tiers, F-A22): no D35 number
enters the band, a threshold or a floor.

**Populations:** trainable = pool patients not sealed, not D35, not reserve. Geometry (band, L1r's run, L2d's gap) uses
the trainable D54 reads outside the D29 strata (ImageCHD, ImageALCAPA) and the 74 header-spacing-suspect volumes;
counts and floors use every trainable read.

**Read kinds** are `stage2_labels.classify_read`'s: four-class, D56 (extended, no branch drawn: trained as four-class
for the branch labels) and D54 (>= 1 branch drawn: every undrawn branch confirmed absent). "Drawn" is defined there.

**What it computes:**
  1. reads and patients by kind; D56's line: the number of branchless extended reads, and the D1, OM1 and PDA
     absent shares among trainable D54 reads beside ImageCAS-X's own absence on the 620 (D56);
  2. per stage-2 class (S1-S3, SN, Conus, RMA): trainable patients with it drawn, sources with >= 5 of them, the
     inter-read floor (F-A23, reader against reader with the scorer of record), and the train rule (F-A11/F-A23);
  3. the band per class group (F-A21): the 95th percentile of the drawn voxels' distance from their host, pooled over
     the group's trainable D54 reads, >= 10 reads, rounded up to 0.5 mm, clamped to [8, 25] mm; else 15 mm, unfrozen;
  4. L1r's run length (F-A30): the smallest of 3.0-5.0 mm (0.5 steps) that >= 99 % of the reads' own ostial runs
     (parent-group centreline points inside a stage-2 channel) do not exceed; then the reads' pooled L1r at that run,
     which must be <= 0.01 (half of the 0.02 line) for L1r's and K1r's 0.02 to be confirmed;
  5. L2d's distance (F-A30): the smallest of 30, 35, 40, 45 mm that <= 1 % of trainable D54 reads exceed with a
     stage-2 component's gap to every other coronary voxel (so 100 correct locked cases have > 5 dirty ones with
     probability < 0.001);
  6. the D35 S tiers (decide >= 30, report >= 20, else counts), per class, from D35 reads (counts only).
**The judge's three changes to Foxtrot v4** (Round 4 ruling, F-A38 to F-A40):
  a. L1r's run (step 4) is set jointly with the line (Atlas v4, Bridge v4): the smallest of 3.0-5.0 mm (0.5 steps)
     at which the worst parent group's one-sided 1.25 % upper bound (patient bootstrap, 2 000 resamples, seed
     fixed) of the reads' own L1r is <= 0.01, half the 0.02 line; none: STOP. The runs' 99th percentile is reported;
  b. the floor (step 2) adds presence agreement >= 0.6 (Crucible v4): on the floor's patients (two D54 reads, the
     class drawn in either), the share with the class drawn in both;
  c. a read with a seed-like branch channel is quarantined (stage2_labels: Delta v4's residue rule as parent
     coverage): not trained, not counted, not measured, printed.
Exit 0: frozen; 3: STOP, a re-check exceeds its cap (the judge rules); 4: not ready (too few reads; J1F-2 waits).
Self-test: python j1f2_freeze.py selftest
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(_HERE, '..', '..', '..'))
sys.path[:0] = [_HERE, os.path.join(ROOT, 'src')]
import stage2_labels as R  # noqa: E402  (imports and pins the scorer of record)
S = R.S
from segqueue14 import labels as SQ  # noqa: E402
from segtrain import pool_seal  # noqa: E402

FREEZE_VERSION = 'judge-j1f-r4-1'
RULE_SHA256 = 'bc0cd391adfe9dcf439e97070a3895a549f0ce017599452a0f22f7cedc80dc69'   # stage2_labels.py
D35_FILE = os.path.join(ROOT, 'experiments', 'Delta', 'r10', 'd35_decision_set_proposal.json')
D35_SHA256 = '1a75fe41ffe44aa37c884b723c066a6b8cd3669164e0c670b6439028c2b966b1'      # A33, Round 10
POOL_LIST = os.path.join(ROOT, 'configs', 'segqueue14', 'pool-2026-10.txt')
LABELS_SHA256 = '5f69b5bef59ad1346c5877a43c65daf7bdf1329b0ca7e427b6addd55d0000a4b'
D29_SOURCES = ('ImageCHD', 'ImageALCAPA')
ICX_ABSENT_620 = {'D1': 0.015, 'OM1': 0.129, 'PDA': 0.021}   # 1 - share of the 620 with >= 5 mm (pass_r3_620.jsonl)
ABSENT_ALERT = 0.30

GROUP_OF = {'S1': 'LAD', 'S2': 'LAD', 'S3': 'LAD', 'Conus': 'RCA', 'RMA': 'RCA'}   # SN: by contact, RCA or LCx
BAND_MIN_READS, BAND_LO, BAND_HI, BAND_DEFAULT, BAND_PCT = 10, 8.0, 25.0, 15.0, 95.0
RUN_GRID = (3.0, 3.5, 4.0, 4.5, 5.0)
RUN_COVER = 0.99                      # reported only (judge: the run is set jointly with the line)
BOOT_N, BOOT_SEED, BOOT_ALPHA = 2000, 20261129, 0.0125
PRESENCE_LINE = 0.6
L1R_LINE, L1R_READ_CAP = 0.02, 0.01
GAP_GRID = (30.0, 35.0, 40.0, 45.0)
GAP_EXCEED_CAP = 0.01
GEOM_MIN_READS = 30
TRAIN_MIN_PATIENTS, TRAIN_MIN_SOURCES, SOURCE_MIN = 30, 3, 5
FLOOR_LINE, FLOOR_MIN_PATIENTS = 0.6, 10
NEAR_MISS_FACTOR = 1.5
TIERS = ((30, 'decide'), (20, 'report'))
HIST_BIN, HIST_MAX = 0.1, 100.0
SLOT = {'S1': 5, 'S2': 5, 'S3': 5, 'SN': 11, 'Conus': 11, 'RMA': 11}   # scorer slot with the same parent set
_READ = re.compile(r'__r\d+$')


class Refused(SystemExit):
    def __init__(self, msg):
        print('REFUSED:', msg, file=sys.stderr)
        super().__init__(2)


def sha(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()


# ------------------------------------------------------------------------------------------- populations
def populations(seal_path=None):
    seal = pool_seal.load_pool_seal(seal_path)                  # refuses an altered seal
    if sha(D35_FILE) != D35_SHA256:
        raise Refused(f'{D35_FILE} is not the A33 decision set {D35_SHA256}')
    d35 = json.load(open(D35_FILE))
    d35_pat = set(d35['patients'])
    reserve = [p for p in seal.extension_order if p not in d35_pat]
    pool, suspect, mark = set(), set(), False
    for line in open(POOL_LIST):
        line = line.strip()
        if line.startswith('# --- header spacing suspect'):
            mark = True
        if not line or line.startswith('#'):
            continue
        stem = line[:-len('.nii.gz')]
        pool.add(stem)
        if mark:
            suspect.add(stem)
    return seal, d35_pat, set(reserve), pool, suspect


def partition(names, seal, d35, reserve, pool):
    """Name-only partition, before any file is opened. Refuses a sealed or unknown name."""
    sealed = [seal.reason(n) for n in names if seal.is_sealed(n)]
    if sealed:
        raise Refused(f'{len(sealed)} sealed pool read(s) in the export, e.g. {sealed[:2]} (D27, D55 Q-F2-1)')
    out = {'trainable': [], 'd35': [], 'reserve': []}
    for n in names:
        stem = _READ.sub('', n)
        if stem.startswith('annotator_benchmark') or stem.startswith('ImageCAS'):
            raise Refused(f'{n}: not a pool case (D43 benchmark or ImageCAS)')
        if stem not in pool:
            raise Refused(f'{n}: not in the D23 pool list {os.path.basename(POOL_LIST)}')
        p = pool_seal.ingest_patient(stem)
        out['d35' if p in d35 else 'reserve' if p in reserve else 'trainable'].append(n)
    return out


def check_manifest(export):
    mp = os.path.join(export, 'manifest.json')
    if not os.path.exists(mp):
        print('note: no manifest.json in the export; the name guard alone applies')
        return None
    m = json.load(open(mp))
    src = m.get('source', {})
    if 'acceptance' in json.dumps(src.get('pool_seal')).lower():
        raise Refused('the export was written with --acceptance-scoring (sealed reads included)')
    if src.get('classes') == 'four':
        raise Refused('the export was written --four-class: extended reads were collapsed, nothing can be frozen')
    return hashlib.sha256(open(mp, 'rb').read()).hexdigest()


# ------------------------------------------------------------------------------------------- one read
def load_read(d):
    import nibabel as nib
    info = json.load(open(os.path.join(d, 'read.json')))
    classes = list(info['classes'])
    masks, sp, shape = {}, None, None
    for c in classes:
        f = os.path.join(d, 'segmentations', c.replace(' ', '_').replace('/', '_') + '.nii.gz')
        im = nib.load(f)
        a = np.asarray(im.dataobj) != 0
        if shape is None:
            shape, sp = a.shape, np.array(im.header.get_zooms()[:3], float)
        elif a.shape != shape:
            raise ValueError(f'{d}: {c} is not on the read grid')
        masks[c] = a
    return masks, sp, bool(info.get('extended', SQ.is_extended(classes))), info.get('completeGroups')


def crop(masks, margin_vox):
    u = np.logical_or.reduce([m for m in masks.values()])
    if not u.any():
        return masks
    lo = np.maximum(np.argwhere(u).min(0) - margin_vox, 0)
    hi = np.argwhere(u).max(0) + margin_vox + 1
    sl = tuple(slice(a, b) for a, b in zip(lo, hi))
    return {k: m[sl] for k, m in masks.items()}


def contact_side(masks):
    """{'RCA': mask, 'LCx': mask} of the SN/PDA/PLB voxels by the vessel they leave (pinned labels.py)."""
    z = np.zeros(next(iter(masks.values())).shape, bool)
    br = [(b, masks[b]) for b in R.CONTACT if masks.get(b) is not None and masks[b].any()]
    if not br:
        return {'RCA': z, 'LCx': z}
    par = {'RCA': masks['RCA'] | masks.get('Conus', z) | masks.get('RMA', z),
           'LCx': masks['LCx'] | masks.get('OM1', z) | masks.get('OM2', z) | masks.get('Ramus', z)}
    return SQ.assign_contact_branches(br, par)['masks']


def geometry(masks, sp, info):
    """Band distances, ostial runs and gaps of one D54 read's drawn stage-2 classes."""
    drawn2 = [c for c in R.STAGE2 if info['status'].get(c) == R.DRAWN]
    if not drawn2:
        return None
    sp = np.asarray(sp, float)
    masks = crop(masks, 2)            # every label lies inside: distances to a host or to other voxels are exact
    z = np.zeros(next(iter(masks.values())).shape, bool)
    get = lambda k: masks.get(k) if masks.get(k) is not None else z  # noqa: E731
    side = contact_side(masks)
    out = {'band': {}, 'runs_mm': [], 'group_pts': {}, 'stolen_by_run': {}, 'gaps_mm': [], 'lengths_mm': {}}
    # band: distance of each drawn voxel (outside its host) from the host
    host = {'LAD': get('LAD') | get('D1') | get('D2') | get('D3'), 'RCA': get('RCA'), 'LCx': get('LCx')}
    edt = {}

    def dist_from(g):
        if g not in edt:
            edt[g] = ndi.distance_transform_edt(~host[g], sampling=sp)
        return edt[g]
    for c in drawn2:
        m = get(c)
        groups = ([GROUP_OF[c]] if c in GROUP_OF else
                  [g for g in ('RCA', 'LCx') if (m & side[g]).any()] or ['RCA'])
        for g in groups:
            mm = m & (side[g] if c == 'SN' else True)
            if not host[g].any() or not mm.any():
                continue
            dist = dist_from(g)[mm & ~host[g]]
            h = np.bincount(np.minimum((dist / HIST_BIN).astype(int), int(HIST_MAX / HIST_BIN)),
                            minlength=int(HIST_MAX / HIST_BIN) + 1)
            prev = out['band'].get(g)
            out['band'][g] = h if prev is None else prev + h
    out['band'] = {g: h.tolist() for g, h in out['band'].items()}
    # L1r proxy: the read's own parent-group centreline (vessels + stage-1 branches), points inside stage-2 channels
    s2 = np.logical_or.reduce([get(c) for c in drawn2])
    names = [n for n in SQ.ALL_NAMES if n not in R.STAGE2 and n not in R.MATERIALS]
    stack = np.stack([get(n) for n in names])
    four = SQ.collapse_to_four(stack, names) != 0      # uint8 0/1 -> bool masks
    tree = np.logical_or.reduce(list(four))
    skel = S._skeleton(tree)
    for gi, g in ((1, 'LAD'), (2, 'LCx'), (3, 'RCA')):
        pts = skel & four[gi]
        stolen = pts & s2
        out['group_pts'][g] = int(pts.sum())
        if stolen.any():
            comp, nc = ndi.label(stolen, S.S26)
            sizes = np.bincount(comp.ravel())[1:]
            lens = (sizes * float(np.mean(sp))).round(3)
            out['runs_mm'] += lens.tolist()
            out['stolen_by_run'][g] = {str(r): int(sizes[lens > r].sum()) for r in RUN_GRID}
        else:
            out['stolen_by_run'][g] = {str(r): 0 for r in RUN_GRID}
    # L2d proxy: each stage-2 component's nearest distance to every other coronary voxel
    allc = np.logical_or.reduce([m for k, m in masks.items() if k not in R.MATERIALS])
    comp, nc = ndi.label(s2, S.S26)
    for i in range(1, nc + 1):
        p = comp == i
        if p.sum() < S.MIN_PRED_VOX:
            continue
        others = allc & ~p
        if not others.any():
            out['gaps_mm'].append(float('inf')); continue
        surf = p & ~ndi.binary_erosion(p, S.S26)
        d, _ = cKDTree(np.argwhere(others) * sp).query(np.argwhere(surf) * sp)
        out['gaps_mm'].append(round(float(d.min()), 3))
    for c in drawn2:
        pts = np.argwhere(skel_c := S._skeleton(get(c)))
        out['lengths_mm'][c] = round(S._graph_length(pts, sp), 2) if len(pts) else 0.0
        del skel_c
    return out


# ------------------------------------------------------------------------------------------- inter-read floor
def scorer_map(masks, info, c):
    """A 13-class map for the scorer of record: every branch but c folded into the four vessels (SegQueue's collapse),
    c drawn on top in the slot whose parent set is c's (5 = D1: LAD; 11 = PDA: LCx or RCA)."""
    z = np.zeros(next(iter(masks.values())).shape, bool)
    names = [n for n in SQ.ALL_NAMES if n != c and n not in R.MATERIALS]
    stack = np.stack([masks.get(n) if masks.get(n) is not None else z for n in names])
    four = SQ.collapse_to_four(stack, names) != 0      # uint8 0/1 -> bool masks
    lab = np.zeros(z.shape, np.uint8)
    for i in range(4):
        lab[four[i] & (lab == 0)] = i + 1
    if info['status'].get(c) == R.DRAWN:
        lab[masks[c]] = SLOT[c]
    return lab


def pair_counts(a, b, sp, c):
    """Pooled pieces / detected / named of class c, read a as reference against read b, and the reverse."""
    (ma, ia), (mb, ib) = a, b
    tot = {'pieces': 0, 'detected': 0, 'named': 0}
    slot_name = S.NAMES[SLOT[c]]
    for (mr, ir), (mp, ip) in (((ma, ia), (mb, ib)), ((mb, ib), (ma, ia))):
        if ir['status'].get(c) != R.DRAWN:
            continue
        ref, pred = scorer_map(mr, ir, c), scorer_map(mp, ip, c)
        r = S.score_case(ref, pred, sp, with_tf1=False)[slot_name]
        tot['pieces'] += len(r['pieces'])
        tot['detected'] += sum(p['detected'] for p in r['pieces'])
        tot['named'] += sum(p['named'] for p in r['pieces'])
    return tot


# ------------------------------------------------------------------------------------------- freeze rules
def pct_from_hist(h, q):
    h = np.asarray(h, float)
    if h.sum() == 0:
        return None
    cdf = np.cumsum(h) / h.sum()
    return float((np.searchsorted(cdf, q / 100.0) + 1) * HIST_BIN)


def ceil_half(x):
    return math.ceil(x * 2 - 1e-9) / 2.0


def freeze(rows, pairs, d35_rows, prior_fail=()):
    """rows: per trainable read {name, patient, source, kind, drawn, status, geom_ok, geom}; pairs: per class
    {patients: set, counts}; d35_rows: per D35 read {patient, drawn}. Returns the freeze dict and its exit code."""
    code, notes = 0, []
    kinds = {k: sum(r['kind'] == k for r in rows) for k in (R.KIND_FOUR, R.KIND_D56, R.KIND_D54, R.KIND_Q)}
    d54 = [r for r in rows if r['kind'] == R.KIND_D54]
    absent = {}
    for b in R.BRANCHES:
        n_abs = sum(r['status'][b] == R.ABSENT for r in d54)
        absent[b] = round(n_abs / len(d54), 4) if d54 else None
    d56_line = {'branchless_extended_reads': kinds[R.KIND_D56], 'd54_reads': len(d54),
                'quarantined_reads': kinds[R.KIND_Q],
                **{f'{b}_absent_share': absent[b] for b in ('D1', 'OM1', 'PDA')},
                **{f'{b}_icx620_absent': ICX_ABSENT_620[b] for b in ('D1', 'OM1', 'PDA')}}
    for b in ('D1', 'OM1', 'PDA'):
        if absent[b] is not None and absent[b] > ABSENT_ALERT:
            notes.append(f'ALERT: {b} is undrawn in {absent[b]:.0%} of D54 reads (ImageCAS-X: {ICX_ABSENT_620[b]:.1%}); '
                         'the PM brings D54\'s absent rule to the lead before J1F-2 is submitted')
    # per-class counts and the train rule
    classes = {}
    for c in R.STAGE2:
        pats = {}
        for r in d54:
            if r['status'][c] == R.DRAWN:
                pats.setdefault(r['patient'], r['source'])
        by_src = {}
        for p, s in pats.items():
            by_src[s] = by_src.get(s, 0) + 1
        need = TRAIN_MIN_PATIENTS * (NEAR_MISS_FACTOR if c in prior_fail else 1)
        pc = pairs.get(c, {'patients': set(), 'pieces': 0, 'detected': 0, 'named': 0, 'both': 0})
        rec = (pc['detected'] / pc['pieces']) if pc['pieces'] else None
        nam = (pc['named'] / pc['detected']) if pc['detected'] else None
        floor = rec * nam if rec is not None and nam is not None else None
        n_src5 = sum(v >= SOURCE_MIN for v in by_src.values())
        pres = (pc['both'] / len(pc['patients'])) if pc['patients'] else None
        ok = (len(pats) >= need and n_src5 >= TRAIN_MIN_SOURCES and floor is not None and floor >= FLOOR_LINE
              and len(pc['patients']) >= FLOOR_MIN_PATIENTS and pres is not None and pres >= PRESENCE_LINE)
        n35 = len({r['patient'] for r in d35_rows if c in r['drawn']})
        tier = next((t for n, t in TIERS if n35 >= n), 'counts')
        classes[c] = {'trainable_patients_drawn': len(pats), 'threshold': need, 'sources_with_5': n_src5,
                      'by_source': dict(sorted(by_src.items())), 'absent_share_d54': absent[c],
                      'floor_patients': len(pc['patients']), 'floor_pieces': pc['pieces'],
                      'floor_recall': None if rec is None else round(rec, 4),
                      'floor_naming': None if nam is None else round(nam, 4),
                      'floor': None if floor is None else round(floor, 4),
                      'presence_agreement': None if pres is None else round(pres, 4), 'train': bool(ok),
                      'd35_patients_drawn': n35, 'd35_tier': tier}
    # geometry
    g_rows = [r for r in d54 if r['geom_ok'] and r['geom']]
    band = {}
    for g in ('LAD', 'RCA', 'LCx'):
        hs = [r['geom']['band'][g] for r in g_rows if g in r['geom']['band']]
        h = np.sum(hs, 0) if hs else np.zeros(1)
        p95 = pct_from_hist(h, BAND_PCT) if hs else None
        if len(hs) >= BAND_MIN_READS and p95 is not None:
            band[g] = {'reads': len(hs), 'p95_mm': round(p95, 2), 'band_mm': min(max(ceil_half(p95), BAND_LO), BAND_HI),
                       'frozen': True}
        else:
            band[g] = {'reads': len(hs), 'p95_mm': p95, 'band_mm': BAND_DEFAULT, 'frozen': False}
    runs = np.array([x for r in g_rows for x in r['geom']['runs_mm']], float)
    run_mm, l1r = None, None
    ladder = {}
    if len(g_rows) >= GEOM_MIN_READS:
        for cand in RUN_GRID:
            ladder[str(cand)] = l1r_bound(g_rows, cand)
            if ladder[str(cand)]['worst_upper'] <= L1R_READ_CAP:
                run_mm = cand; l1r = ladder[str(cand)]['worst_point']; break
        if run_mm is None:
            code = 3; notes.append(f'STOP: the reads\' own L1r upper bound exceeds {L1R_READ_CAP} at every run up to '
                                   f'{RUN_GRID[-1]} mm ({ladder[str(RUN_GRID[-1])]["worst_upper"]:.4f})')
    gaps = [max(r['geom']['gaps_mm']) if r['geom']['gaps_mm'] else 0.0 for r in g_rows]
    gap_mm = None
    if len(g_rows) >= GEOM_MIN_READS:
        for cand in GAP_GRID:
            if np.mean([g > cand for g in gaps]) <= GAP_EXCEED_CAP:
                gap_mm = cand; break
        if gap_mm is None:
            code = 3; notes.append(f'STOP: > {GAP_EXCEED_CAP:.0%} of reads leave a stage-2 gap > {GAP_GRID[-1]} mm')
    lengths = {c: sorted(r['geom']['lengths_mm'][c] for r in g_rows if c in r['geom']['lengths_mm']) for c in R.STAGE2}
    trained = [c for c in R.STAGE2 if classes[c]['train']]
    ready = (code == 0 and run_mm is not None and gap_mm is not None and bool(trained) and
             all(band[g]['frozen'] for g in needed_groups(trained)))
    if code == 0 and not ready:
        code = 4
        notes.append('NOT READY: too few reads for ' + ', '.join(
            x for x, bad in (('the geometry re-checks', run_mm is None or gap_mm is None),
                             ('any stage-2 class', not trained),
                             ('a band', bool(trained) and not all(band[g]['frozen'] for g in needed_groups(trained))))
            if bad) + '; J1F-2 waits (F-A23)')
    out = {'version': FREEZE_VERSION, 'reads_by_kind': kinds,
           'patients_trainable': len({r['patient'] for r in rows}),
           'd56_line': d56_line, 'absent_share_d54': absent, 'classes': classes, 'trained': trained,
           'band': band, 'l1r': {'run_mm': run_mm, 'line': L1R_LINE, 'reads_l1r_at_run': None if l1r is None else
                                 round(l1r, 5), 'ladder': ladder, 'runs_n': int(len(runs)),
                                 'runs_p99_mm': None if not len(runs) else round(float(np.quantile(runs, .99)), 3),
                                 'runs_max_mm': None if not len(runs) else round(float(runs.max()), 3)},
           'k1r': {'run_mm': run_mm, 'line': L1R_LINE if run_mm is not None and code != 3 else None},
           'l2d': {'gap_mm': gap_mm, 'reads': len(g_rows),
                   'share_over_30': round(float(np.mean([g > 30 for g in gaps])), 4) if gaps else None,
                   'gap_p99_mm': round(float(np.quantile(gaps, .99)), 2) if gaps else None},
           'stage2_lengths_mm': {c: {'n': len(v), 'median': float(np.median(v)) if v else None,
                                     'p95': float(np.quantile(v, .95)) if v else None,
                                     'max': max(v) if v else None} for c, v in lengths.items()},
           'notes': notes, 'exit': code}
    return out, code


def l1r_bound(g_rows, run):
    """Per parent group, the reads' own L1r at `run` (stolen centreline in runs > run over the group's centreline,
    pooled) and its one-sided BOOT_ALPHA upper bound from a patient bootstrap. Returns the worst group's."""
    pats = sorted({r['patient'] for r in g_rows})
    ix = {p: i for i, p in enumerate(pats)}
    groups = ('LAD', 'LCx', 'RCA')
    pts = np.zeros((len(pats), 3)); st = np.zeros((len(pats), 3))
    for r in g_rows:
        for j, g in enumerate(groups):
            pts[ix[r['patient']], j] += r['geom']['group_pts'].get(g, 0)
            st[ix[r['patient']], j] += r['geom']['stolen_by_run'].get(g, {}).get(str(run), 0)
    rng = np.random.default_rng(BOOT_SEED)
    idx = rng.integers(0, len(pats), (BOOT_N, len(pats)))
    out = {}
    for j, g in enumerate(groups):
        if pts[:, j].sum() == 0:
            continue
        den = pts[idx, j].sum(1)
        b = np.where(den > 0, st[idx, j].sum(1) / np.maximum(den, 1), 0.0)
        out[g] = {'point': round(float(st[:, j].sum() / pts[:, j].sum()), 5),
                  'upper': round(float(np.quantile(b, 1 - BOOT_ALPHA)), 5)}
    worst = max(out, key=lambda g: out[g]['upper']) if out else None
    return {'groups': out, 'worst_group': worst, 'worst_upper': out[worst]['upper'] if worst else 0.0,
            'worst_point': out[worst]['point'] if worst else 0.0}


def needed_groups(trained):
    g = set()
    for c in trained:
        g |= {GROUP_OF[c]} if c in GROUP_OF else {'RCA', 'LCx'}
    return sorted(g)


# ------------------------------------------------------------------------------------------- main
def run(export, outp, prior_fail=(), seal_path=None):
    if R.rule_sha256() != (RULE_SHA256 or R.rule_sha256()):
        raise Refused('stage2_labels.py is not the pinned stage-2 label rule')
    if sha(os.path.join(ROOT, 'src', 'segqueue14', 'labels.py')) != LABELS_SHA256:
        raise Refused('src/segqueue14/labels.py is not the pinned SegQueue collapse')
    seal, d35, reserve, pool, suspect = populations(seal_path)
    man = check_manifest(export)
    names = sorted(n for n in os.listdir(export) if os.path.isdir(os.path.join(export, n)))
    part = partition(names, seal, d35, reserve, pool)                      # refuses before any file is opened
    print(f'export: {len(names)} reads; trainable {len(part["trainable"])}, D35 {len(part["d35"])} (counts only), '
          f'reserve {len(part["reserve"])} (not opened)')
    rows, by_vol = [], {}
    for n in part['trainable']:
        masks, sp, ext, ticks = load_read(os.path.join(export, n))
        info = R.classify_read(masks, sp, ext, ticks)
        stem = _READ.sub('', n)
        src = stem.split('__')[0]
        geom_ok = src not in D29_SOURCES and stem not in suspect
        geom = geometry(masks, sp, info) if (info['kind'] == R.KIND_D54 and geom_ok) else None
        rows.append({'name': n, 'patient': pool_seal.ingest_patient(stem), 'source': src, 'kind': info['kind'],
                     'drawn': info['drawn'], 'status': info['status'], 'geom_ok': geom_ok, 'geom': geom})
        if info['kind'] == R.KIND_D54:
            by_vol.setdefault(stem, []).append(n)
        del masks
    # floor: the first two D54 reads of the first double-read volume of each patient
    pairs, seen = {}, set()
    for stem in sorted(by_vol):
        p = pool_seal.ingest_patient(stem)
        if len(by_vol[stem]) < 2 or p in seen:
            continue
        seen.add(p)
        a, b = sorted(by_vol[stem], key=lambda x: (len(x), x))[:2]
        ma, sp, ea, ta = load_read(os.path.join(export, a)); mb, _, eb, tb = load_read(os.path.join(export, b))
        ia, ib = R.classify_read(ma, sp, ea, ta), R.classify_read(mb, sp, eb, tb)
        both = crop({**{'a' + k: v for k, v in ma.items()}, **{'b' + k: v for k, v in mb.items()}}, 3)
        ma = {k[1:]: v for k, v in both.items() if k[0] == 'a'}     # one joint box, a few voxels wider: the
        mb = {k[1:]: v for k, v in both.items() if k[0] == 'b'}     # scorer's 1.5 mm tolerance stays inside it
        for c in R.STAGE2:
            if R.DRAWN not in (ia['status'][c], ib['status'][c]):
                continue
            t = pair_counts((ma, ia), (mb, ib), sp, c)
            pc = pairs.setdefault(c, {'patients': set(), 'pieces': 0, 'detected': 0, 'named': 0, 'both': 0})
            pc['patients'].add(p)
            pc['both'] += int(ia['status'][c] == R.DRAWN and ib['status'][c] == R.DRAWN)
            for k in ('pieces', 'detected', 'named'):
                pc[k] += t[k]
    d35_rows = []
    for n in part['d35']:
        masks, sp, ext, ticks = load_read(os.path.join(export, n))
        info = R.classify_read(masks, sp, ext, ticks)
        if info['kind'] != R.KIND_D54:                 # only a D54 read draws a class for the S tier
            del masks; continue
        d35_rows.append({'patient': pool_seal.ingest_patient(_READ.sub('', n)), 'drawn': info['drawn']})
        del masks
    out, code = freeze(rows, pairs, d35_rows, prior_fail)
    out['inputs'] = {'scorer_sha256': S.scorer_sha256(), 'rule_sha256': R.rule_sha256(), 'labels_sha256': LABELS_SHA256,
                     'seal_sha256': seal.sha256, 'd35_sha256': D35_SHA256, 'export_manifest_sha256': man,
                     'freeze_sha256': sha(os.path.abspath(__file__)), 'reads_excluded_reserve': len(part['reserve']),
                     'reads_d35_counted': len(part['d35']), 'prior_failures': sorted(prior_fail)}
    txt = json.dumps(out, indent=1, sort_keys=True) + '\n'
    open(outp, 'w').write(txt)
    print(json.dumps({k: out[k] for k in ('reads_by_kind', 'd56_line', 'trained', 'band', 'l1r', 'k1r', 'l2d')},
                     sort_keys=True))
    for c, v in out['classes'].items():
        print(c, {k: v[k] for k in ('trainable_patients_drawn', 'threshold', 'sources_with_5', 'floor_patients',
                                    'floor', 'presence_agreement', 'train', 'd35_tier')})
    for nline in out['notes']:
        print(nline)
    print(f'{os.path.basename(outp)} sha256 {hashlib.sha256(txt.encode()).hexdigest()}  exit {code}')
    return code


def selftest():
    """Name-guard checks with no read data: a sealed name refuses before anything opens; reserve and D35 split."""
    seal, d35, reserve, pool, _ = populations()
    fails = []
    sealed_vol = sorted(seal.volumes)[0]
    try:
        partition([sealed_vol, sealed_vol + '__r2'], seal, d35, reserve, pool)
        fails.append('a sealed volume was not refused')
    except SystemExit as e:
        fails += [] if e.code == 2 else ['wrong exit code for a sealed name']
    free = sorted(s for s in pool if not seal.is_sealed(s) and pool_seal.ingest_patient(s) not in d35
                  and pool_seal.ingest_patient(s) not in reserve)
    d35v = sorted(s for s in pool if pool_seal.ingest_patient(s) in d35)
    resv = sorted(s for s in pool if pool_seal.ingest_patient(s) in reserve and not seal.is_sealed(s))
    p = partition([free[0], free[0] + '__r2', d35v[0], resv[0]], seal, d35, reserve, pool)
    if p != {'trainable': [free[0], free[0] + '__r2'], 'd35': [d35v[0]], 'reserve': [resv[0]]}:
        fails.append(f'partition {p}')
    for bad in ('annotator_benchmark_0001', 'ImageCAS__0001', 'NotASource__x'):
        try:
            partition([bad], seal, d35, reserve, pool); fails.append(f'{bad} not refused')
        except SystemExit:
            pass
    # the hist / ceil helpers
    if ceil_half(8.01) != 8.5 or ceil_half(8.0) != 8.0:
        fails.append('ceil_half')
    print('selftest', 'ok' if not fails else fails, f'(pool {len(pool)}, trainable volumes {len(free)}, '
          f'D35 volumes {len(d35v)}, reserve volumes {len(resv)}, sealed volumes {len(seal.volumes)})')
    return not fails


if __name__ == '__main__':
    if sys.argv[1:] == ['selftest']:
        sys.exit(0 if selftest() else 1)
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--export', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--prior-failures', default='', help='comma-separated stage-2 classes that failed a J1F-2 look '
                    'with their count within 1.5x of the line (F-A23); empty for the first freeze')
    a = ap.parse_args()
    sys.exit(run(a.export, a.out, tuple(x for x in a.prior_failures.split(',') if x)))
