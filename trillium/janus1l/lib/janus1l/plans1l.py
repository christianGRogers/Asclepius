"""The plans check for dataset 718: `janus1f.plans.check` (L-A21: equal to Janus 0's once `dataset_name` and
`image_reader_writer` are removed; `batch_dice` False; Step T's plans and fingerprint pins; the placed fingerprint
byte-identical) plus L-A35 #6: `plans_name` and every configuration's `data_identifier` unchanged, which holds only
when `nnUNetv2_move_plans_between_datasets` ran with `-tp` = `-sp`.

  python -m janus1l.plans1l <janus0_plans.json> <718_plans.json> <janus0_fingerprint.json> <placed_fingerprint.json>
"""
import json
import sys

from janus1f import plans as plans1f

from . import config


def check(j0_bytes, t_bytes, fp0_bytes=None, fp_bytes=None, pins=True):
    errs = plans1f.check(j0_bytes, t_bytes, fp0_bytes, fp_bytes, pins=pins)
    j0, t = json.loads(j0_bytes), json.loads(t_bytes)
    if t.get('plans_name') != j0.get('plans_name') or t.get('plans_name') != config.PLANS:
        errs.append(f"plans_name {t.get('plans_name')!r} is not Janus 0's {j0.get('plans_name')!r} "
                    f"({config.PLANS}); move_plans needs -tp = -sp (L-A35 #6)")
    for c, cfg in (j0.get('configurations') or {}).items():
        a = cfg.get('data_identifier')
        b = (t.get('configurations') or {}).get(c, {}).get('data_identifier')
        if a != b:
            errs.append(f'{c} data_identifier {b!r} is not Janus 0s {a!r} (L-A35 #6)')
    return errs


def line(errs):
    return 'plans check OK (Step T b7178bbc...3cc2, fingerprint e41c772f...7e05, batch_dice False, ' \
           f'plans_name {config.PLANS} and data_identifier unchanged)' if not errs else 'plans check FAILED: ' + \
           '; '.join(errs)


if __name__ == '__main__':
    e = check(*[open(p, 'rb').read() for p in sys.argv[1:5]])
    print(line(e))
    sys.exit(2 if e else 0)
