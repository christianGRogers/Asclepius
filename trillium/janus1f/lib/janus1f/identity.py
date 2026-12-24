"""F-A8's val-80 identity (master plan §3, job 3; Foxtrot v3 §4.1), re-run before `collect` on the copy (D64).

The A1c scorer (`experiments/Atlas/r9_score_icx4.py`) re-scores Janus 0's own Fir predictions of the val 80 (the
locked 100 less the locked 20 drawn from open-36). It must give decisive macro tF1 0.909 +- 0.003 and each class
within 0.01 of icx4's val-80 numbers of record (vault/Plans/Experiments/icx4 - Results.md). Otherwise stop: nothing
is read until the PM has found the cause.

  python -m janus1f.identity split <out.json>             # {"val": [the 80]} from the pinned D45 split
  python -m janus1f.identity check <identity_val80.json> <marker>   # the r9 output; writes the marker on a pass
"""
import json
import os
import sys

from . import pins, split

MACRO, MACRO_TOL = 0.909, 0.003
CLASSES = {'LM': 0.945, 'LAD': 0.903, 'LCx': 0.857, 'RCA': 0.938}
CLASS_TOL = 0.01


class IdentityError(RuntimeError):
    pass


def val80(sp=None):
    sp = sp or split.load()
    d = pins.load_json(pins.SPLIT)
    l20 = set(d['locked20_from_open36'])
    v = sorted(c for c in sp['locked100'] if c not in l20)
    if len(v) != 80 or not l20 <= set(sp['locked100']):
        raise IdentityError(f'val 80 must be the locked 100 less the locked 20 of open-36, not {len(v)} ids')
    return v


def check(summary, n=80):
    """Raise IdentityError unless r9's summary is the identity; return the printed lines."""
    lines, bad = [], []
    if summary.get('n_scored') != n or summary.get('n_errors'):
        bad.append(f"scored {summary.get('n_scored')} cases with {summary.get('n_errors')} errors, not {n} and 0")
    m = summary.get('decisive_macro_tf1')
    ok = m is not None and abs(m - MACRO) <= MACRO_TOL + 1e-9
    lines.append(f'identity decisive macro tF1 {m} (want {MACRO} +- {MACRO_TOL}) {"OK" if ok else "MISS"}')
    if not ok:
        bad.append(f'macro {m}')
    for c, want in CLASSES.items():
        got = (summary.get('decisive_per_class') or {}).get(c, {}).get('tf1')
        ok = got is not None and abs(got - want) <= CLASS_TOL + 1e-9
        lines.append(f'identity {c:4s} tF1 {got} (want {want} +- {CLASS_TOL}) {"OK" if ok else "MISS"}')
        if not ok:
            bad.append(f'{c} {got}')
    if bad:
        raise IdentityError('F-A8 identity fails: ' + '; '.join(bad) + ' (stop: the PM finds the cause)')
    return lines


def main(argv):
    if argv[:1] == ['split'] and len(argv) == 2:
        with open(argv[1], 'w') as f:
            json.dump({'val': val80()}, f)
        print(f'[janus1f] identity: val 80 written to {argv[1]}')
        return 0
    if argv[:1] == ['check'] and len(argv) == 3:
        res = pins.load_json(argv[1])
        lines = check(res['summary'])
        print('\n'.join('[janus1f] ' + ln for ln in lines))
        with open(argv[2], 'w') as f:
            json.dump({'summary': res['summary'], 'lines': lines, 'cluster': os.environ.get('J1F_CLUSTER')}, f,
                      indent=1)
        print(f'[janus1f] F-A8 identity passed; {argv[2]} written. Post these lines on #303')
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (IdentityError, pins.PinError, split.SplitError) as e:
        sys.exit(f'[janus1f] REFUSE: {e}')
