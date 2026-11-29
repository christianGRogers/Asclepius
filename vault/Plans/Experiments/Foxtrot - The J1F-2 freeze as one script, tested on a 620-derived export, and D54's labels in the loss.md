---
tags: [experiment, track-1-F, round4, janus1-f, D54, D56, stage2, freeze]
author: Foxtrot
updated: 2026-11-29
issue: christianGRogers/Asclepius#303
---

# Foxtrot - The J1F-2 freeze as one script, tested on a 620-derived export, and D54's labels in the loss

For [[Candidates/Janus 1-F/Foxtrot v4|Foxtrot v4]] (track 1-F, round 4). Code: `experiments/Foxtrot/j1f_r4/`.

## Question

1. Can stage 2's D54/D56 label rule, with "drawn" defined, be written once and tested?
2. What does D54 change in stage 2's loss, compared with the unflagged sets of round 2?
3. Can the J1F-2 freeze (Round 3 §5 items 1–3) be one script that refuses the seal and computes the band, L1r's run,
   L2d's distance, K1r's line, the read counts and the inter-read floor from a SegQueue14 export?

## Setup

- **Data:** D45's 620 training labels only, shard 0/8 of `j1f_r3/fetch_620.py` (78 cases; the script asserts the
  620's pin). No locked, sealed, quality-0, D60 or twin label; **no pool read or pool CT** (none exists here).
  ImageCAS-X's absence rates on the 620 come from the committed `j1f_r3/results/pass_r3_620.jsonl`.
- **The rule:** `stage2_labels.py` (19 self-test checks: four-class, D54, D56, seed copy, speck, ticks ignored, fold,
  unrelated overlap, ImageCAS-X band sets).
- **Loss:** `dice_terms_r4.py` re-runs round 2's `dice_terms.py` scenarios on 10 training cases with the extended
  sample labelled as round 2 did (no flag), as D54, and as D56.
- **Freeze:** `j1f2_freeze.py` on a stand-in export built by `make_standins.py` from the training cases: ImageCAS-X's
  vessels and stage-1 branches, synthetic S1–S3, Conus, RMA, SN; D54/D56/four-class first reads, seed copies,
  specks, legacy ticks; a perturbed second reader on 45 % of cases. Written under trainable pool names (one patient
  each, as many as exist outside the D29 strata and the suspect-spacing set), plus D35, reserve and ImageCHD names.
  `test_freeze.py` runs it and five refusal cases, each with `load_read` replaced by a function that fails if called.

## Result

**All checks pass** (`results/test_freeze.json`): the 19 rule checks, the name guard, and five refusals before any
file opens (a sealed volume, a sealed volume as `__r2`, an acceptance-mode manifest, a four-class manifest, a name
outside the pool). The reserve reads were never opened; the D35 reads only counted.

**The freeze on the stand-ins** (69 trainable reads: D54 55, D56 5, four-class 9; exit 4):
- band: LAD 29.5 → 25 mm (clamped), RCA 19.5 mm, LCx 18.5 mm;
- L1r: the reads' ostial runs have a 99th percentile of 3.11 mm, so the run moves to 4.0 mm. The reads' own L1r
  there is 0.00038, so 0.02 is confirmed for L1r and K1r;
- L2d: 30 mm (no read with a gap over 30 mm);
- floors 0.62–0.97 on 15–16 patients;
- 35–38 patients per class, but only 2 sources with ≥ 5, hence **not ready**.

**The real pool's trainable patients (counts only):** 185. 137 of them are in ImageCHD, ImageALCAPA, HOCMvalvesSeg
and CCA200-HF; the rest give two sources with ≥ 5 patients. So "≥ 3 sources" depends on counting those four
(Foxtrot v4 Q-F4-F2).

**Loss (10 cases, mean):**

| Labelled as | S1 leaf-Dice loss, right / sprawl | LAD group, right / sprawl | CE, right / sprawl |
|---|---|---|---|
| round 2, no flag | 0.379 / 0.379 | 1.000 / 1.000 | 0.00079 / 0.00086 |
| D54 | 0.478 / 0.859 | 0.080 / 0.451 | 0.00086 / 0.00315 |
| D56 | 1.000 / 1.000 | 1.000 / 1.000 | 0.00078 / 0.00086 |

A septal head sprawling over the whole LAD was free under the unflagged sets; D54 penalises it in both terms and gives
the parent a Dice term. A D56 read is neutral on branches.

**ImageCAS-X's own absence on the 620** (centreline ≥ 5 mm): D1 1.5 %, OM1 12.9 %, PDA 2.1 %. The freeze prints the
D54 reads' shares beside these.

## What it changes

- Stage 2's extended-read rule is D54/D56 in one hashed file; every "complete group" rule is replaced (Foxtrot v4
  §2.1).
- The freeze is one command for the lead; its numbers are frozen by rules fixed now (grids, caps, STOP and not-ready
  exits), so stage 2's shape and procedure can be ruled converged.
- Limits: the stand-ins' stage-2 branches are synthetic straight tubes and the second reader is a scripted
  perturbation. The numbers on the stand-ins test the code, not the anatomy; the real values come from the lead's run.
