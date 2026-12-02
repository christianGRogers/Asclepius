"""Janus 1-F round 4 (Crucible), Q-F4-1: what D54 read literally does to an extended read with NO branch drawn.

A read is extended through plaque work alone (D53) or a flagged case (D47 Q6) and may draw no branch at all. D54 read
literally makes all 14 branch classes "confirmed absent" there, so every branch the reader left in its parent becomes a
parent singleton in the training label. On ImageCAS-X's own labels (the 40 stand-in TRAINING cases), this measures how
much of each parent group that is: the share of the group's voxels and of its centreline (skeleton of the whole tree)
that ImageCAS-X calls a traced branch (D1-D3; OM1, OM2, Ramus; PDA, PLB by the vessel they leave), and the share of
cases in which each stage-1 branch class is present (>= 5 mm, the scorer of record's presence).
Usage: python nobranch_cost.py <icx_label_dir> <out.json>
"""
import json, os, sys
from multiprocessing import Pool
import numpy as np, nibabel as nb

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'trillium', 'janus1f', 'lib')]
import j1f_scorer as S  # noqa
from fetch_standin_cases import chosen  # noqa


def one(job):
    d, cid = job
    im = nb.load(os.path.join(d, '%d.coronary.nii.gz' % (int(cid[1:]) + 1))); z = np.array(im.header.get_zooms()[:3], float)
    lab, _ = S.stage1_labels(np.asarray(im.dataobj).astype(np.uint8), z)
    four = S.collapse4(lab, z)
    tree = (lab > 0) & (lab != S.IGNORE)
    skel = S._skeleton(tree)
    pres = S.presence(S.pieces_of(lab, z))
    row = {'case': cid, 'present': {S.NAMES[c]: bool(pres[c]) for c in S.BRANCHES}}
    for g, v in (('LAD', 2), ('LCx', 3), ('RCA', 4)):
        grp = four == v
        br = grp & (lab >= 5) & (lab <= 12)
        row[g] = {'vox_share': float(br.sum() / max(grp.sum(), 1)),
                  'cl_share': float((br & skel).sum() / max((grp & skel).sum(), 1))}
    return row


if __name__ == '__main__':
    d, outp = sys.argv[1], sys.argv[2]
    with Pool(2) as p:
        rows = p.map(one, [(d, c) for c in chosen(40)])
    summ = {g: {k: round(float(np.median([r[g][k] for r in rows])), 3) for k in ('vox_share', 'cl_share')}
            for g in ('LAD', 'LCx', 'RCA')}
    summ['prevalence'] = {c: round(float(np.mean([r['present'][c] for r in rows])), 3) for c in rows[0]['present']}
    summ['cases_with_no_branch_present'] = int(sum(not any(r['present'].values()) for r in rows))
    json.dump({'rows': rows, 'median': summ}, open(outp, 'w'), indent=1)
    print(json.dumps(summ, indent=1))
