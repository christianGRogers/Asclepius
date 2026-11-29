"""The modes of `trillium/janus1l/janus1l`, after its shell guards (master plan §5.2-5.3; L-A38).

  check | prepare | train a1|a2 | predict | transfer | collect | status | s-train | s-look   [--a1-only]

Environment: SCRATCH; JANUS0 (default $SCRATCH/janus0), JANUS1L_JOB0 ($SCRATCH/j1l_job0), JANUS1L_WORK ($SCRATCH/j1l),
JANUS1L_VENV ($HOME/icx14-venv), JANUS1L_CASES ($SCRATCH/asclepius/cases), JANUS1L_ICX (the ImageCAS-X labels prepare
reads, $JANUS0/icx; predict and collect always score against $JANUS0/icx), JANUS0_COMPILE (t|f; L-A31),
JANUS1L_SELECT_SHA256 (must be 73d6717b...462f), JANUS1L_RULE_T_SHA256 (collect and s-look's second part: the posted
hash), JANUS1L_A1_ONLY=1 or --a1-only (L-A14's fallback), JANUS1L_DRYRUN=1 (print every job script, submit nothing).
"""
import json
import os
import shutil
import subprocess
import sys

from janus1f import pins, split

from . import cases, config, guards, jobs, ledger, prepare, sbatch, selftest


class Refuse(RuntimeError):
    pass


def say(msg):
    print(f'[janus1l] {msg}', flush=True)


def context(env=None):
    env = os.environ if env is None else env
    scratch = env.get('SCRATCH')
    if not scratch:
        raise Refuse('$SCRATCH is not set (run this on trillium-gpu.scinet.utoronto.ca)')
    home = env.get('HOME', '~')
    j0 = env.get('JANUS0') or os.path.join(scratch, 'janus0')
    return dict(R=config.ROOT, J0=j0, ICX=env.get('JANUS1L_ICX') or os.path.join(j0, 'icx'),
                W0=env.get('JANUS1L_JOB0') or os.path.join(scratch, 'j1l_job0'),
                W=env.get('JANUS1L_WORK') or os.path.join(scratch, 'j1l'),
                VENV=env.get('JANUS1L_VENV') or os.path.join(home, 'icx14-venv'),
                CASES=env.get('JANUS1L_CASES') or os.path.join(scratch, 'asclepius', 'cases'),
                COMPILE=env.get('JANUS0_COMPILE', ''), A1_ONLY=env.get('JANUS1L_A1_ONLY') == '1',
                RTS=env.get('JANUS1L_RULE_T_SHA256', ''), DRY=env.get('JANUS1L_DRYRUN') == '1',
                USER=env.get('USER', ''))


# ------------------------------------------------------------------------------------------------ slurm
def _jobs_file(ctx):
    return os.path.join(ctx['W'], 'jobs.json')


def recorded(ctx):
    try:
        return json.load(open(_jobs_file(ctx)))
    except (OSError, ValueError):
        return {}


def record(ctx, name, jid):
    d = recorded(ctx)
    d.setdefault(name, []).append(jid)
    json.dump(d, open(_jobs_file(ctx), 'w'), indent=1)


def running(ctx, name):
    if ctx['DRY'] or not shutil.which('squeue'):
        return False
    r = subprocess.run(['squeue', '-u', ctx['USER'], '-h', '-o', '%j'], capture_output=True, text=True)
    return name in r.stdout.split()


def write(ctx, fname, text):
    errs = sbatch.check(text)
    if errs:
        raise Refuse(f'{fname}: not a Trillium header: {errs}')
    p = os.path.join(ctx['W'], fname)
    open(p, 'w').write(text)
    os.chmod(p, 0o755)
    return p


def submit(ctx, path, name, dep=None):
    if ctx['DRY']:
        say(f'dry run: {path}' + (f' (would depend on {dep})' if dep else ''))
        print(open(path).read(), flush=True)
        return f'DRYRUN-{name}'
    cmd = ['sbatch', '--parsable'] + ([f'--dependency={dep}'] if dep else []) + [path]
    r = subprocess.run(cmd, cwd=ctx['W'], capture_output=True, text=True)
    if r.returncode != 0:
        raise Refuse(f'sbatch failed: {r.stderr.strip()}')
    jid = r.stdout.strip().split(';')[0]
    record(ctx, name, jid)
    return jid


def marker(ctx, m):
    return os.path.exists(os.path.join(ctx['W'], m))


def need_check(ctx):
    if ctx['DRY']:
        return
    p = os.path.join(ctx['W'], '.check_ok')
    if not os.path.exists(p):
        raise Refuse(f"run 'janus1l check' first (no {p})")
    c = open(p).read().split()[0]
    if c != f"JANUS0_COMPILE={ctx['COMPILE']}":
        raise Refuse(f"check ran with {c}; JANUS0_COMPILE is now '{ctx['COMPILE']}': re-run check")


# ------------------------------------------------------------------------------------------------ check
def icx_line(ctx, sp):
    """#402: the label directory prepare will read holds a label for each of the 720 (write_raw's check, at C6)."""
    d = jobs.icx_dir(ctx)
    if not os.path.isdir(d):
        if ctx['DRY']:
            return f'dry run: no {d}; ImageCAS-X labels not checked'
        raise Refuse(f'no ImageCAS-X label directory {d}: set JANUS1L_ICX to the full label set')
    n = sum(f.endswith('.coronary.nii.gz') for f in os.listdir(d))
    miss = [c for c in cases.index718(sp) if not os.path.exists(prepare.icx_path(d, c))]
    if miss:
        raise Refuse(f'{len(miss)} of the 720 have no ImageCAS-X label in {d} ({n} *.coronary.nii.gz there; '
                     f'e.g. {miss[:3]}): set JANUS1L_ICX to the full label set')
    return f'ImageCAS-X labels for prepare (JANUS1L_ICX): {d}, {n} *.coronary.nii.gz, all 720 present OK'


def check_lines(ctx):
    """Everything `check` prints and refuses on, except the self-tests and the dry run."""
    out = []
    sp = cases.load()
    out.append(f'split {pins.SPLIT} sha256 {pins.SPLIT_SHA256} OK')
    out.append(f"train620 {pins.ids_sha256(sp['train620'])} n={len(sp['train620'])}; "
               f"locked100 {pins.ids_sha256(sp['locked100'])} n={len(sp['locked100'])}")
    out.append(f"val {len(sp['val10'])} (tuning: {sp['val10'][0]}..{sp['val10'][-1]}, inside the tuning "
               f"{len(sp['tuning60'])}); locked-in-train {len(set(sp['train620']) & set(sp['locked100']))}; "
               f"sealed {len((set(sp['train620']) | set(sp['locked100'])) & sp['sealed'])}; D60 {len(sp['d60'])} "
               f"{config.D60_SHA256[:8]}... OK")
    out.append(f"JANUS0_COMPILE = {guards.compile_value({'JANUS0_COMPILE': ctx['COMPILE']})} (training; "
               'inference always f)')
    out.append(icx_line(ctx, sp))
    m = jobs.model_dir(ctx)
    if os.path.isdir(m):
        pins.check_file(os.path.join(m, 'plans.json'), pins.PLANS_SHA256, "Janus 0's plans.json (Step T)")
        pins.check_file(os.path.join(m, 'dataset_fingerprint.json'), pins.FINGERPRINT_SHA256,
                        "Janus 0's dataset_fingerprint.json (Step T)")
        c3 = pins.load_json(os.path.join(m, 'plans.json'))['configurations'][config.CONF]
        if c3.get('batch_size') != 2 or list(c3.get('patch_size', [])) != [256, 256, 256]:
            raise Refuse(f"Janus 0's 3d_fullres is batch {c3.get('batch_size')} patch {c3.get('patch_size')}, not 2 / 256^3")
        for f in ('checkpoint_final.pth',):
            if not os.path.exists(os.path.join(m, 'fold_0', f)):
                raise Refuse(f'no {m}/fold_0/{f}')
        out.append(f"Janus 0 {m}: plans {pins.PLANS_SHA256[:8]}..., fingerprint {pins.FINGERPRINT_SHA256[:8]}..., "
                   'batch 2, patch 256^3, checkpoint_final present')
    elif ctx['DRY']:
        out.append(f'dry run: no {m}; Janus 0 pins not checked')
    else:
        raise Refuse(f'no Janus 0 model folder {m} (Step T)')
    sel = os.path.join(ctx['W0'], 'select.json')
    if os.path.exists(sel) or not ctx['DRY']:
        if not ctx['DRY'] and os.environ.get('JANUS1L_SELECT_SHA256') is None:
            raise Refuse(f'JANUS1L_SELECT_SHA256 is unset: export {config.SEL}')
        out.append(f'select.json {guards.select_ok(sel)} = SEL OK (t* {config.TSTAR})')
    else:
        out.append(f'dry run: no {sel}; select.json not checked')
    from segtrain import proxy
    import segtrain
    resolved = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(segtrain.__file__)))),
                            'trillium', 'sealed_test.json')
    for p in (config.SEALED, os.path.join(config.ROOT, 'trillium', 'icx4', 'sealed_test.json'), resolved,
              os.environ.get('SEGTRAIN_SEALED_LIST') or config.SEALED):
        if proxy.load_sealed(p) != split.load_sealed():
            raise Refuse(f'sealed list {p} differs from {pins.SEALED}')
    out.append(f'sealed lists: {config.SEALED} and segtrain\'s {resolved}: 100 ids each, identical OK')
    import janus1f.pins, janus1f.split, janus1f.plans  # noqa: E401
    for mod in (janus1f.pins, janus1f.split, janus1f.plans):
        f = os.path.abspath(mod.__file__)
        if os.path.dirname(f) != os.path.join(config.J1F_LIB, 'janus1f'):
            raise Refuse(f'{mod.__name__} is imported from {f}, not trillium/janus1f (L-A38: import, not copy)')
        out.append(f'imported from 1-F: {os.path.relpath(f, config.ROOT)} sha256 {pins.sha256_file(f)[:16]}')
    for run, fold in config.RUNS.items():
        d = jobs.fold_dir(ctx, fold)
        if os.path.isdir(d):
            guards.refuse_ce(d)
            out.append(f'{run}: training logs {guards.ce_lines(d)}: no class-weighted CE line')
    return out


def mode_check(ctx, args):
    for l in check_lines(ctx):
        say(l)
    say('self-tests 1-14:')
    if selftest.run(strict=True):
        raise Refuse('a self-test failed')
    say('dry run of every job script (Trillium GPU headers, D57):')
    scripts = jobs.all_scripts(dict(ctx, RTS=ctx['RTS'] or None))
    for name, text in scripts.items():
        errs = sbatch.check(text)
        if errs:
            raise Refuse(f'{name}: {errs}')
        hdr = [l for l in text.splitlines() if l.startswith('#SBATCH')]
        say(f'  {name:16s} ' + ' '.join(l.split(' ', 1)[1] for l in hdr if '--output' not in l))
        if ctx['DRY']:
            print(text, flush=True)
    if guards.script_order(scripts['collect']) or guards.scores_nothing(scripts['predict']):
        raise Refuse('collect does not open the ledger first, or predict scores something')
    if not ctx['DRY']:
        open(os.path.join(ctx['W'], '.check_ok'), 'w').write(f"JANUS0_COMPILE={ctx['COMPILE']}\n")
    say('check passed. Post this printout on #302 (C6)')


# ------------------------------------------------------------------------------------------------ modes
def mode_prepare(ctx, args):
    need_check(ctx)
    if marker(ctx, '.prepare_done'):
        return say('prepare already done')
    if running(ctx, 'janus1l-prepare'):
        return say('prepare already queued or running')
    p = write(ctx, 'prepare.sh', jobs.prepare(ctx))
    say(f'submitted prepare: {submit(ctx, p, "janus1l-prepare")}')


def mode_train(ctx, args):
    if not args or args[0] not in config.RUNS:
        raise Refuse('usage: janus1l train a1|a2')
    run = args[0]
    guards.compile_value({'JANUS0_COMPILE': ctx['COMPILE']})
    need_check(ctx)
    if marker(ctx, f'.completed_{run}'):
        return say(f'{run} already complete')
    name = f'janus1l-train-{run}'
    if running(ctx, name):
        return say(f'{run} already queued or running')
    dep = None
    if not marker(ctx, '.prepare_done'):
        pj = recorded(ctx).get('janus1l-prepare')
        if not pj and not ctx['DRY']:
            raise Refuse('prepare has neither finished nor been submitted')
        dep = f'afterok:{pj[-1]}' if pj else None
    prev = None
    for i in range(1, config.TRAIN_LINKS + 1):
        p = write(ctx, f'train_{run}_link{i}.sh', jobs.train_link(ctx, run, i))
        d = f'afterany:{prev}' if prev else dep
        prev = submit(ctx, p, name, d)
        say(f'submitted {run} link {i} (fold {config.RUNS[run]}): {prev}' + (f' ({d})' if d else ''))


def _fallback(ctx, args):
    a1 = ctx['A1_ONLY'] or '--a1-only' in args
    if a1 and marker(ctx, '.completed_a2'):
        raise Refuse('--a1-only is L-A14\'s fallback for an a2 that did not finish; a2 has finished')
    return dict(ctx, A1_ONLY=a1)


def mode_predict(ctx, args):
    ctx = _fallback(ctx, args)
    need_check(ctx)
    need = ['.completed_a1'] + ([] if ctx['A1_ONLY'] else ['.completed_a2'])
    miss = [m for m in need if not marker(ctx, m)]
    if miss and not ctx['DRY']:
        raise Refuse(f'predict waits for the completed markers: missing {miss} (L-A14: --a1-only if a2 failed twice)')
    if marker(ctx, '.predict_done'):
        return say('predict already done')
    if running(ctx, 'janus1l-predict'):
        return say('predict already queued or running')
    p = write(ctx, 'predict.sh', jobs.predict(ctx))
    say(f'submitted predict: {submit(ctx, p, "janus1l-predict")}')


def mode_transfer(ctx, args):
    ctx = _fallback(ctx, args)
    need_check(ctx)
    if not ctx["DRY"]:
        guards.select_ok(os.path.join(ctx["W0"], "select.json"))
    if marker(ctx, '.transfer_done'):
        return say(f"transfer already done: {open(os.path.join(ctx['W'], 'rule_t.sha256')).read().strip()}")
    dep = None
    if not marker(ctx, '.predict_done'):
        pj = recorded(ctx).get('janus1l-predict')
        if not pj and not ctx['DRY']:
            raise Refuse('predict has neither finished nor been submitted')
        dep = f'afterok:{pj[-1]}' if pj else None
    if running(ctx, 'janus1l-transfer'):
        return say('transfer already queued or running')
    p = write(ctx, 'transfer.sh', jobs.transfer(ctx))
    say(f'submitted transfer: {submit(ctx, p, "janus1l-transfer", dep)}. Post rule_t.json and its sha256')


def mode_collect(ctx, args):
    ctx = _fallback(ctx, args)
    need_check(ctx)
    if not ctx['DRY']:
        guards.select_ok(os.path.join(ctx['W0'], 'select.json'))
        guards.rule_t_ok(os.path.join(ctx['W'], 'rule_t.json'), ctx['RTS'])
    elif not ctx['RTS']:
        raise Refuse('JANUS1L_RULE_T_SHA256 is unset: export the sha256 posted on #302 after transfer')
    if ledger.opened(os.path.join(ctx['W'], 'looks.json'), config.MODEL_C):
        raise Refuse(f"{config.MODEL_C}'s look is already in {ctx['W']}/looks.json; a second collect refuses")
    if running(ctx, 'janus1l-collect'):
        return say('collect already queued or running')
    p = write(ctx, 'collect.sh', jobs.collect(ctx))
    say(f'submitted collect: {submit(ctx, p, "janus1l-collect")}. Post the printed block')


def mode_s_train(ctx, args):
    guards.compile_value({'JANUS0_COMPILE': ctx['COMPILE']})
    need_check(ctx)
    guards.s_triggers(os.path.join(ctx['W'], 'results', 'gate_C.json'))
    if marker(ctx, '.completed_S'):
        return say('S already complete')
    if running(ctx, 'janus1l-s-train'):
        return say('S already queued or running')
    prev = None
    for i in range(1, config.S_LINKS + 1):
        p = write(ctx, f's_train_link{i}.sh', jobs.s_train_link(ctx, i))
        prev = submit(ctx, p, 'janus1l-s-train', f'afterany:{prev}' if prev else None)
        say(f'submitted S link {i}: {prev}')


def mode_s_look(ctx, args):
    need_check(ctx)
    guards.s_triggers(os.path.join(ctx['W'], 'results', 'gate_C.json'))
    if not marker(ctx, '.s_predict_done'):
        if not marker(ctx, '.completed_S') and not ctx['DRY']:
            raise Refuse('S has not completed (no .completed_S)')
        p = write(ctx, 's_predict.sh', jobs.s_predict(ctx))
        return say(f'submitted s-look part 1 (predict, Rule T for S): {submit(ctx, p, "janus1l-s-predict")}. '
                   'Post rule_t_S.json and its sha256, then run s-look again with JANUS1L_RULE_T_SHA256')
    guards.select_ok(os.path.join(ctx['W0'], 'select.json'))
    guards.rule_t_ok(os.path.join(ctx['W'], 'rule_t_S.json'), ctx['RTS'])
    if ledger.opened(os.path.join(ctx['W'], 'looks.json'), config.MODEL_S):
        raise Refuse(f"{config.MODEL_S}'s look is already in the ledger; a second s-look refuses")
    p = write(ctx, 's_collect.sh', jobs.s_collect(ctx))
    say(f'submitted s-look part 2 (S\'s one look): {submit(ctx, p, "janus1l-s-collect")}')


def mode_status(ctx, args):
    if not ctx['DRY'] and shutil.which('squeue'):
        r = subprocess.run(['squeue', '-u', ctx['USER'], '-h', '-o', '%i %j %T %M %r'], capture_output=True,
                           text=True)
        for l in r.stdout.splitlines():
            if l.split()[1:2] and l.split()[1].startswith('janus1l-'):
                say(f'job: {l}')
    for m in ('.check_ok', '.raw_done', '.plans_done', '.preprocess_done', '.prepare_done', '.completed_a1',
              '.completed_a2', '.predict_done', '.transfer_done', '.collect_done', '.completed_S',
              '.s_predict_done', '.s_collect_done'):
        if marker(ctx, m):
            say(f'done: {m}')
    w = ctx['W']
    if marker(ctx, '.plans_done'):
        say(open(os.path.join(w, '.plans_done')).read().strip())
    if marker(ctx, 'prepare_census.json'):
        say('label counts: ' + json.dumps(json.load(open(os.path.join(w, 'prepare_census.json')))))
    for run, fold in config.RUNS.items():
        d = jobs.fold_dir(ctx, fold)
        logs = sorted(f for f in os.listdir(d) if f.startswith('training_log_')) if os.path.isdir(d) else []
        if logs:
            text = open(os.path.join(d, logs[-1]), errors='replace').read().splitlines()
            ep = [l for l in text if 'Epoch ' in l and 'time' not in l]
            tm = [l for l in text if 'Epoch time' in l]
            say(f"{run}: {ep[-1].split(': ', 1)[-1] if ep else 'no epoch yet'}; "
                f"{tm[-1].split(': ', 1)[-1] if tm else ''}; class-weighted CE lines {guards.ce_lines(d)}")
    if marker(ctx, 'rule_t.sha256'):
        say('rule_t.json ' + open(os.path.join(w, 'rule_t.sha256')).read().strip())
    looks = os.path.join(w, 'looks.json')
    if os.path.exists(looks):
        say('looks: ' + json.dumps(ledger.read(looks)))
    g = os.path.join(w, 'results', 'gate_C.json')
    if marker(ctx, '.collect_done') and os.path.exists(g):
        d = json.load(open(g))
        say(f"Janus 1-L.1: {d.get('verdict')} ({d.get('branch')}); S_triggers: {(d.get('S_trigger') or {}).get('fires')}")


MODES = {'check': mode_check, 'prepare': mode_prepare, 'train': mode_train, 'predict': mode_predict,
         'transfer': mode_transfer, 'collect': mode_collect, 'status': mode_status, 's-train': mode_s_train,
         's-look': mode_s_look}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in MODES:
        print(__doc__)
        return 2
    try:
        ctx = context()
        os.makedirs(os.path.join(ctx['W'], 'logs'), exist_ok=True)
        MODES[argv[0]](ctx, argv[1:])
    except (Refuse, guards.GuardError, cases.CaseError, split.SplitError, pins.PinError, ledger.LedgerError) as e:
        print(f'[janus1l] REFUSE: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
