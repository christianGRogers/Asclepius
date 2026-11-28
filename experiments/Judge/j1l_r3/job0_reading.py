"""Judge, Janus 1-L round 3: re-apply the plan's rules to Job 0's posted numbers (#302 comments 7120109683 and
7121283341). Reads no file of any case: the inputs are the posted tuning-60 rows, the L0 summary and the
decomposition summary, typed in below. Writes job0_reading.json beside this file.

  python experiments/Judge/j1l_r3/job0_reading.py
"""
import json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'experiments', 'Delta', 'j1l_r2'))
from rule_t import dice_bound  # noqa: E402

# select.json per_threshold as posted: t -> (tF1, Dice, FP); every row posted "qualifies".
ROWS = {'0.50': (0.9101, 0.8791, 0.417), '0.45': (0.9103, 0.8806, 0.417), '0.40': (0.9112, 0.8822, 0.417),
        '0.35': (0.9112, 0.8838, 0.450), '0.30': (0.9119, 0.8854, 0.450)}
L0 = {'macro': (0.9094, 0.909, 0.003), 'LM': (0.9449, 0.945, 0.01), 'LAD': (0.9035, 0.903, 0.01),
      'LCx': (0.8566, 0.857, 0.01), 'RCA': (0.9375, 0.938, 0.01)}
# error_decomp at t*: class -> (trees, breaks, naming, extent, other); distal share below A23's line
DEC = {'LM': (59, 0.0342, 0.0300, 0.0, 0.0021), 'LAD': (59, 0.0386, 0.0041, 0.0420, 0.0098),
       'LCx': (60, 0.0430, 0.0034, 0.0456, 0.0130), 'RCA': (59, 0.0498, 0.0, 0.0379, 0.0047)}
DISTAL_LOW = {'LAD': 0.902, 'LCx': 0.867, 'RCA': 0.936}
MACRO_POSTED = {'0.50': {'breaks': 0.0416, 'naming': 0.0100, 'extent': 0.0316},
                '0.35': {'breaks': 0.0409, 'naming': 0.0092, 'extent': 0.0314}}


def main():
    out = {}
    b = ROWS['0.50']
    q = [t for t, (f, d, p) in ROWS.items() if f >= b[0] - 0.005 and p <= b[2] + 0.10]
    best = max(ROWS[t][1] for t in q)
    chosen = max(float(t) for t in q if ROWS[t][1] >= best - 0.002)
    out['rule_w'] = dict(qualifying=q, best_dice=best, chosen=f'{chosen:.2f}', posted='0.35')
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
        json.dump({'per_threshold': {t: {'dice': d} for t, (_, d, _) in ROWS.items()}}, f)
    out['rule_t_scope_dice_bound'] = dice_bound(f.name, chosen)
    os.unlink(f.name)
    ts = ROWS[f'{chosen:.2f}']
    out['la23'] = {
        'dice_gain_over_argmax': round(ts[1] - b[1], 4),                  # row fires if < 0.003
        'gap_to_0934': round(0.934 - ts[1], 4),                           # grid row: > 0.03 and volume ratio >= 0.95
        'grid_row_first_clause': 0.934 - ts[1] > 0.03,
        'fp_rises_at_every_t_below_050': all(ROWS[t][2] > b[2] for t in ROWS if t != '0.50'),
        'edge_t030': chosen == 0.30,
        'guard_held': not out['rule_t_scope_dice_bound']}
    out['l0_clauses_1_2'] = {k: abs(v - r) <= tol + 1e-12 for k, (v, r, tol) in L0.items()}
    n = sum(v[0] for v in DEC.values())
    out['decomp_class_means_t035'] = {g: round(sum(v[i + 1] for v in DEC.values()) / 4, 4)
                                      for i, g in enumerate(('breaks', 'naming', 'extent', 'other'))}
    out['decomp_tree_weighted_t035'] = {g: round(sum(v[0] * v[i + 1] for v in DEC.values()) / n, 4)
                                        for i, g in enumerate(('breaks', 'naming', 'extent', 'other'))}
    out['la22'] = {
        'breaks': 'connectivity arm may be costed later (>= 0.030); not Skeleton Recall',
        'extent': 'barred: distal share below the A23 line > 0.5 in ' +
                  ', '.join(k for k, v in DISTAL_LOW.items() if v > 0.5),
        'naming': 'no arm (< 0.015)',
        'naming_traded_for_width': MACRO_POSTED['0.35']['naming'] - MACRO_POSTED['0.50']['naming'] > 0.005,
        'all_macro_ceilings_posted': MACRO_POSTED}
    json.dump(out, open(os.path.join(HERE, 'job0_reading.json'), 'w'), indent=1)
    print(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()
