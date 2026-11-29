"""Janus 1-F round 4 (judge): the freeze of record's rules at their edges, on synthetic rows (no image data).

Checks the three changes the judge made to Foxtrot v4's freeze (F-A38 to F-A40) and the rules it kept:
  * L1r's run, set jointly with the line: kept at 3 mm, raised, STOP; the thief STOPs;
  * the floor's presence clause (>= 0.6): passes at 0.6, fails below, beside a detection x naming that passes;
  * quarantined reads count for nothing; D56 reads are printed and count for nothing;
  * the source rule counts the D58 sources; geometry leaves out D29 strata and spacing-suspect volumes (in `run`,
    checked by name);
  * L2d's gap grid; the band clamp; not-ready when a needed band has < 10 reads.
Usage: python test_rules.py   (prints one line per check and ALL PASS)
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import j1f2_freeze as F  # noqa: E402
R = F.R

FAILS = []


def check(cond, what):
    print('PASS' if cond else 'FAIL', what)
    if not cond:
        FAILS.append(what)


def status(drawn):
    return {b: (R.DRAWN if b in drawn else R.ABSENT) for b in R.BRANCHES}


def geom(stolen3=0, stolen_long=0, run_len=2.0, pts=1000, gap=0.5, band_mm=12.0):
    """One read's geometry: `pts` LAD centreline points; `stolen3` points in runs of `run_len` mm (counted for runs
    shorter than run_len), `stolen_long` points in a 10 mm run (a thief)."""
    sbr = {}
    for r in F.RUN_GRID:
        sbr[str(r)] = (stolen3 if run_len > r else 0) + (stolen_long if 10.0 > r else 0)
    h = [0] * (int(F.HIST_MAX / F.HIST_BIN) + 1)
    h[int(band_mm / F.HIST_BIN)] = 100
    return {'band': {'LAD': h}, 'runs_mm': [run_len] * (1 if stolen3 else 0) + [10.0] * (1 if stolen_long else 0),
            'group_pts': {'LAD': pts, 'LCx': pts, 'RCA': pts},
            'stolen_by_run': {'LAD': sbr, 'LCx': {str(r): 0 for r in F.RUN_GRID},
                              'RCA': {str(r): 0 for r in F.RUN_GRID}},
            'gaps_mm': [gap], 'lengths_mm': {'S1': 30.0}}


def rows(n=40, sources=('A', 'B', 'C'), **g):
    out = []
    for i in range(n):
        out.append({'name': f'{sources[i % len(sources)]}__p{i}', 'patient': f'p{i}',
                    'source': sources[i % len(sources)], 'kind': R.KIND_D54, 'drawn': ['S1'],
                    'status': status(['S1']), 'geom_ok': True, 'geom': geom(**g)})
    return out


def pairs(n=12, pieces=20, detected=20, named=20, both=12):
    return {'S1': {'patients': {f'p{i}' for i in range(n)}, 'pieces': pieces, 'detected': detected,
                   'named': named, 'both': both}}


# 1. clean reads: 3 mm kept, exit 0, S1 trains
out, code = F.freeze(rows(), pairs(), [])
check(code == 0 and out['l1r']['run_mm'] == 3.0 and out['trained'] == ['S1'], f'clean: run 3.0, exit 0 ({code})')
check(out['k1r']['line'] == 0.02, 'clean: K1r line 0.02')

# 2. ostia of 3.8 mm in every read, 1.5 % of the LAD each: 3 mm fails the bound, 4.0 mm passes
out, code = F.freeze(rows(stolen3=15, run_len=3.8), pairs(), [])
check(out['l1r']['run_mm'] == 4.0 and code == 0, f"3.8 mm ostia raise the run to 4.0 ({out['l1r']['run_mm']})")

# 3. long ostia in 5 % of reads but a small pooled share: the run stays 3 mm (the joint rule, not a percentile)
rs = rows()
for r in rs[:2]:
    r['geom'] = geom(stolen3=3, run_len=4.5)
out, code = F.freeze(rs, pairs(), [])
check(out['l1r']['run_mm'] == 3.0 and out['l1r']['runs_p99_mm'] >= 4.5,
      f"two 4.5 mm ostia in 40 reads keep 3.0 mm (p99 {out['l1r']['runs_p99_mm']})")

# 4. ostia of 6 mm everywhere at 2 %: no run <= 5 mm passes -> STOP (exit 3)
out, code = F.freeze(rows(stolen3=20, run_len=6.0), pairs(), [])
check(code == 3 and out['l1r']['run_mm'] is None, f'6 mm ostia at 2 %: STOP ({code})')

# 5. the round-3 thief (10 mm of LAD as S1) in half the reads: STOP
rs = rows()
for r in rs[::2]:
    r['geom'] = geom(stolen_long=20)
out, code = F.freeze(rs, pairs(), [])
check(code == 3, f'thief in half the reads: STOP ({code})')

# 6. presence clause: 0.6 passes, 0.5 fails while detection x naming passes
out, _ = F.freeze(rows(), pairs(n=10, both=6), [])
check(out['classes']['S1']['train'] and out['classes']['S1']['presence_agreement'] == 0.6, 'presence 6/10 passes')
out, _ = F.freeze(rows(), pairs(n=10, both=5), [])
check(not out['classes']['S1']['train'] and out['classes']['S1']['floor'] == 1.0, 'presence 5/10 fails, floor 1.0')
out, _ = F.freeze(rows(), pairs(n=9, both=9), [])
check(not out['classes']['S1']['train'], 'nine floor patients do not train')
out, _ = F.freeze(rows(), pairs(detected=11, named=11), [])
check(not out['classes']['S1']['train'], 'floor 0.55 fails')

# 7. counts: 29 patients fail; two sources with >= 5 fail; 30 from three train; near miss needs 45
out, _ = F.freeze(rows(n=29), pairs(), [])
check(not out['classes']['S1']['train'], '29 patients do not train')
out, _ = F.freeze(rows(n=40, sources=('A', 'B')), pairs(), [])
check(not out['classes']['S1']['train'], 'two sources do not train')
out, _ = F.freeze(rows(n=30), pairs(), [])
check(out['classes']['S1']['train'], '30 patients from three sources train')
out, _ = F.freeze(rows(n=40), pairs(), [], prior_fail=('S1',))
check(not out['classes']['S1']['train'] and out['classes']['S1']['threshold'] == 45, 'near miss: 45 needed')

# 8. quarantined and D56 reads count for nothing and are printed
rs = rows(n=30)
for r in rs[:3]:
    r['kind'] = R.KIND_Q
for r in rs[3:6]:
    r['kind'] = R.KIND_D56; r['status'] = {b: R.UNKNOWN for b in R.BRANCHES}; r['drawn'] = []
out, _ = F.freeze(rs, pairs(), [])
check(out['classes']['S1']['trainable_patients_drawn'] == 24 and not out['classes']['S1']['train'],
      'quarantined and D56 reads give no positives')
check(out['d56_line']['quarantined_reads'] == 3 and out['d56_line']['branchless_extended_reads'] == 3,
      'quarantined and branchless reads printed')

# 9. L2d: gaps over 30 mm in 2 of 40 reads move it to 35; in 30 % of reads past 45 mm, STOP
rs = rows()
for r in rs[:2]:
    r['geom']['gaps_mm'] = [32.0]
out, code = F.freeze(rs, pairs(), [])
check(out['l2d']['gap_mm'] == 35.0, f"2/40 reads at 32 mm: L2d 35 ({out['l2d']['gap_mm']})")
rs = rows()
for r in rs[:12]:
    r['geom']['gaps_mm'] = [60.0]
out, code = F.freeze(rs, pairs(), [])
check(code == 3 and out['l2d']['gap_mm'] is None, 'gaps past 45 mm: STOP')

# 10. band: clamp to 25 above, 8 below; a needed band with < 10 reads: not ready (exit 4)
out, _ = F.freeze(rows(band_mm=40.0), pairs(), [])
check(out['band']['LAD']['band_mm'] == 25.0, 'band clamps at 25 mm')
out, _ = F.freeze(rows(band_mm=3.0), pairs(), [])
check(out['band']['LAD']['band_mm'] == 8.0, 'band clamps at 8 mm')
rs = rows()
for r in rs[9:]:
    r['geom']['band'] = {}
out, code = F.freeze(rs, pairs(), [])
check(code == 4 and not out['band']['LAD']['frozen'], 'nine band reads: not ready (exit 4)')

# 11. too few geometry reads: not ready
out, code = F.freeze(rows(n=29), pairs(), [])
check(code == 4 and out['l1r']['run_mm'] is None, '29 geometry reads: not ready')

# 12. geometry populations by name (D58): spacing-suspect and D29 volumes out of geometry, in the counts
seal, d35, reserve, pool, suspect = F.populations()
check(len(suspect) == 74 and {s.split('__')[0] for s in suspect} == {'ImageALCAPA', 'HOCMvalvesSeg', 'CCA200-HF'},
      'the 74 spacing-suspect volumes are ImageALCAPA, HOCMvalvesSeg and CCA200-HF')
check(F.D29_SOURCES == ('ImageCHD', 'ImageALCAPA'), 'D29 strata out of geometry')

# 13. determinism of the bootstrap
a = F.l1r_bound(rows(stolen3=15, run_len=3.8), 3.0)
b = F.l1r_bound(rows(stolen3=15, run_len=3.8), 3.0)
check(a == b, 'the bootstrap is seeded')

print('ALL PASS' if not FAILS else f'{len(FAILS)} FAILED')
sys.exit(1 if FAILS else 0)
