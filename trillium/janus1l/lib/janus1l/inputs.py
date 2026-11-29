"""predict's input folders (master plan §5.3): $W/in/locked100 and $W/in/d60, as `cNNNN_0000.nii.gz` links to
`<cases>/cNNNN/ct.nii.gz`. Each folder holds exactly its set; a sealed, training or tuning id refuses (L-A21 #2).

  python -m janus1l.inputs <W> <cases dir>
"""
import os
import sys

from . import cases


def link(work, cases_dir, sp=None):
    sp = sp or cases.load()
    out = {}
    for which, ids in (('locked100', sp['locked100']), ('d60', sp['d60'])):
        cases.refuse_predict(ids, sp, which)
        d = os.path.join(work, 'in', which)
        os.makedirs(d, exist_ok=True)
        present = sorted(f[:-len('_0000.nii.gz')] for f in os.listdir(d) if f.endswith('_0000.nii.gz'))
        cases.refuse_predict(sorted(set(present) | set(ids)), sp, which)      # nothing else already in there
        miss = []
        for c in ids:
            src = os.path.join(cases_dir, c, 'ct.nii.gz')
            if not os.path.exists(src):
                miss.append(c)
                continue
            dst = os.path.join(d, f'{c}_0000.nii.gz')
            if not os.path.lexists(dst):
                os.symlink(src, dst)
        if miss:
            raise cases.CaseError(f'{len(miss)} {which} CT(s) missing in {cases_dir}, e.g. {miss[:3]}')
        out[which] = len(ids)
    return out


if __name__ == '__main__':
    try:
        n = link(sys.argv[1], sys.argv[2])
    except cases.CaseError as e:
        sys.exit(f'[janus1l] REFUSE: {e}')
    print(f"[janus1l] predict inputs: locked100 {n['locked100']}, d60 {n['d60']}; no sealed, training or tuning id")
