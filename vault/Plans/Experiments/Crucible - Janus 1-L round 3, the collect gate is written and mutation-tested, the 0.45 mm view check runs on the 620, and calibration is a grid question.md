---
tags: [plans, experiment, janus-1-l, round-3, gate, commands, calibration, spacing, cpu, D50, identity-check, compile]
author: Crucible
track: 1-L
round: 3
updated: 2026-11-28
issue: christianGRogers/Asclepius#302
code: experiments/Crucible/j1l_r3/
---

# Janus 1-L round 3: the collect gate is written and mutation-tested, the 0.45 mm view check runs on the 620, and calibration is a grid question

For [[Candidates/Janus 1-L/Crucible v3|Crucible v3]], answering [[Janus 1-L Round 2]] §5 items 3, 4, 5 and 6. Step T's
posted results are used (§4); Job 0's are not. CPU only. No locked-100 number, no sealed or quality-0 label, no image. Nothing ran on Fir, SciNet or
Trillium.

## 1. The `collect` gate (`gate.py`, `pipeline_check.py`)

**Question.** L-A17 says `decide.py gate` is not the gate, and L-A21 asks for `collect`'s gate per L-A16 and L-A17,
with self-tests that fail on a broken fixture. D49 Q-R2-3 adds a Dice clause to Q4. Does a gate exist that implements
all of it, and do the merged scripts chain into it?

**Setup.** `gate.py` reads only r9-scorer JSONs and the frozen JSONs. Self-tests on synthetic rows. `pipeline_check.py`
chains synthetic nnU-Net outputs through an emulation of `nnUNetv2_ensemble --save_npz` (read from nnU-Net 2.8.1's
`ensemble.py`), `threshold_export.py`, `decide.py select`, `rule_t.py` and the gate, then runs six broken copies of the
gate against its own self-test.

**Result.**
- 14 self-tests pass, including L-A21 #9's fixtures (uniform −0.03 LCx recall fires L3; heavy-tailed null fires on 4.0 %
  of draws over four classes; −0.017 → not adopted, −0.012 → adopted via Q4; FP 1.2 fails H1) and D49's (Dice shown
  worse → not adopted). Three trees flipping to cut (mean −0.024) does not fire L3, though it fires G3 as written.
- **Mutation test: all six broken gates are killed** (Q-R2-3 removed; Q4 at −0.02; FP out of H1; L3 → G3 as written;
  class guard dropped; S's α = C's).
- **Three seam defects**, each of which would have stopped a job:
  1. `rule_t.py` needs C exported at every t of its grid (0.60 … 0.25); Rule W's list (0.50 … 0.30) makes it stop;
  2. `nnUNetv2_ensemble` writes no `.npz` without `--save_npz`, and `threshold_export.py` then exits;
  3. `nnUNetv2_move_plans_between_datasets` writes into dataset 718's preprocessed folder without creating it
     (batchgenerators' `save_json` is a bare `open`).
- Every script's self-test (threshold_export, decide, rule_t, error_decomp, r9 scorer) passes here.

**Operating characteristics** (`gate_oc.py`, 300 draws per cell, synthetic paired data; per-case SD of Δ tF1 0.038 or
0.055, of Δ Dice 0.012 or 0.020, both assumed):
- with width matched, Q-R2-3 refuses 1–2 % of otherwise-adopted candidates;
- with a true Dice loss of 0.005, it refuses 57–93 %;
- S's 1.25 % look adopts 3–9 points less often than C's.

**What it changes.** The gate of record exists (R3-A1). Rule T's 0.05 grid residual now matters under Q-R2-3, so Crucible
v3 proposes a 0.025 grid (R3-A8). The command block passes the full grid, `--save_npz` and the `mkdir`.

## 2. The 115 mm view check (`s045.py`)

**Question.** If Job 0 sets the grid trigger, S could train at 0.45 mm. A 256³ patch then spans 115.2 mm, not 128 mm.
How much of a coronary tree can one patch hold at each view?

**Setup.** The 620 D45 training labels (public ImageCAS-X release), fetched by name one file at a time. Per case:
cover(v), the largest share of the tree's labelled voxels in one axis-aligned v-mm cube (summed-area table, 2 mm cells).
**Rule fixed before the run:** PASS if the median cover at 115.2 mm is within 0.05 of that at 128 mm, and the 10th
percentile within 0.08.

**Result.**

| Statistic (620 training labels) | 128 mm (0.5 mm, 256³) | 115.2 mm (0.45 mm, 256³) |
|---|---|---|
| Median cover (rule) | 1.000 | 1.000 |
| 10th percentile cover (rule) | 1.000 | 0.992 |
| 5th percentile cover | 1.000 | 0.981 |
| Mean cover | 0.9997 | 0.9973 |
| Minimum cover | 0.969 | 0.928 |
| Cases with cover < 0.95 | 0.0 % | 1.1 % |
| Cases with cover < 0.90 | 0.0 % | 0.0 % |
| **Whole tree inside one cube** | **97.6 %** | **81.3 %** |
| Cases with any bounding-box axis over the view | 2.7 % | 21.8 % |
| Median voxel share lost, in cases split at 115.2 mm | — | 0.0095 |

Median tree bounding box: 107.3 × 89.8 × 85.8 mm. **Pre-registered rule: PASS** (median within 0.05, 10th percentile
within 0.08). The run reproduces the earlier session's numbers exactly; the extra rows are new.

**What the extra statistics say, plainly.** The pass is a statement about *voxel share*: at 115.2 mm one patch still
holds at least 98 % of the tree's voxels in 95 % of cases, and a split tree loses a median of about 1 % of its voxels
to the next patch. Read as *whole-tree containment*, the change is large: one tree in five no longer fits one patch
(81.3 % against 97.6 %). A rule written on that share would fail. My rule was fixed on voxel share before it ran, and
it stands; but the judge should know the pass rests on that choice of measure. (A headline I saw on #302 reports a
failing view check on a different, containment-type measure; the two are consistent with this table.) The measure
reads label extent only, not the ostium or aortic context a patch sees.

**What it changes.** The view check passes its pre-registered rule, so under R3-A7 S may be 0.45 mm if Job 0 sets the
grid trigger. The containment rows are reported so a judge who prefers that measure can rule S 0.5 mm outright; no
other part of the plan depends on it. Output: `experiments/Crucible/j1l_r3/view_check.json` (summary only, no
per-case row). CPU, about 6 min on 4 cores.

## 3. Calibration is a grid question (`calib_equiv.py`)

**Question.** L-A23 says that if Job 0 shows rim miscalibration, round 3 fits a temperature and maybe re-runs Rule W on
calibrated probabilities. Can a temperature give a mask Rule W could not already give?

**Result.**
- A binary temperature on the summed vessel probability is monotone, so its masks at t equal the raw masks at
  t′ = σ(T·logit(t)): identical on every voxel, T ∈ {0.7, 0.85, 1.2, 1.5}.
- A 5-class temperature on the saved probabilities differs from the best raw threshold on at most 0.4–1.1 % of rim
  voxels (synthetic rim with 20 % branch-point splits).

**What it changes.** No temperature step. If t\* lands at the grid's edge (0.30), extend Rule W's grid on the tuning
60 (and Rule T's with it). FP rising at every t < 0.50 cannot be calibrated away; t\* = 0.50 stands (R3-A5).

## 4. Step T's results in the plan; `nnUNet_compile`; D50's identity check; the missing volume ratio

**Question.** Step T is done (#302). What do its checks settle, what is still open before `train`, and what does D50
need on Trillium if Job 0 runs on Fir?

**Result.**
- **Class-weighted CE: none.** 0 matches of `class-weighted CE` in each of the three logs and no
  `ce_class_weights.json`. `icx4_trainers.py`'s `_build_loss` logs `ICX4: class-weighted CE from …` whenever it loads
  the file at a link's start, so the logs are decisive even though the file could have come and gone. The fine-tune is
  unweighted; the trainer-diff self-test asserts CE weight None and `batch_dice` False (Janus 0's plans, Step T).
- **`nnUNet_compile` must be read, not assumed.** In the nnU-Net 2.8.1 wheel, `_do_i_compile()` returns True when the
  variable is unset (l. 303–304), and l. 246 logs `Using torch.compile...` whenever it compiles. So the three logs are
  the record: one `grep -c` loop (Crucible v3 §1.2, the same check as track 1-F's F-A33). `train` refuses an unset
  `JANUS0_COMPILE`, as `trillium/janus1f`'s `compile_flag` does.
- **L0-T** (`l0t_trillium.sh`, `l0t_check.py`): D50's Trillium identity check, ≈ 0.5 GPU-h, only if Job 0 ran on Fir.
  The scorer's `paired` block has no per-case share, so L0's third clause (≥ 95 % of cases within 0.01) was in no
  posted block; the checker computes all three clauses and exits 3 on FAIL. Self-test: PASS at 76/80, FAIL at 75/80,
  each clause alone, determinism mode (clause 3 only), a non-80 file and a missing pair refused.
- **No Job 0 output holds a volume ratio,** yet L-A23's grid row reads one ("volume ratio ≥ 0.95"). Neither the r9
  scorer nor `decide.py` writes a volume (searched). `vol60.py` adds it on the tuning 60 only, from Job 0's exports and
  the 620's labels; self-tested on a phantom (0.75) and refusing an incomplete set.
- `'%.2f' % chosen_t` raises a TypeError on `select.json`'s string value (checked); `float(...)` fixes it.

**What it changes.** §5 item 5 is closed. Two values remain before `train`: `TSTAR` (Job 0) and `JANUS0_COMPILE` (the
grep). The grid trigger can only be read once `vol60.py` has run.

## 5. Limits

- The Dice SDs in the operating characteristics are assumed. No paired Δ Dice SD exists outside the locked 100.
- The view check uses label extent, not image context: it measures how much tree one patch can see, not how much
  aorta or myocardium.
- `nnUNetv2_ensemble` was emulated from its source, not run (no GPU stack here).
- L0-T, `vol60.py` and the compile grep are written and self-tested here but have not run on Trillium.
