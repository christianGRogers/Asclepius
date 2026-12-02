---
tags: [plans, judgement, track-1-L, round3, janus1-l, D45, D46, D49, D50, trillium, locked100, ensemble, convergence, swe-spec]
track: 1-L
round: 3
updated: 2026-11-28
issue: christianGRogers/Asclepius#302
---

# Janus 1-L, Round 3 ruling

This is round 3 of track 1-L (D45, #302): the training plan for **Janus 1-L**, run by the lead on **Trillium**. The
five round-3 candidates are in `Candidates/Janus 1-L/`:
- [[Candidates/Janus 1-L/Atlas v3|Atlas v3]] (#357);
- [[Candidates/Janus 1-L/Bridge v3|Bridge v3]] (#359);
- [[Candidates/Janus 1-L/Crucible v3|Crucible v3]] (#396);
- [[Candidates/Janus 1-L/Delta v3|Delta v3]] (#360, the holder);
- [[Candidates/Janus 1-L/Foxtrot v3|Foxtrot v3]] (#361).

Each candidate's Experiments note and its code under `experiments/<advocate>/j1l_r3/` were read with it.

**Binding inputs:**
- D45, D46, **D49** (the lead's yes to Q-R2-1 to Q-R2-4) and **D50** (Job 0 may run once on Fir);
- [[Janus 1-L Round 1]] (L-A1 to L-A12) and [[Janus 1-L Round 2]] (L-A13 to L-A25, its §5 items);
- D51 to D54 concern SegQueue14. D55 and D56 concern track 1-F. None changes the 1-L plan. One consequence of D55 is
  noted in §3.10: 1-F's `collect` may wait up to 14 days for 1-L's verdict.

**Facts in since round 2 (#302):**
- **Step T is done on both clusters** (2026-11-23). The `SHA256SUMS` lines verify on Trillium. Class-weighted CE
  appears 0 times in each of Janus 0's three training logs, and `ce_class_weights.json` is absent. `batch_dice` is
  False. `nnUNet_compile` is still unknown.
- **Job 0 ran on 2026-11-23** (comment 7120109683): Trillium job 1393305 and Fir job 5368027.
  - L0 passed on Trillium.
  - `select.json` is `73d6717b0994808aa976cf54c18d4a13ea0a277d7966609f726e6ecf2f85462f`, with t\* = 0.35.
  - The decomposition is in comment 7121283341.
  - The PM's correction (7246772947) confirms this is the record. Atlas, Bridge, Delta and Foxtrot were briefed
    that Job 0 had not run. Crucible was briefed the same way, but read the posts anyway (§1.5). **This ruling
    reads the posted outputs.** A candidate that planned without them loses nothing, because every candidate's tables
    are applied to the posted numbers here.
- **Still missing from Job 0's record** (all CPU): `vol60.py`'s block, `mde_from_job0.py`'s printout, and the compile
  grep's three counts.

**What the judge ran.** Every number this ruling leans on was re-run or re-derived on CPU in this container (§2).
- `experiments/Judge/j1l_r3/job0_reading.py` re-applies Rule W, Rule T's scope, L-A23 and L-A22 to the posted
  numbers. It opens no case file.
- Atlas's `l3_null.py` was re-run (`l3_null_rerun_1000x1000.json`).
- Every round-3 self-test and the round-3 mutation test were re-run.
- nnU-Net 2.8.1's wheel was read; it was not installed and not run.

## 0. Where the five agree

Nobody needs to argue these again:
- **The plan in force stands**: Delta v2 as amended by L-A1 to L-A25, D49 written through. C = E at t_C. Rule T runs
  on D60. Q4 needs "Dice not shown worse". S runs on its trigger without another round.
- **S is 0.5 mm.** Atlas, Bridge, Delta and Foxtrot say so whatever Job 0 shows. Crucible says so unless the grid
  trigger fires and its own view check passes (§3.2).
- **No calibration step.** A temperature, a Platt map or an isotonic map is a re-gridding of Rule W, exactly or to
  within about 1–2 % of rim voxels. Rule W is not re-run on calibrated probabilities.
- **No class weights.** Step T's logs settle it. The trainer-diff self-test asserts CE weight None and `batch_dice`
  False.
- **Every candidate found the same interface defects in the plan of record:**
  - the post-Job-0 `'%.2f' % chosen_t` line raises a TypeError, because `chosen_t` is a string;
  - `nnUNetv2_predict -f 0 1` averages **logits**, so it is not E (the mean softmax);
  - `nnUNetv2_ensemble` writes no probabilities without `--save_npz`;
  - Rule T needs C exported at all eight thresholds of its grid on D60, and no job wrote them;
  - L0's third clause is in no posted block.
- **The D50 identity check:** if Job 0 ran on Trillium, its own L0 is the identity check. Job 0 did run on Trillium.
- **The decomposition decides nothing for Janus 1-L.1.**
- **Step T's route of record is the tar via the lead's machine.** The master plan's `rsync` line is withdrawn.

## 1. Ruling: Crucible v3 is the plan in force, as amended (L-A26 to L-A39). The plan is converged on conditions

**[[Candidates/Janus 1-L/Crucible v3|Crucible v3]] takes the holder's seat.** Rule T stays Delta's. Crucible v3 wins on
three points:
1. **It is the only candidate that read Job 0's posted outputs, and it read them correctly** (§1.5). In particular:
   - breaks map to a connectivity lever, not Skeleton Recall;
   - the extent arm is barred by L-A22's contrast-line clause;
   - the volume ratio and the MDE printout are missing.

   The PM's reading (7121283341) reverses the first point and misses the second. That reading is the verdict string
   printed by `error_decomp.py` itself, which predates L-A22's correction (§3.6).
2. **It closes `nnUNet_compile` with evidence.** nnU-Net 2.8.1 compiles **when the variable is unset**, so "as Janus
   0's" cannot be assumed to mean `f`. The training logs record what ran. Its grep and outcome table are track 1-F's
   F-A33, and one post serves both tracks.
3. **Its gate is the only one mutation-tested.** Six broken gates are each killed by the self-test. It also fixes the
   two seams the others missed: `move_plans` writes into a folder it does not create, and the locked-100 scorer must
   not run before the hashes and the ledger are checked.

**Its weak points, fixed by amendment:**
- **S's form.** Its rule ("0.45 mm if the grid trigger fires and the view check passes") rests on a voxel-share
  measure. Crucible's own extra statistics show that measure passes while whole-tree containment falls by 16 points.
  The other four have the better argument, and the form is ruled 0.5 mm (L-A28).
- **The ledger is written after scoring** (`gate.py` l. 347). The look is the scorer run, so the ledger must open
  before it (Atlas F8; L-A34).
- **The baseline check:** it relies on Fir's posted baseline line. The baseline of record is Trillium's file, and
  it needs a completeness check (L-A37 C3).

**What the others contribute:**
- **Atlas v3:**
  - **F5:** L3's clause (b) must use the t bound its stated false-alarm rate was measured with. A percentile
    bootstrap roughly doubles the false-alarm rate, with no gain in power. Re-run here (§2);
  - **F8:** the ledger opens before the look;
  - the view check with a naming-context measure;
  - `l0_check.py`.
- **Bridge v3:**
  - `move_plans` rewrites `plans_name`, and also `data_identifier` when `-tp` differs. The plans check holds only
    with `-tp` = `-sp`;
  - nnU-Net's own planner keeps 256³ / batch 2 at 0.45 mm, so the 115.2 mm view is real;
  - **why a temperature cannot see an inward rim**;
  - the disk rule;
  - `SEGTRAIN_MAX_SECONDS` = 84 000.
- **Delta v3:**
  - **the argument that settles S**: S tests the warm start, and a new grid would confound it;
  - Rule T on a 0.025 step, with a phantom miss that the 0.05 step makes and the 0.025 step recovers;
  - the `t{t:.3f}` naming;
  - the proof that calibration is a threshold.
- **Foxtrot v3:**
  - the plan's commands run end to end on 220 phantom cases (24 of 24 steps);
  - Rule T's sub-voxel resolution on continuous geometry (0.031 mm mean wall error, against 0.098 mm frozen);
  - the dr = 0 share report (F5);
  - the separate S argument: two changes in one run cannot be read.

### Binding amendments (track 1-L, Round 3)

L-A1 to L-A25 stay in force except where these change them. They override the candidate text where they conflict.

**L-A26. The plan in force.** Crucible v3 as amended here, on top of L-A1 to L-A25, D46, D49 and D50. Rule T is Delta's
(`experiments/Delta/j1l_r2/rule_t.py`), as L-A33 extends it. [[Master plan - Janus 1-L]] is rewritten as the one
consolidated text (§5 item 7).

**L-A27. Job 0 of record, and what it fixes** (settles §5 item 1 for Job 0).
- **Record:** Trillium job 1393305. **The Fir run (5368027) is a cross-check only:** its tuning-60 rows and chosen t
  match Trillium's. Under D50 it proves only that Fir reproduces itself.
- **D50's "short identity check on Trillium" is met by Trillium's own L0**, with clause 3 computed under L-A37 C2. No
  `l0t_trillium.sh`, `l0_trillium.sh` or J0T is run.
- **The baseline of record** is Trillium's `$SCRATCH/j1l_job0/scores/locked100_janus0_argmax.json`, checked under
  L-A37 C3. Fir's posted 0.9111 is a cross-check, not the baseline.
- **t\* = 0.35**, chosen by the tie rule (Dice 0.8838; the best Dice is 0.8854 at 0.30, within 0.002). It is
  **Dice-bound, not guard-held**: `rule_t.dice_bound` is True and the gap is 0.0016. So Rule T runs (L-A15 scope).
- **L-A23, row by row, on the posted numbers:**

| L-A23 row | Posted | Fires? | Then |
|---|---|---|---|
| L0 fails | macro 0.9094; LM 0.9449, LAD 0.9035, LCx 0.8566, RCA 0.9375; paired mean diff 0.0, fp diff 0 | **No** (clauses 1–2 pass; clause 3 by C2) | — |
| t\* ∈ {0.45, 0.40, 0.35}, Dice-bound | 0.35, Dice-bound | **Yes** | **The plan as written.** `TSTAR=0.35` |
| t\* = 0.50 with Dice peaking at 0.50 | no | No | — |
| t\* held by a guard | gap 0.0016 < 0.002 | No | — |
| t\* = 0.30, or FP rising at every t < 0.50 | FP 0.417, 0.417, 0.417, 0.450, 0.450 | No | No calibration step (L-A29) |
| Dice at t\* > 0.03 below 0.934, volume ratio ≥ 0.95 | 0.934 − 0.8838 = 0.0502; **volume ratio not posted** | First clause yes; second unknown | **Nothing in this track's look changes either way** (L-A28). `vol60.py` is posted as a report (C4) |
| Dice(t\*) − Dice(0.50) < 0.003 | 0.0047 | No | Nothing to state |
| Janus 0's locked-100 per-case SD | MDE printout not posted | — | Fixes the MDE sentence only (C5). No margin moves (L-A7) |
| The decomposition | posted | — | L-A36, for later rounds only |

**L-A28. S is 0.5 mm, whatever `vol60.py` shows** (settles §5 item 3; amends L-A18's "round 3 decides its form" and
L-A23's two "0.45 mm form of S" cells).
- S keeps Janus 0's plans, moved to dataset 718 exactly as for P. It needs no plans step and no view check.
- If the grid row fires (volume ratio ≥ 0.95), the finding is posted as evidence for a later round's width arm. That
  arm needs its own decision set, because the track's two looks are spent (L-A18).
- §3.2 gives the reasons.

**L-A29. Calibration: none** (settles §5 item 4). No L-A23 calibration row fired.
- Rule W is never re-run on calibrated probabilities. `calib60.py` and `calib.py fit` are not run.
- Delta's D3-3 grid-edge rule (one re-run with 0.25 if t\* = 0.30 and Dice is still rising) is recorded for a
  re-use of this plan, and is moot here.

**L-A30. No class weights** (settles §5 item 5).
- The fine-tune and S are unweighted DiceCE.
- The trainer-diff self-test (L-A21 #6) asserts CE weight None and `batch_dice` False.
- `check` refuses a `class-weighted CE` line in the first log of a1 or a2.

**L-A31. `nnUNet_compile` = `JANUS0_COMPILE`, from Janus 0's logs** (amends L-A20's open line and L-A21's "as Janus
0's"; the same rule as 1-F's F-A33).
- **The lead runs the grep** in L-A37 C1. One post on #302 or #303 serves both tracks.

| `grep -c 'Using torch.compile'` over the three logs | `JANUS0_COMPILE` (a1, a2 and S training) |
|---|---|
| 0 in every log (expected) | `f` |
| ≥ 1 in every log | `t` |
| mixed | the last log's value (the link that wrote `checkpoint_final`) |
| a log missing or unreadable | `f`. The verdict states "Janus 0's compile setting: unverified" |

- **`train` refuses to submit** if `JANUS0_COMPILE` is unset or is not `t` or `f`. `check` prints it.
- **Inference keeps `nnUNet_compile=f`** (`predict`, S's predict), as Job 0 and Fir's stored predictions did.
- **Why it matters, and why it cannot stop the plan:**
  - compile changes kernels, so it affects round-off only, not the recipe;
  - `finetune_load` loads a compiled or plain checkpoint either way (it strips `_orig_mod.`);
  - so every answer gives a valid run, and the grep only removes an avoidable difference.

**L-A32. E is `nnUNetv2_ensemble --save_npz` of the two folds' saved probabilities, and nothing else** (corrects
L-A14).
- L-A14's sentence "`nnUNetv2_ensemble` … equals `nnUNetv2_predict -f 0 1`" is **withdrawn**. `predict` sums the
  folds' logits and divides (`predict_from_raw_data.py` l. 524–530). `ensemble` averages the probabilities
  (`ensemble.py` l. 18–31). The two agree only at t = 0.5.
- `predict` runs each fold separately with `--save_probabilities`.
- `nnUNetv2_ensemble` gets `--save_npz` (l. 122), or E has no `.npz` and `threshold_export.py` stops.

**L-A33. Rule T on a 0.025 step** (amends L-A15's grid; Delta D3-4 = Crucible R3-A8).
- **Grid:** t ∈ {0.600, 0.575, …, 0.250}, 15 values. t_C is chosen only from t ≤ 0.50. The tie rule (0.005 mm, then
  t\*, then the larger t) is unchanged.
- **Reason:** under D49 Q-R2-3, a true Δ Dice of −0.005 is refused 57–93 % of the time (`gate_oc.json`). So half a
  0.05 step of residual mismatch is no longer negligible. Delta's phantom misses one scenario at 0.05 (Dice 0.959)
  and recovers it at 0.025 (0.981), re-run here (§2). Foxtrot's evidence that Rule T is within one step of the
  oracle supports this: a finer step tightens exactly that bound.
- **Interface (#306):**
  - `rule_t.py` takes `--grid` (default the 0.025 grid) and reads folders `t{t:.3f}`;
  - `threshold_export.py` takes `--name-digits 3` for these exports only. Job 0's `t{t:.2f}` folders and every
    other caller are unchanged;
  - a self-test checks that the 15 folders exist and that 0.425 is not rounded to `t0.42`.
- **Rule W's grid on the tuning 60 stays 0.05.** It is frozen in `select.json`.
- **Reports:** `transfer` prints the share of shared centreline points with dr = 0 at each t (Foxtrot F5). If dr = 0
  at every t ≤ 0.50, the verdict says "Rule T could not resolve a width difference; t_C = t\* by the tie rule".

**L-A34. The gate of record** (completes L-A16, L-A17, L-A21 #9).
- **Code:** `experiments/Crucible/j1l_r3/gate.py`, imported by `collect`, with these four rules:
  1. **L3's clause (b) uses the t bound:** mean + t₀.₉₇₅,ₙ₋₁ · SD/√n (Atlas F5). It is not L-A5's percentile
     bootstrap. Every other bound stays a 10 000-resample bootstrap. `gate.py` already does this (l. 74–99).
  2. **Pairing (R3-A2):** a class flagged in either row is out of both, and a case provisional in either row decides
     no tF1. The mismatch count is printed.
  3. **α at S's look (R3-A3 = Bridge §6.3):** 1.25 % one-sided applies to the bounds that grant a claim: H1's
     macro bound, Q4's −0.015, H2 and H3. The two guards that deny adoption keep C's level: L3's upper bound and
     Q-R2-3's Dice upper bound. This reads L-A18's "every bound"; it changes no D-number.
  4. **The looks ledger opens before the look** (Atlas F8). `collect` appends the look to `$W/looks.json` before
     any locked-100 export of C is scored. It refuses a second entry for the same model and a third model. It
     reuses `trillium/janus1f/lib/janus1f/ledger.py`'s semantics (L-A38). `gate.py`'s `--ledger` done-marker stays
     as a second guard.
- **Self-tests:** `gate.py --selftest` (14) and `pipeline_check.py` S5 (six mutants killed) are #306's self-test 9.

**L-A35. Seams and interface fixes** (completes L-A21; each would have stopped or mis-scored a job).

| # | Where | Fix | Source |
|---|---|---|---|
| 1 | Every `T=` line | `'%.2f' % float(…['chosen_t'])` | all five |
| 2 | `predict` | each fold separately; `nnUNetv2_ensemble … --save_npz` (L-A32) | all five |
| 3 | `transfer` | C, a1 and a2 exported on D60 at Rule T's whole grid (L-A33). Janus 0 on D60 at t\* only | all five |
| 4 | `collect` | Janus 0 at t_C exported from Job 0's saved probabilities. Job 0 exported only 0.50…0.30 | Atlas F6, Bridge 3 |
| 5 | `prepare` | `mkdir -p $nnUNet_preprocessed/Dataset718_Janus1L` before `move_plans` (it does not create it) | Crucible 3 |
| 6 | `prepare` | `move_plans -sp X -tp X`. The plans check also asserts `plans_name` and every `data_identifier` unchanged | Bridge 5 |
| 7 | `collect` | `sha256sum -c` of `select.json` and `rule_t.json`, then the ledger (L-A34), then the scorer | Crucible, Atlas F8 |
| 8 | `train` | `SEGTRAIN_MAX_SECONDS=84000` (23:50 − 30 min) | Bridge |
| 9 | Disk | keep the locked-100 `.npz` of E, a1 and a2 until `collect` ends; delete each D60 `.npz` once its exports and `voxels.json` are written. Janus 0's Job 0 `.npz` is kept until `collect` ends | Bridge §6.4, Delta |
| 10 | L0 | clause 3 computed by `l0t_check.py --mode identity`, which exits 3 on FAIL | Atlas F4, Crucible, Foxtrot F2 |
| 11 | Step T | the posted tar route replaces the `rsync` line. The purge-safe copy is `$HOME/janus0-keep` on Fir | all five |

**L-A36. The decomposition reading of record** (settles §5 item 6's open sentence; for later rounds only).
- **Breaks:** the macro ceiling is 0.041 at both thresholds (≥ 0.030). **A connectivity arm may be costed in a later
  round. It is not Skeleton Recall** (L-A22: Skeleton Recall recovers branches without connecting them). Its kind is
  set by which part of `breaks` dominates: `gap` and `break` (a cut along a traced vessel), `root` (a tree cut off
  from its parent) or `fragment`. The JSON's `recall_points_share` and `per_tree_mean` give the split; the post did
  not. Because the ceiling is above 0.030, a no-training test is not required. **But the cheapest first test is a
  post-processing bridge of gaps on the tuning 60**, on CPU, and the later round should cost that before a training
  arm.
- **Extent:** the ceiling is 0.031, but **no extent arm.** 90.2 % (LAD), 86.7 % (LCx) and 93.6 % (RCA) of `distal`
  points lie below A23's contrast line, and L-A22 bars an extent arm "whatever its ceiling" when more than half do.
  Those distal misses sit where the image barely shows the vessel, so an arm that chases them learns the reference's
  extent, not the image.
- **Naming:** the ceiling is 0.009–0.010 (< 0.015). No naming arm.
- **Width:** the threshold, already in the plan.
- **The t\* check:** the naming ceiling moved 0.0100 → 0.0092. The threshold did not trade naming for width.
- **`error_decomp.py`'s printed `verdict` strings are not the reading.** They are Bridge v2's pre-registration, which
  L-A22 corrected. #306 does not reuse them. A later round reads the `summary` numbers through L-A22.

**L-A37. Convergence, and the conditions before `train`** (settles §5 items 1, 2 and 6).

**The plan is ruled converged.** §5 item 1 is met for Step T and for Job 0's decision outputs: L0, `select.json`
and the decomposition. Item 2 is met by D49. Items 3 to 7 are settled by L-A26 to L-A36 and the consolidated master
plan.

What remains of Job 0's record **does not block convergence**. Each item fixes a value, or reports one, and each
has a stop rule that a command checks:

| # | Check (the lead; CPU on the login node unless stated) | Fixes | Stop rule |
|---|---|---|---|
| **C1** | The compile grep over Janus 0's three logs | `JANUS0_COMPILE` (L-A31) | `train` refuses an unset or malformed value. The table decides, so no answer stops the plan |
| **C2** | `l0t_check.py --mode identity` on Trillium's `identity_val80.json` | L0's third clause | Exit 3, FAIL: **stop** (L-A8). #306's `train` and `predict` are not run |
| **C3** | Trillium's `locked100_janus0_argmax.json`: 100 rows, 0 errors, decisive macro within 0.003 of Fir's posted 0.9111; and `select.json`'s sha256 equals `73d6717b…462f` | the baseline of record and `TSTAR` | Any miss: **stop**. The PM diagnoses before `prepare` |
| **C4** | `vol60.py` at 0.50 and 0.35 | the volume ratio. **A report**: it no longer sets S's form (L-A28) | The script refuses an incomplete set. It is re-run until it prints; no value stops anything |
| **C5** | `mde_from_job0.py` | the stated MDE and the "under-powered" flag (tF1 MDE of E > 0.025) | No value stops the plan or moves a margin (L-A7). The script must print, or `collect` cannot write its wording |
| **C6** | #306's `check` on Trillium | the self-tests, pins and dry run | Any failure: **stop**. Nothing is submitted |

- C1 to C5 are posted on #302 before `prepare` is submitted. C6 runs once #306 is merged.
- **If C2 or C3 stops,** the ruling stands, but nothing trains until the cause is posted and the PM confirms it is
  fixed. If it cannot be fixed, the next round re-opens the baseline (§7).
- **The 0.0165 in comment 7121283341 is not the MDE printout of record.** It is in none of Job 0's outputs, and C5
  replaces it.

**L-A38. The `role:swe` launcher: #306, `trillium/janus1l`** (settles §5 item 6; replaces L-A21's "built only after
the round that rules the plan converged"). It is built now. §4 gives the lead's commands.
- **Modes:** `check`, `prepare`, `train a1|a2`, `predict`, `transfer`, `collect`, `status`, and `s-train`/`s-look`
  (refused unless `collect`'s `S_triggers` is true). `JANUS1L_DRYRUN=1` prints every job script and submits nothing.
- **The mode bodies are [[Master plan - Janus 1-L]] §5**, which is Crucible v3 §6.3 with L-A31 to L-A35 applied.
- **Reused from track 1-F's `trillium/janus1f/lib/janus1f/` (#393), by import. No file there changes**, because 1-F's
  launcher is in use and its `check` prints its own state:

| 1-F module | 1-L use |
|---|---|
| `pins.py` | `sha256_file`, `ids_sha256`, `check_file`, `load_json`; `PLANS_SHA256`, `FINGERPRINT_SHA256`, `SPLIT_SHA256`, `TRAIN620_SHA256`, `LOCKED100_SHA256` (Step T's and D45's pins are shared) |
| `split.py` | `load()` of `configs/janus1/split-2026-11.json` with its pins, and the sealed and locked refusals. 1-L writes its own `splits_final.json` (val = the 10 lowest-id tuning cases, L-A21) |
| `plans.py` | `check()` (the moved plans equal Janus 0's once `dataset_name` and `image_reader_writer` are removed; `batch_dice` False; the fingerprint byte-identical), plus L-A35 #6's assertion on `plans_name` and `data_identifier` |
| `ledger.py` | the open-before-score semantics. 1-L carries `janus1l/ledger.py` with `ORDER = ('Janus 1-L.1', 'Janus 1-L.2')` and no T_L readings. 1-F's `ORDER` is hard-coded |
| the `compile_flag` shell guard in `trillium/janus1f/janus1f` | copied as is: the same variable, `JANUS0_COMPILE`, and the same refusals |
| `sbatch.py` | the pattern only. 1-L's headers are Trillium's (§4) |

- **Not reused:** 1-F's scorer, gates, decode and `collect`. 1-L scores with icx4's `tf1_score` through
  `r9_score_icx4.py`, at A1c `24441cf8…5254`, and decides with L-A34's gate.
- **Self-tests** (L-A21's 1–9, plus):
  - 10: `JANUS0_COMPILE` refusal;
  - 11: L-A33's 15 folders;
  - 12: the ledger opens before the scorer;
  - 13: `-tp` = `-sp`, with `plans_name` unchanged;
  - 14: `collect` refuses a look whose `select.json` is not `73d6717b…462f`.

  Each must first fail on a broken fixture.
- **What #306 must not do:** score anything in `predict`; read any locked-100 number before `collect`; train on
  any case outside the 620; or read `checkpoint_best`.

**L-A39. Cost** (Trillium, 1 × H100, `def-aso22`, 181 s/epoch; amends L-A25).

| Job | GPU-h |
|---|---|
| Job 0 | 1.25 (done; Fir's 1.1 GPU-h cross-check was D50's one-off) |
| prepare | ≈ 1 (a GPU-node job, §4) |
| a1 + a2 (concurrent, one 23:50 link each expected; two allowed) | ≈ 25–27 |
| predict | ≈ 3 |
| transfer, collect | ≈ 1.5 if run as 1-GPU jobs (§4, Q-R3-2); 0 on the CPU subcluster |
| **Total still to run** | **≈ 30–33** |
| S, only on its trigger (D49 Q-R2-4) | +≈ 53 (0.5 mm) |
| E on all 1000, if adopted | ≈ 4–8 |

## 2. Scorecards

Scores are out of 5: (a) reasoning, (b) evidence, including spot-checked citations, (c) fit to D45/D46/D49/D50 and
Trillium, (d) risk and cost.

| Candidate | (a) Reasoning | (b) Evidence | (c) Fit | (d) Risk/cost | Verdict |
|---|---|---|---|---|---|
| **Crucible v3** | 4.5. The only reading of the posted Job 0 that applies L-A22 as written. The compile question is answered from the record, not assumed. Its R3-A3 reading of S's α is right. Its S rule rests on a measure its own extra rows undercut, and it says so | 5. `gate.py` selftest (14) and the mutation test (6 of 6 killed) re-run here. The seams re-read in the wheel: `move_plans` writes with `save_json` into a folder it does not create; `ensemble` writes `.npz` only with `--save_npz`; `_do_i_compile` returns True when unset (l. 303–304); the log line is at l. 246. `vol60.py`, `l0t_check.py` selftests pass | 4.5. Baseline on Fir's posted line; ledger after scoring | 5. 0 extra GPU-h (L0-T not needed) | **Track 1-L plan** (new holder), as amended |
| **Delta v3** | 4.5. The clearest argument that S must stay 0.5 mm: it is the warm-start test, and a grid change confounds it. Calibration shown to be a threshold, five ways. Accepting `nnUNet_compile` as "unverified" when the record is one grep away is the weak point | 5. `grid045_finegrid.py` re-run here: softer scenario, Rule T at 0.025 = oracle 0.425, Dice 0.959 → 0.981. `gate.py` selftest passes. F1–F4 confirmed. No view check of its own, and it says so | 4.5. D50 baseline rule sound, moot (Job 0 on Trillium) | 5. `l0_trillium.sh` moot | Lost the holder's seat. S's argument (L-A28), the 0.025 Rule T step (L-A33), the calibration proof (L-A29) adopted; compile = `f` unverified not adopted |
| **Atlas v3** | 4.5. Finds the round's one statistical defect: L3's rate was stated for a t bound and would be run with a bootstrap. The F8 ordering point is right. Its class-weight table is sound and moot | 5. **`l3_null.py` re-run here (1000 × 1000):** heavy λ = 0: t 0.043 against bootstrap 0.089; λ = 1: 0.075 / 0.119; λ = 3: 0.071 / 0.122; Gaussian λ = 1: 0.183 / 0.194; power equal (1.000 / 1.000, 0.988 / 0.989, 0.938 / 0.939). The committed 2000-rep file says the same. `gate.py`, `vol60.py`, `l0_check.py` selftests pass. F2 confirmed in the wheel | 4.5. F0-in-Job-0 is moot | 4.5 | Lost. F5 (L-A34 #1), F8 (L-A34 #4), F4/F6 (L-A35) adopted; its view check is corroboration (§3.2) |
| **Bridge v3** | 4.5. A temperature cannot see an inward rim, cleanly shown. `-tp` = `-sp` is a real seam. V1/V2 are a sound rule fixed before the run | 4.5. `move_plans` l. 32–57 re-read: `plans_name` set to the target identifier, `data_identifier` rewritten only when the identifiers differ. `gate.py` selftest passes. The view check was not re-run here (§3.2) | 4.5 | 4.5. The disk rule saves a failure mode | Lost. `-tp` = `-sp` (L-A35 #6), the disk rule (#9), 84 000 s (#8) adopted; its Platt reading is recorded (L-A29) |
| **Foxtrot v3** | 4. The S argument is right and independent. Making a Trillium baseline compulsory was sound under D50, and is moot now. "`nnUNet_compile=f` asserted" contradicts the logs' authority | 4.5. The 24-step dry run and `rule_t_resolution.json` are the round's best evidence that Rule T works as merged. `l0_check.py` selftest passes. F3 re-read in the wheel | 4. J0T moot; compile rule not adopted | 4.5. +1 GPU-h for J0T, now not needed | Lost. The dr = 0 report (L-A33), L0's exit code (L-A35 #10) and the S argument (L-A28) adopted |

### Spot-checks this round

- **Job 0's reading** (`experiments/Judge/j1l_r3/job0_reading.py` → `job0_reading.json`, from the posted numbers
  only):
  - Rule W on the posted rows chooses **0.35**. All five t qualify, the best Dice is 0.8854 at 0.30, and the tie
    rule takes the larger t within 0.002;
  - `rule_t.dice_bound` returns True;
  - Dice(t\*) − Dice(0.50) = **0.0047**; 0.934 − Dice(t\*) = **0.0502**;
  - FP does not rise at every t < 0.50;
  - L0's clauses 1 and 2 pass;
  - **decomposition at t\***: the class means are breaks **0.0414**, naming 0.0094, extent **0.0314** and other
    0.0074. The posted macro is 0.0409 for breaks, because `summarise` averages per case over the kept classes and
    then over cases (code read). Both are ≥ 0.030;
  - the distal share below A23's line is above 0.5 in LAD, LCx and RCA.
- **`'%.2f' % '0.35'`** raises `TypeError: must be real number, not str` (re-run).
- **nnU-Net 2.8.1's wheel** (downloaded to the scratchpad and read, not installed):
  - `nnUNetTrainer.py` l. 245–247: `if self._do_i_compile(): self.print_to_log_file('Using torch.compile...')`;
  - l. 303–304: unset means compile;
  - `predict_from_raw_data.py` l. 524–530: logits summed, then divided;
  - `ensemble.py` l. 18–31: probabilities averaged; l. 122: `--save_npz`;
  - `move_plans_between_datasets.py`: rewrites `dataset_name`, `image_reader_writer` and `plans_name`; rewrites
    `data_identifier` only when `-tp` ≠ `-sp`; saves into the target folder without creating it.
- **Self-tests re-run, all passing:**
  - the scripts of record: `decide.py`, `threshold_export.py`, `rule_t.py`, `error_decomp.py`;
  - round 3: Crucible's `gate.py`, `vol60.py`, `l0t_check.py` and `pipeline_check.py` (S1–S5, 6 of 6 mutants killed);
  - Atlas's `gate.py`, `vol60.py` and `l0_check.py`;
  - Delta's `gate.py`;
  - Bridge's `gate.py`;
  - Foxtrot's `l0_check.py`.
- **`error_decomp.py`'s `verdict()`** (l. 321–332) prints "a topology arm (e.g. Skeleton Recall)" for breaks, and has
  no contrast-line clause. That is the source of the PM's reading (L-A36).
- **Track 1-F's `trillium/janus1f`** (#393) was read: `ledger.py`, `plans.py`, `pins.py`, `split.py`, `sbatch.py` and
  the `compile_flag` guard. `configs/janus1/split-2026-11.json` exists.
- **Not re-run:** the three 115 mm view checks (Atlas, Bridge, Crucible). They need the 620 labels. **L-A28 does not
  rest on them** (§3.2).
- **Citations:** no new external source this round. Lipton et al. (arXiv:1402.1892, in Delta's calibration note) is
  cited for a standard result (the F1-optimal threshold is F\*/2), which L-A29 does not depend on. Ash & Adams and BCS
  are as checked in round 1. **No citation was found unfindable or misquoted.**
- **Not opened:** no case file of any kind, no locked-100 number of any model except the posted Janus 0 baseline line,
  no sealed or quality-0 label, no pool read, no TotalSegmentator file.

## 3. Rulings on the contested points and on §5's items

### 3.1 Job 0 under L-A22 and L-A23 (the PM's reading against Crucible's)

| Point | PM, 7121283341 | Crucible v3 §1.5 | Ruling |
|---|---|---|---|
| t\* | 0.35 | 0.35, Dice-bound, no extension, no calibration | **0.35** (L-A27) |
| Grid trigger | not read | fires iff the volume ratio ≥ 0.95; open | **Its first clause fires.** The second waits on `vol60.py` (C4). **Neither changes this track's look** (L-A28) |
| Breaks | "a topology arm (e.g. Skeleton Recall)" | a connectivity lever, not Skeleton Recall | **Crucible.** L-A22 names it. L-A36 says what kind |
| Extent | "an extent arm is worth a run" | barred: 87–94 % of distal points are below the line | **Crucible.** The clause is "whatever its ceiling" |
| Naming | no arm | no arm | Agreed |

The PM's reading is not an error of judgement. It copies the verdict string the script prints. L-A36 makes the
`summary` numbers, read through L-A22, the only reading.

### 3.2 S's form: 0.5 mm, not 0.45 mm

**The ruling rests on design, not on the view checks:**
1. **S has one question.** L-A18 triggers S only on the warm-start signature: H1 fails and both members are below
   Janus 0 at argmax. A 0.45 mm S changes the grid as well as the start. If it passed, nobody could say which change
   did it. And it is the track's last look (Delta, Foxtrot).
2. **The grid row is a width finding.** Width already has its lever, the threshold, carried by Rule T. A grid change
   is a recipe arm. Recipe arms go to a later round on another decision set (L-A18, L-A22).
3. **L-A21 forbids a plan step**, and a 0.45 mm form needs one.

**The view checks agree on the direction.** They are corroboration, and were not re-run here:

| Measure (620 training labels) | 128 mm | 115.2 mm | Rule fixed before the run | Result |
|---|---|---|---|---|
| Whole tree in one cube: Atlas | 0.974 | 0.784 | — | — |
| Whole tree in one cube: Bridge V1 | 97.3 % | 78.2 % | fall ≤ 10 pp | **FAIL** |
| Whole tree in one cube: Crucible | 97.6 % | 81.3 % | — (report) | — |
| LAD-centred patch holds the LM: Atlas | 0.985 | 0.938 | ≥ 0.95 | **FAIL** |
| RCA root in view: Bridge V2 | 94.4 % | 86.2 % | fall ≤ 5 pp | **FAIL** |
| Best cube's voxel share, median / p10: Crucible | 1.000 / 1.000 | 1.000 / 0.992 | within 0.05 / 0.08 | PASS |

Crucible's pass is real, but it measures voxel share. By construction, that share barely moves when a patch loses a
tree's root but keeps its bulk. The three containment measures agree within 3 points that one tree in five stops
fitting one patch. Crucible itself says a containment rule would fail. **S is 0.5 mm** (L-A28). Its cost stays
≈ 53 GPU-h.

### 3.3 Calibration (§5 item 4)

No trigger fired (L-A27). On the principle, all five agree, and Bridge's point is the sharpest. A temperature keeps
the 0.5 crossing, so it cannot see the inward rim that is Janus 0's measured defect. A Platt map is monotone, so its
"calibrated 0.5" is a raw threshold that Rule W's grid already searches. **Nothing runs** (L-A29).

### 3.4 Class-weighted CE (§5 item 5)

Settled by Step T: there was none. The fork of round 2 §5 item 5 does not arise (L-A30).

### 3.5 `nnUNet_compile`

**What the lead must run** (Trillium login node; Fir's `$HOME/janus0-keep/…/fold_0/` gives the same answer):

```sh
M=$SCRATCH/janus0/nnunet_results/Dataset715_ICX4/nnUNetTrainerICX4__nnUNetResEncUNetPlans_60G_iso05__3d_fullres
for f in $M/fold_0/training_log_*.txt; do echo "$(basename $f) $(grep -c 'Using torch.compile' $f)"; done
```

**What each answer sets** is L-A31's table: three 0s give `f`, three ≥ 1 give `t`, mixed gives the last log's value,
and a missing log gives `f`, stated as unverified.
- **Delta and Foxtrot would pin `f` regardless.** That is safe for the recipe, but the record is one grep away, and
  L-A21 said "as Janus 0's".
- If track 1-F's job 1 posts these three lines on #303 first, that post is the record for both tracks.

### 3.6 What remains of Job 0's record

- **`vol60.py`:** a report (C4). It **no longer sets anything** in track 1-L, because S's form is fixed. It is still
  run: if the grid row fires, it is the evidence a later width arm starts from.
  - Crucible's `vol60.py` is the script of record (the PM's comment names it). Atlas's computes the same ratio and is
    not run.
  - An aside that decides nothing: Crucible's docstring records Janus 0's argmax volume ratio at 0.867 on 140
    training labels. So the row's second clause may well not fire.
- **The MDE printout:** fixes the MDE sentence and the "under-powered" flag (C5). No margin moves (L-A7). It is
  posted before `train` so the lead knows the look's resolution before spending ≈ 27 GPU-h. It cannot stop the plan.
- **Neither blocks convergence.**

### 3.7 L3's bound (Atlas F5)

**Adopted** (L-A34 #1). L-A17's stated 3–8 % false-alarm rate was measured with a t bound. On the measured,
heavy-tailed differences, a percentile bootstrap of the mean is narrower, and doubles the false alarms, with equal
power (re-run, §2). Keeping the stated rate true is worth one line of code, and Crucible's gate already has it.

### 3.8 Rule T's step

**0.025** (L-A33). Foxtrot argues the 0.05 grid already sits within one step of the oracle, so no change is needed.
The answer is that D49 Q-R2-3 made a few thousandths of Dice decisive, and the change costs only CPU and disk. The
change is made before any candidate exists, so it is not chosen on a result.

### 3.9 The baseline platform (Foxtrot §3.2, Delta §5.3)

Moot. Job 0 ran on Trillium, so the baseline and the candidate share a cluster and a stack. Trillium's file is the
baseline (L-A27), checked by C3.

### 3.10 D55's consequence for 1-L

D55 Q-F3-1 lets J1F-A's `collect` wait up to 14 days for 1-L's verdict, if 1-L's `collect` has been submitted when
1-F's a1 `predict` ends. This changes nothing in 1-L's plan. It gives the #306 build a date to aim for (Q-R3-3).
**If 1-L is adopted**, carrying E's locked-100 exports at t_C to Fir for 1-F's T_L is 1-F's plan, not 1-L's (F-A32).
The tar route of L-A35 #11 is the way to do it.

## 4. The training jobs (Trillium, `def-aso22`; the lead runs every one)

**Fir:** none. D50 allowed Fir for Job 0 only, and Job 0 is done. Nothing in track 1-L runs on Fir again. If the lead
ever re-runs a 1-L inference job there, its header is `--account=def-aso22_gpu --gpus-per-node=h100:1
--cpus-per-task=12 --mem=280G`, and it is a determinism check only (D50).

**Trillium headers** (written by `trillium/janus1l`; icx4's Trillium convention, which trained on that cluster):
- **GPU job:**

  ```
  #SBATCH --account=def-aso22
  #SBATCH --nodes=1
  #SBATCH --gpus-per-node=1
  #SBATCH --time=<per job>
  ```

  Trillium gives a 1-GPU job 24 cores and about 188 GiB, and its documentation says not to set `--mem` or
  `--partition` (`trillium/icx4/icx4` l. 230–231). So no `--mem` is set. The cores and memory are stated in the
  script header.
- **Walltimes:**
  - `prepare` 3:00:00;
  - each `train` link 23:50:00, with `SEGTRAIN_MAX_SECONDS=84000`. A second link is chained `afterany` and exits at
    once if the run's `completed` marker exists;
  - `predict` 6:00:00;
  - `transfer` 2:00:00;
  - `collect` 3:00:00;
  - S's three links 23:50:00 each, then its predict 6:00:00.

**Before anything is submitted: C1 to C5** (Trillium GPU login node, inside `tmux`; CPU, about 30 min):

```sh
module load StdEnv/2023 python/3.11.5 && source $HOME/icx14-venv/bin/activate
R=$SCRATCH/asclepius/repo; J0=$SCRATCH/janus0; W0=$SCRATCH/j1l_job0
git -C $R pull --ff-only
M=$J0/nnunet_results/Dataset715_ICX4/nnUNetTrainerICX4__nnUNetResEncUNetPlans_60G_iso05__3d_fullres
# C1: Janus 0's compile setting (L-A31)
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
# C4: the volume ratio at 0.50 and t* (a report, L-A28)
T=$(python -c "import json;print('%.2f' % float(json.load(open('$W0/select.json'))['chosen_t']))")
python $R/experiments/Crucible/j1l_r3/vol60.py --thr $W0/thr --icx $J0/icx --t 0.50 $T --out $W0/scores/vol60.json
# C5: the MDE restatement (fixes the MDE sentence only, L-A7)
python $R/experiments/Delta/j1l_r2/mde_from_job0.py $W0/scores/locked100_janus0_argmax.json | tee $W0/scores/mde.json
du -sh $W0/probs                                    # sizes predict's disk (L-A35 #9)
```

**Post on #302:**
- the C1 lines;
- C2's printed block and exit code;
- C3's `sha256sum` OK line and its PASS line;
- C4's printed block;
- C5's JSON;
- the `du` line.

**No per-case row.** If C2 or C3 says FAIL, stop.

**Then, once #306 is merged** (the bodies are [[Master plan - Janus 1-L]] §5.3):

```sh
cd $SCRATCH/asclepius/repo/trillium/janus1l && pip install --no-deps -e $SCRATCH/asclepius/repo
export JANUS0_COMPILE=<C1's value>     # f expected; train refuses if unset
export JANUS1L_SELECT_SHA256=73d6717b0994808aa976cf54c18d4a13ea0a277d7966609f726e6ecf2f85462f
./janus1l check | tee $SCRATCH/j1l/check.txt          # C6, login node. Post it. Any failure: stop
./janus1l prepare                                     # GPU-node job, 3:00:00: dataset 718, plans moved, preprocess
./janus1l status                                      # plans check and counts; post
./janus1l train a1 ; ./janus1l train a2               # concurrent; each 23:50:00, at most two links
./janus1l status                                      # epoch, s/epoch, completed markers; post at epoch 20 and at the end
./janus1l predict                                     # 6:00:00; folds 0 and 1 on the locked 100 and D60, Janus 0 on D60, E by ensemble --save_npz
./janus1l transfer                                    # 2:00:00; Rule T on E (0.025 grid); prints rule_t.json's sha256. POST it
JANUS1L_RULE_T_SHA256=<posted> ./janus1l collect      # 3:00:00; hashes, ledger, then the one look. POST the printed block
```

- **Under L-A14's fallback** (a2 did not finish within two links), `predict`, `transfer` and `collect` take `--a1-only`.
- **S runs only if `collect` prints `S_triggers: true`.** Then `./janus1l s-train` (three chained links) and
  `./janus1l s-look`, with α = 1.25 % on the claims (L-A34 #3).

## 5. What is left (no round 4 for Janus 1-L.1's plan)

The plan is converged (L-A37). No further round is scheduled for track 1-L before the look. What remains is work:
1. **#306** builds `trillium/janus1l` to L-A38 and the master plan §5.
2. **The lead runs C1 to C5** and posts them, then C6 and the jobs of §4.
3. **The PM** checks each post against its stop rule and the master plan's "send back" list.

**A round is re-opened only by** a stop in C2, C3 or C6 that cannot be fixed, an L0 failure, or the verdict (§7). A
later round, after the verdict, may cost the connectivity arm of L-A36 on its own decision set.

## 6. Questions for the lead

None of these changes a D-number. Each has a recommendation.

**Q-R3-1. Release a1 and a2 together** (≈ 25–27 GPU-h on `def-aso22`) once C1 to C6 pass, with no further sign-off?
- **Recommended: yes.** Every rule they feed is frozen: `select.json`, the gate, Rule T's grid and the ledger. The
  conditions are mechanical checks with stop rules.
- If no, the PM asks again after C6, and the timeline slips by the wait.

**Q-R3-2. Run `prepare`, `transfer` and `collect` as 1-GPU jobs on Trillium's GPU subcluster** (≈ 1.5 GPU-h more),
rather than on the CPU subcluster?
- **Recommended: yes.** It is the one header convention the repository has verified on Trillium (icx4), and it needs
  no second login, account set-up or job format. The cost is small.
- If no, #306 writes CPU-subcluster headers for those three modes, and the lead confirms their form on the first
  `JANUS1L_DRYRUN=1`.

**Q-R3-3. Prioritise the #306 build, after #393's 1-F launcher work, so that 1-L's `collect` can be submitted inside
D55 Q-F3-1's 14-day window for 1-F?**
- **Recommended: yes.** If 1-L is adopted, 1-F's release can then carry 1-L's vessels (D55 Q-F2-3) without a second
  1-F decision.
- If no, 1-F's `collect` runs on its own timer and T_L is a report (D55 Q-F3-1).

**Actions, not decisions:**
- run C1 to C5 and post them;
- if 1-F's job 1 has already posted the compile grep on #303, that post serves as C1.

## 7. What would change this ruling

| Observation | Then |
|---|---|
| C1 shows compile on, or mixed | `JANUS0_COMPILE=t` (or the last log's value). Nothing else changes |
| C2 FAIL (clause 3) | Stop (L-A8). Nothing trains. The PM diagnoses; if Trillium cannot reproduce Fir, the next round re-opens D50's identity question |
| C3 FAIL (baseline incomplete, or > 0.003 off Fir's) | Stop. The baseline is re-scored from Job 0's exports; if it still fails, the next round rules the baseline |
| C4: volume ratio ≥ 0.95 | Posted as evidence for a later width arm on another decision set. S stays 0.5 mm |
| C5: tF1 MDE of E > 0.025 | The verdict says "under-powered". No margin moves |
| `check` fails a self-test | Fix in #306. No plan change unless a self-test shows a rule is wrong; then the PM brings it to a round |
| a2 fails twice | C = a1 at t_C (L-A14). D28's replicate is reported missing |
| \|a1 − a2\| > 0.02 at the look | A37's ≥ 2 runs per arm for later recipe claims. E's look is unaffected |
| Rule T: dr = 0 at every t ≤ 0.50 | t_C = t\* by the tie rule, stated (L-A33) |
| S's trigger fires | S at 0.5 mm, its look at 1.25 % on the claims (D49 Q-R2-4) |
| The lead answers Q-R3-2 no | CPU-subcluster headers for three modes, 0 GPU-h for them |
