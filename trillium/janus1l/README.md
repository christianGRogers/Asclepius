# janus1l: Janus 1-L on Trillium (track 1-L)

This launcher fine-tunes Janus 0 warm on D45's 620 ImageCAS-X cases twice (a1 = fold 0, a2 = fold 1), ensembles them
(E), carries t\* = 0.35 to E by Rule T on D60, and decides E once on the locked 100 against Janus 0 at argmax.

- Issue: #306. Track: #302.
- Spec: **L-A38** in [`vault/Plans/Judgements/Janus 1-L Round 3.md`](../../vault/Plans/Judgements/Janus%201-L%20Round%203.md).
  The mode bodies are [`vault/Plans/Master plan - Janus 1-L.md`](../../vault/Plans/Master%20plan%20-%20Janus%201-L.md)
  §5.3, with L-A31 to L-A35 applied.
- **The lead runs every job, on Trillium.** Nothing here runs on Fir, and nothing runs by itself.

## The lead's commands

Before anything is submitted, C1 to C5 (master plan §5.1) are posted on #302. Then, on
`trillium-gpu.scinet.utoronto.ca` inside `tmux`, once #306 is merged:

```sh
module load StdEnv/2023 python/3.11.5 && source $HOME/icx14-venv/bin/activate
git -C $SCRATCH/asclepius/repo pull --ff-only
cd $SCRATCH/asclepius/repo/trillium/janus1l && pip install --no-deps -e $SCRATCH/asclepius/repo   # L-A21: editable
export JANUS0_COMPILE=<C1's value>                     # f expected; train refuses if unset (L-A31)
export JANUS1L_SELECT_SHA256=73d6717b0994808aa976cf54c18d4a13ea0a277d7966609f726e6ecf2f85462f
mkdir -p $SCRATCH/j1l
./janus1l check | tee $SCRATCH/j1l/check.txt          # C6, login node. Post it. Any failure: stop
./janus1l prepare && ./janus1l status                  # post status (plans check, counts)
./janus1l train a1 ; ./janus1l train a2                # concurrent; two 23:50:00 links each
./janus1l status                                       # post at epoch 20 and at the end
./janus1l predict
./janus1l transfer                                     # post rule_t.json and its sha256
JANUS1L_RULE_T_SHA256=<posted> ./janus1l collect       # post the printed block. No per-case row
```

- **L-A14's fallback** (a2 did not finish within its two links): add `--a1-only` to `predict`, `transfer` and
  `collect`. C is then a1 at t_C, Rule T runs on a1, and the a2 reports are dropped.
- **S, only if `collect` printed `S_trigger.fires: true`:** `./janus1l s-train` (three chained links), then
  `./janus1l s-look` (S on the locked 100 and D60, and Rule T for S; post `rule_t_S.json`'s sha256), then
  `JANUS1L_RULE_T_SHA256=<posted> ./janus1l s-look` (the ledger's second entry, `gate.py --look S`).
- `JANUS1L_DRYRUN=1` prints every job script and submits nothing.

Defaults: `JANUS0=$SCRATCH/janus0`, `JANUS1L_JOB0=$SCRATCH/j1l_job0` (Job 0's outputs), `JANUS1L_WORK=$SCRATCH/j1l`,
`JANUS1L_CASES=$SCRATCH/asclepius/cases`, `JANUS1L_VENV=$HOME/icx14-venv`, `JANUS1L_ICX=$JANUS0/icx`.

`JANUS1L_ICX` is the ImageCAS-X label directory `prepare` reads for all 720 (#402; like 1-F's `J1F_ICX`). Step T's
`$JANUS0/icx` holds only Janus 0's 160, so on Trillium export `JANUS1L_ICX=$SCRATCH/icx4/icx` (the full set, fetched
with `trillium/icx4/lib/fetch_icx.py`) before `check` and `prepare`. `check` prints the directory and its
`*.coronary.nii.gz` count, and refuses if any of the 720 is missing. `predict` and `collect` (and `s-look`) still
score the locked 100 against `$JANUS0/icx` and `$JANUS0/aorta`.

## What each mode does

| Mode | Job (Trillium, `def-aso22`, 1 GPU) | Body (master plan §5.3) |
|---|---|---|
| `check` | login node | prints and refuses on: the split pins (train 620, val 10 from the tuning 60, locked-in-train 0, sealed 0, D60 60); the `JANUS1L_ICX` label directory and its count (all 720 present); Janus 0's `SHA256SUMS`, plans and fingerprint pins; `select.json` = `73d6717b…462f`; `JANUS0_COMPILE`; both sealed-list paths; the 1-F modules it imports; self-tests 1–14; any `class-weighted CE` line in a1's or a2's logs; the dry run of every job script |
| `prepare` | 3:00:00 | `Dataset718_Janus1L` (the 620 + the locked 100, labels by `territory.to_four`); Step T's plans copied, the target folder made, `move_plans -sp X -tp X`, the fingerprint placed, the plans check; `dataset.json` copied byte for byte to the preprocessed folder (an existing copy must be identical) and every input of preprocess checked, on every run (#404); `nnUNetv2_preprocess` only; `splits_final.json` (two entries: the 620, val = the 10 lowest-id tuning cases) |
| `train a1\|a2` | 2 × 23:50:00, `afterany` | `nnUNetTrainer_janus1l` (A17a + 250 epochs fixed + the split's key test + final validation off), `SEGTRAIN_FINETUNE_FROM`, window off, save every 10, `SEGTRAIN_MAX_SECONDS=84000`, `nnUNet_compile=$JANUS0_COMPILE`; a link exits at once if the run is complete; each link refuses a `class-weighted CE` log line |
| `predict` | 6:00:00 | folds 0 and 1 separately on the locked 100 and D60 (`--save_probabilities --disable_tta`, `checkpoint_final.pth`, `nnUNet_compile=f`); Janus 0 on D60; E = `nnUNetv2_ensemble --save_npz`. **Scores nothing** |
| `transfer` | 5:00:00 | exports at Rule T's 15-value grid (`--name-digits 3`); `rule_t.py --grid` on E (a1's and a2's dr are reports); prints `rule_t.json`'s sha256 before the reports; deletes the D60 `.npz`. 20 workers (`--np 20`). **Resumable** (#302): a rerun skips each finished export and each `rule_t.py` run its marker records (`janus1l.resume`). 2:00:00 at `--np 8` timed out twice (jobs 1634897, 1642012) |
| `collect` | 3:00:00 | `sha256sum -c` of `select.json` and `rule_t.json`, **then the looks ledger**, then the exports at t_C and 0.500, the scorer, and `gate.py --look C` |
| `status` | — | jobs, markers, the plans check, label counts, epochs, s/epoch, `class-weighted CE` lines, rule_t's sha256, the ledger; the verdict line only after `collect` |
| `s-train`, `s-look` | 3 × 23:50:00; 6:00:00 + 3:00:00 | refused unless `gate_C.json`'s `S_trigger.fires` is true. S = `nnUNetTrainerICX4` from scratch on dataset 718 at 0.5 mm, 1000 epochs; its look is `Janus 1-L.2` |

## Reused from track 1-F, and what is carried

Imported unchanged from `trillium/janus1f/lib/janus1f/` (#393): `pins` (hashes and the split pins), `split` (the D45
split and its sealed and locked refusals) and `plans` (the plans check). No file there changes. `check` prints the
path and sha256 of each, and refuses if one is imported from anywhere else.

Carried: `lib/janus1l/ledger.py` (1-F's open-before-score semantics, `ORDER = ('Janus 1-L.1', 'Janus 1-L.2')`, no
T_L readings) and 1-F's `compile_flag` shell guard, byte for byte (self-test 10 checks that).

Not reused: 1-F's scorer, gates, decode and `collect`. 1-L scores with `experiments/Atlas/r9_score_icx4.py` at A1c
(`src/segtrain/tf1.py` `24441cf8…5254`, unchanged) and decides with `experiments/Crucible/j1l_r3/gate.py` (L-A34).

## The self-tests (`python -m janus1l.selftest`)

Each first fails on a broken fixture, then passes on the real thing. All are synthetic.

| # | Test | Broken fixture that must fail |
|---|---|---|
| 1 | split pins; val10 ⊂ tuning 60 | a split with a locked id in training; a sealed id; val = the 10 lowest of the 620 |
| 2 | sealed refusal at index, prepare, trainer, predict, transfer, decomposition | a sealed id at each stage |
| 3 | no plan step (mocked `PATH`); plans check | a planning or fingerprint call; a changed percentile |
| 4 | strict load, heads included, bitwise | nnU-Net's own loader leaves the heads random; other classes |
| 5 | fingerprint present and pinned; sealed list resolves | a missing or changed fingerprint; a missing sealed list |
| 6 | trainer diff from live objects | the stock `nnUNetTrainer`; `SEGTRAIN_EPOCHS` set |
| 7 | exports at t are `threshold_export.py`'s | the argmax export |
| 8 | `nnUNetv2_ensemble --save_npz` of two copies of a fold reproduces it | no `--save_npz`; two different folds |
| 9 | `gate.py --selftest` (14) and `pipeline_check.py` S1–S5 | S5's six mutants |
| 10 | `JANUS0_COMPILE` refusal | unset, empty, `false`, `T`, `0` |
| 11 | L-A33's 15 folders | two-digit names (`t0.42`) |
| 12 | the ledger opens before the scorer | a collect script with the scorer moved first; a repeat or third look |
| 13 | `-tp` = `-sp` keeps `plans_name` and `data_identifier` (nnU-Net 2.8.1's own `move_plans`) | `-tp` ≠ `-sp` |
| 14 | collect refuses a `select.json` other than `73d6717b…462f` | any other file, or another exported hash |

Tests 4, 6, 8 and 13 need torch and nnU-Net; on Trillium the icx14 venv has both. CI's `janus1l` job installs CPU
torch and nnU-Net 2.8.1 and fails on any skip.

## Never

No job writes or posts a per-case row, a volume, a weight file or any file of a sealed case. `predict` and
`transfer` score nothing, and nothing reads a locked-100 number before `collect` opens the ledger. No case outside
the 620 is trained on, and `checkpoint_best` is never read.
