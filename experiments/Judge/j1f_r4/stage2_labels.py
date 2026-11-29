"""Janus 1-F round 4, the judge's rule of record (F-A38), from Foxtrot's v4 rule with two changes: stage 2's training labels from a pool read, under D54 and D56. CPU, arrays only.

This file is the stage-2 label rule. The J1F-2 trainer's label writer and the freeze (`j1f2_freeze.py`) both call it,
so "drawn", "absent" and the label sets mean one thing in both. It replaces every rule that used D47 Q3's
"complete" ticks (D54 removed them; the ticks a read may still carry are recorded and never used).

Output classes of J1F-2 (19 values; ignore on disk is max + 1 = 19, F-A29's rule):
  0 bg, 1 LM, 2 LAD, 3 LCx, 4 RCA, 5 D1, 6 D2, 7 D3, 8 OM1, 9 OM2, 10 Ramus, 11 PDA, 12 PLB,
  13 S1, 14 S2, 15 S3, 16 SN, 17 Conus, 18 RMA.
Label SETS (marginal CE + leaf-Dice, F-A21) are stored as codes >= SET_BASE (20) with the fixed table `set_table()`.

**A branch class is DRAWN in a read** (`classify_read`) when all four hold:
  1. the read is an extended read (21 channels; a four-class read draws nothing);
  2. its channel has a 26-component of >= DRAWN_MIN_VOX (20) voxels whose centreline is >= DRAWN_MIN_MM (3 mm);
  3. it is not seed-like: < SEED_LIKE_FRACTION (0.5) of its voxels lie in a vessel channel (LM, LAD, LCx, RCA) other
     than its own parent(s). An untouched or half-cut copy of the whole-tree seed (D26, D51) fails this. D51 (d)
     already sends an untouched copy as an empty channel; this catches a copy an older module sent, or one the
     annotator started to cut and left;
     It is also seed-like (judge, from Delta v4's residue test) when it covers >= PARENT_COVER (0.5) of one of its own
     parent channels: a copy cut down to the parent's territory but not to the branch (a "D1" that is the LAD).
     Under D47 Q4 such a channel would turn the whole parent into the branch;
  4. the channel read is the one the export wrote: the reviewer's revision when there is one (#331), else the
     annotator's read. Edits are therefore judged on the exported submission only, never on a draft.
  A non-empty channel that fails 2 is a SPECK: not drawn, its voxels that no kept channel claims become ignore,
  counted. One that fails 3 is SEED_LIKE, and **the whole read is quarantined** (judge, from Delta v4): not trained,
  not counted, not measured, printed. Whether its branch was looked for cannot be told from it.

**The read's kind:**
  four  a four-class read: each parent is {parent and its trained children} (F-A21, unchanged);
  D56   an extended read with NO branch class drawn (plaque or stent work only, a D47 Q6 flag, or only specks): trained exactly as a four-class read, for the branch labels only (D56). No branch is absent;
  D54   an extended read with >= 1 branch class drawn: every drawn class is a singleton; every branch class NOT drawn
        is CONFIRMED ABSENT (D54), so each parent is the singleton {parent}. This is read-wide, as D54 says ("every
        extended read that draws at least one branch class"), not per group.
  quarantine  an extended read with a SEED_LIKE branch channel: not trained in J1F-2 (judge).

**Labels** (`label_sets`), in this order:
  a. materials (stent, calcified, non-calcified plaque) are dropped first: a vessel voxel also marked plaque stays
     vessel; a voxel marked only as material is background (D46 Q8's rule; D56: "materials and vessels unchanged");
  b. a drawn class without a J1F-2 head (`trained` excludes it, F-A22's fold) is folded into its parent channel;
  c. SN, PDA and PLB components take the vessel they leave by SegQueue's contact rule (D47 Q1, pinned labels.py);
  d. overlaps (D47 Q4 as amended): a branch over its own parent is the branch; any other shared voxel is ignore;
  e. vessel voxels get their parent's set by kind (above); branch voxels their singleton; background is {bg}.
Traced ImageCAS-X cases are labelled by `icx_label_sets` (F-A21's band sets around each host, unchanged by D54/D56).
Self-test: python stage2_labels.py selftest
"""
import hashlib
import itertools
import os
import sys

import numpy as np
from scipy import ndimage as ndi

_HERE = os.path.dirname(os.path.abspath(__file__))
_LIB = os.path.join(_HERE, '../../../trillium/janus1f/lib')
sys.path.insert(0, _LIB)
import j1f_scorer as S  # noqa: E402  (the scorer of record; pins tf1.py and labels.py at import)
from segqueue14 import labels as SQ  # noqa: E402

SCORER_SHA256 = '5221032f3dc086d686b63fa946149a215ac00738a87fd9669d7faa15962b2e5b'
assert S.scorer_sha256() == SCORER_SHA256, 'trillium/janus1f/lib/j1f_scorer.py is not the scorer of record (F-A28)'

CLASSES = ['bg', 'LM', 'LAD', 'LCx', 'RCA', 'D1', 'D2', 'D3', 'OM1', 'OM2', 'Ramus', 'PDA', 'PLB',
           'S1', 'S2', 'S3', 'SN', 'Conus', 'RMA']
IDX = {n: i for i, n in enumerate(CLASSES)}
VESSELS = ('LM', 'LAD', 'LCx', 'RCA')
STAGE1_BRANCHES = ('D1', 'D2', 'D3', 'OM1', 'OM2', 'Ramus', 'PDA', 'PLB')
STAGE2 = ('S1', 'S2', 'S3', 'SN', 'Conus', 'RMA')
BRANCHES = ('D1', 'D2', 'D3', 'S1', 'S2', 'S3', 'OM1', 'OM2', 'Ramus', 'SN', 'Conus', 'RMA', 'PDA', 'PLB')
MATERIALS = tuple(SQ.MATERIALS)
FIXED_PARENT = {'D1': 'LAD', 'D2': 'LAD', 'D3': 'LAD', 'S1': 'LAD', 'S2': 'LAD', 'S3': 'LAD',
                'OM1': 'LCx', 'OM2': 'LCx', 'Ramus': 'LCx', 'Conus': 'RCA', 'RMA': 'RCA'}
CONTACT = ('SN', 'PDA', 'PLB')                       # parent decided per component, RCA or LCx (D47 Q1)
POSSIBLE_PARENTS = {**{b: (p,) for b, p in FIXED_PARENT.items()}, **{b: ('LCx', 'RCA') for b in CONTACT}}
CHILDREN = {'LM': (), 'LAD': ('D1', 'D2', 'D3', 'S1', 'S2', 'S3'),
            'LCx': ('OM1', 'OM2', 'Ramus', 'PDA', 'PLB', 'SN'), 'RCA': ('PDA', 'PLB', 'SN', 'Conus', 'RMA')}
assert sorted(BRANCHES) == sorted(SQ.PARENT), 'the 14 branch classes must be SegQueue14 D44 classes'

IGNORE_DISK = 19
SET_BASE = 20
DRAWN_MIN_VOX = 20
DRAWN_MIN_MM = 3.0
SEED_LIKE_FRACTION = 0.5
PARENT_COVER = 0.5
ALL_TRAINED = tuple(STAGE1_BRANCHES + STAGE2)

DRAWN, ABSENT, UNKNOWN, SPECK, SEED_LIKE, EMPTY, NOT_IN_READ = (
    'drawn', 'absent', 'unknown', 'speck', 'seed_like', 'empty', 'not_in_read')
KIND_FOUR, KIND_D56, KIND_D54, KIND_Q = 'four', 'D56', 'D54', 'quarantine'


def rule_sha256():
    return hashlib.sha256(open(os.path.abspath(__file__), 'rb').read()).hexdigest()


# ------------------------------------------------------------------------------------------- drawn
def _longest_component_mm(mask, sp):
    """Largest centreline length (mm) among the mask's 26-components of >= DRAWN_MIN_VOX voxels; 0 if none."""
    comp, nc = ndi.label(mask, S.S26)
    if not nc:
        return 0.0, 0
    sizes = np.bincount(comp.ravel())[1:]
    best, nbig = 0.0, 0
    objs = ndi.find_objects(comp)
    for i in np.argsort(-sizes):
        if sizes[i] < DRAWN_MIN_VOX:
            break
        nbig += 1
        sl = tuple(slice(max(s.start - 1, 0), s.stop + 1) for s in objs[i])
        p = comp[sl] == i + 1
        pts = np.argwhere(S._skeleton(p))
        if not len(pts):
            pts = S._tf1._fallback_points(p, sp)
        best = max(best, S._graph_length(pts, sp))
        if best >= DRAWN_MIN_MM:
            break
    return best, nbig


def channel_status(name, m, masks, sp):
    """DRAWN / SPECK / SEED_LIKE / EMPTY for branch channel `name` of an extended read."""
    if m is None or not m.any():
        return EMPTY, {}
    m_full, masks_full = m, masks
    idx = np.argwhere(m)                               # work in the channel's bounding box (one voxel wider)
    box = tuple(slice(max(a - 1, 0), b + 2) for a, b in zip(idx.min(0), idx.max(0)))
    m = m[box]
    masks = {k: (v[box] if v is not None else None) for k, v in masks.items()}
    own = POSSIBLE_PARENTS[name]
    other = np.zeros(m.shape, bool)
    for v in VESSELS:
        if v not in own and masks.get(v) is not None:
            other |= masks[v]
    frac_other = float((m & other).sum()) / float(m.sum())
    if frac_other >= SEED_LIKE_FRACTION:
        return SEED_LIKE, {'frac_other_vessel': round(frac_other, 3)}
    for v in own:                                     # judge: a copy cut to the parent's territory, not the branch
        pv = masks_full.get(v)
        if pv is not None and pv.sum() >= DRAWN_MIN_VOX and (m_full & pv).sum() >= PARENT_COVER * pv.sum():
            return SEED_LIKE, {'covers_parent': v, 'cover': round(float((m_full & pv).sum()) / float(pv.sum()), 3)}
    mm, nbig = _longest_component_mm(m, sp)
    if mm < DRAWN_MIN_MM:
        return SPECK, {'longest_mm': round(mm, 2), 'vox': int(m.sum())}
    return DRAWN, {'longest_mm': round(mm, 2), 'vox': int(m.sum())}


def classify_read(masks, sp, extended, complete_groups=None):
    """`masks`: {class name: bool array} as the export wrote them (missing name = channel absent from the read).
    Returns {'kind', 'status': {branch: status}, 'drawn': [...], 'complete_groups_ignored': ...}."""
    sp = np.asarray(sp, float)
    status, detail = {}, {}
    if not extended:
        status = {b: NOT_IN_READ for b in BRANCHES}
        kind = KIND_FOUR
    else:
        for b in BRANCHES:
            st, d = channel_status(b, masks.get(b), masks, sp)
            status[b], detail[b] = st, d
        drawn = [b for b in BRANCHES if status[b] == DRAWN]
        kind = KIND_Q if any(status[b] == SEED_LIKE for b in BRANCHES) else KIND_D54 if drawn else KIND_D56
        for b in BRANCHES:
            if status[b] != DRAWN:
                status[b] = (ABSENT if kind == KIND_D54 else UNKNOWN) if status[b] == EMPTY else status[b]
    return {'kind': kind, 'status': status, 'detail': detail,
            'drawn': [b for b in BRANCHES if status[b] == DRAWN],
            'complete_groups_ignored': complete_groups}


# ------------------------------------------------------------------------------------------- sets
def set_table(trained=ALL_TRAINED):
    """The fixed code table: [(code, frozenset of class indices)], codes from SET_BASE. Deterministic in `trained`.
    Parent sets (four / D56 reads) first, then every union of ImageCAS-X's band sets (F-A21)."""
    tr = set(trained)
    sets = []
    for v in ('LAD', 'LCx', 'RCA'):
        kids = [c for c in CHILDREN[v] if c in tr]
        if kids:
            sets.append(frozenset([IDX[v]] + [IDX[c] for c in kids]))
    band = [tuple(c for c in grp if c in tr) for grp in (('S1', 'S2', 'S3'), ('RMA',), ('RMA', 'SN', 'Conus'), ('SN',))]
    band = [b for b in band if b]
    for k in range(1, len(band) + 1):
        for combo in itertools.combinations(band, k):
            s = frozenset([0] + [IDX[c] for g in combo for c in g])
            if s not in sets:
                sets.append(s)
    assert SET_BASE + len(sets) <= 255
    return [(SET_BASE + i, s) for i, s in enumerate(sets)]


def _code(table, members):
    members = frozenset(members)
    if len(members) == 1:
        return next(iter(members))
    for c, s in table:
        if s == members:
            return c
    raise KeyError(f'no code for set {sorted(CLASSES[i] for i in members)}')


def label_sets(masks, sp, info, trained=ALL_TRAINED, table=None):
    """One pool read -> uint8 code map (0-18 singletons, 19 ignore, >= 20 sets of `table`). See the module text."""
    if info['kind'] == KIND_Q:
        raise ValueError('a quarantined read (seed-like branch channel) is not trained in J1F-2')
    table = table or set_table(trained)
    sp = np.asarray(sp, float)
    shape = next(m.shape for m in masks.values() if m is not None)
    z = np.zeros(shape, bool)
    vessel = {v: (masks.get(v) if masks.get(v) is not None else z).copy() for v in VESSELS}
    kept = {}                                         # drawn branch channels that train as themselves
    dropped = np.zeros(shape, bool)                   # specks, seed copies: ignore where nothing else claims them
    for b in BRANCHES:
        m = masks.get(b)
        if m is None or not m.any():
            continue
        if info['status'].get(b) == DRAWN:
            if b in trained:
                kept[b] = m.copy()
            elif b in FIXED_PARENT:                   # (b) folded into its parent
                vessel[FIXED_PARENT[b]] |= m
            else:
                kept['_fold_' + b] = m.copy()
        else:
            dropped |= m
    # (c) contact branches: which vessel each component leaves
    contact = [(b, kept.get(b, kept.get('_fold_' + b))) for b in CONTACT]
    contact = [(b, m) for b, m in contact if m is not None]
    side = {}
    if contact:
        par = {'RCA': vessel['RCA'] | sum((kept[b] for b in ('Conus', 'RMA') if b in kept), z),
               'LCx': vessel['LCx'] | sum((kept[b] for b in ('OM1', 'OM2', 'Ramus') if b in kept), z)}
        res = SQ.assign_contact_branches(contact, par)
        side = res['masks']                           # {'RCA': voxels of SN/PDA/PLB leaving RCA, 'LCx': ...}
        for b in CONTACT:
            if '_fold_' + b in kept:
                m = kept.pop('_fold_' + b)
                vessel['RCA'] |= m & side['RCA']; vessel['LCx'] |= m & side['LCx']
    names = list(VESSELS) + list(kept)
    stack = np.stack([vessel[v] for v in VESSELS] + [kept[b] for b in kept])
    n = stack.sum(0)
    out = np.zeros(shape, np.uint8)
    # singletons
    for i, nm in enumerate(names):
        sel = stack[i] & (n == 1)
        if nm in VESSELS:
            if info['kind'] == KIND_D54:
                out[sel] = IDX[nm]
            else:
                kids = [c for c in CHILDREN[nm] if c in trained]
                out[sel] = _code(table, [IDX[nm]] + [IDX[c] for c in kids])
        else:
            out[sel] = IDX[nm]
    # (d) overlaps
    multi = n >= 2
    if multi.any():
        out[multi] = IGNORE_DISK
        bi = [i for i, nm in enumerate(names) if nm not in VESSELS]
        for i in bi:
            b = names[i]
            if b in FIXED_PARENT:
                pv = {FIXED_PARENT[b]: stack[i]}
            else:
                pv = {'RCA': stack[i] & side.get('RCA', z), 'LCx': stack[i] & side.get('LCx', z)}
            for p, bm in pv.items():
                j = names.index(p)
                pair = multi & bm & stack[j] & (n == 2)
                out[pair] = IDX[b]
    out[(n == 0) & dropped] = IGNORE_DISK
    return out


def decode_members(code, table):
    if code < len(CLASSES):
        return {code}
    if code == IGNORE_DISK:
        return set()
    return set(dict(table)[code])


# ------------------------------------------------------------------------------------------- ImageCAS-X (F-A21)
def icx_label_sets(lab, sp, band_mm, trained=ALL_TRAINED, table=None, prox_rca=None, prox_lcx=None):
    """ImageCAS-X stage-1 map (0-12, 255) -> stage-2 codes. Traced voxels are singletons; 255 -> ignore; background
    within band_mm[group] of a host takes the union of its band sets (F-A21). `prox_rca` / `prox_lcx`: masks of the
    proximal RCA (30 mm) and LCx (20 mm) hosts; when None they are not used (callers pass them)."""
    table = table or set_table(trained)
    tr = set(trained)
    sp = np.asarray(sp, float)
    out = np.where(lab == S.IGNORE, IGNORE_DISK, lab).astype(np.uint8)
    bg = lab == 0
    hosts = [('LAD', np.isin(lab, (2, 5, 6, 7)), ('S1', 'S2', 'S3')), ('RCA', lab == 4, ('RMA',))]
    if prox_rca is not None:
        hosts.append(('RCA', prox_rca, ('RMA', 'SN', 'Conus')))
    if prox_lcx is not None:
        hosts.append(('LCx', prox_lcx, ('SN',)))
    mem = np.zeros(lab.shape, np.int64)              # bit c set if class c joins the background set
    for g, host, cls in hosts:
        cls = [c for c in cls if c in tr]
        if not cls or not host.any():
            continue
        near = bg & (ndi.distance_transform_edt(~host, sampling=sp) <= band_mm[g])
        for c in cls:
            mem[near] |= 1 << IDX[c]
    for bits in np.unique(mem[bg & (mem > 0)]):
        members = [0] + [i for i in range(len(CLASSES)) if bits >> i & 1]
        out[bg & (mem == bits)] = _code(table, members)
    return out


# ------------------------------------------------------------------------------------------- self-test
def _toy_read():
    """A tiny extended read: LM -> LAD with S1 drawn off it (ostium over the LAD), LCx, RCA with a conus."""
    sh = (30, 60, 60)
    m = {k: np.zeros(sh, bool) for k in list(VESSELS) + list(BRANCHES) + list(MATERIALS)}
    m['LM'][15, 5:9, 5] = True
    m['LAD'][15, 9:50, 5] = True
    m['LCx'][15, 5, 6:50] = True
    m['RCA'][15, 55, 10:55] = True
    m['S1'][15:29, 20:22, 5] = True     # 28 voxels, 14 mm, its first voxel over the LAD
    m['Conus'][16:29, 55, 30:32] = True
    m['Conus'][15, 55, 30] = True       # over its parent
    return m


def selftest():
    sp = (1.0, 1.0, 1.0)
    T = set_table()
    fails = []

    def ok(cond, what):
        (None if cond else fails.append(what))

    # 1. four-class read: parents are {parent + children}
    m = _toy_read()
    four = {k: m[k] for k in VESSELS}
    i4 = classify_read(four, sp, extended=False)
    ok(i4['kind'] == KIND_FOUR, 'four-class kind')
    o = label_sets(four, sp, i4)
    ok(decode_members(o[15, 20, 5], T) == {IDX['LAD'], IDX['D1'], IDX['D2'], IDX['D3'], IDX['S1'], IDX['S2'], IDX['S3']},
       'four-class LAD voxel is {LAD, D1-D3, S1-S3}')
    # 2. D54: S1 and Conus drawn -> LAD and RCA singletons; S1 over LAD -> S1; undrawn D1 absent
    i = classify_read(m, sp, extended=True)
    ok(i['kind'] == KIND_D54 and set(i['drawn']) == {'S1', 'Conus'}, f'D54 drawn {i["drawn"]}')
    ok(i['status']['D1'] == ABSENT and i['status']['OM1'] == ABSENT, 'undrawn branches are absent (D54)')
    o = label_sets(m, sp, i)
    ok(o[15, 30, 5] == IDX['LAD'], 'D54 LAD voxel is the singleton LAD')
    ok(o[20, 20, 5] == IDX['S1'] and o[15, 20, 5] == IDX['S1'], 'S1 voxel and S1-over-LAD voxel are S1 (D47 Q4)')
    ok(o[15, 55, 30] == IDX['Conus'], 'Conus over RCA is Conus')
    # 3. D56: plaque only -> four-class labels for branches; plaque voxel outside the lumen is background
    m2 = {k: v.copy() for k, v in _toy_read().items()}
    for b in BRANCHES:
        m2[b][:] = False
    m2['Calcified plaque'][15, 30, 5:8] = True
    i = classify_read(m2, sp, extended=True)
    ok(i['kind'] == KIND_D56 and i['status']['D1'] == UNKNOWN, 'branchless extended read is D56, nothing absent')
    o = label_sets(m2, sp, i)
    ok(len(decode_members(o[15, 30, 5], T)) == 7, 'D56 LAD voxel (also plaque) is {LAD + children}')
    ok(o[15, 30, 7] == 0, 'material-only voxel is background')
    # 4. a seed copy is not drawn; with nothing else drawn the read is D56
    m3 = {k: v.copy() for k, v in m2.items()}
    m3['D1'] = m3['LM'] | m3['LAD'] | m3['LCx'] | m3['RCA']
    i = classify_read(m3, sp, extended=True)
    ok(i['status']['D1'] == SEED_LIKE and i['kind'] == KIND_Q, 'a seed copy is seed-like and quarantines the read')
    try:
        label_sets(m3, sp, i); fails.append('a quarantined read was labelled')
    except ValueError:
        pass
    # 4b (judge). a "D1" that is a copy of the LAD alone (no foreign voxels) is seed-like too
    m3b = {k: v.copy() for k, v in _toy_read().items()}
    m3b['D1'] = m3b['LAD'].copy()
    ib = classify_read(m3b, sp, extended=True)
    ok(ib['status']['D1'] == SEED_LIKE and ib['kind'] == KIND_Q, 'a parent-only copy is seed-like (covers its parent)')
    # 4c (judge). a real branch whose ostium lies over its parent stays drawn
    ok(classify_read(_toy_read(), sp, True)['status']['S1'] == DRAWN, 'an ostium over the parent is not a copy')
    # 5. a speck is not drawn, its own voxels become ignore
    m4 = {k: v.copy() for k, v in m2.items()}
    m4['OM1'][5, 40:42, 40] = True
    i = classify_read(m4, sp, extended=True)
    ok(i['status']['OM1'] == SPECK and i['kind'] == KIND_D56, 'a 2-voxel stroke is a speck')
    o = label_sets(m4, sp, i)
    ok(o[5, 40, 40] == IGNORE_DISK, 'speck voxels are ignore')
    # 6. ticks are ignored: same labels with or without
    i_t = classify_read(m, sp, extended=True, complete_groups=['LAD branches'])
    ok(i_t['kind'] == classify_read(m, sp, True)['kind'] and
       (label_sets(m, sp, i_t) == label_sets(m, sp, classify_read(m, sp, True))).all(), 'complete ticks change nothing')
    # 7. untrained S1 folds into LAD (singleton LAD in a D54 read)
    tr = tuple(c for c in ALL_TRAINED if c != 'S1')
    o = label_sets(m, sp, classify_read(m, sp, True), trained=tr)
    ok(o[20, 20, 5] == IDX['LAD'], 'a drawn class without a head trains as its parent')
    # 8. unrelated overlap (S1 over LCx) is ignore
    m5 = {k: v.copy() for k, v in m.items()}
    m5['LCx'][16, 20, 5] = True
    o = label_sets(m5, sp, classify_read(m5, sp, True))
    ok(o[16, 20, 5] == IGNORE_DISK, 'branch over a non-parent is ignore')
    # 9. ImageCAS-X band sets
    lab = np.zeros((20, 40, 40), np.uint8); lab[10, 5:35, 10] = 2; lab[10, 20, 30:35] = 4
    o = icx_label_sets(lab, sp, {'LAD': 5.0, 'RCA': 5.0, 'LCx': 5.0})
    ok(decode_members(o[10, 20, 13], T) == {0, IDX['S1'], IDX['S2'], IDX['S3']}, 'band voxel near the LAD')
    ok(o[10, 20, 20] == 0, 'voxel outside every band is bg')
    ok(o[10, 20, 10] == IDX['LAD'], 'traced voxel is a singleton')
    for f in fails:
        print('FAIL', f)
    print('selftest', 'ok' if not fails else f'{len(fails)} FAILED', f'(rule sha256 {rule_sha256()})')
    return not fails


if __name__ == '__main__':
    if sys.argv[1:] == ['selftest']:
        sys.exit(0 if selftest() else 1)
    print(__doc__)
