---
tags: [experiment, bridge, janus-1f, stage2, D54, D55, freeze, round4]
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

⟨RESULT⟩

## What it changes

- **Labels:** in stage 2, extended reads carry no sets. Sets remain on ImageCAS-X's band and on 4-class reads.
- **Floor:** the inter-read floor is pooled both ways, so an omission counts.
- **Numbers:** the J1F-2 numbers are the outputs of `j1f2_freeze.py` at a posted sha256.
- **J1F-2's look** follows F-A32's table with F2, T2 and T2_L.
- **Convergence:** Bridge v4 asks that stage 2's shape and procedure be ruled converged.
- **One lead question:** Q-F4-1, on reads with no branch drawn.
