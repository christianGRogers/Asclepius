"""The job script of every mode (master plan §5.3, with L-A31 to L-A35 applied). `cli` writes and submits them;
`check` prints them (the dry run). Each script is its SBATCH header (`sbatch.header`) + a preamble + its body.

Context keys (`ctx`): R (repository), J0 ($SCRATCH/janus0), W0 ($SCRATCH/j1l_job0), W ($SCRATCH/j1l), VENV, CASES
(CTs, $SCRATCH/asclepius/cases), ICX (JANUS1L_ICX: the ImageCAS-X labels prepare reads, default $J0/icx), COMPILE
(JANUS0_COMPILE), A1_ONLY (L-A14's fallback), RTS (rule_t.json's posted sha256, collect only).
"""
import os
import shlex

from . import config, sbatch

GRID_S = ' '.join('%.3f' % t for t in config.GRID)
PRED = (f'-c {config.CONF} -p {config.PLANS} -chk checkpoint_final.pth --disable_tta --save_probabilities '
        '-device cuda')


def model_dir(ctx):
    return os.path.join(ctx['J0'], config.J0_MODEL_REL)


def icx_dir(ctx):
    """The ImageCAS-X label directory `prepare` reads (JANUS1L_ICX, #402). predict and collect keep $J0/icx."""
    return ctx.get('ICX') or os.path.join(ctx['J0'], 'icx')


def fold_dir(ctx, fold, trainer=config.TRAINER):
    return os.path.join(ctx['W'], 'nnunet_results', config.DS, f'{trainer}__{config.PLANS}__{config.CONF}',
                        f'fold_{fold}')


def preamble(ctx):
    libs = ':'.join((os.path.join(config.HERE, 'lib'), config.J1F_LIB))
    q = shlex.quote
    return f"""set -euo pipefail
module purge >/dev/null 2>&1 || true
module load StdEnv/2023 python/3.11.5
source {q(os.path.join(ctx['VENV'], 'bin', 'activate'))}
export PYTHONPATH={q(libs)} PYTHONUNBUFFERED=1
R={q(ctx['R'])}; J0={q(ctx['J0'])}; W0={q(ctx['W0'])}; W={q(ctx['W'])}; CASES={q(ctx['CASES'])}
M={q(model_dir(ctx))}
SEL={config.SEL}
export nnUNet_raw="$W/nnunet_raw" nnUNet_preprocessed="$W/nnunet_preprocessed" nnUNet_results="$W/nnunet_results"
(cd "$J0" && sha256sum --quiet -c SHA256SUMS) || {{ echo "[janus1l] REFUSE: Janus 0's SHA256SUMS is not OK"; exit 2; }}
mkdir -p "$W/logs" "$W/results" "$W/scores" "$W/looks"
"""


def script(kind, name, ctx, body):
    log = os.path.join(ctx['W'], 'logs', f'{name}-%j.out')
    return sbatch.header(kind, name, log) + preamble(ctx) + body


# ------------------------------------------------------------------------------------------------ prepare
def prepare(ctx):
    body = f"""# ---- prepare: dataset 718 (the 620 + the locked 100), Janus 0's plans moved -tp = -sp, preprocess only
python -m janus1l.prepare "$W" "$M" "$CASES" {shlex.quote(icx_dir(ctx))} 20
"""
    return script('prepare', 'janus1l-prepare', ctx, body)


# ------------------------------------------------------------------------------------------------ train
def train_link(ctx, run, link):
    fold = config.RUNS[run]
    out = fold_dir(ctx, fold)
    body = f"""# ---- train {run} (fold {fold}), link {link} of at most {config.TRAIN_LINKS}; exits at once if the run is complete
OUT={shlex.quote(out)}
if [ -f "$OUT/checkpoint_final.pth" ]; then touch "$W/.completed_{run}"; echo "[janus1l] {run} already complete"; exit 0; fi
[ -f "$W/.prepare_done" ] || {{ echo "[janus1l] REFUSE: prepare has not finished"; exit 2; }}
export SEGTRAIN_FINETUNE_FROM="$M/fold_0/checkpoint_final.pth"
export SEGTRAIN_CT_WINDOW=off SEGTRAIN_SAVE_EVERY=10 SEGTRAIN_SAVE_PROBABILITIES=0 SEGTRAIN_MAX_SECONDS={sbatch.TRAIN_MAX_SECONDS}
export SEGTRAIN_SEALED_LIST="$R/trillium/sealed_test.json" nnUNet_compile={ctx['COMPILE']}
unset SEGTRAIN_ITERATIONS SEGTRAIN_EPOCHS
CONT=""; [ -f "$OUT/checkpoint_latest.pth" ] && CONT="--c"
set +e
nnUNetv2_train {config.DS_ID} {config.CONF} {fold} -tr {config.TRAINER} -p {config.PLANS} $CONT
rc=$?
set -e
python -m janus1l.guards ce-log "$OUT" || exit 4          # L-A30: no 'class-weighted CE' line in the logs
[ -f "$OUT/checkpoint_final.pth" ] && touch "$W/.completed_{run}"
exit $rc
"""
    return script('train', f'janus1l-train-{run}', ctx, body)


# ------------------------------------------------------------------------------------------------ predict
def predict(ctx):
    a1 = bool(ctx.get('A1_ONLY'))
    folds = '0' if a1 else '0 1'
    need = '[ -f "$W/.completed_a1" ]' if a1 else '[ -f "$W/.completed_a1" ] && [ -f "$W/.completed_a2" ]'
    ens = '' if a1 else f"""for s in locked100 d60; do
  [ -f "$W/p/E/$s/.done" ] && continue
  nnUNetv2_ensemble -i "$W/p/f0/$s" "$W/p/f1/$s" -o "$W/p/E/$s" --save_npz -np 4      # E = mean softmax (L-A32)
  touch "$W/p/E/$s/.done"
done
"""
    body = f"""# ---- predict: each fold separately on the locked 100 and D60; Janus 0 on D60; E by ensemble. Scores nothing
{need} || {{ echo "[janus1l] REFUSE: the completed marker(s) are missing{' (a1)' if a1 else ' (a1 and a2)'}"; exit 2; }}
python -m janus1l.inputs "$W" "$CASES"          # exactly the locked 100 and D60; a sealed, training or tuning id refuses
P="{PRED}"
for f in {folds}; do for s in locked100 d60; do
  [ -f "$W/p/f$f/$s/.done" ] && continue
  nnUNet_compile=f nnUNetv2_predict -i "$W/in/$s" -o "$W/p/f$f/$s" -d {config.DS_ID} -f $f -tr {config.TRAINER} $P
  touch "$W/p/f$f/$s/.done"
done; done
if [ ! -f "$W/p/j0/d60/.done" ]; then
  nnUNet_compile=f nnUNet_results="$J0/nnunet_results" nnUNetv2_predict -i "$W/in/d60" -o "$W/p/j0/d60" -d {config.SRC_ID} -f 0 -tr {config.J0_TRAINER} $P
  touch "$W/p/j0/d60/.done"
fi
{ens}touch "$W/.predict_done"
"""
    return script('predict', 'janus1l-predict', ctx, body)


# ------------------------------------------------------------------------------------------------ transfer
#: transfer's workers (#302): 20 of the job's 24 cores. Jobs 1634897 and 1642012 ran --np 8 and timed out at 2:00:00
#: (UserCPU 8.6 h); each case is a separate process in both scripts and Pool.map keeps the order, so the outputs are
#: the same bytes at any --np. Peak ~3.5 GiB a worker (one D60 case's probabilities, or 15 masks and two EDTs): ~70 GiB.
TRANSFER_NP = 20


def transfer(ctx):
    a1 = bool(ctx.get('A1_ONLY'))
    cands = 'f0' if a1 else 'E f0 f1'
    main = 'f0' if a1 else 'E'
    reports = '' if a1 else """for m in f0 f1; do                                                 # a1's and a2's dr: reports
  python -m janus1l.resume rule-t "$W/rule_t_$m.json" $m $SEL $G && continue
  python "$RT" --grid $G --j0 "$W/thr/j0/d60" --cand "$W/thr/$m/d60" --select "$W0/select.json" --out "$W/rule_t_$m.json" --np $NP
  python -m janus1l.resume mark "$W/rule_t_$m.json" $m $SEL $G
done
"""
    body = f"""# ---- transfer: Rule T on {main} (0.025 grid, t{{t:.3f}} folders, L-A33); prints rule_t.json's sha256. POST it
# Resumable (#302): a rerun skips each finished export and each rule_t.py run its marker records (janus1l.resume).
[ -f "$W/.predict_done" ] || {{ echo "[janus1l] REFUSE: predict has not finished"; exit 2; }}
echo "$SEL  $W0/select.json" | sha256sum -c || exit 1
TE="$R/experiments/Crucible/j1l_r1/threshold_export.py"; RT="$R/experiments/Delta/j1l_r2/rule_t.py"
G="{GRID_S}"
NP={TRANSFER_NP}; export OMP_NUM_THREADS=1
T=$(python -c "import json; print('%.2f' % float(json.load(open('$W0/select.json'))['chosen_t']))")   # L-A35 #1
[ "$T" = "{config.TSTAR:.2f}" ] || {{ echo "[janus1l] REFUSE: t* is $T, not {config.TSTAR:.2f}"; exit 2; }}
for m in {cands}; do
  python -m janus1l.resume exported "$W/thr/$m/d60" $G && continue
  python "$TE" --probs "$W/p/$m/d60" --out "$W/thr/$m/d60" --t $G --name-digits 3 --np $NP
done
python -m janus1l.resume exported "$W/thr/j0/d60" $T || \
  python "$TE" --probs "$W/p/j0/d60" --out "$W/thr/j0/d60" --t $T --name-digits 3 --np $NP
if ! python -m janus1l.resume rule-t "$W/rule_t.json" {main} $SEL $G; then
  python "$RT" --grid $G --j0 "$W/thr/j0/d60" --cand "$W/thr/{main}/d60" --select "$W0/select.json" --out "$W/rule_t.json" --np $NP
  python -m janus1l.resume mark "$W/rule_t.json" {main} $SEL $G
fi
sha256sum "$W/rule_t.json" | tee "$W/rule_t.sha256"      # POST with rule_t.json (written before the reports)
{reports}for m in {cands} j0; do                                            # L-A35 #9: the D60 .npz go once exported
  [ -f "$W/thr/$m/d60/voxels.json" ] && rm -f "$W/p/$m/d60/"*.npz
done
touch "$W/.transfer_done"
"""
    return script('transfer', 'janus1l-transfer', ctx, body)


# ------------------------------------------------------------------------------------------------ collect
def collect(ctx):
    a1 = bool(ctx.get('A1_ONLY'))
    rts = ctx.get('RTS') or 'UNSET_POSTED_RULE_T_SHA256'
    cand = 'f0' if a1 else 'E'
    members = 'f0' if a1 else 'E f0 f1'
    rep_scores = f"""$SC --pred "$W/thr/f0/locked100/t$TC" --out "$W/scores/a1_tC.json"          # reports from here on
$SC --pred "$W/thr/f0/locked100/t0.500" --out "$W/scores/a1_argmax.json"
""" if not a1 else """$SC --pred "$W/thr/f0/locked100/t0.500" --out "$W/scores/a1_argmax.json"    # reports from here on
"""
    if not a1:
        rep_scores += """$SC --pred "$W/thr/f1/locked100/t$TC" --out "$W/scores/a2_tC.json"
$SC --pred "$W/thr/f1/locked100/t0.500" --out "$W/scores/a2_argmax.json"
"""
    rep_scores += '$SC --pred "$W/thr/j0all/t$TC" --out "$W/scores/j0_tC.json"\n'
    reports = ('a1_argmax="$W/scores/a1_argmax.json" j0_tC="$W/scores/j0_tC.json"' if a1 else
               'a1_argmax="$W/scores/a1_argmax.json" a2_argmax="$W/scores/a2_argmax.json" '
               'a1_tC="$W/scores/a1_tC.json" a2_tC="$W/scores/a2_tC.json" j0_tC="$W/scores/j0_tC.json"')
    body = f"""# ---- collect: hashes, then the looks ledger, then the one look ({config.MODEL_C}{', L-A14 fallback: a1 at t_C' if a1 else ''})
RTS={rts}
[ -f "$W/.transfer_done" ] || {{ echo "[janus1l] REFUSE: transfer has not finished"; exit 2; }}
echo "$SEL  $W0/select.json" | sha256sum -c && echo "$RTS  $W/rule_t.json" | sha256sum -c || exit 1
python -m janus1l.ledger open --ledger "$W/looks.json" --model "{config.MODEL_C}" || exit 1      # opens the look first
TE="$R/experiments/Crucible/j1l_r1/threshold_export.py"
TC=$(python -c "import json; print('%.3f' % float(json.load(open('$W/rule_t.json'))['t_C']))")
for m in {members}; do python "$TE" --probs "$W/p/$m/locked100" --out "$W/thr/$m/locked100" --t $TC 0.500 --name-digits 3 --np 8; done
python "$TE" --probs "$W0/probs" --out "$W/thr/j0all" --t $TC --name-digits 3 --np 8
SC="python $R/experiments/Atlas/r9_score_icx4.py --icx $J0/icx --aorta $J0/aorta --layout $W0/layout.json --splits $W0/split_locked100.json --set val --np 20"
$SC --pred "$W/thr/{cand}/locked100/t$TC" --out "$W/scores/C.json"               # the look
{rep_scores}python "$R/experiments/Crucible/j1l_r3/gate.py" --look C \\
  --base "$W0/scores/locked100_janus0_argmax.json" --cand "$W/scores/C.json" \\
  --select "$W0/select.json" --select_sha "$SEL" --rule_t "$W/rule_t.json" --rule_t_sha "$RTS" \\
  --identity "$W0/scores/identity_val80.json" --mde "$W0/scores/mde.json" \\
  --report {reports} \\
  --ledger "$W/looks/C.done" --out "$W/results/gate_C.json" | tee "$W/results/collect_C.txt"
touch "$W/.collect_done"
# POST on #302: the printed block (branch, verdict, bounds, S_trigger, wording). No per-case row.
"""
    return script('collect', 'janus1l-collect', ctx, body)


# ------------------------------------------------------------------------------------------------ S (on its trigger)
def s_train_link(ctx, link):
    out = fold_dir(ctx, 0, config.J0_TRAINER)
    body = f"""# ---- s-train: Janus 0's recipe from scratch on the 620 at 0.5 mm (L-A28), link {link} of {config.S_LINKS}
python -m janus1l.guards s-trigger "$W/results/gate_C.json" || exit 2
OUT={shlex.quote(out)}
[ -f "$W/.completed_S" ] && {{ echo "[janus1l] S already complete"; exit 0; }}
[ -f "$W/ce_class_weights.json" ] && {{ echo "[janus1l] REFUSE: $W/ce_class_weights.json exists (no class weights)"; exit 2; }}
export nnUNet_compile={ctx['COMPILE']} ICX4_SKIP_FINAL_VAL=1 ICX4_COMPLETE_MARKER="$W/.completed_S"
export ICX4_DEADLINE=$(( $(date +%s) + {sbatch.TRAIN_MAX_SECONDS} ))
unset ICX4_EPOCHS ICX4_TEST_ITERS SEGTRAIN_FINETUNE_FROM
CONT=""; {{ [ -f "$OUT/checkpoint_latest.pth" ] || [ -f "$OUT/checkpoint_final.pth" ]; }} && CONT="--c"
nnUNetv2_train {config.DS_ID} {config.CONF} 0 -tr {config.J0_TRAINER} -p {config.PLANS} $CONT
python -m janus1l.guards ce-log "$OUT" || exit 4
"""
    return script('s-train', 'janus1l-s-train', ctx, body)


def s_predict(ctx):
    body = f"""# ---- s-look, part 1: S on the locked 100 and D60, Rule T for S. Scores nothing. POST rule_t_S.json's sha256
python -m janus1l.guards s-trigger "$W/results/gate_C.json" || exit 2
[ -f "$W/.completed_S" ] || {{ echo "[janus1l] REFUSE: S has not completed 1000 epochs"; exit 2; }}
echo "$SEL  $W0/select.json" | sha256sum -c || exit 1
python -m janus1l.inputs "$W" "$CASES"
P="{PRED}"
for s in locked100 d60; do
  [ -f "$W/p/S/$s/.done" ] && continue
  nnUNet_compile=f nnUNetv2_predict -i "$W/in/$s" -o "$W/p/S/$s" -d {config.DS_ID} -f 0 -tr {config.J0_TRAINER} $P
  touch "$W/p/S/$s/.done"
done
TE="$R/experiments/Crucible/j1l_r1/threshold_export.py"; RT="$R/experiments/Delta/j1l_r2/rule_t.py"
G="{GRID_S}"
python "$TE" --probs "$W/p/S/d60" --out "$W/thr/S/d60" --t $G --name-digits 3 --np 8
python "$RT" --grid $G --j0 "$W/thr/j0/d60" --cand "$W/thr/S/d60" --select "$W0/select.json" --out "$W/rule_t_S.json" --np 8
sha256sum "$W/rule_t_S.json" | tee "$W/rule_t_S.sha256"      # POST
[ -f "$W/thr/S/d60/voxels.json" ] && rm -f "$W/p/S/d60/"*.npz
touch "$W/.s_predict_done"
"""
    return script('s-predict', 'janus1l-s-predict', ctx, body)


def s_collect(ctx):
    rts = ctx.get('RTS') or 'UNSET_POSTED_RULE_T_SHA256'
    body = f"""# ---- s-look, part 2: hashes, the ledger's second entry ({config.MODEL_S}), then S's one look (alpha 1.25 % on claims)
RTS={rts}
python -m janus1l.guards s-trigger "$W/results/gate_C.json" || exit 2
[ -f "$W/.s_predict_done" ] || {{ echo "[janus1l] REFUSE: s-look part 1 has not finished"; exit 2; }}
echo "$SEL  $W0/select.json" | sha256sum -c && echo "$RTS  $W/rule_t_S.json" | sha256sum -c || exit 1
python -m janus1l.ledger open --ledger "$W/looks.json" --model "{config.MODEL_S}" || exit 1
TE="$R/experiments/Crucible/j1l_r1/threshold_export.py"
TC=$(python -c "import json; print('%.3f' % float(json.load(open('$W/rule_t_S.json'))['t_C']))")
python "$TE" --probs "$W/p/S/locked100" --out "$W/thr/S/locked100" --t $TC --name-digits 3 --np 8
SC="python $R/experiments/Atlas/r9_score_icx4.py --icx $J0/icx --aorta $J0/aorta --layout $W0/layout.json --splits $W0/split_locked100.json --set val --np 20"
$SC --pred "$W/thr/S/locked100/t$TC" --out "$W/scores/S.json"                   # the look
python "$R/experiments/Crucible/j1l_r3/gate.py" --look S \\
  --base "$W0/scores/locked100_janus0_argmax.json" --cand "$W/scores/S.json" \\
  --select "$W0/select.json" --select_sha "$SEL" --rule_t "$W/rule_t_S.json" --rule_t_sha "$RTS" \\
  --identity "$W0/scores/identity_val80.json" --mde "$W0/scores/mde.json" \\
  --ledger "$W/looks/S.done" --out "$W/results/gate_S.json" | tee "$W/results/collect_S.txt"
touch "$W/.s_collect_done"
"""
    return script('collect', 'janus1l-s-collect', ctx, body)


def all_scripts(ctx):
    """Every script the launcher can write, for the dry run and the self-tests: {name: text}."""
    out = {'prepare': prepare(ctx)}
    for r in config.RUNS:
        for i in range(1, config.TRAIN_LINKS + 1):
            out[f'train_{r}_link{i}'] = train_link(ctx, r, i)
    out.update(predict=predict(ctx), transfer=transfer(ctx), collect=collect(ctx))
    for i in range(1, config.S_LINKS + 1):
        out[f's_train_link{i}'] = s_train_link(ctx, i)
    out.update(s_predict=s_predict(ctx), s_collect=s_collect(ctx))
    return out
