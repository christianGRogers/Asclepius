"""Janus 1-F round 4 (Delta): stage 2's label sets under D54 and D56, and what counts as "drawn".

Replaces every rule that read D47 Q3's "complete" ticks (F-A21's "a complete group's parent is a singleton, otherwise
{parent u children}"). The ticks are no longer read for training (D54: "replaces the D47 Q3 tick as the signal of
absence"); `read.json`'s `completeGroups` is only counted.

Stage 2 has 19 outputs:
   0 bg  1 LM  2 LAD  3 LCx  4 RCA  5 D1  6 D2  7 D3  8 OM1  9 OM2  10 Ramus  11 PDA  12 PLB
  13 S1  14 S2  15 S3  16 SN  17 Conus  18 RMA
A voxel's label is a SET of classes, stored as a uint32 bitmask (bit k = class k allowed). 0 = ignore (the empty
set). A singleton is an ordinary label. The trainer's marginal CE is -log sum_{k in set} p_k; leaf-Dice (F-A21) drops
a set voxel from class k's sums only when k is in the set.

**What counts as drawn (D56).** A branch channel of an exported extended read counts as drawn when, after its specks
are removed, it keeps at least one 26-component of >= MIN_DRAWN_VOX voxels whose longest bounding-box side is
>= MIN_DRAWN_MM, and it is not seed residue.
  - Seed copies: SegQueue14 sends an untouched seed copy as an EMPTY channel (D51 d, D52, D53), so an untouched copy
    is never drawn. Nothing else is needed for it.
  - Specks: 26-components below the size rule. Their voxels are ignore for every class (neither drawn nor absent).
  - Seed residue (a copy that was edited but not cut down to the branch): a branch channel that covers
    >= RESIDUE_FOREIGN_VOX voxels of a vessel channel outside its own territory, or whose volume is
    >= RESIDUE_PARENT_SHARE of its own parent channel. A read with residue is QUARANTINED: it is not trained in J1F-2
    at all (its four-class collapse would move the residue's voxels into the wrong vessel), and it is printed.
  - Edits are not counted: any non-empty, non-speck, non-residue channel is drawn.

**The three trained forms of a pool read.**
  D54 (an extended read with >= 1 drawn branch class): every drawn class is a singleton on its voxels; a voxel in a
    child and its own parent is the child (D47 Q4); any other overlap is ignore; every undrawn branch class is
    confirmed absent, so the parent's other voxels are the parent singleton and background is {bg}. No band.
  D56 (an extended read with no drawn branch class): trained as a four-class read for the branch labels. LAD ->
    {LAD, D1-D3, S1-S3}, LCx -> {LCx, OM1, OM2, Ramus, PDA, PLB, SN}, RCA -> {RCA, SN, Conus, RMA, PDA, PLB}, LM ->
    {LM}; background in the band of the stage-2 hosts -> the band sets (as ImageCAS-X); vessel overlaps ignore.
  Materials (stent, plaques) are dropped first in both forms: a vessel voxel also marked as material stays vessel, a
  voxel marked only as material is background (as D46 Q8 for 1-L).
ImageCAS-X (the 620): F-A21's table, unchanged, with the band widths of the freeze.

Classes that J1F-2 does not train (they miss F-A23's counts or floor) are removed from every set before training
(a set that becomes empty is ignore); their voxels in a D54 read train as their parent, and the read stays a D54 read.
"""
import numpy as np
from scipy import ndimage as ndi

NAMES19 = ['bg', 'LM', 'LAD', 'LCx', 'RCA', 'D1', 'D2', 'D3', 'OM1', 'OM2', 'Ramus', 'PDA', 'PLB',
           'S1', 'S2', 'S3', 'SN', 'Conus', 'RMA']
IDX = {n: i for i, n in enumerate(NAMES19)}
VESSELS = ('LM', 'LAD', 'LCx', 'RCA')
BRANCHES = ('D1', 'D2', 'D3', 'S1', 'S2', 'S3', 'OM1', 'OM2', 'Ramus', 'SN', 'Conus', 'RMA', 'PDA', 'PLB')
STAGE2 = ('S1', 'S2', 'S3', 'SN', 'Conus', 'RMA')
MATERIALS = ('Stent', 'Calcified plaque', 'Non-calcified plaque')
# Own parent(s) of each branch (D44's PARENT; SN, PDA and PLB leave RCA or LCx, D47 Q1).
OWN = {'D1': ('LAD',), 'D2': ('LAD',), 'D3': ('LAD',), 'S1': ('LAD',), 'S2': ('LAD',), 'S3': ('LAD',),
       'OM1': ('LCx',), 'OM2': ('LCx',), 'Ramus': ('LCx',),
       'SN': ('RCA', 'LCx'), 'PDA': ('RCA', 'LCx'), 'PLB': ('RCA', 'LCx'), 'Conus': ('RCA',), 'RMA': ('RCA',)}
# The vessels a branch channel may cover without being residue: its own parents and the LM (left ostia).
TERRITORY = {b: set(p) | ({'LM'} if set(p) & {'LAD', 'LCx'} else set()) for b, p in OWN.items()}
TERRITORY['Ramus'] |= {'LAD'}
# D56 / four-class: each vessel's set.
FOUR_SET = {'LM': ('LM',),
            'LAD': ('LAD', 'D1', 'D2', 'D3', 'S1', 'S2', 'S3'),
            'LCx': ('LCx', 'OM1', 'OM2', 'Ramus', 'PDA', 'PLB', 'SN'),
            'RCA': ('RCA', 'SN', 'Conus', 'RMA', 'PDA', 'PLB')}
# F-A21's band groups: the stage-2 classes released into background near each host.
BAND_GROUPS = {'S': ('S1', 'S2', 'S3'), 'R': ('RMA',), 'N': ('SN', 'Conus')}
BAND_HOSTS = {'S': ('LAD', 'D1', 'D2', 'D3'), 'R': ('RCA',), 'N': ('RCA', 'LCx')}

MIN_DRAWN_VOX = 20          # = the scorer of record's MIN_PIECE_VOX and L2d's component floor
MIN_DRAWN_MM = 2.0          # a component's longest bounding-box side
RESIDUE_FOREIGN_VOX = 20    # voxels of a vessel outside the branch's territory
RESIDUE_PARENT_SHARE = 0.9  # branch volume / own parent channel volume; real ImageCAS-X branches reach 0.78
S26 = np.ones((3, 3, 3), bool)


def bit(*names):
    v = 0
    for n in names:
        v |= 1 << IDX[n]
    return np.uint32(v)


def _box(mask, pad=1):
    sl = ndi.find_objects(mask.astype(np.uint8))[0]
    return tuple(slice(max(a.start - pad, 0), a.stop + pad) for a in sl)


def clean_channel(mask, sp):
    """(kept, specks) for one branch channel: kept = the 26-components that pass the size rule."""
    mask = np.asarray(mask, bool)
    kept, specks = np.zeros_like(mask), np.zeros_like(mask)
    if not mask.any():
        return kept, specks
    box = _box(mask)
    m = mask[box]
    comp, n = ndi.label(m, S26)
    keep = np.zeros(n + 1, bool)
    sizes = np.bincount(comp.ravel(), minlength=n + 1)
    for i, sl in enumerate(ndi.find_objects(comp), 1):
        if sizes[i] < MIN_DRAWN_VOX:
            continue
        ext = max((s.stop - s.start) * z for s, z in zip(sl, sp))
        keep[i] = ext >= MIN_DRAWN_MM
    k = keep[comp] & m
    kept[box] = k
    specks[box] = m & ~k
    return kept, specks


def residue_reason(name, ch, masks):
    """Why branch channel `ch` of class `name` looks like an unfinished seed copy, or None."""
    box = _box(ch)
    for v in VESSELS:
        if v in masks and v not in TERRITORY[name]:
            k = int(np.count_nonzero(ch[box] & masks[v][box]))
            if k >= RESIDUE_FOREIGN_VOX:
                return f'{name} covers {k} voxels of {v}'
    par = [masks[p] for p in OWN[name] if p in masks]
    pv = int(np.count_nonzero(np.logical_or.reduce(par))) if par else 0
    nv = int(np.count_nonzero(ch[box]))
    if pv and nv >= RESIDUE_PARENT_SHARE * pv:
        return f'{name} is {nv / pv:.2f} of its parent channel'
    return None


def classify(masks, sp):
    """masks: {SegQueue class name: bool array} of one exported read. Returns a dict:
    form ('four' | 'D54' | 'D56' | 'quarantine'), drawn (list), specks (list), residue (list of reasons),
    clean ({branch: kept mask} for drawn classes), speck_mask (bool array)."""
    ext = any(n in masks for n in BRANCHES + MATERIALS)
    shape = next(iter(masks.values())).shape
    out = {'drawn': [], 'specks': [], 'residue': [], 'clean': {}, 'speck_mask': np.zeros(shape, bool)}
    if not ext:
        out['form'] = 'four'
        return out
    for b in BRANCHES:
        if b not in masks or not masks[b].any():
            continue
        kept, sp_ = clean_channel(masks[b], sp)
        if sp_.any():
            out['specks'].append(b)
            out['speck_mask'] |= sp_
        if kept.any():
            why = residue_reason(b, kept, masks)
            if why:
                out['residue'].append(why)
            else:
                out['drawn'].append(b)
                out['clean'][b] = kept
    out['form'] = 'quarantine' if out['residue'] else ('D54' if out['drawn'] else 'D56')
    return out


def sets_D54(masks, cls):
    """uint32 set map for a D54 read (see the module docstring)."""
    shape = next(iter(masks.values())).shape
    vessel = {v: np.asarray(masks[v], bool) for v in VESSELS if v in masks}
    drawn = cls['clean']
    nin = np.zeros(shape, np.uint8)
    for m in list(vessel.values()) + list(drawn.values()):
        nin += m
    out = np.full(shape, bit('bg'), np.uint32)
    for v, m in vessel.items():
        out[m & (nin == 1)] = bit(v)
    for b, m in drawn.items():
        out[m & (nin == 1)] = bit(b)
        # D47 Q4: a child over its own parent, and nothing else, is the child.
        own = np.zeros(shape, bool)
        for p in OWN[b]:
            if p in vessel:
                own |= m & vessel[p]
        if len(OWN[b]) > 1:        # SN/PDA/PLB: over RCA or LCx, but not both at once
            both = vessel.get('RCA', np.zeros(shape, bool)) & vessel.get('LCx', np.zeros(shape, bool))
            own &= ~both
        out[own & (nin == 2)] = bit(b)
    over = nin >= 2
    claimed = np.zeros(shape, bool)
    for b, m in drawn.items():
        for p in OWN[b]:
            if p in vessel:
                claimed |= m & vessel[p] & (nin == 2)
    out[over & ~claimed] = 0                    # other overlaps: ignore
    out[cls['speck_mask'] & (nin == 0)] = 0     # specks: ignore
    return out


def band_sets(host, dist_mm, bg_mask, widths, prox=None):
    """Background band sets around the stage-2 hosts (F-A21's table, the widths of the freeze).
    host: {'S': mask, 'R': mask, 'N': mask}; dist_mm: {g: distance map from host g} (computed by the caller);
    widths: {g: mm or None (group not trained)}. `prox` restricts N to the proximal RCA/LCx (the caller's arc rule)."""
    out = np.where(bg_mask, bit('bg'), np.uint32(0)).astype(np.uint32)
    for g, names in BAND_GROUPS.items():
        w = widths.get(g)
        if w is None or g not in dist_mm:
            continue
        inside = bg_mask & (dist_mm[g] <= w)
        out[inside] |= bit(*names)
    return out


def sets_D56(masks, host_dist, widths):
    """uint32 set map for a D56 (or four-class) read: vessels by FOUR_SET, overlaps ignore, band in background."""
    shape = next(iter(masks.values())).shape
    vessel = {v: np.asarray(masks[v], bool) for v in VESSELS if v in masks}
    nin = np.zeros(shape, np.uint8)
    for m in vessel.values():
        nin += m
    bg = nin == 0
    out = band_sets(None, host_dist, bg, widths)
    for v, m in vessel.items():
        out[m & (nin == 1)] = bit(*FOUR_SET[v])
    out[nin >= 2] = 0
    return out


def drop_untrained(sets, trained):
    """Remove classes J1F-2 does not train from every set; a branch that is not trained becomes its parent in a D54
    read (the caller maps it before calling); an emptied set is ignore."""
    keep = bit('bg', *VESSELS, 'D1', 'D2', 'D3', 'OM1', 'OM2', 'Ramus', 'PDA', 'PLB', *trained)
    return sets & keep


def selftest():
    sp = np.array([.5, .5, .5])
    z = np.zeros((40, 40, 40), bool)
    lad = z.copy(); lad[20, 20, 2:38] = True; lad = ndi.binary_dilation(lad, iterations=2)
    s1 = z.copy(); s1[20, 21:36, 20] = True; s1 = ndi.binary_dilation(s1, iterations=1)
    rca = z.copy(); rca[5, 5, 2:30] = True; rca = ndi.binary_dilation(rca, iterations=1)
    m = {'LM': z.copy(), 'LAD': lad, 'LCx': z.copy(), 'RCA': rca, 'S1': s1, 'D1': z.copy()}
    c = classify(m, sp)
    assert c['form'] == 'D54' and c['drawn'] == ['S1'], c
    s = sets_D54(m, c)
    assert s[20, 30, 20] == bit('S1') and s[20, 20, 5] == bit('LAD') and s[0, 0, 0] == bit('bg')
    assert s[20, 21, 20] == bit('S1'), 'child over its own parent is the child (D47 Q4)'
    # S1 over the RCA is an unrelated overlap -> residue if large, ignore if small
    m2 = dict(m); m2['S1'] = s1 | rca
    assert classify(m2, sp)['form'] == 'quarantine'
    # a speck-only branch read is D56; its speck is not drawn
    m3 = dict(m); sk = z.copy(); sk[30, 30, 30] = True; m3['S1'] = sk
    c3 = classify(m3, sp)
    assert c3['form'] == 'D56' and c3['specks'] == ['S1'] and not c3['drawn'], c3
    # plaque only: D56
    m4 = {k: v for k, v in m.items() if k in VESSELS}; m4['Calcified plaque'] = lad
    assert classify(m4, sp)['form'] == 'D56'
    # four-class
    assert classify({k: v for k, v in m.items() if k in VESSELS}, sp)['form'] == 'four'
    # D56 sets
    d = {'S': ndi.distance_transform_edt(~lad, sampling=sp)}
    s5 = sets_D56(m4, d, {'S': 3.0})
    assert s5[20, 20, 5] == bit(*FOUR_SET['LAD'])
    assert s5[20, 24, 20] == bit('bg', 'S1', 'S2', 'S3') and s5[0, 39, 39] == bit('bg')
    # residue by parent share: a copy of the whole LAD as D1
    m6 = dict(m); m6['D1'] = lad.copy()
    assert classify(m6, sp)['form'] == 'quarantine'
    print('j1f2_labels selftest ok')


if __name__ == '__main__':
    selftest()
