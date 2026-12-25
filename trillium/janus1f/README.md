# janus1f: J1F-A on Fir or Trillium (track 1-F, stage 1)

This launcher trains Janus 1-F stage 1 (J1F-A) and decides it once on the locked 100.

**Every mode needs `J1F_CLUSTER=fir` or `J1F_CLUSTER=trillium`** (D64, #438). There is no default. While Fir is
down, J1F-A runs on Trillium: see [J1F-A on Trillium (D64)](#j1f-a-on-trillium-d64).

- Issue: #392. Track: #303.
- Plan: [`vault/Plans/Master plan - Janus 1-F.md`](../../vault/Plans/Master%20plan%20-%20Janus%201-F.md) §5, step 4.
- Spec: Delta v3 §4, as amended by F-A27 to F-A35 ([[Janus 1-F Round 3]], F-A36).
- **The lead runs every job.** Nothing here runs by itself.

## The lead's commands on Fir

Run these on `fir.alliancecan.ca`, inside `tmux`:

```sh
module load StdEnv/2023 python/3.11.5
cd $SCRATCH/asclepius && git -C repo fetch origin dev && git -C repo checkout dev && git -C repo pull --ff-only
source $HOME/icx14-venv/bin/activate && pip install --no-deps -e repo        # L-A21: editable
export JANUS0=$HOME/janus0-keep; [ -f $JANUS0/SHA256SUMS ] || export JANUS0=$SCRATCH/janus0_out
(cd $JANUS0 && sha256sum -c SHA256SUMS)                                       # four OK lines
export J1F_WORK=$SCRATCH/janus1f; mkdir -p $J1F_WORK
export J1F_SCORER_SHA256=5221032f3dc086d686b63fa946149a215ac00738a87fd9669d7faa15962b2e5b
export J1F_GATES_SHA256=198b3b158098d846358971ad8a85f22eda7f9a76c00f0e1ee798e15171191406
export JANUS0_COMPILE=f                                                       # the value job 1 gave (F-A33)
export J1F_CLUSTER=fir                                                        # D64: required, no default
L=$SCRATCH/asclepius/repo/trillium/janus1f/janus1f

$L check | tee $J1F_WORK/check.txt    # login node. Post it on #303
$L prep                               # CPU job (def-aso22, 16 cores, 64G, 3:00:00). Run it before ~2026-12-20 (D55 Q-F3-3)
$L status                             # after prep: the plans check and the label counts
J1F_RUN=a1 $L train                   # fold 0: two chained 23:50 GPU links (afterok)
J1F_RUN=a2 $L train                   # fold 1, concurrent, report only (D47 Q8, D55 Q-F3-2)
$L status                             # epoch, s/epoch, step-0 identity, fitcheck.json (150, 300), STALL
J1F_RUN=a1 $L predict                 # afterok: 10 chunks of 10; F, T, G decoded; each chunk's npz deleted
J1F_RUN=a2 $L predict                 # report only
$L collect                            # CPU job: opens the looks ledger first, then V, B and the verdict
```

**Send back on #303:**
- `check.txt`;
- `status` after `prep`, after epoch 20, and after epoch 150 (with `fitcheck.json`);
- chunk 0's `du -sh` (`$J1F_WORK/results/du_a1.txt`);
- `results/DECISION.md`, `results/verdict.json` and `results/looks.json`;
- the `.out` of any job that failed (`$J1F_WORK/logs/`).

Never send a volume, a weight file, or a per-case locked map.

`J1F_DRYRUN=1` writes and prints every job script without loading modules or submitting anything.

## J1F-A on Trillium (D64)

Fir is down for holiday maintenance. D64 runs J1F-A on Trillium up to `predict`. The method is unchanged: the same
split, labels, converter, trainer (`nnUNetTrainer_janus1f`, 500 × 250), recipe, decode, scorer, gates (pins unchanged)
and verdict. Only the cluster, the job sizes and the paths change.

**What differs on Trillium:**

| | Fir | Trillium |
|---|---|---|
| Jobs | GPU: `def-aso22_gpu`, `h100:1`, 12 cores, 280G. CPU (prep, collect): 16 cores, 64G | **Every job is a 1-GPU job**, prep, identity and collect included: `--account=def-aso22 --nodes=1 --gpus-per-node=1`, no `--mem`, no `--partition` (24 cores, ~188 GiB) |
| Times | train 23:50:00 per link, predict 6:00:00, prep 3:00:00, collect 4:00:00, identity 1:00:00 | the same |
| `JANUS0` | `$HOME/janus0-keep`, else `$SCRATCH/janus0_out` | `$SCRATCH/janus0` (Step T's copy, with SHA256SUMS) |
| `J1F_ICX` | `$SCRATCH/icx4/icx` | the same path: Trillium's copy, the one 1-L used |
| `J1F_LAYOUT` | `$SCRATCH/icx4/layout.json` (icx4's, all 1000) | **`$J1F_WORK/layout.json`, written by `janus1f layout`** (#303): Trillium's icx4 copy has no layout.json (prep job 1642720 failed on it). `layout` lists the 620 + the locked 100 only, with CTs from `J1F_CASES` (default `$SCRATCH/asclepius/cases`, where 1-L's `prepare` read them); it tests that each of the 720 files exists and opens none, and never names a sealed or quality-0 case. `check` and `prep` refuse a layout that lacks a CT for any of the 720 (`predict`, one of the locked 100) |
| Janus 0's Fir predictions | `$JANUS0/pred_fir`, read by `check` and `predict` | **not read by `check`, `prep`, `train` or `predict`.** `identity` and `collect` read the copy in `J1F_JANUS0_PRED` (default `$JANUS0/pred_fir`), which must match `configs/janus1/j1f_pred_fir.sha256`, made on Fir |
| T | decoded in `predict` | **built in `collect`**, from the stored G maps and Janus 0's Fir map, by the same `decode_t` under the same assertion. T is a function of G and that map alone, so it is the same array |
| Fir's ledger | n/a | `J1F_FIR_LOOKS=0` is required: the lead's statement that Fir's `results/looks.json` shows no look. It is recorded in `.check_ok` and in the look. `J1F_FIR_LEDGER=<copy of Fir's looks.json>`, when given, must hold no look |

`J1F_JANUS0_PRED` may never be Trillium's re-predicted Janus 0 (`$SCRATCH/j1l_job0`): F-A8 rejected it for 1-F, and
every mode refuses a path through `j1l_job0`.

`check` re-derives F0-r2's lines on Trillium's ImageCAS-X (`train620 1350cb1f…1152`, `locked100 bbd9c687…5895`) and
re-counts the converter line from the 620 labels (`{'d3': 47, 'd4_to_lad': 2, 'other_lcx': 20, 'other_nearest': 1,
'other_ignore': 8}`). If either differs, `check` refuses, and `prep` refuses again on a converter difference.

**Cores and memory.** `check` prints, per job, its workers against its cores (train: `nnUNet_n_proc_DA=10` of 24;
predict: `-npp 2 -nps 2`; prep and collect: 16 of 24; identity: 8 of 24) and why each fits ~188 GiB:
- `train` is Janus 0's plans and network, which icx4 trained in this same 1-GPU Trillium job with 22 augmentation
  workers; 1-F uses 10, and its 13 output channels add only the head and a patch's one-hot targets;
- `predict` holds ~4 cases' 13-channel float32 probabilities at a time, ~20 GiB; 1-L predicts the same plans with
  `--save_probabilities` on Trillium;
- `prep`, `collect` and `identity` ran on Fir in 64G, 64G and 32G.

`status` prints each job's measured `MaxRSS` from `sacct`. Post it after `prep`, after epoch 20 and after `predict`.

### The lead's commands, in order

**1. On Trillium** (`trillium-gpu.scinet.utoronto.ca`, the GPU login node, inside `tmux`):

```sh
module load StdEnv/2023 python/3.11.5
cd $SCRATCH/asclepius && git -C repo fetch origin dev && git -C repo checkout dev && git -C repo pull --ff-only
source $HOME/icx14-venv/bin/activate && pip install --no-deps -e repo        # L-A21: editable
export JANUS0=$SCRATCH/janus0
(cd $JANUS0 && sha256sum -c SHA256SUMS)                                       # Step T's copy: every line OK
export J1F_WORK=$SCRATCH/janus1f; mkdir -p $J1F_WORK
export J1F_SCORER_SHA256=5221032f3dc086d686b63fa946149a215ac00738a87fd9669d7faa15962b2e5b
export J1F_GATES_SHA256=198b3b158098d846358971ad8a85f22eda7f9a76c00f0e1ee798e15171191406
export JANUS0_COMPILE=f                                                       # the value job 1 gave (F-A33)
export J1F_CLUSTER=trillium
export J1F_FIR_LOOKS=0          # D64: you state that no J1F-A look was opened on Fir (Fir's results/looks.json)
L=$SCRATCH/asclepius/repo/trillium/janus1f/janus1f

$L layout                             # login node: $J1F_WORK/layout.json, the 720 CTs in $SCRATCH/asclepius/cases (#303)
$L check | tee $J1F_WORK/check.txt    # login node: cluster, F0-r2 on Trillium's copy, pins, layout, headers. Post it on #303
$L prep                               # 1-GPU job, 3:00:00
$L status                             # after prep: plans check, label counts, sacct MaxRSS
J1F_RUN=a1 $L train                   # fold 0: two chained 23:50 1-GPU links (afterok)
J1F_RUN=a2 $L train                   # fold 1, at the same time, report only
$L status                             # epoch, s/epoch, step-0 identity, fitcheck.json (150, 300), STALL, MaxRSS
J1F_RUN=a1 $L predict                 # afterok: 10 chunks; F and G decoded (T waits for collect); npz deleted
J1F_RUN=a2 $L predict                 # report only
```

**2. On Fir, once it is back** (`fir.alliancecan.ca`). Make the sha256 list of Janus 0's own Fir predictions of the
locked 100, and copy those 100 files to Trillium:

```sh
R=$SCRATCH/asclepius/repo
git -C $R fetch origin dev && git -C $R checkout dev && git -C $R pull --ff-only
cat $SCRATCH/janus1f/results/looks.json 2>/dev/null || echo "no Fir ledger"      # must show no J1F-A look
python3 -c "import json; print('\n'.join(c + '.nii.gz' for c in sorted(json.load(open('$R/configs/janus1/split-2026-11.json'))['locked100'])))" > $SCRATCH/j1f_l100.txt
(cd $HOME/janus0-keep/pred_fir && xargs -a $SCRATCH/j1f_l100.txt sha256sum) > $SCRATCH/j1f_pred_fir.sha256
wc -l < $SCRATCH/j1f_pred_fir.sha256                                               # 100
sha256sum $SCRATCH/j1f_pred_fir.sha256                                             # post this hash on #303 and #438
# the copy (TRI = your Trillium $SCRATCH, e.g. /scratch/$USER)
rsync -av --checksum --files-from=$SCRATCH/j1f_l100.txt $HOME/janus0-keep/pred_fir/ \
    trillium-gpu.scinet.utoronto.ca:$TRI/janus0/pred_fir/
# the list into the repository (a PR into dev; the PM merges it)
git -C $R switch -c chore/j1f-pred-fir-list origin/dev
cp $SCRATCH/j1f_pred_fir.sha256 $R/configs/janus1/j1f_pred_fir.sha256
git -C $R add configs/janus1/j1f_pred_fir.sha256 && git -C $R commit -m "J1F-A: Janus 0's Fir pred_fir sha256 list (D64)"
git -C $R push -u origin chore/j1f-pred-fir-list
```

The list holds only file hashes and case ids, never a volume.

**3. On Trillium, after that PR is on dev:**

In a new shell, first repeat step 1's `export` lines and `L=` (`JANUS0`, `J1F_WORK`, the two hashes,
`JANUS0_COMPILE`, `J1F_CLUSTER=trillium`, `J1F_FIR_LOOKS=0`): `identity` and `collect` refuse without them.

```sh
git -C $SCRATCH/asclepius/repo pull --ff-only                        # brings configs/janus1/j1f_pred_fir.sha256
export J1F_PRED_FIR_LIST_SHA256=<the hash posted from Fir>
(cd $SCRATCH/janus0/pred_fir && sha256sum -c $SCRATCH/asclepius/repo/configs/janus1/j1f_pred_fir.sha256)   # 100 OK
$L identity                           # F-A8: val 80 re-scored to 0.909 ± 0.003, each class within 0.01 (1-GPU job)
$L status                             # done: .identity_ok. Post the identity lines from logs/janus1f-identity-*.out
$L collect                            # pred_fir list and identity checked again; ledger first; V, B, the verdict
```

`identity` and `collect` refuse unless all 100 files match the list made on Fir and the list has the posted hash.
`collect` also refuses until the identity has passed. A missed identity is a stop (F-A8): the PM finds the cause.
`verdict.json`, `DECISION.md` and `looks.json` record the cluster, the predictions' path and `J1F_FIR_LOOKS`.

**Send back on #303:** as on Fir, plus `status` with `sacct` lines after each job, and the identity lines.

## What each mode does and refuses

**Every mode** first runs `sha256sum -c SHA256SUMS` on Janus 0 (F-A34). Every mode except `status` refuses an exported `J1F_SCORER_SHA256` or `J1F_GATES_SHA256` that is not the hash of record.

### `check`

`check` runs on the login node and prints:
- `JANUS0_COMPILE`. It refuses if it is unset or is not `t` or `f` (F-A33).
- The Janus 0 sums.
- The editable install.
- The numpy, scipy, scikit-image, nnU-Net and torch versions.
- **The four pins:**
  - scorer `5221032f…2e5b`;
  - gates `198b3b15…1406`;
  - `labels.py` `5f69b5be…0a4b`;
  - `tf1.py` `24441cf8…5254`.
- Every self-test (`python -m janus1f.selftest`). Each one first fails on a broken fixture.
- The scorer's own tests on its six training fixtures (`lib/test_scorer.py`, F-A28).
- F0-r2's split lines, re-derived from `$SCRATCH/icx4/icx` (Bridge v3 §4).
- Whether the trainer is importable.
- Janus 0's Fir predictions for all 100 locked cases.
- Every SBATCH header.

Any mismatch stops `check`.

### `prep`

`prep` builds `Dataset719_J1F` from **the 620 only**:
- Labels come from the scorer's `stage1_labels`, the one converter (F-A28).
- 255 is written as **13** (F-A29).
- `dataset.json` has `"ignore": 13`.
- Step T's plans are moved with `-tp` equal to `-sp` and checked (L-A21, Step T's sha256, `batch_dice` False).
- Janus 0's fingerprint is placed.
- `dataset.json` is copied, byte for byte, to `nnUNet_preprocessed/Dataset719_J1F/` (nnU-Net's planning step would
  have; #404) on every run, resumed runs included. An existing copy must be identical, and the copy must pass the
  `"ignore": 13` check.
- Then `nnUNetv2_preprocess` runs, and nothing else.

`prep` refuses on any of these:
- a preprocessed `dataset.json` that differs from the raw one, or a missing `dataset.json`,
  `dataset_fingerprint.json` or plans file in the preprocessed folder before `nnUNetv2_preprocess` (#404);
- the converter counts differ from F0-r2's line (`d3` 47, `d4_to_lad` 2, `other_lcx` 20, `other_nearest` 1, `other_ignore` 8);
- a 255 is left in a label;
- a locked, sealed or unknown id is in `imagesTr`, `labelsTr` or the preprocessed folder;
- a used dataset id;
- a class-weight file;
- an incomplete CT or label set (it prints icx4's fetch steps).

### `train`

The trainer is `nnUNetTrainer_janus1f` (`src/segtrain/nnunet_ext/`):
- It loads Janus 0 by parent copy (`configs/janus1/j1f_parents.json`). Non-head tensors must match bitwise.
- At step 0 it checks the identity: territory sums within 1e-5 and the decode equal to Janus 0's argmax.
- It runs 500 epochs.
- It refuses a locked id in the split, and any val that is not the 20 fit-check cases.
- After epochs 150 and 300 it writes `fitcheck.json`. At epoch 150 it writes `STALL` if D1, OM1, PDA or PLB is below 0.10.
- Its final validation is a no-op.

### `predict`

`predict` links the locked CTs into 10 chunks; no other id is allowed. For each chunk it:
1. refuses with less than 40 GB free;
2. runs `nnUNetv2_predict --save_probabilities --disable_tta`;
3. records `du -sh`;
4. runs `python -m janus1f.decode`, which writes F, T and G with a sha256 marker and deletes the chunk's npz, pkl and argmax export.

It refuses a missing Janus 0 baseline.

### `collect`

1. Checks the four pins.
2. Opens `results/looks.json` **before scoring anything**. A second run refuses.
3. Checks every map against its marker, and rebuilds T from G byte for byte.
4. Runs V on F against Janus 0: the A1c scorer via `experiments/Atlas/r9_score_icx4.py`, one-sided 2.5 %.
5. Runs B on F and T with the scorer of record and `configs/janus1/j1f_gates.json`.
6. Applies the verdict table, including F-A32's T_L rule when it applies.
7. Writes `DECISION.md` and `verdict.json`.

**D55 Q-F3-1:** `collect` waits for Janus 1-L's verdict only if all three hold:
- `J1F_Q_F2_3` is `yes` (the default);
- 1-L is not yet adopted;
- 1-L's `collect` had been submitted when a1's `predict` ended (`J1F_JANUS1L_COLLECT_SUBMITTED=1`).

The wait lasts at most 14 days. To apply F-A32, set `J1F_JANUS1L_ADOPTED=1` and `J1F_JANUS1L_MAPS=<dir>`.

## Data rules (#392)

- Only the 620 D45 training cases are trained on or labelled.
- The locked 100's CTs are only linked for `predict`. Their labels are read only by `collect`.
- No label of the 80 sealed test or 20 quality-0 cases is read; the split guard refuses them everywhere.
- The sealed pool is never read.
- No TotalSegmentator-dataset twin case is read. V's ostia use icx4's in-job aorta masks, as master plan §3 says.

## Files

| File | What |
|---|---|
| `janus1f` | The launcher (seven modes) |
| `lib/j1f_scorer.py` | The scorer of record, a byte copy of `experiments/Atlas/j1f_r3/j1f_scorer.py` (F-A28) |
| `lib/test_scorer.py` | Its tests on six training fixtures, a byte copy of Atlas's |
| `lib/janus1f/` | `pins`, `split`, `parents`, `decode`, `plans`, `dataset`, `layout`, `predict_inputs`, `ledger`, `verdict`, `sbatch`, `identity`, `collect`, `selftest` |
| `../../configs/janus1/j1f_pred_fir.sha256` | D64: Janus 0's Fir predictions of the locked 100, hashed on Fir (made by the lead; absent until then) |
| `../../configs/janus1/j1f_gates.json` | The gate file of record, a byte copy of `experiments/Judge/j1f_r3/j1f_gates.json` (F-A27) |
| `../../configs/janus1/j1f_parents.json` | The parent-copy rule |
| `../../configs/janus1/split-2026-11.json` | The D45 split, pinned `19b832fe…4dd3` (#306 §1) |

#306's `trillium/janus1l` is not on dev yet. The shared pieces Delta v3 §4 expected to import from it live in `lib/janus1f/`, one module each, so `janus1l` can import them later: the split and seal guards, the plans check, the ledger and the chain.
