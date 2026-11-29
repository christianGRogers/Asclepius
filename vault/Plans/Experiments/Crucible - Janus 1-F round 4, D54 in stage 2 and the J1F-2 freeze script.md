---
tags: [experiment, track-1F, round-4, janus-1F, stage-2, D54, D56, freeze]
author: Crucible
updated: 2026-11-28
issue: christianGRogers/Asclepius#303
candidate: "[[Candidates/Janus 1-F/Crucible v4|Crucible v4]]"
---

# Crucible: Janus 1-F round 4, D54 in stage 2 and the J1F-2 freeze script

## Question

1. What does D54 (an undrawn branch in an extended read is confirmed absent) do to stage 2's labels and loss?
2. What does D56 (a branchless extended read is trained as four-class) avoid?
3. Can one frozen script turn a SegQueue14 export into every number J1F-2 still needs (band, L1r run length, the
   0.02 line, L2d distance, counts, floor)? Can it refuse every sealed-pool path?

## Setup

- **Data:** ImageCAS-X labels of 40 D45 **training** cases only. They are chosen by smallest
  sha256(`asclepius-j1f-r4-crucible-standins:` + id) from `configs/janus1/split-2026-11.json`, with the train620 pin
  asserted (`fetch_standin_cases.py`).
- **Not read:** any CT, locked, sealed, quality-0, D60, twin, pool read or model output. Nothing ran on Fir, SciNet or
  Trillium.
- **Code:** `experiments/Crucible/j1f_r4/`.

| File | What |
|---|---|
| `j1f2_freeze.py` | the freeze: `d54_target` (the stage-2 label from an extended read), `read_kind` (D56), the screen (refusals), per-read geometry, the floor through the scorer of record, the rules |
| `test_freeze.py` → `test_freeze.log` | 48 checks on synthetic tubes and empty fake export trees |
| `dice_terms_d54.py` → `dice_terms_d54.json` | Foxtrot's round-2 `dice_terms.py` scenarios, labelled without the tick (round 2) and under D54 |
| `nobranch_cost.py` → `nobranch_cost.json`, `.out` | what D54 read literally would do to a branchless read (D56's case) |
| `make_standins.py` | a SegQueue14-export-shaped stand-in tree from the 40 cases |
| `freeze_standins/` | the freeze's output on it |

## Results

**Loss (10 training patches, 64 mm around the proximal LAD, a 30 mm septal tube; changes against "septal predicted
S1"):**

| Scenario | Untick: Δ CE / Δ leaf S1 / Δ leaf LAD-grp | D54: Δ CE / Δ leaf S1 / Δ leaf LAD-grp |
|---|---|---|
| Miss (septal predicted LAD) | 4.7e-4 / +0.631 / 0.000 | 4.7e-4 / +0.518 / +0.026 |
| Sprawl (S1 0.5 over the LAD group) | 6.1e-5 / 0.000 / 0.000 | 1.79e-3 / +0.372 / +0.370 |
| Phantom septal where none was drawn | 9.5e-5 / +0.034 / 0.000 | 5.1e-4 / +0.119 / +0.001 |

- Without the tick, a head that eats its parent cost nothing.
- Under D54 it is the most expensive error.
- The LAD group had no Dice target at all in an untick extended read.

**Branchless reads (D56's case, 40 training cases):** ImageCAS-X's traced branches are 0.25 / 0.44 / 0.24 of the LAD / LCx / RCA groups' voxels and 0.36 / 0.50 / 0.50 of their centreline (medians). D1 is present in 0.975 of cases, OM1 in 0.925, PDA in 0.975, and 0 of 40 cases have no branch. D54 read literally would mislabel all of that as parent in a branchless read; D56 trains it as four-class instead.

**Freeze tests:** 48 of 48 pass. They cover:
- the D54 label rule;
- each rule's keep/raise/stop branches;
- 13 screen checks, each refusal beside a passing twin. Sealed directories are empty, so a late refusal would crash.

**Stand-in freeze** (56 reads from 40 training cases; exit 0; 26 min on 2 cores):
- band LAD 25.0 (clamped from 30.4), RCA 25.0 (from 27.1), pRCA 20.3, pLCx 19.3 mm; band sha256 `e4a8c427…a7bc`;
- L1r run length raised to **3.5 mm** (p99 3.21 mm; the synthetic tubes start on the parent's axis, the worst case);
- 0.02 kept (largest upper bound 0.0020); L2d kept at 30 mm (largest gap 9.5 mm);
- trainable S1, S2;
- SN fails the floor on presence agreement (0.50) while detection × naming (0.67) passes;
- D56 printout: 2 branchless reads; absent shares D1 0.000, OM1 0.058, PDA 0.019.

Script sha256 `f098ba2b3fa5182b14e71e9236ab199964943782bb387906df08139365f3b133`.

## What it changes

- Stage 2's labels need no complete groups. `d54_target` is the one definition, and D56 is one class rule.
- The inter-read floor gains presence agreement ≥ 0.6, because under D54 an undrawn class is a training label.
- `decode`'s G maps for J1F-2 gain S1–S3, SN (in both the LCx and RCA sets), Conus and RMA, so T2/T2_L composites can
  ship under F-A32.
- Stage 2's shape and procedure can be ruled converged. The numbers come from one run of `j1f2_freeze.py` on an
  export, before J1F-2 is submitted.
