"""The refusals that read files (L-A30, L-A31, L-A34, L-A37, L-A38).

  python -m janus1l.guards ce-log <fold dir>          exit 4 if a training log carries a 'class-weighted CE' line
  python -m janus1l.guards collect <select.json> <rule_t.json> [<posted rule_t sha256>]
  python -m janus1l.guards s-trigger <gate_C.json>    exit 0 only if S's trigger fired
"""
import glob
import json
import os
import sys

from janus1f import pins

from . import config

CE_LINE = 'class-weighted CE'


class GuardError(RuntimeError):
    pass


def compile_value(env=None):
    """Python mirror of the shell `compile_flag` guard (L-A31): t or f, else refuse."""
    v = (os.environ if env is None else env).get('JANUS0_COMPILE', '')
    if v == '':
        raise GuardError("JANUS0_COMPILE is unset: export the value job 1's grep gave (F-A33; expected f)")
    if v not in ('t', 'f'):
        raise GuardError(f"JANUS0_COMPILE must be t or f, not '{v}'")
    return v


def select_ok(path, env=None):
    """select.json must be Job 0's of record (73d6717b...462f), and so must JANUS1L_SELECT_SHA256 when exported."""
    env = os.environ if env is None else env
    exported = env.get('JANUS1L_SELECT_SHA256')
    if exported is not None and exported != config.SEL:
        raise GuardError(f'JANUS1L_SELECT_SHA256={exported} is not the select.json of record {config.SEL}')
    if not os.path.exists(path):
        raise GuardError(f'no {path} (Job 0)')
    got = pins.sha256_file(path)
    if got != config.SEL:
        raise GuardError(f'{path} has sha256 {got}, not the select.json of record {config.SEL} (L-A27); refusing')
    t = float(pins.load_json(path)['chosen_t'])
    if abs(t - config.TSTAR) > 1e-9:
        raise GuardError(f'select.json chooses t* = {t}, not {config.TSTAR}')
    return got


def rule_t_ok(path, posted):
    """collect refuses without rule_t.json's posted sha256, and on any mismatch (L-A21, L-A35 #7)."""
    if not posted:
        raise GuardError('JANUS1L_RULE_T_SHA256 is unset: export the sha256 posted on #302 after transfer')
    if not os.path.exists(path):
        raise GuardError(f'no {path}: run transfer first')
    got = pins.sha256_file(path)
    if got != posted:
        raise GuardError(f'{path} has sha256 {got}, not the posted {posted}; refusing')
    return got


def ce_lines(fold_dir):
    """The number of 'class-weighted CE' lines in each training log of a run (L-A30: must be 0)."""
    out = {}
    for f in sorted(glob.glob(os.path.join(fold_dir, 'training_log_*.txt'))):
        with open(f, errors='replace') as fh:
            out[os.path.basename(f)] = sum(CE_LINE in l for l in fh)
    return out


def refuse_ce(fold_dir):
    bad = {k: v for k, v in ce_lines(fold_dir).items() if v}
    if bad:
        raise GuardError(f'class-weighted CE in {fold_dir}: {bad} (L-A30: the fine-tune is unweighted); stop')
    return True


def s_triggers(gate_json):
    """S runs only if collect's gate printed S_trigger.fires = true (L-A18, D49)."""
    if not os.path.exists(gate_json):
        raise GuardError(f'no {gate_json}: S is refused until collect has run')
    g = pins.load_json(gate_json)
    st = g.get('S_trigger') or {}
    if not (isinstance(st, dict) and st.get('fires') is True):
        raise GuardError(f'S_triggers is not true in {gate_json} ({st}); s-train and s-look refuse')
    return True


def script_order(text, ledger_marker='janus1l.ledger open'):
    """Self-test 12's rule on a collect script: the two hash checks, then the ledger, then any scorer or gate."""
    lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith('#')]
    def first(pred):
        return next((i for i, l in enumerate(lines) if pred(l)), None)
    i_hash = first(lambda l: 'sha256sum -c' in l)
    i_led = first(lambda l: ledger_marker in l)
    i_score = first(lambda l: '$SC ' in l or 'r9_score_icx4' in l or 'gate.py' in l
                    or ('threshold_export' in l and 'locked100' in l))
    errs = []
    if i_hash is None:
        errs.append('no sha256sum -c before the look')
    if i_led is None:
        errs.append('no ledger open')
    if i_score is None:
        errs.append('no scorer')
    if not errs and not (i_hash < i_led < i_score):
        errs.append(f'order is hash@{i_hash} ledger@{i_led} scorer@{i_score}; the ledger must open before any '
                    'locked-100 export is made or scored')
    return errs


def scores_nothing(text):
    """predict and transfer score nothing and read no locked-100 number (L-A38 'must not')."""
    bad = [l for l in text.splitlines() if not l.lstrip().startswith('#') and
           ('r9_score_icx4' in l or 'gate.py' in l or 'scores/' in l or 'checkpoint_best' in l)]
    return bad


def main(argv):
    try:
        if argv[:1] == ['ce-log']:
            refuse_ce(argv[1])
            print(f'[janus1l] {argv[1]}: no class-weighted CE line ({ce_lines(argv[1])})')
            return 0
        if argv[:1] == ['collect']:
            select_ok(argv[1])
            rule_t_ok(argv[2], argv[3] if len(argv) > 3 else os.environ.get('JANUS1L_RULE_T_SHA256'))
            print('[janus1l] select.json and rule_t.json are the posted ones')
            return 0
        if argv[:1] == ['s-trigger']:
            s_triggers(argv[1])
            print('[janus1l] S_triggers: true')
            return 0
    except GuardError as e:
        print(f'[janus1l] REFUSE: {e}', file=sys.stderr)
        return 4
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
