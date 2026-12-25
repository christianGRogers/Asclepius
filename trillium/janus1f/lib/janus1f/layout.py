"""1-F's layout.json: the CT path of each of the 620 + the locked 100, and nothing else (#303, #438, D64).

  python -m janus1f.layout build <cases_dir> <layout.json>   write it from <cases_dir>/cNNNN/ct.nii.gz
  python -m janus1f.layout check <layout.json>               refuse unless it covers the 720 with a CT each

On Fir, icx4's own `$SCRATCH/icx4/layout.json` (all 1000 cases) serves. Trillium's icx4 copy has none (job 1642720):
its CTs are where 1-L's `prepare` read them, `$SCRATCH/asclepius/cases/cNNNN/ct.nii.gz` (fetch_cases.py, girder-ct),
so `janus1f layout` writes 1-F's own, in icx4's format ({'cases_dir', 'layout', 'cases': {id: {'ct', 'mask'}},
'incomplete'}), holding only the 720 ids `prep`, `predict`, `identity` and `collect` read (the val 80 are inside the
locked 100). `build` only tests that each of those 720 files exists: it opens no CT, lists no other folder, and
never names a sealed or quality-0 id or any other case (no TotalSegmentator twin). An existing layout.json that
differs is not overwritten.

`check` (in `janus1f check`, and again before `prep` and `predict`) refuses a missing file, a missing id of the 720,
an id whose CT file is gone, and a sealed id. Ids outside the 720 that are not sealed are ignored: Fir's icx4 layout
lists all 1000 cases.
"""
import json
import os
import sys

from . import pins, split

KIND = 'janus1f-720'


class LayoutError(RuntimeError):
    pass


def ids720(sp):
    return sorted(set(sp['train620']) | set(sp['locked100']))


def make(cases_dir, sp):
    """The layout dict for the 720; raises if any of their CTs is not a file."""
    cases_dir = os.path.abspath(cases_dir)
    if not os.path.isdir(cases_dir):
        raise LayoutError(f'{cases_dir} is not a directory (the CTs: fetch_cases.py, as 1-L used)')
    ids = ids720(sp)
    bad = sorted(set(ids) & sp['sealed'])
    if bad:
        raise LayoutError(f'refusing: sealed id(s) among the 720: {bad[:3]}')
    cases = {c: {'ct': os.path.join(cases_dir, c, 'ct.nii.gz'), 'mask': None} for c in ids}
    miss = [c for c in ids if not os.path.isfile(cases[c]['ct'])]
    if miss:
        n620 = len(set(miss) & set(sp['train620']))
        raise LayoutError(f'{len(miss)} of the 720 have no {cases_dir}/<id>/ct.nii.gz ({n620} of the 620, '
                          f'{len(miss) - n620} of the locked 100), e.g. {miss[:5]}. Fetch them (resumable):\n'
                          f'  python3 $SCRATCH/asclepius/repo/trillium/fetch_cases.py {cases_dir}')
    return {'cases_dir': cases_dir, 'layout': KIND, 'ids_sha256': pins.ids_sha256(ids), 'cases': cases,
            'incomplete': {}}


def build(cases_dir, out, sp=None):
    sp = sp or split.load()
    d = make(cases_dir, sp)
    text = json.dumps(d, indent=1, sort_keys=True) + '\n'
    if os.path.exists(out):
        if open(out).read() == text:
            print(f'[janus1f] layout: {out} already holds the 720 (unchanged)', flush=True)
            return check(out, sp)
        raise LayoutError(f'refusing: {out} exists and differs from the layout of {d["cases_dir"]}; '
                          'move it aside yourself if it is stale')
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out + '.part', 'w') as f:
        f.write(text)
    os.replace(out + '.part', out)
    print(f'[janus1f] layout: wrote {out}: 720 CTs (620 + locked 100) from {d["cases_dir"]}', flush=True)
    return check(out, sp)


def check(layout_json, sp=None):
    """Refuse unless layout_json gives an existing CT for each of the 620 and the locked 100, and no sealed id."""
    sp = sp or split.load()
    if not os.path.isfile(layout_json):
        raise LayoutError(f'no layout at {layout_json}. On Trillium write it with `janus1f layout` '
                          '(trillium-run janus1f layout), from $SCRATCH/asclepius/cases; or set J1F_LAYOUT')
    try:
        cases = pins.load_json(layout_json)['cases']
    except (ValueError, KeyError, TypeError) as e:
        raise LayoutError(f'{layout_json} is not a layout.json ({e!r})') from e
    bad = sorted(set(cases) & sp['sealed'])
    if bad and pins.load_json(layout_json).get('layout') == KIND:
        raise LayoutError(f'refusing: sealed id(s) in {layout_json}: {bad[:3]}')
    out = []
    for name, ids in (('620', sp['train620']), ('locked 100', sp['locked100'])):
        absent = [c for c in ids if c not in cases]
        gone = [c for c in ids if c in cases and not os.path.isfile(str((cases[c] or {}).get('ct')))]
        if absent or gone:
            raise LayoutError(f'{layout_json}: of the {name}, {len(absent)} not listed and {len(gone)} without a CT '
                              f'file, e.g. {(absent + gone)[:5]}; rebuild it with `janus1f layout` after fetching')
        out.append(f'{len(ids)} of the {name}')
    msg = f'layout {layout_json}: a CT for each: ' + ', '.join(out)
    print(f'[janus1f] {msg}', flush=True)
    return msg


def main(argv):
    if argv[:1] == ['build'] and len(argv) == 3:
        build(argv[1], argv[2])
        return 0
    if argv[:1] == ['check'] and len(argv) == 2:
        check(argv[1])
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (LayoutError, split.SplitError, pins.PinError) as e:
        sys.exit(f'[janus1f] REFUSE: {e}')
