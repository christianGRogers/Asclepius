"""`transfer` resumes (#302): which of its parts a rerun may skip. It decides nothing and changes no output.

Jobs 1634897 and 1642012 hit the 2:00:00 limit in the Rule T reports, after the exports and rule_t.json were written.
A rerun now skips:
  * an export folder whose threshold_export.py run finished: voxels.json (written only after every case) lists
    exactly the 60 D60 ids, and each asked-for t{t:.3f} folder holds a .nii.gz for each of them;
  * a rule_t.py run whose marker (written by `mark` right after it) names the same candidate, the same grid, the
    same select.json sha256 and the output file's own sha256. A rule_t.json without a marker (jobs 1634897,
    1642012) is computed again: nothing recorded which candidate it was for. rule_t.py is deterministic on the same
    exports, so the bytes, and the sha256, are the same.

  python -m janus1l.resume exported <thr dir> <t>...                      exit 0 = done (skip), 1 = run it
  python -m janus1l.resume rule-t <out.json> <cand> <select sha256> <t>... exit 0 = done (skip), 1 = run it
  python -m janus1l.resume mark <out.json> <cand> <select sha256> <t>...  record a finished rule_t.py run
"""
import hashlib
import json
import os
import sys

from . import config


def d60_ids(path=None):
    return sorted(json.load(open(path or config.D60_PATH))['drift60'])


def _grid(ts):
    return [round(float(t), 3) for t in ts]


def exported(thr_dir, ts, ids=None):
    """(done, why): threshold_export.py finished in thr_dir for every t and exactly the given ids (default D60)."""
    ids = sorted(ids if ids is not None else d60_ids())
    try:
        rows = json.load(open(os.path.join(thr_dir, 'voxels.json')))
        got = sorted(r['case'] for r in rows)
    except (OSError, ValueError, KeyError, TypeError) as e:
        return False, f'no finished voxels.json ({type(e).__name__})'
    if got != ids:
        return False, f'voxels.json lists {len(got)} cases, not the {len(ids)} expected'
    for t in _grid(ts):
        d = os.path.join(thr_dir, f't{t:.3f}')
        miss = [c for c in ids if not os.path.isfile(os.path.join(d, c + '.nii.gz'))]
        if miss:
            return False, f'{d}: {len(miss)} export(s) missing'
    return True, f'{len(ids)} cases x {len(ts)} thresholds already exported'


def _sha(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()


def _marker(out):
    return out + '.done'


def _record(out, cand, sel, ts):
    return {'cand': cand, 'select_sha256': sel, 'grid': _grid(ts), 'sha256': _sha(out)}


def mark(out, cand, sel, ts):
    rec = _record(out, cand, sel, ts)
    with open(_marker(out) + '.part', 'w') as f:
        json.dump(rec, f)
    os.replace(_marker(out) + '.part', _marker(out))
    return rec


def rule_t_done(out, cand, sel, ts):
    """(done, why): rule_t.py already wrote `out` for this candidate, grid and select.json, and it is unchanged."""
    if not os.path.isfile(out):
        return False, 'not written yet'
    try:
        rec = json.load(open(_marker(out)))
    except (OSError, ValueError) as e:
        return False, f'no marker ({type(e).__name__}): computed again'
    try:
        res = json.load(open(out))
    except ValueError:
        return False, 'not valid JSON (cut off): computed again'
    if rec != _record(out, cand, sel, ts):
        return False, 'its marker names another candidate, grid, select.json or file: computed again'
    if res.get('select_sha256') != sel or _grid(res.get('grid', [])) != _grid(ts) or res.get('n_cases') != 60:
        return False, 'its contents differ from the marker: computed again'
    return True, f'already written for {cand}: sha256 {rec["sha256"]}'


def main(argv):
    if argv[:1] == ['exported'] and len(argv) >= 3:
        ok, why = exported(argv[1], argv[2:])
    elif argv[:1] in (['rule-t'], ['mark']) and len(argv) >= 5:
        if argv[0] == 'mark':
            rec = mark(argv[1], argv[2], argv[3], argv[4:])
            print(f'[janus1l] resume: {argv[1]} recorded for {argv[2]} (sha256 {rec["sha256"]})', flush=True)
            return 0
        ok, why = rule_t_done(argv[1], argv[2], argv[3], argv[4:])
    else:
        print(__doc__)
        return 2
    print(f'[janus1l] resume: {argv[1]}: {"SKIP, " if ok else "run: "}{why}', flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
