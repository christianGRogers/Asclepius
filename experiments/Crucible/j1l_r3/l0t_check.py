"""Crucible, Janus 1-L round 3: L0's three clauses, read from one r9 scorer file run with --pair (D50, L-A21).

Mode `identity` (Trillium against Fir; D50's "short identity check", or L0 itself if Job 0 ran on Trillium):
  1. decisive macro tF1 of --pred within 0.003 of Fir's 0.909;
  2. each class's decisive tF1 within 0.01 of Fir's LM 0.945, LAD 0.903, LCx 0.857, RCA 0.938;
  3. >= 95 % of the paired decisive cases within 0.01 of Fir's own predictions (the --pair run).
Mode `determinism` (Job 0 on Fir under D50): clause 3 only, Fir's re-prediction against Fir's stored predictions.
Clauses 1-2 are printed but are a report there: D50 says L0 on Fir proves only that Fir reproduces itself.

The file must be a val-80 score (the scorer's `--splits` of the val 80): any other case count is refused, so this
never reads the locked 20. It prints the summary and one PASS/FAIL line and exits 3 on FAIL (no per-case row).

  python l0t_check.py --mode identity --scores $W/scores/identity_val80_trillium.json --out $W/l0t.json
  python l0t_check.py --selftest
"""
import argparse
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'trillium', 'icx4', 'lib'))

FIR = {'macro': 0.909, 'LM': 0.945, 'LAD': 0.903, 'LCx': 0.857, 'RCA': 0.938}
TOL_MACRO, TOL_CLASS, TOL_CASE, SHARE = 0.003, 0.01, 0.01, 0.95


def dec(r):
    """report.decisive_case_score (A1a/A1b), restated so the self-test needs no import."""
    if r['provisional']:
        return None
    v = [x for c, x in r['per_class'].items() if c not in r['flagged_classes']]
    return statistics.mean(v) if v else None


def check(res, mode):
    rows = [r for r in res['rows'] if 'error' not in r]
    pair = [r for r in res.get('rows_pair', []) if 'error' not in r]
    if len(res['rows']) != 80:
        sys.exit(f'[l0t] REFUSING: {len(res["rows"])} cases; L0 reads the val 80 only')
    if not pair:
        sys.exit('[l0t] REFUSING: no rows_pair; run the scorer with --pair <Fir predictions>')
    a = {r['case']: dec(r) for r in rows}; b = {r['case']: dec(r) for r in pair}
    common = sorted(c for c in a if c in b and a[c] is not None and b[c] is not None)
    within = sum(abs(a[c] - b[c]) <= TOL_CASE for c in common)
    s = res['summary']
    macro = s['decisive_macro_tf1']
    cls = {n: s['decisive_per_class'][n]['tf1'] for n in ('LM', 'LAD', 'LCx', 'RCA')}
    c1 = macro is not None and abs(macro - FIR['macro']) <= TOL_MACRO + 1e-9
    c2 = all(v is not None and abs(v - FIR[n]) <= TOL_CLASS + 1e-9 for n, v in cls.items())
    c3 = len(common) > 0 and within / len(common) >= SHARE
    passed = (c1 and c2 and c3) if mode == 'identity' else c3
    return {'mode': mode, 'n_scored': len(res['rows']), 'n_errors': len(res['rows']) - len(rows),
            'decisive_macro_tf1': macro, 'per_class': cls, 'clause1_macro': c1, 'clause2_classes': c2,
            'n_paired_decisive': len(common), 'n_within_0.01': within,
            'share_within_0.01': round(within / len(common), 4) if common else None, 'clause3_cases': c3,
            'clauses_deciding': 'all three' if mode == 'identity' else 'clause 3 only (D50: Fir determinism)',
            'L0': 'PASS' if passed else 'FAIL'}


def selftest():
    def row(c, v, prov=False):
        return {'case': c, 'provisional': prov, 'flagged_classes': [],
                'per_class': {'LM': v + 0.036, 'LAD': v - 0.006, 'LCx': v - 0.052, 'RCA': v + 0.029}}
    rows = [row(f'c{i:04d}', 0.909) for i in range(80)]
    summ = {'decisive_macro_tf1': 0.909, 'decisive_per_class': {n: {'tf1': FIR[n]} for n in ('LM', 'LAD', 'LCx', 'RCA')}}
    good = {'rows': rows, 'rows_pair': [dict(r) for r in rows], 'summary': summ}
    assert check(good, 'identity')['L0'] == 'PASS'
    bad3 = dict(good, rows_pair=[row(r['case'], 0.909 + (0.05 if i < 5 else 0)) for i, r in enumerate(rows)])
    assert check(bad3, 'identity')['L0'] == 'FAIL' and check(bad3, 'determinism')['L0'] == 'FAIL'
    edge = dict(good, rows_pair=[row(r['case'], 0.909 + (0.05 if i < 4 else 0)) for i, r in enumerate(rows)])
    assert check(edge, 'identity')['L0'] == 'PASS'                       # 76 / 80 = 0.95 exactly
    bad1 = dict(good, summary=dict(summ, decisive_macro_tf1=0.905))
    assert check(bad1, 'identity')['L0'] == 'FAIL' and check(bad1, 'determinism')['L0'] == 'PASS'
    bad2 = dict(good, summary=dict(summ, decisive_per_class=dict(summ['decisive_per_class'], LCx={'tf1': 0.845})))
    assert check(bad2, 'identity')['L0'] == 'FAIL'
    try:
        check(dict(good, rows=rows + [row('c0999', 0.9)]), 'identity'); raise RuntimeError('101 cases not refused')
    except SystemExit as e:
        assert 'REFUSING' in str(e)
    try:
        check(dict(good, rows_pair=[]), 'identity'); raise RuntimeError('missing pair not refused')
    except SystemExit as e:
        assert 'REFUSING' in str(e)
    print('[l0t] self-test passed: PASS; clause 3 FAIL at 75/80, PASS at 76/80; macro and class clauses; '
          'determinism mode reads clause 3 only; 81 cases and a missing pair refused')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['identity', 'determinism'])
    ap.add_argument('--scores'); ap.add_argument('--out'); ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    r = check(json.load(open(a.scores)), a.mode)
    if a.out:
        json.dump(r, open(a.out, 'w'), indent=1)
    print(json.dumps(r, indent=1))
    sys.exit(0 if r['L0'] == 'PASS' else 3)


if __name__ == '__main__':
    main()
