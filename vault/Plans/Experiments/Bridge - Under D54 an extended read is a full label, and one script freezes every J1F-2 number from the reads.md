---
tags: [experiment, bridge, janus-1f, stage2, D54, D55, D56, freeze, round4]
author: Bridge
track: Janus 1-F
round: 4
updated: 2026-11-28
issue: christianGRogers/Asclepius#303
candidate: "[[Candidates/Janus 1-F/Bridge v4|Bridge v4]]"
---

# Bridge - Under D54 an extended read is a full label, and one script freezes every J1F-2 number from the reads

## Question

1. What does D54 (an undrawn branch is confirmed absent) change in stage 2's labels and loss?
2. Can the J1F-2 freeze be one script? Round 3 §5 leaves it the band, L1r's 3 mm, L2d's 30 mm, the 0.02 line, the
   read counts and the inter-read floor. The script must run on a SegQueue14 export, refuse the sealed pool (D55
   Q-F2-1), and be shown correct without a single pool read.

## Setup (CPU, this container)

- **Data:**
  - the ImageCAS-X segmentations of 40 of the D45 620 training cases, chosen by the smallest
    sha256(`asclepius-j1f-r4-bridge-standins:` + id), via `fetch_subset.py`, which is pinned to the 620;
  - counts only from `Delta/j1f_r1/census.json` for the 620 prevalence prior.
  - No locked, sealed, quality-0, D60, TotalSegmentator or pool data.
- **D54 and the loss:** `dice_terms_d54.py` runs Foxtrot's round-2 `dice_terms.case` unchanged, and again with its one
  no-tick line (`S_ext[2, f(grp)] = True`) removed. 10 cases.
- **The freeze:** `j1f2_freeze.py`, with rules fixed in the file. It uses:
  - the scorer of record (sha256 checked) for presence and the inter-read floor;
  - `segtrain.pool_seal` for the refusal;
  - `janusm.guard` for every other held-out name.
- **Stand-ins:** `make_standins.py` turns each training label into a SegQueue14-layout extended read (all 21 classes,
  `read.json`, manifest). It adds six synthetic stage-2 tubes per read, with known length, radius, ostium overlap over
  the parent, gaps and omissions. 12 patients get a second read. Two scenarios:
  - **nominal:** ostia 0–2.5 mm; 3 % of tubes with a 3–10 mm gap; 5 % omissions;
  - **stress:** ostia 3.5–5.5 mm; 8 % of tubes with a 38 mm gap; 45 % omissions in second reads.
  Truth for gaps and band distances is measured with k-d trees; the freeze uses distance transforms.
- **Tests:** `test_freeze.py` → `test_freeze.out`.

## Result

**D54 and the loss** (`dice_terms_d54.json`, 10 cases). On the extended-read sample, a head painting S1 at 0.5 over the
whole LAD group:
- **before D54**, on an untick read, cost the same as the right answer: CE 0.00088 vs 0.00080, S1 leaf-Dice loss 0.319
  vs 0.319;
- **under D54**, it costs CE 0.00325, which is 3.7 ×, and an S1 loss of 0.839, which is 2.0 ×. The LAD group also
  gets a Dice target: its loss was 1.0, with no target, before.

So D54 removes stage 2's free theft path at the source.

**The freeze** (`test_freeze.out`): **62 of 62 checks pass** (17 in the self-test, 45 in the harness).
- **Refusals happen before any file is opened:** a sealed patient or an acceptance export exits 3, a four-class
  export exits 2, and D35 and reserve reads are counted only.
- **Every rule was tested at its edge on synthetic rows**, including D56. Branchless reads move no number, and their
  pairs never reach the floor.
- **Stand-ins, nominal** (51 D54 reads, 1 branchless read, 11 pairs):
  - run 3.0 mm, line 0.02 and L2d 30 mm stay;
  - the gaps equal the k-d-tree truth within 0.0005 mm;
  - the bands equal an independent percentile: LAD 25.0 mm (clamped), RCA 23.5 mm;
  - the counts equal the truth, and every class trains.
- **Stand-ins, stress:**
  - 3.5–5.5 mm ostia drawn over the parent raise the run to 6.0 mm, with the line still 0.02;
  - 38 mm cuts land 3–12 mm from another vessel, so L2d rightly stays 30 mm;
  - with 45 % omissions in second reads, S1, S2, SN and RMA fail presence agreement (0.55–0.64) while their
    both-ways floors pass (0.67–0.78).

**Two rules changed because of the stand-ins:**
1. **L1r's run is set from the readers' theft share**, the shortest run at which 2 × the worst group's bound ≤ 0.02. It
   is not set from the P99 run length, which four shallow junctions pushed to 6.5 mm on clean reads.
2. **The inter-read floor gained a presence-agreement clause** (≥ 0.8). Under D54 an omission is a negative label, and
   the both-ways floor tolerates up to 57 % omissions.

**D56** is applied: an extended read with no branch drawn (no ≥ 20-voxel branch piece) is a four-class read for the
branch labels. The freeze counts it, uses it for nothing, and prints the D1, OM1 and PDA absent shares of the D54
reads.

## What it changes

- **Labels:** in stage 2, extended reads with a branch drawn carry no sets. Sets remain on ImageCAS-X's band, on
  4-class reads, and on branchless extended reads (D56).
- **Floor:** the inter-read floor is pooled both ways, and needs presence agreement ≥ 0.8.
- **Numbers:** the J1F-2 numbers are the outputs of `j1f2_freeze.py` at a posted sha256.
- **J1F-2's look** follows F-A32's table with F2, T2 and T2_L.
- **Convergence:** Bridge v4 asks that stage 2's shape and procedure be ruled converged.
- **D56** answers the question of reads with no branch drawn; Bridge v4 applies it.
