---
tags: [experiment, janus1-F, track-1F, round4, D54, D55, D56, stage2, freeze, leaf-dice]
author: Delta
track: 1-F
round: 4
updated: 2026-11-29
issue: christianGRogers/Asclepius#303
code: experiments/Delta/j1f_r4/
---

# Delta: Janus 1-F round 4, D54 makes an extended read a full label, D56 a four-class one, and the J1F-2 freeze is one script that refuses the seal

For [[Candidates/Janus 1-F/Delta v4|Delta v4]].

## Question

Three things had to be settled.
1. What do stage 2's labels, loss, band, gates and read counts become once D54 makes an undrawn branch class
   *confirmed absent* and D56 makes a branchless extended read a four-class read? What exactly counts as "drawn"?
2. Does leaf-Dice still learn a drawn branch, and still stop paint where it does not belong, under those labels?
3. Can the J1F-2 freeze (Round 3 §5 items 1–3) be one script, tested without the pool reads, that refuses the seal and
   computes every number from a SegQueue14 export?

## Setup

All of it ran on CPU in this container.

**Data:**
- ImageCAS-X segmentations of 40 of the D45 training 620, chosen by smallest
  sha256(`asclepius-j1f-r4-delta-standin:` + id) (`fetch_standin40.py`);
- the committed 620 census rows (`Delta/j1f_r3/census620.jsonl.gz`).

**Not read:** no locked-100, sealed, quality-0 or D60 data, no pool read and no TotalSegmentator twin.

**Code** (`experiments/Delta/j1f_r4/`):
- `j1f2_labels.py`: the stage-2 label sets and "drawn" (D54, D56, specks, seed residue);
- `j1f2_freeze.py`: the freeze;
- `make_standins.py`: a SegQueue14-shaped export built from the 40 training cases;
  - four-class channels as a seed gives them, with stage-1 branches inside their parents;
  - synthetic S1/S2, SN, Conus and RMA tubes (0.6 mm radius, starting on the host's centreline);
  - seven pre-registered read forms by hash, and 15 second reads;
- `test_freeze.py`: end-to-end, form, determinism and refusal checks;
- `dice_terms_r4.py`: Foxtrot's round-2 Dice-term test with D54/D56 sets. Foxtrot's `terms` is imported unchanged.

## Result

**1. Leaf-Dice under D54 and D56** (10 training patches; Dice loss by class, and marginal CE):

| Sample | Right | Missed | Sprawl over the parent | Intrude from OM1 |
|---|---|---|---|---|
| D54, septal drawn | S1 0.539, CE 0.00092 | S1 0.983, CE 0.00136 | S1 0.866, **LAD 0.452** | **OM1 0.796** |
| D54, septal visible but not drawn | S1 1.000, **CE 0.00136** | CE 0.00136 | CE 0.00362 | CE 0.00362 |
| D56, nothing drawn | LAD and S1 1.000 (no Dice term), CE 0.00085 | CE 0.00118 | CE 0.00092 (free) | CE 0.00296 |

- **A D54 read teaches the branch and forbids sprawl.** The parent is a singleton, so sprawl costs LAD Dice 0.45
  against 0.08. Under D47 Q3's unmarked group, sprawl was free.
- **D54's price is a missed septal.** A correct prediction pays CE (0.00136 against 0.00092) and gets no Dice.
- **A D56 read teaches branches only through CE**, as a four-class read does.

**2. The freeze on the stand-ins:**

`test_freeze.py` result: **ALL PASS** (`test_freeze.log`). There are 51 reads from 40 training cases.

- **Forms:** 51 of 51 as generated: D54 41, D56 7, four-class 2, quarantine 1. 8 ticks are seen and ignored.
- **Determinism:** a second run is byte-identical.
- **Counts and floor:** S1 has 30 patients from 4 sources and a floor of 0.76 on 11 pairs, so it trains. The other
  stage-2 classes are below 30.
- **Band:** S 25.0 mm; R and N are null, because none of their classes trains.
- **L1r run:** p99 3.75 mm, so it is raised to 4.0 mm.
- **The 0.02 line:** kept; L1r and K1r false fails are both 0.000.
- **L2d:** STOP. 6 of 41 D54 reads carry a planted far island. Without them, 30 mm is kept.
- **Refusals:** a sealed-pool read and a locked-100 id each exit 3 before any mask is read.
- **A rule changed.** The first run quarantined a correct read: a real OM1 is 0.78 of its LCx channel. So the residue
  line moved from 0.6 to 0.9, before any real read exists.

## What it changes

- **F-A21's extended-read rule** ("complete group → singleton parent") is replaced by the read's form. D54 reads have
  singleton parents and {bg} background, with no band. D56 reads have {parent ∪ children} vessels and band sets.
  Reads with seed residue are quarantined.
- **The band, the counts and the floor** are measured on D54 reads only.
- **The J1F-2 freeze is `j1f2_freeze.py`.**
  - The lead runs it on the Girder host's export. The command is in Delta v4 §4.4.
  - Its frozen block is pinned by the J1F-2 ruling.
  - It refuses a sealed-pool read, an acceptance export and any locked or sealed ImageCAS-X id.
- **Stage 2's shape and procedure are ready to rule converged.** Only the freeze's numbers and the swe's stage-2 build
  remain.

## Caveats

- **The stand-ins are synthetic.** Their tubes are straight and their second reader is a perturbation. They test that
  the procedure works, not what the numbers will be.
- **The real numbers come only from the lead's run.**
- **The residue thresholds are untested on real data.** Its two numbers (20 foreign voxels, 0.6 of the parent) are
  set from what an unedited seed copy looks like, not from real partial copies. The freeze prints every quarantine
  reason so the PM can check them.
