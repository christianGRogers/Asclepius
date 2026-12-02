---
aliases: [Master plan - Janus 1-L, Janus 1-L plan]
tags: [plans, master, track-1-L, janus1-l, four-class, trillium, D45, D46, D49, D50, locked100, ensemble, converged]
status: living
track: 1-L
round: 3
updated: 2026-11-28
issue: christianGRogers/Asclepius#302
---

# Master plan, track 1-L (Janus 1-L)

**In force: [[Candidates/Janus 1-L/Crucible v3|Crucible v3]] (track 1-L), as amended by the judge in
[[Janus 1-L Round 1]] (L-A1 to L-A12), [[Janus 1-L Round 2]] (L-A13 to L-A25) and [[Janus 1-L Round 3]] (L-A26 to
L-A39). Rule T is Delta's.**
- This file is the one consolidated text. Every amendment still in force is written in place, and no superseded
  clause is left.
- Where this text and an amendment disagree, the amendment wins, and this file is corrected.
- The main [[Master plan]] (Delta v10, Round 10) still governs pool-driven work, D35 and the seal.
- Track 1-F (#303) has its own plan. It shares the split, Step T and the compile record.

**Binding decisions:**
- **D45:** the split; Trillium; the lead runs every job.
- **D46:** the lead's answers to round 1.
- **D49:** E may ship with a2 as a member; D60 label-free; Q4 needs "Dice not shown worse"; S runs on its trigger.
- **D50:** Job 0 may run once on Fir. That has happened, and nothing else in this track runs on Fir.
- **D25 and D8:** four classes by territory, on ImageCAS-X's lumen.
- **D27/D32:** the seals.
- **D34:** naming.
- **D35** decides pool questions only.
- **D40:** overlaps become ignore, for pool reads.
- **D55 Q-F3-1:** 1-F's `collect` may wait up to 14 days for 1-L's verdict.

**Status: converged (round 3), on conditions C1–C6** (§5.1). Step T and Job 0 are done. Next:
1. the lead runs C1 to C5;
2. #306 builds `trillium/janus1l`;
3. `check` (C6);
4. the jobs of §5.3.

## In one paragraph

**Janus 1-L is Janus 0 fine-tuned warm on D45's 620 ImageCAS-X cases, twice.**
- The repository's A17a trainer, 250 epochs, peak LR 1e-2, unweighted DiceCE, mirroring off.
- Janus 0's plans, moved with `-tp` = `-sp`. They are identical except `dataset_name` and `image_reader_writer`.
- **a1** and **a2** are folds 0 and 1 of the same split entry.
- **The candidate C is their ensemble E**, the mean softmax from `nnUNetv2_ensemble --save_npz`.

**Janus 0's one measured defect, a lumen drawn about one voxel thin, is fixed at export.**
- **Rule W** chose **t\* = 0.35** on Janus 0's probabilities for the 60 training cases it never saw (Job 0,
  `select.json` `73d6717b…462f`).
- **Rule T** carries the width t\* gives, not the number, to E. It matches local radius on the shared centreline of 60
  unlabelled quality-0 CTs (D60), on a 0.025 grid.

**The locked 100 judge E at t_C against Janus 0 at argmax once:**
- H1: tF1 non-inferior at −0.02, with class, recall and FP guards;
- H2: whole-tree Dice superior;
- H3: tF1 superior.

A non-inferior, not-better candidate is adopted if H1's lower bound is above −0.015 **and** its Dice is not shown worse
(D46 Q4, D49). One fallback, a from-scratch run S at 0.5 mm, is pre-registered with its own look at 1.25 %.

**Cost still to run:** ≈ 30–33 Trillium GPU-h. S, only if triggered, adds ≈ 53.

## 1. Data

| Set | Cases | Use |
|---|---|---|
| **Train 620** | ImageCAS-X train 560 + dev 44 + c0123 c0195 c0340 c0416 c0430 c0435 c0447 c0617 c0624 c0660 c0726 c0758 c0772 c0877 c0971 c0984 | Training (folds 0 and 1, identical) |
| ↳ **tuning 60** | dev 44 + those 16; never trained on by Janus 0 | Rule W (done: t\* = 0.35). The 10 lowest ids are nnU-Net's fold val (in-sample display only) |
| **Locked 100** | val 80 + c0068 c0102 c0251 c0271 c0323 c0327 c0470 c0545 c0592 c0620 c0644 c0805 c0807 c0824 c0827 c0841 c0908 c0946 c0957 c0996 | The one decision (§3). Never trained on, never used to choose anything, never nnU-Net's val |
| **D60** | 60 unlabelled ImageCAS quality-0 CTs (`experiments/Delta/j1l_r2/drift60.json`, pin `916e8a18…004e`) | Rule T only. Janus 0's and the candidates' predictions are compared. No label or original mask is ever read (D49 Q-R2-2) |
| Sealed | ImageCAS-X test 80 + quality-0 20 | **Never read, predicted, scored or trained on** |

- **Pins:** sha256 of the sorted ids joined by `\n`:
  - locked 100: `bbd9c687818956e2d5664b06fd8c8bd02ddb031e9b9d08036d59cc0e1a4d5895`;
  - train 620: `1350cb1f50b0080f985835eee0c65b4c8fd1b3b071efadd914c1928863891152`.
- **File of record:** `configs/janus1/split-2026-11.json` (sha256 `19b832fe…4dd3`), loaded by
  `trillium/janus1f/lib/janus1f/split.py` (L-A38).
- **Labels:** ImageCAS-X as drawn (D8), collapsed by `trillium/icx4/lib/territory.py` (D25, D1, D1b), as dataset 715.
- **Janus 0 (Step T, done 2026-11-23):** `$SCRATCH/janus0` on Trillium, verified by `SHA256SUMS`:
  - checkpoint `a0fb75de…a9ca43`;
  - `plans.json` `b7178bbc…93cc2`;
  - `dataset_fingerprint.json` `e41c772f…f37e05`;
  - `lists.json` `7ecc464b…fd56`.

  The purge-safe copy is `$HOME/janus0-keep` on Fir. The route of record was one tar through the lead's machine
  (`c30cb01e…0b9b2959`).
- **Pool reads:** none in Janus 1-L. When A39's counts are met, the pool fine-tune of Round 10 runs **member-wise**
  from the adopted Janus 1-L (L-A11, L-A19):
  - pool a1′ starts from a1, and pool a2′ from a2. The candidate is E′;
  - the 620 are the replay set;
  - the locked 100 replace val 80 in G2 and in L3's G3;
  - D35 decides;
  - D44 reads collapse to four by territory before D40, with PDA and PLB by side (D47 Q1);
  - material classes follow D46 Q8.

## 2. Recipe

| Item | Setting |
|---|---|
| Start | Janus 0 `checkpoint_final.pth`, `nnUNetTrainer_segtrain_finetune` (A17a) via the subclass `nnUNetTrainer_janus1l`; full strict load with heads, bitwise-checked, sha256 logged |
| Plans | Step T's `plans.json`, copied to `Dataset715_ICX4/nnUNetResEncUNetPlans_60G_iso05.json` under `$nnUNet_preprocessed`, then `nnUNetv2_move_plans_between_datasets -s 715 -t 718 -sp X -tp X` (the target folder created first), then `nnUNetv2_preprocess` only. **No fingerprint step, no plan step.** Janus 0's fingerprint is placed in the new folder. The plans check: equal to Janus 0's once `dataset_name` and `image_reader_writer` are removed; `plans_name` and every `data_identifier` unchanged; `batch_dice` False; the fingerprint byte-identical |
| Window | `SEGTRAIN_CT_WINDOW=off`. `finetune_load` compares plans and normalisation field by field |
| Schedule | 2500-iteration linear warm-up to 1e-2, then poly; SGD with Nesterov 0.99; 250 epochs × 250 iterations |
| Loss, augmentation | DiceCE with deep supervision, **no class weights** (Step T: none in Janus 0's logs); nnU-Net's default augmentation, **mirroring off** in training and inference |
| Sampling | Uniform over the 620 |
| Validation | Fold val = the 10 lowest-id tuning cases (in-sample display). **nnU-Net's final validation is skipped** (the subclass's `perform_actual_validation` returns). `checkpoint_best` is never read |
| Environment | `SEGTRAIN_FINETUNE_FROM`; `SEGTRAIN_SAVE_EVERY=10`; `SEGTRAIN_SAVE_PROBABILITIES=0`; `SEGTRAIN_MAX_SECONDS=84000`; `SEGTRAIN_ITERATIONS` and `SEGTRAIN_EPOCHS` unset. **`nnUNet_compile=$JANUS0_COMPILE`** from Janus 0's logs (§5.1 C1; refused if unset). Inference always runs with `nnUNet_compile=f`. segtrain is installed editable |
| Checkpoint, inference | `checkpoint_final` only; `--disable_tta`; each fold predicted separately with `--save_probabilities` on the locked 100 and D60 |
| Runs | **a1** = fold 0, **a2** = fold 1, concurrent. **C = E** = `nnUNetv2_ensemble --save_npz` of the two folds (never `predict -f 0 1`, which averages logits). If a2 has not finished 250 epochs within two chained jobs, C = a1 at t_C |
| Export | **t_C** = t\* = 0.35, moved only by Rule T (§2.2). Applied to C, with every report made at t_C too |
| Not in this plan | Skeleton Recall or any topology loss, the 1e-3 arm, class-weighted CE, a new spacing, calibration, and from-scratch training (except S) |

### 2.1 Rule W: the export threshold (done)

- **Grid:** t ∈ {0.50, 0.45, 0.40, 0.35, 0.30}. A voxel is vessel where the summed vessel probability is ≥ t; its
  class is the argmax among the four vessels.
- **Choice:** the highest mean whole-tree Dice, subject to tF1 ≥ tF1(0.50) − 0.005, FP ≤ FP(0.50) + 0.10, and no
  class's centreline recall falling. Ties (Dice within 0.002) go to the larger t. The code is
  `experiments/Crucible/j1l_r1/decide.py select`.
- **Result of record (Job 0, Trillium 1393305):** t\* = **0.35**, Dice-bound (the best Dice is 0.8854 at 0.30,
  within 0.002). `select.json` sha256 `73d6717b0994808aa976cf54c18d4a13ea0a277d7966609f726e6ecf2f85462f`.

| t | tF1 | Dice | FP |
|---|---|---|---|
| 0.50 | 0.9101 | 0.8791 | 0.417 |
| 0.45 | 0.9103 | 0.8806 | 0.417 |
| 0.40 | 0.9112 | 0.8822 | 0.417 |
| **0.35** | 0.9112 | 0.8838 | 0.450 |
| 0.30 | 0.9119 | 0.8854 | 0.450 |

- **No calibration step.** A temperature or Platt map is a re-gridding of this rule, and no L-A23 calibration row
  fired (L-A29).

### 2.2 Rule T: carrying the width to the candidate (L-A15, L-A33)

- **Reference:** Janus 0 at t\* on D60: its skeleton, and the local radius (EDT, in mm) on it.
- **Measure:** dr(t), the 10 %-trimmed mean of C(t)'s radius minus Janus 0's, on the reference centreline points C(t)
  covers, pooled over D60.
- **Choice:** t_C is the t ≤ 0.50 on **{0.600, 0.575, …, 0.250}** (exports at all 15, chosen only at or below 0.50)
  with the smallest |dr|. Ties within 0.005 mm go to t\*, then to the larger t.
- **Scope:** t\* was not guard-held, so Rule T applies.
- **Code:** `experiments/Delta/j1l_r2/rule_t.py` with `--grid` and `t{t:.3f}` folders (#306). It runs on E's
  probabilities. a1's and a2's dr are reports; if they shift in opposite directions, the report says the shift is seed
  noise.
- **Reports:** the share of shared points with dr = 0 at each t. If dr = 0 at every t ≤ 0.50, the verdict says Rule T
  could not resolve a width difference.
- **Frozen:** `rule_t.json` and its sha256 are posted on #302 before `collect` scores anything.

## 3. The decision on the locked 100

**The identity check (L0) has passed** (Trillium 1393305, val 80, t = 0.50 against Fir's own predictions):
- decisive macro 0.9094 against 0.909 ± 0.003;
- LM 0.9449, LAD 0.9035, LCx 0.8566, RCA 0.9375, each within 0.01;
- paired mean difference 0.0.

Clause 3 (≥ 95 % of cases within 0.01) is confirmed by C2 (§5.1).

**The comparison:**
- **Candidate C** = E at t_C (Janus 1-L.1).
- **Baseline** = Janus 0 at argmax: Trillium's `$SCRATCH/j1l_job0/scores/locked100_janus0_argmax.json` (checked by
  C3). Fir's posted 0.9111 is a cross-check.
- Decisive tF1 @ 1.5 mm at A1c `24441cf8…5254`, with Janus 0's A1 aortas, and A1a/A1b exclusions.
- **Pairing:** a case decides tF1 only if non-provisional in both rows, and a class counts only if unflagged in both.
  The mismatch count is printed.
- Paired by case; bootstrap 10 000; one-sided 2.5 % bounds. The exception is L3's clause (b), which uses a t bound.
- **One look per candidate model. At most two candidate looks in the track** (C, and S if triggered). The looks
  ledger is opened before any locked-100 export of the candidate is scored.

| # | Test | Passes when |
|---|---|---|
| **H1** | tF1 non-inferior, nothing lost | Lower bound Δ macro tF1 > −0.02; no class mean Δ < −0.03; recall guard **L3** holds; C's FP components ≤ 1 per case |
| **H2** | Width | Lower bound Δ whole-tree Dice > 0 |
| **H3** | tF1 superior | Lower bound Δ macro tF1 > 0 |

**L3, the recall guard,** on the scorer's per-class `recall`. For no class may either hold:
- the 10 %-trimmed mean Δ is < −0.02;
- the mean Δ is < −0.02 with its 95 % **t** upper bound (mean + t₀.₉₇₅,ₙ₋₁ · SD/√n) < 0.

Its stated false-alarm rate is 3–8 %, and up to about 19 % under a broad shift. The report prints each class's excess
kurtosis of the recall Δ.

**Verdicts (fixed sequence):**

| Outcome | Verdict | Wording of record (brackets filled by `collect`) |
|---|---|---|
| H1 fails | **Not adopted.** Janus 0 stays. G5 lists five cases for any class with point Δ < −0.05. S if its trigger fires (§3.1) | "Janus 1-L.1 was not shown non-inferior to Janus 0 in tree-F1 (Δ m, 95 % CI [l, u]; margin −0.02) [or: failed the class / L3 / FP guard, named]. Janus 0 remains the model." |
| H1 passes, lower bound in (−0.02, −0.015], H2 fails | **Not adopted** | "Non-inferior to Janus 0 at 0.02 but not at the 0.015 that D46 Q4 requires for adoption without a width gain; not shown better. Janus 0 remains." |
| H1 passes, lower bound > −0.015, H2 fails, Dice upper bound < 0 | **Not adopted** (D49 Q-R2-3) | "Non-inferior in tree-F1 at 0.015, but its lumen width is shown worse than Janus 0's (Δ Dice d, 95 % CI [dl, du]). Janus 0 remains." |
| H1 passes, lower bound > −0.015, H2 fails, Dice upper bound ≥ 0 | **Adopted** (D46 Q4, D49) | "Janus 1-L is non-inferior to Janus 0 in tree-F1 at a pre-specified margin of 0.015 (Δ m, 95 % CI [l, u]), and passed the class, recall and FP guards (smallest class mean Δ: [class, value]). It is not shown better in lumen width (whole-tree Dice Δ d, 95 % CI [dl, du]) or in tree-F1. Adopted for its larger training set." |
| H1 and H2 pass, H3 fails | **Adopted** (D46 Q3) | "Janus 1-L is better than Janus 0 in lumen width: whole-tree Dice +d (95 % CI [dl, du]). Its tree-F1 is non-inferior at 0.02 (Δ m, lower bound l), with the class, recall and FP guards passed. A tree-F1 gain was not shown. [Share sentence.]" |
| H1, H2 and H3 pass | **Adopted** | As above, ending "… and better in tree-F1 (Δ m, lower bound l > 0)." |

- **Every adopted wording also states:**
  - "a two-network ensemble of fine-tunes of Janus 0, exported at foreground threshold t_C", and whether Rule T moved
    t_C from 0.35;
  - the MDE (C5), and "under-powered" if E's tF1 MDE is above 0.025;
  - L3's stated false-alarm rate;
  - Janus 0's compile setting at training, if C1 could not read it;
  - the val-80 and locked-20 parts, with any sign reversal reported and not acted on (A26).
- **The share sentence:** s = (Janus 0 at t_C − Janus 0 at argmax) / (C − Janus 0 at argmax), in whole-tree Dice.
  - s ≥ 0.8: "Most of the width gain is the export threshold, which applies to Janus 0 as well; the fine-tune adds
    [1 − s]."
  - s ≤ 0.2: "Most of the width gain is the fine-tune."
  - Otherwise: "The threshold and the fine-tune each contribute."
- **CONSORT form:** every claim prints its two-sided 95 % CI beside the margin. "Not shown better" is never written
  "no better".
- **What ships is C exactly as tested:** E at t_C. Never an argmax export, and never a1 alone after the look.
  Exception: L-A14's fallback, where a1 at t_C was the candidate.

**Reports, which decide nothing:**
- Janus 0 at t_C (the threshold alone);
- a1, a2, a1 at t_C, a1 at argmax, and E − a1 with its CI;
- σ_g = |a1 − a2| / √2, with A37's ≥ 2-runs rule if |a1 − a2| > 0.02;
- C's Dice and volume ratio at t_C;
- per class: tF1, Dice, tolerant Dice, volume ratio, centreline recall and precision, FP;
- val 80 and locked 20 apart;
- the 89 never-inspected cases.

### 3.1 The fallback S (L-A18, L-A28, D49 Q-R2-4)

- **Trigger (all of these):**
  - H1 fails;
  - a1 at argmax and a2 at argmax both have a point Δ macro tF1 < 0 against Janus 0;
  - L0 passed.

  Never on one class, L3 or FP alone with either member's point Δ ≥ 0.
- **Run:** Janus 0's recipe from scratch on the 620 at **0.5 mm**:
  - Janus 0's plans moved exactly as for P, `nnUNetTrainerICX4`, no weights file;
  - 1000 epochs, one run, `ICX4_SKIP_FINAL_VAL=1`;
  - `nnUNet_compile=$JANUS0_COMPILE`;
  - ≈ 53 GPU-h in three chained 23:50 jobs.
- **Its threshold:** Rule T run on S's D60 probabilities against the same Janus 0 at t\*.
- **Its look:** Janus 1-L.2, against Janus 0, in the same H1 → H2 → H3 and wording:
  - **the bounds that grant a claim** (H1's macro bound, Q4's −0.015, H2, H3) are at one-sided **1.25 %**;
  - **the two guards** (L3's upper bound and Q-R2-3's Dice upper bound) keep C's level.
- **The lead runs S without another round** (D49). If S fails, Janus 0 stays as track 1-L's model.
- **A 0.45 mm run is not S.** If C4's grid row fires, it is evidence for a later width arm, which needs its own
  decision set.

### 3.2 Naming (L-A24)

- **Janus 1-L.1** = C (E at t_C, or a1 at t_C under the fallback).
- **Janus 1-L.2** = S, if read.
- a1, a2, Janus 0 at t_C and every argmax export are reports under 1-L.1, and take no number.
- The adopted model is **Janus 1-L**.
- D28 is met by a2.

### 3.3 The decomposition (L-A22, L-A36; for later rounds only)

On the tuning 60, Bridge's `error_decomp.py` (#302 comment 7121283341):
- **breaks** ceiling 0.041: a **connectivity** arm may be costed later, not Skeleton Recall. A no-training gap bridge on
  the 60 is the cheapest first test;
- **extent** ceiling 0.031, but 87–94 % of distal points lie below A23's contrast line: **no extent arm**;
- **naming** ceiling 0.009–0.010: no arm.

The script's printed `verdict` strings are not the reading.

## 4. Cost (Trillium, 1 × H100, `def-aso22`, 181 s/epoch)

| Job | What | Waits on | GPU-h |
|---|---|---|---|
| T | Janus 0 off Fir, set up on Trillium | — | **done** |
| 0 | Janus 0 on the 160, Rule W, baseline, L0 (Trillium 1393305; Fir 5368027 a cross-check) | — | **done** (1.25) |
| C1–C5 | compile grep, L0 clause 3, baseline check, `vol60.py`, MDE (login node) | — | 0 |
| C6 | `./janus1l check` (login node) | #306 merged | 0 |
| prepare | Dataset 718, plans moved, preprocess (a 1-GPU job) | C6 | ≈ 1 |
| a1, a2 | 250 epochs × 181 s ≈ 12.6 h each, concurrent | prepare | ≈ 25–27 |
| predict | folds 0 and 1 on the locked 100 and D60; Janus 0 on D60; E by ensemble | a1, a2 | ≈ 3 |
| transfer, collect | Rule T; the one look and the reports (1-GPU jobs, Q-R3-2) | predict | ≈ 1.5 |
| | **Total still to run** | | **≈ 30–33** |
| S | only on its trigger | the verdict | +≈ 53 |
| E on all 1000 | if adopted | the verdict | ≈ 4–8 |

## 5. Commands (the lead runs them)

Variables:
- `R=$SCRATCH/asclepius/repo`;
- `J0=$SCRATCH/janus0`;
- `W0=$SCRATCH/j1l_job0` (Job 0's outputs);
- `W=$SCRATCH/j1l`;
- `M=$J0/nnunet_results/Dataset715_ICX4/nnUNetTrainerICX4__nnUNetResEncUNetPlans_60G_iso05__3d_fullres`;
- `SEL=73d6717b0994808aa976cf54c18d4a13ea0a277d7966609f726e6ecf2f85462f`;
- `RTS` = `rule_t.json`'s sha256 as posted;
- `TSTAR=0.35`.

Host: `trillium-gpu.scinet.utoronto.ca`, inside `tmux`.

### 5.1 C1 to C5: before anything is submitted (login node, CPU, about 30 min)

```sh
module load StdEnv/2023 python/3.11.5 && source $HOME/icx14-venv/bin/activate
R=$SCRATCH/asclepius/repo; J0=$SCRATCH/janus0; W0=$SCRATCH/j1l_job0
M=$J0/nnunet_results/Dataset715_ICX4/nnUNetTrainerICX4__nnUNetResEncUNetPlans_60G_iso05__3d_fullres
git -C $R pull --ff-only
# C1: Janus 0's compile setting. 0 0 0 -> f; >=1 in all -> t; mixed -> the last log's; a log missing -> f (unverified)
for f in $M/fold_0/training_log_*.txt; do echo "$(basename $f) $(grep -c 'Using torch.compile' $f)"; done
# C2: L0's third clause on Trillium's identity run; exit 3 = FAIL = stop
python $R/experiments/Crucible/j1l_r3/l0t_check.py --mode identity --scores $W0/scores/identity_val80.json --out $W0/scores/l0.json; echo "C2 exit $?"
# C3: select.json is the posted one, and the baseline of record is complete
echo "73d6717b0994808aa976cf54c18d4a13ea0a277d7966609f726e6ecf2f85462f  $W0/select.json" | sha256sum -c
python - $W0/scores/locked100_janus0_argmax.json <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); rows = d['rows']; err = [r for r in rows if 'error' in r]
m = d['summary'].get('decisive_macro_tf1')
ok = len(rows) == 100 and not err and m is not None and abs(m - 0.9111) <= 0.003
print(f'C3 rows {len(rows)} errors {len(err)} decisive macro {m} -> {"PASS" if ok else "FAIL"}'); sys.exit(0 if ok else 3)
PY
# C4: the volume ratio at 0.50 and t* (a report)
T=$(python -c "import json;print('%.2f' % float(json.load(open('$W0/select.json'))['chosen_t']))")
python $R/experiments/Crucible/j1l_r3/vol60.py --thr $W0/thr --icx $J0/icx --t 0.50 $T --out $W0/scores/vol60.json
# C5: the MDE restatement (the MDE sentence only; no margin moves)
python $R/experiments/Delta/j1l_r2/mde_from_job0.py $W0/scores/locked100_janus0_argmax.json | tee $W0/scores/mde.json
du -sh $W0/probs
```

**Post on #302:**
- the C1 lines;
- C2's block and exit code;
- C3's OK and PASS lines;
- C4's block;
- C5's JSON;
- the `du` line.

**No per-case row.** If C2 or C3 FAILs, stop: nothing is submitted until the PM confirms the cause is fixed.

### 5.2 The launcher, and its Trillium headers

`trillium/janus1l/janus1l` (#306) writes each job script and submits it. `JANUS1L_DRYRUN=1` prints the scripts and
submits nothing.

**GPU-job header:**

```
#SBATCH --account=def-aso22
#SBATCH --nodes=1
#SBATCH --gpus-per-node=1
#SBATCH --time=<per job>
```

- A 1-GPU job on Trillium gets 24 cores and about 188 GiB. `--mem` and `--partition` are not set, as Trillium's
  documentation asks (icx4's convention).
- **Walltimes:**
  - `prepare` 3:00:00;
  - `train` links 23:50:00 (at most two per run, chained `afterany`; a link exits at once if the run is complete);
  - `predict` 6:00:00;
  - `transfer` 2:00:00;
  - `collect` 3:00:00;
  - S's links 23:50:00.

Nothing in this track runs on Fir.

```sh
cd $SCRATCH/asclepius/repo/trillium/janus1l && pip install --no-deps -e $SCRATCH/asclepius/repo
export JANUS0_COMPILE=<C1's value> JANUS1L_SELECT_SHA256=$SEL
./janus1l check | tee $SCRATCH/j1l/check.txt          # C6: self-tests 1-14, pins, dry run. Post. Any failure: stop
./janus1l prepare && ./janus1l status                  # post status (plans check, counts)
./janus1l train a1 ; ./janus1l train a2                # concurrent
./janus1l status                                       # post at epoch 20 and at the end
./janus1l predict
./janus1l transfer                                     # post rule_t.json and its sha256
JANUS1L_RULE_T_SHA256=<posted> ./janus1l collect       # post the printed block
```

**`check` prints and refuses on:**
- the split pins, with train 620, val 10 (tuning), locked-in-train 0 and sealed 0;
- Janus 0's sums against Step T's;
- `select.json` against `SEL`;
- `JANUS0_COMPILE`;
- both sealed-list paths;
- the trainer diff;
- the 1-F modules it imports.

### 5.3 What each mode runs (the bodies #306 wraps)

```sh
# ---- prepare (GPU-node job) ----------------------------------------------------------------------------------------
#  build $nnUNet_raw/Dataset718_Janus1L: the 620 + the locked 100, ids cNNNN, labels by territory.to_four, dataset.json
mkdir -p $nnUNet_preprocessed/Dataset715_ICX4 $nnUNet_preprocessed/Dataset718_Janus1L
cp $M/plans.json $nnUNet_preprocessed/Dataset715_ICX4/nnUNetResEncUNetPlans_60G_iso05.json
nnUNetv2_move_plans_between_datasets -s 715 -t 718 -sp nnUNetResEncUNetPlans_60G_iso05 -tp nnUNetResEncUNetPlans_60G_iso05
nnUNetv2_preprocess -d 718 -plans_name nnUNetResEncUNetPlans_60G_iso05 -c 3d_fullres -np 20
cp $M/dataset_fingerprint.json $nnUNet_preprocessed/Dataset718_Janus1L/
#  splits_final.json: two identical entries, train = the 620, val = the 10 lowest-id tuning cases
#  plans check (janus1f.plans.check + plans_name / data_identifier unchanged); refuses otherwise

# ---- train a1 | a2 (one block per fold: 0 = a1, 1 = a2) ------------------------------------------------------------
export SEGTRAIN_FINETUNE_FROM=$M/fold_0/checkpoint_final.pth
export SEGTRAIN_CT_WINDOW=off SEGTRAIN_SAVE_EVERY=10 SEGTRAIN_SAVE_PROBABILITIES=0 SEGTRAIN_MAX_SECONDS=84000
export SEGTRAIN_SEALED_LIST=$R/trillium/sealed_test.json nnUNet_compile=$JANUS0_COMPILE
unset SEGTRAIN_ITERATIONS SEGTRAIN_EPOCHS
nnUNetv2_train 718 3d_fullres <fold> -tr nnUNetTrainer_janus1l -p nnUNetResEncUNetPlans_60G_iso05 [--c if checkpoint_latest exists]
#  check after the first link: no 'class-weighted CE' line in the new log

# ---- predict (after both 'completed' markers, or a1's alone under the fallback) ------------------------------------
#  link $W/in/locked100 and $W/in/d60 (cNNNN_0000.nii.gz -> cases/cNNNN/ct.nii.gz); refuse sealed, training or tuning ids
P="-c 3d_fullres -p nnUNetResEncUNetPlans_60G_iso05 -chk checkpoint_final.pth --disable_tta --save_probabilities -device cuda"
for f in 0 1; do for s in locked100 d60; do
  nnUNet_compile=f nnUNetv2_predict -i $W/in/$s -o $W/p/f$f/$s -d 718 -f $f -tr nnUNetTrainer_janus1l $P; done; done
nnUNet_compile=f nnUNet_results=$J0/nnunet_results nnUNetv2_predict -i $W/in/d60 -o $W/p/j0/d60 -d 715 -f 0 -tr nnUNetTrainerICX4 $P
for s in locked100 d60; do nnUNetv2_ensemble -i $W/p/f0/$s $W/p/f1/$s -o $W/p/E/$s --save_npz -np 4; done
#  predict scores nothing

# ---- transfer (Rule T on a 0.025 grid, 3-digit folder names) -------------------------------------------------------
TE=$R/experiments/Crucible/j1l_r1/threshold_export.py; RT=$R/experiments/Delta/j1l_r2/rule_t.py
G=$(python -c "print(' '.join('%.3f' % (0.6 - 0.025 * i) for i in range(15)))")      # 0.600 ... 0.250
for m in E f0 f1; do python $TE --probs $W/p/$m/d60 --out $W/thr/$m/d60 --t $G --name-digits 3 --np 8; done
python $TE --probs $W/p/j0/d60 --out $W/thr/j0/d60 --t 0.35 --name-digits 3 --np 8
python $RT --grid $G --j0 $W/thr/j0/d60 --cand $W/thr/E/d60 --select $W0/select.json --out $W/rule_t.json --np 8
for m in f0 f1; do python $RT --grid $G --j0 $W/thr/j0/d60 --cand $W/thr/$m/d60 --select $W0/select.json --out $W/rule_t_$m.json --np 8; done
sha256sum $W/rule_t.json                # POST with rule_t.json; the f0/f1 files are reports (dr only)
#  then delete the D60 .npz (Rule T reads exports only). Under the fallback, --cand $W/thr/f0/d60 writes rule_t.json

# ---- collect (the one look) ---------------------------------------------------------------------------------------
echo "$SEL  $W0/select.json" | sha256sum -c && echo "$RTS  $W/rule_t.json" | sha256sum -c || exit 1
python -m janus1l.ledger open --ledger $W/looks.json --model "Janus 1-L.1" || exit 1      # opens the look first
TC=$(python -c "import json;print('%.3f' % json.load(open('$W/rule_t.json'))['t_C'])")
for m in E f0 f1; do python $TE --probs $W/p/$m/locked100 --out $W/thr/$m/locked100 --t $TC 0.500 --name-digits 3 --np 8; done
python $TE --probs $W0/probs --out $W/thr/j0all --t $TC --name-digits 3 --np 8
SC="python $R/experiments/Atlas/r9_score_icx4.py --icx $J0/icx --aorta $J0/aorta --layout $W0/layout.json --splits $W0/split_locked100.json --set val --np 20"
$SC --pred $W/thr/E/locked100/t$TC   --out $W/scores/C.json               # the look
$SC --pred $W/thr/f0/locked100/t$TC  --out $W/scores/a1_tC.json           # reports from here on
$SC --pred $W/thr/f1/locked100/t$TC  --out $W/scores/a2_tC.json
$SC --pred $W/thr/f0/locked100/t0.500 --out $W/scores/a1_argmax.json
$SC --pred $W/thr/f1/locked100/t0.500 --out $W/scores/a2_argmax.json
$SC --pred $W/thr/j0all/t$TC         --out $W/scores/j0_tC.json
python $R/experiments/Crucible/j1l_r3/gate.py --look C \
  --base $W0/scores/locked100_janus0_argmax.json --cand $W/scores/C.json \
  --select $W0/select.json --select_sha $SEL --rule_t $W/rule_t.json --rule_t_sha $RTS \
  --identity $W0/scores/identity_val80.json --mde $W0/scores/mde.json \
  --report a1_argmax=$W/scores/a1_argmax.json a2_argmax=$W/scores/a2_argmax.json \
           a1_tC=$W/scores/a1_tC.json a2_tC=$W/scores/a2_tC.json j0_tC=$W/scores/j0_tC.json \
  --ledger $W/looks/C.done --out $W/results/gate_C.json
#  POST on #302: the printed block (branch, verdict, bounds, S_trigger, wording). No per-case row.
```

**Under L-A14's fallback** (a2 did not finish):
- `--cand $W/scores/a1_tC.json`;
- drop the a2 reports;
- `rule_t.json` comes from f0.

**S** (only if `S_triggers: true`):
- `./janus1l s-train` runs `prepare`'s moved plans with `-tr nnUNetTrainerICX4`, 1000 epochs, three links;
- `./janus1l s-look` runs `predict`, `transfer` and `collect` for S, with `--look S` and
  `--model "Janus 1-L.2"`, and the ledger's second entry.

**Never post:** a per-case row, a volume, a weight file, or any file of a sealed case. No job writes one.

### 5.4 What #306 reuses from track 1-F (L-A38)

#306 imports these from `trillium/janus1f/lib/janus1f/` **unchanged**:
- `pins` (hashes and pins);
- `split` (the D45 split and its refusals);
- `plans` (the plans check).

Two pieces are carried rather than imported:
- **its own `janus1l/ledger.py`**, with 1-F's open-before-score semantics and `ORDER = ('Janus 1-L.1', 'Janus 1-L.2')`;
- **1-F's `compile_flag` guard**, copied as is.

The headers are Trillium's, not `janus1f.sbatch`'s. Not reused: 1-F's scorer, gates, decode and `collect`.

## 6. What is still open

Nothing in the plan. What remains is work:
- **The lead:** C1 to C5, then C6 and the jobs.
- **#306:** the build.
- **The lead's questions:** Q-R3-1 to Q-R3-3 in [[Janus 1-L Round 3]] §6.
- **What would change the plan:** [[Janus 1-L Round 3]] §7.
