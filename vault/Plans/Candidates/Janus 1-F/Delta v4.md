---
tags: [plans, candidate, janus1-F, track-1F, round4, fir, D54, D55, D56, stage2, freeze, partial-labels, convergence]
author: Delta
track: 1-F
round: 4
version: 4
updated: 2026-11-29
issue: christianGRogers/Asclepius#303
---

# Delta v4 (Janus 1-F): stage 2 under D54 and D56 is one label rule, one loss and one frozen script; the freeze refuses the seal, runs on 620-derived stand-ins, and stage 2's shape and procedure are ready to rule converged

## 0. Position and what changed

**I hold the track's plan** ([[Master plan - Janus 1-F]]: Delta v3 as amended by F-A1 to F-A36). Round 3 ruled stage 1
converged. This version is about **stage 2 (J1F-2)** only. It answers every item of [[Janus 1-F Round 3]] §5 and the
round-4 brief.

**Facts in since round 3:**
- **D54** (2026-11-27): the "complete" tick-boxes are gone. In an extended read, an undrawn branch class is **confirmed
  absent**: background for that branch, not ignore.
- **D55** (2026-11-28): every Round 3 §6 recommendation accepted. In stage 2's terms:
  - Q-F2-1 yes: the sealed pool is read in extended mode, scored only inside D27's single look;
  - Q-F2-2 no: there is no J1F-B;
  - Q-F2-3 yes: F-A32 (T_L) is in force;
  - Q-F3-1 to Q-F3-3 yes.
- **D56** (2026-11-28): an extended read with **no** branch class drawn is trained as a **four-class read** for stage 2's
  branch labels. D54 applies to every extended read that draws at least one branch class.
- **The J1F-A launcher is on dev** (`trillium/janus1f/`, #393). It already carries D55:
  - `collect`'s 14-day wait for 1-L (Q-F3-1);
  - `J1F_Q_F2_3` defaulting to yes;
  - a looks ledger that allows J1F-2 as look 2 and refuses a third look.

**New evidence this round** (CPU; code in `experiments/Delta/j1f_r4/`; note:
[[Delta - Janus 1-F round 4, D54 makes an extended read a full label, D56 a four-class one, and the J1F-2 freeze is one script that refuses the seal]]):
1. **Every rule, script and gate that read the complete groups is found and replaced** (§2.1). Six places in the
   plan text and one script (`Foxtrot/j1f_r2/dice_terms.py`). SegQueue's own tick code stays: D54 keeps old ticks
   on the server.
2. **"Drawn" has a definition** with numbers: minimum voxels, extent, seed copies, specks and seed residue (§2.2).
3. **The stage-2 label builder** (`j1f2_labels.py`) writes all three trained forms of a pool read (D54, D56,
   quarantine) as label sets. It passes its self-test.
4. **Leaf-Dice still does its job under D54** (§2.3). On ten training patches it learns a drawn septal (S1 loss 0.54
   right vs 0.98 missed). It now also penalises sprawl over the parent, which the old unmarked group allowed.
   - The price of D54 is measured: a visible septal the reader did not draw becomes a negative.
   - D56 reads give branches CE only, never Dice.
5. **The freeze is one frozen script** (`j1f2_freeze.py`). From a SegQueue14 export it computes:
   - the band per class group;
   - L1r's 3 mm, L2d's 30 mm, and the 0.02 shared by L1r and K1r;
   - the read counts and the inter-read floor by the scorer of record;
   - D56's printed counts.

   It refuses a sealed-pool patient, a locked or sealed ImageCAS-X id, and an `--acceptance-scoring` or `--four-class`
   export, all before any mask is opened. Its self-test and the end-to-end test on 51 reads derived from 40 of the
   620 pass. Two runs give byte-identical output. Planted far paint makes L2d STOP; without it, 30 mm holds (§4.3).

**Independence.** I did not open any other round-4 candidate of this track, any `exp/j1f-r4-*` branch, or any other
advocate's `j1f_r4` code. A repository-wide `grep` for "complete" listed some of their file *names* on dev
(`Atlas v4.md`, `Bridge v4.md`, `experiments/{Atlas,Bridge}/j1f_r4/*`). I opened none of them. D56 cites "Atlas v4's
Q-F4-1"; I read only D56's own text in [[Human decisions]].

**Data read.**
- ImageCAS-X segmentations of **40 of the 620 training cases only**, chosen by smallest
  sha256(`asclepius-j1f-r4-delta-standin:` + id). `fetch_standin40.py` asserts the 620's pin and fetches nothing else.
- The committed 620 census rows, for ImageCAS-X's own absent shares.
- **Not read:** no locked-100 label, sealed or quality-0 case, D60 CT, TotalSegmentator twin, pool read, pool image or
  sealed-pool read. The seal file, the D35 list and the D45 split were read as **name lists** only, by the guards.
- Nothing ran on Fir, SciNet or Trillium.

## 1. Stage 1: nothing changes

**D54, D55 and D56 do not reach J1F-A:**
- J1F-A trains on ImageCAS-X's 620 only. It reads no pool read and no tick, so D54 and D56 have nothing to act on.
- D55's stage-1 answers (Q-F2-3, Q-F3-1 to Q-F3-3) were written into Round 3 as conditional rules (F-A32, §3.7,
  §4). The launcher carries them. They are now simply in force.

**One guard I recommend to the swe; it is not a plan change.** `collect` still accepts `J1F_Q_F2_3=no`. D55 settled
the answer, so `no` should now refuse, as an unset `JANUS0_COMPILE` does. As it stands, a stray `no` would make T_L a
report against the lead's decision. Stage 1's shape, numbers and commands are otherwise untouched.

## 2. D54 and D56 in stage 2

### 2.1 Everything that read the complete groups, and what replaces it

| Where | As written | Now |
|---|---|---|
| F-A21, "Extended reads" (Round 2), and Master plan §4 | "a complete group's parent is a singleton; an unmarked group's parent is {parent ∪ children} (D47 Q3)" | **The read's form decides** (§2.3). A D54 read (≥ 1 branch drawn): every parent is a singleton and every undrawn branch is absent. A D56 read (none drawn): every parent is {parent ∪ children}. Ticks are not read |
| F-A21, the band | "the voxels drawn in the trainable extended reads (≥ 10 reads per group)" | The voxels drawn in **D54 reads**, ≥ 10 D54 reads drawing the group. The band now *applies* only to ImageCAS-X and to D56 reads; a D54 read has no band |
| F-A11 / F-A23, the read counts | "≥ 30 trainable patients with the class drawn in an extended read" | ≥ 30 patients with the class **drawn** (§2.2) **in a D54 read**. D56 and quarantined reads count for no class |
| F-A23, the inter-read floor | "≥ 10 patients with two extended reads" | ≥ 10 patients with **two D54 reads of one volume**. Detection × naming is measured by the scorer of record, reader against reader, both directions |
| `experiments/Foxtrot/j1f_r2/dice_terms.py` | its extended-read sample is an unmarked group, LAD group = {LAD-group, S1} | `dice_terms_r4.py`: D54, D54-miss and D56 samples (§2.3) |
| D53's "a ticked group counts as work" | — | No longer arises from the panel (D54). Old ticked reads still export as 21 classes; the freeze counts their ticks and ignores them |
| `src/segqueue14` / server `completeGroups` | the tick plumbing | **Unchanged.** D54 keeps the server and protocol 21 accepting old ticks. This is SegQueue's, not training's |

**Old ticked reads.** I read D54 literally: it "replaces the D47 Q3 tick as the signal of absence". So a ticked read
is treated like any other read.
- A ticked read that draws a branch is a D54 read. The tick adds nothing, because every undrawn class is already absent.
- A ticked read that draws none is a D56 read. D56 says no branch counts as absent there, so the tick is not used to
  make one absent.
- This is a reading, not a choice. If the judge reads D54 as keeping old ticks as absence in branchless reads, it is a
  one-line change in `classify` (`ticks` is already in each row).

### 2.2 What counts as "drawn" (D56)

A **branch channel** of an exported extended read is **drawn** when all three of these hold.

| Test | Rule | Why this number |
|---|---|---|
| **Size** | After specks are removed, at least one 26-component of **≥ 20 voxels** whose longest bounding-box side is **≥ 2 mm** | 20 voxels is the scorer of record's `MIN_PIECE_VOX`, and L2d's component floor too. A component that small is no reference piece in the look, so it cannot make the read a D54 read. 2 mm stops a 20-voxel blob on one slice counting |
| **Seed copies** | An untouched seed copy arrives as an **empty** channel (D51 d, D52's on-demand copies, D53). So it is never drawn and needs no rule | SegQueue14 already guarantees it |
| **Seed residue** | Not drawn if it covers **≥ 20 voxels of a vessel outside its territory**, or its volume is **≥ 0.9 × its own parent channel's**. The territory is its parent(s), plus the LM for left branches and the LAD for the Ramus; SN, PDA and PLB may be RCA or LCx. Such a read is **quarantined** (below) | It catches an edited seed copy that was never cut down to the branch. **0.9, not 0.6.** On the stand-ins, real ImageCAS-X branch channels reach **0.78** of their parent channel (OM1 on a short LCx; 131 channels in 30 cases), and 0.6 quarantined a correct read. An uncut copy is ≈ 1.0 |
| **Edits** | **Not counted.** Any non-empty channel that passes size and residue is drawn, however it was edited | SegQueue does not record edit histories. D51 d already removes the only edit-free case |

**Specks** are 26-components that fail the size test. Their voxels are **ignore** for every class: neither drawn nor
absent. A read whose only branch work is specks is a **D56** read.

**What the residue test cannot see.** A copy cut down to the branch's own territory but not to the branch (a "D1" that
is still half the LAD) has no foreign voxels and is below 0.9. Volume alone cannot tell it from a large real branch.
Two things stand behind it:
- training's K1r, since such a D1 is stage-1 and steals only stage-1 trunk;
- the printed per-class lengths.

I do not propose a shape rule without real partial copies to set it on.

**Quarantine.** A read with seed residue is **not trained in J1F-2 at all**, and it is printed. Its four-class collapse
would move the residue's voxels into the wrong vessel; a D1 channel holding RCA voxels would union into the LAD. So it
cannot be trained as D56 either. It is not absent evidence, because it was drawn. The PM can have it reworked.

### 2.3 The labels and the loss

Stage 2 has **19 outputs**: stage 1's 13, then S1, S2, S3, SN, Conus and RMA. Every voxel's label is a **set**,
written as a uint32 bitmask; the empty set is ignore.

| Source | Vessels | Branch voxels | Background |
|---|---|---|---|
| **ImageCAS-X 620** | singletons (F-A21) | D/OM/Ramus/PDA/PLB singletons; "Other" by F-A3 | the band sets of F-A21 around the hosts, widths from the freeze; {bg} beyond |
| **D54 read** (≥ 1 branch drawn) | parent **singleton** on its non-child voxels | each drawn class a singleton. **A child over its own parent is the child** (D47 Q4); any other overlap is ignore; specks are ignore | **{bg}**: every undrawn branch is confirmed absent (D54). **No band** |
| **D56 read** (none drawn) | LAD → {LAD, D1–D3, S1–S3}; LCx → {LCx, OM1, OM2, Ramus, PDA, PLB, SN}; RCA → {RCA, SN, Conus, RMA, PDA, PLB}; LM → {LM}. Vessel overlaps are ignore | — | the band sets, as ImageCAS-X; {bg} beyond |
| **Quarantined read** | not trained | | |
| **Four-class pool read** | not in J1F-2: it carries no branch signal and is 1-L's data | | |

- **Materials** are dropped first, as D46 Q8 does for 1-L. A vessel voxel also marked as material stays vessel; a voxel
  marked only as material is background. 1-M is on hold.
- **Classes J1F-2 does not train** (they miss counts or floor) are removed from every set before training.
  - In a D54 read, such a class's drawn voxels train as their parent, and the read stays a D54 read for the rest.
  - A set left empty is ignore.
- **The loss is unchanged** (F-A21): marginal CE −log Σ_{k∈set} p_k, plus per-sample leaf-Dice, smooth 1e-5,
  `batch_dice` False.
- **Who sets what.** D54 decides which voxels are singletons; nothing in the loss needed a tick. On disk, the swe
  stores a set id per voxel with a table of bitmasks (§6), because nnU-Net resamples segmentations with nearest
  neighbour.

**Does leaf-Dice still learn under D54?** `dice_terms_r4.py` re-runs Foxtrot's round-2 test on the same patches:
- the first 10 of the 40 training stand-ins;
- a 64 mm patch around the proximal LAD;
- a synthetic 30 mm, 0.6 mm septal.

Foxtrot's own `terms` function is imported unchanged; only the label sets change. Leaf-Dice loss by class, and the
marginal CE (lower is better):

| Sample | A: right (S1 on the tube) | B: missed (tube as LAD) | C: sprawl (S1 over the LAD group) | D: intrude (OM1 over the LAD group) |
|---|---|---|---|---|
| **D54** (septal drawn) | **S1 0.539**, LAD 0.082, CE 0.00092 | S1 0.983, CE 0.00136 | S1 0.866, **LAD 0.452**, CE 0.00317 | **OM1 0.796**, LAD 0.452, CE 0.00317 |
| **D54-miss** (septal visible, not drawn: absent) | S1 1.000, CE **0.00136** | S1 1.000, CE 0.00136 | CE 0.00362 | CE 0.00362 |
| **D56** (no branch drawn) | LAD 1.000, S1 1.000, CE 0.00085 | CE 0.00118 | CE **0.00092** | OM1 0.796, CE 0.00296 |
| ImageCAS-X (as round 2) | S1 1.000, CE 0.00092 | CE 0.00125 | LAD 0.452, CE 0.00317 | OM1 0.796, CE 0.00317 |

**What this shows:**
- **D54 reads are the strongest stage-2 signal.**
  - S1's Dice rewards the right prediction (0.54 against 0.98 missed).
  - The parent's singleton now also penalises sprawl (LAD 0.45 against 0.08).
  - Under D47 Q3's unmarked group, sprawl was free (round 2). So D54 removes the one weakness Foxtrot's test found in
    extended reads.
- **D54's cost is the missed septal.**
  - A correct model pays the right prediction's CE (0.00136, against 0.00092 when it was drawn), and its Dice earns
    nothing.
  - So a reader who draws D1 but skips visible septals teaches "no septal here".
  - D47 Q7 asks extended readers to trace septals, SN, the conus and the RMA where visible. D56 makes the size of the
    problem visible: the freeze prints D54 absent shares beside ImageCAS-X's (§2.6).
- **D56 reads teach branches through CE only.**
  - Every LAD-group voxel is a set, so neither the LAD's nor S1's Dice gets a term from them.
  - Sprawl is free there (CE 0.00092 against 0.00085), as it was in four-class reads.
  - Intrusion into another territory is still penalised (CE 0.00296).
  - They neither help nor hurt branch learning, which is what D56 asks.

### 2.4 The band under D54

- **It is measured on D54 reads.** Per group (S: S1–S3 around the LAD and D1–D3; R: the RMA around the RCA; N: SN
  and the conus around the RCA and LCx), the measure is the 95th percentile of the distance from the host of the
  group's drawn voxels that lie outside the host.
  - It is pooled over voxels, as F-A21 words it.
  - It needs ≥ 10 D54 reads drawing the group.
  - It is rounded up to 0.5 mm and clamped to [8, 25] mm.
- **It applies to ImageCAS-X and D56 reads only.** A D54 read has no band: there the undrawn classes are absent.
- **A group none of whose classes trains gets no band** (`width_mm: null`), and its classes are in no set.
- **Distance window.** Distances are exact below 26 mm. A host voxel outside the window is ≥ 26 mm from every drawn
  voxel, and the clamp is 25 mm, so the window changes no frozen number.

### 2.5 L1r, L2d and K1r under D54

**Unchanged on the locked 100** (F-A30). The look scores predictions against ImageCAS-X's references, which D54 does
not touch. D54 changes only **which reads re-check the numbers**: D54 reads. Their drawn stage-2 classes are the
stand-in for a reader-level model, and their own vessels are the trunk it is measured on.

| Number | Statistic on the reads | Frozen rule |
|---|---|---|
| **L1r's 3 mm** | Each drawn stage-2 component's **ostium run**: the longest of the shortest paths along the tree's skeleton inside the child between two trunk segments outside it, entered from ≥ 2 sides. A child at the trunk's end is no run | 3 mm stays if the 99th percentile is ≤ 3 mm. Otherwise it is that percentile rounded up to 0.5 mm. **Above 6 mm: STOP** (the 10 mm thief would no longer stand far above it) |
| **The 0.02 of L1r and K1r** | Per D54 read and parent group: stolen centreline in runs > R, over the trunk's skeleton length outside every drawn child, plus the runs. L1r: 2 000 draws of 100 reads, each with a one-sided 1.25 % upper bound from 500 inner resamples. K1r: 2 000 draws of 20, pooled. A false fail is any group above the line | The first of 0.02, 0.025, 0.03, 0.035 and 0.04 where both false-fail rates are ≤ 0.05. **None: STOP.** The thief takes 0.09–0.14 |
| **L2d's 30 mm** | Per D54 read, the largest gap from a stage-2 26-component (≥ 20 voxels) to every other coronary voxel (any class, other stage-2 pieces included); KD-tree on surfaces, exact below 51 mm | With p(D) the share of reads with a gap > D, D is the first of 30, 35, 40, 45 and 50 mm with P(Binomial(100, p(D)) > 5) ≤ 0.05. **None: STOP.** Septal lengths are printed: Round 3 §7's 40 mm trigger |

**K1r keeps L1r's statistic** (F-A30). Its line is frozen with L1r's because they are one statistic. The
20-read draw is the fit-check size. A K1r line above 0.02 can only be raised by the reads, never set by a look.

### 2.6 The read counts each class needs

| Rule | Value |
|---|---|
| **Positives** | ≥ **30 patients** with the class drawn in a D54 read, from ≥ 3 sources with ≥ 5 each (F-A23). 45 for a class named in `--raised`, after a near-miss failure (F-A23, D55 Q-F2-2's revisit rule) |
| **Negatives** | Every D54 read is a negative for each class it does not draw, so negatives come with the positives. No separate count |
| **Floor** | Detection × naming ≥ 0.6 on ≥ 10 patients with two D54 reads of one volume, scorer of record, both directions. Each stage-2 class is scored in an unused scorer slot (S1–S3 → 5–7, SN/Conus/RMA → 8–10); stage-1 branches are folded into their vessel. Pieces < 20 voxels are dropped, as in the look |
| **Train** | counts **and** floor |
| **Not counted** | D35 patients (they are S's scoring set), A34 reserve patients and sealed patients. Each is excluded by name before any file is opened |
| **Printed (D56)** | The number of D56 (branchless) reads, D54 reads, quarantined reads and reads with specks. The **absent share among D54 reads of D1, OM1 and PDA**, beside ImageCAS-X's own on the 620: D1 0.015, OM1 0.129, PDA 0.019 (`Delta/j1f_r3/census620.jsonl.gz`). All 14 branch classes are in the JSON |

**A suspect absent share is reported, not gated.** A D54 absent share far above ImageCAS-X's (for example, D1 absent
in 30 % of D54 reads against 1.5 % in ImageCAS-X) means readers draw some branches and skip others. Under D54 that
teaches false negatives. D56 asks for the share to be printed, not acted on. If it is large, the PM may ask readers to
finish groups; I propose no automatic rule, because any line would be set after seeing the reads.

## 3. D55 in stage 2: the plan as it now stands

| D55 | Stage 2 |
|---|---|
| **Q-F2-1 yes** | The 150 sealed pool patients are read in extended mode. Their extended classes are scored **once, inside D27's single acceptance look**, as a report with n and CI by the scorer of record. **Never** earlier, never deciding J1F-2, never setting the band or a threshold. **The freeze refuses** an export with any sealed-pool read and an `--acceptance-scoring` export (§4.2). |
| **Q-F2-2 no** | **No J1F-B.** Fir's order is a1 and a2 (released together, Q-F3-2), then J1F-2 when the freeze says a class trains. F-A23's thresholds stand. If a J1F-2 class fails S or L with its count within 1.5× of its threshold, its threshold rises to 1.5× (`--raised`), and Q-F2-2 is revisited then |
| **Q-F2-3 yes: F-A32 in force** | Stage 2 inherits it. See the readings below |

**J1F-2's readings under F-A32.** J1F-2 replaces "the shipped stage-1 model" (F-A22's V′). Since T_L can ship, that
model may be F, T or T_L, so J1F-2's look names its readings to match. They are pre-registered in the ledger before
anything is scored, as F-A32 does for J1F-A.
- **Warm start:** always a1's network. It is the only 1-F network, whatever reading shipped. New heads come by parent
  copy: S1–S3 from the LAD; SN, Conus and RMA from the RCA.
- **Decode:** `decode` writes **G′**, the stage-2 name maps:
  - within {LAD, D1–D3, S1–S3};
  - within {LCx, OM1, OM2, Ramus, PDA, PLB, SN};
  - within {RCA, PDA, PLB, SN, Conus, RMA}.

  It writes F′ beside them, exactly as F-A31 writes F and G.
- **The readings:**
  - **F′**: J1F-2's own decode.
  - **T′**: G′ selected by Janus 0's territory. Pre-registered only if T shipped.
  - **T_L′**: G′ selected by Janus 1-L's shipped map. Pre-registered only if T_L shipped.
- **V′:** V's four clauses against the shipped stage-1 reading's own locked maps (F, T or T_L). Reported against
  Janus 0 too.
- **The verdict:**
  - If F shipped, V′ is on F′ against F.
  - If T or T_L shipped, V′ is on F′ against it. If F′ fails V′, the matching T′ or T_L′ ships, provided B′, L1r, L2d
    and S pass on it. These are F-A32's rows with "Janus 0" read as "the shipped stage-1 model".
  - Nothing new is adopted by V′. The shipped vessels are already adopted.
- **One look.** The ledger already allows J1F-2 as look 2 and refuses a third (`ledger.py`). The swe adds J1F-2's
  reading list.

## 4. The freeze procedure

### 4.1 The script

`experiments/Delta/j1f_r4/j1f2_freeze.py` (with `j1f2_labels.py`) computes from **one** SegQueue14 export:
- each read's form;
- the band per group (§2.4);
- R, the line, and L2d's D (§2.5);
- the counts and floor (§2.6);
- the D56 counts and absent shares.

It writes `j1f2_freeze.json`: the frozen block, every aggregate and the sha256 of each input file. It holds **no
per-read rows and no image data**. The per-read rows go to `j1f2_freeze.json.reads.jsonl`, which stays local and is
never posted.

The **frozen block** (with `frozen_sha256`) is:
- `band_mm` {S, R, N};
- `L1r_run_mm`, `L1r_line`, `K1r_line`, `L2d_mm`;
- `trained` (the stage-2 classes);
- `read_thresholds`;
- `stop` (empty unless a rule hit its cap).

It is deterministic: fixed salts, sorted reads, a seeded generator.

### 4.2 Refusals and exclusions (before any mask is opened)

| Input | Action |
|---|---|
| Any read of a D27 sealed pool patient (`segtrain.pool_seal`, seal hash checked, patient rule included) | **REFUSE** (exit 3). D55 Q-F2-1 |
| A manifest whose pool-seal mode is `acceptance` (`--acceptance-scoring`) | **REFUSE** |
| A `--four-class` export, or a directory that is not a segqueue14-export | **REFUSE** |
| A read name holding a locked-100, sealed ImageCAS-X or quality-0 id (the D45 split through `trillium/janus1f`'s own `split.load()`, pinned) | **REFUSE**. This guards 620-derived stand-ins and any ImageCAS-X material |
| D35 decision patients (`configs/segqueue14/decision-set-2026-10.json` once #116 freezes it, else `Delta/r10/d35_decision_set_proposal.json`); A34 reserve patients (the seal's extension order less D35); the annotator benchmark | **Excluded and counted** |
| No D35 file | **REFUSE** |
| The scorer is not `5221032f…2e5b` | **REFUSE** |

### 4.3 Tested on 620-derived stand-ins

`make_standins.py` builds a SegQueue14-shaped export from 40 of the 620 (no pool read exists here):
- four-class channels from the scorer's collapse (parent ∪ children, as a seed gives);
- stage-1 branch channels from `stage1_labels`;
- **synthetic** S1/S2, SN, Conus and RMA tubes (radius 0.6 mm, starting on the host's centreline, lengths 10–55 mm by
  hash, drawn beyond the seed);
- seven pre-registered read forms: D54 55 %, D54 without stage-1 branches 10 %, D56 plaque only 10 %, D56 speck only
  5 %, residue 5 %, four-class 10 %, D54 with a stray far island 5 %;
- 15 second reads (lengths × 0.7–1.1, radius 0.5/0.7, one tube dropped half the time, stage-1 branches dilated or
  eroded one voxel);
- four pseudo-sources;
- a few reads ticked complete, to show that ticks are ignored.

**`test_freeze.py`: ALL PASS** (`test_freeze.log`). Script `1242b785…1c5b`, labels `506930b2…0504`, scorer of
record `5221032f…2e5b`.

| Check | Result |
|---|---|
| Self-tests (rules, ostium runs, gaps, the refusals) | pass |
| Forms | **51 of 51 reads** get the form they were generated as: D54 41, D56 7 (5 plaque only, 2 speck only), four-class 2, quarantine 1 (the residue read). 8 ticked reads are seen and ignored |
| Determinism | the second run's `j1f2_freeze.json` is **byte-identical** (sha256 `865153fa…7146`) |
| Counts | S1 30/30 patients from 4 sources, floor 0.762 on 11 pairs → **trains**. S2 13, SN 14, Conus 23, RMA 26, S3 0 → not trained |
| Floor | detection × naming 0.71–0.88 on 5–11 pairs (the second reader drops one tube half the time) |
| Band | S: p95 25.0 mm → **25.0** (S1 trains); R and N: no class trains → null |
| L1r run | 125 ostium runs, p99 3.75 mm, max 8.7 mm → **4.0 mm (raised)**. The synthetic tubes sometimes leave the trunk at a shallow angle |
| L1r / K1r line | false fail 0.000 / 0.000 at 0.02 → **0.02 kept** |
| L2d | **6 of 41 D54 reads carry a planted far island** → dirty share 0.146 at every D → **STOP**, as it should. Without those 6 reads (`standin_freeze_clean.json`): dirty share 0.000 → **30 mm kept**, no STOP |
| Septal lengths | p95 36.0 mm, max 38.1 mm (the generator's range); none over 40 mm |
| Absent shares (D56's print) | D1 0.171, OM1 0.220, PDA 0.171 among D54 reads, against 0.015 / 0.129 / 0.019 in ImageCAS-X. The cause is the generator's 10 % "D54 without stage-1 branches" form, and the print exposes it |
| Refusals | a sealed-pool read → exit 3 `REFUSE … D27`; a locked-100 id → exit 3 `REFUSE … D45`; both before any mask is opened. The `--acceptance-scoring` refusal and the D35 exclusion are in the self-test |

**One rule was changed by this test, before any real read exists.**
- The first run quarantined a correct read: a real ImageCAS-X OM1 is 0.78 of its LCx channel.
- So the residue line moved from 0.6 to 0.9 (§2.2).
- After the change, the stand-ins' forms are 51 of 51.

**What the stand-ins do and do not test.** They test the procedure:
- every form is assigned as generated;
- every rule runs end to end and gives its frozen value;
- the floor's pairs are scored by the scorer of record;
- the refusals fire;
- the output is reproducible.

**The stand-ins' numbers are not the freeze's numbers.** The tubes are straight and the readers synthetic. The freeze's
numbers come only from the lead's run on the real export.

### 4.4 The lead's commands

**When:** once the queue's extended reads look enough for a class to train. The freeze's own counts decide that; a
run that trains nothing changes nothing and may be repeated later. **Each run is posted.** The run that J1F-2 is
submitted on is the one whose sha256 the J1F-2 ruling pins. No GPU.

On the Girder host (the export stays there; nothing moves to a cluster):

```sh
# 1. export: second reads as <case>__r2; sealed pool reads left out (the default); every read's own classes
segqueue14-export --out /srv/segqueue14/export-j1f2 --replicas all

# 2. the freeze, from a dev checkout with its venv (numpy, scipy, nibabel, scikit-image; `pip install -e .`)
cd <dev checkout> && git pull --ff-only
python experiments/Delta/j1f_r4/j1f2_freeze.py --selftest      # expect: j1f2_freeze selftest ok
python experiments/Delta/j1f_r4/j1f2_freeze.py --export /srv/segqueue14/export-j1f2 \
    --out $HOME/j1f2/j1f2_freeze.json --np 8
sha256sum experiments/Delta/j1f_r4/j1f2_freeze.py experiments/Delta/j1f_r4/j1f2_labels.py $HOME/j1f2/j1f2_freeze.json
```

- Add `--raised S1,...` only after a near-miss J1F-2 failure (F-A23).
- Each worker peaks near 3 GB. Use `--np` ≤ free memory / 3 GB.
- On the stand-ins a read takes about 25 s and a pair of reads about 70 s, so 300 reads with 50 pairs take about 25 minutes at `--np 8`.

**Post on #303:**
- the printed block, from `J1F-2 FREEZE` to `sha256`;
- the three `sha256sum` lines;
- `j1f2_freeze.json` (aggregates only).

**Never post** `j1f2_freeze.json.reads.jsonl`, a mask or a CT.

**Exit 3 (`REFUSE`):** post the one line and stop; the PM finds the cause. A `STOP` in the frozen block: post it; the
PM brings it to a round. No number is chosen by hand.

### 4.5 What the J1F-2 ruling then does

It checks that the posted script and labels hashes are this PR's. Then it copies the frozen block byte for byte to
`configs/janus1/j1f2_frozen.json` and pins its sha256 in the stage-2 launcher. No number in it is set by judgement. If a
STOP fires, the cap that fired is what the ruling must re-argue.

## 5. Round 3 §5, item by item

| §5 item | Answer |
|---|---|
| 1. Re-set the band per class group from the trainable extended reads; post it with its sha256 | `band_mm` in the frozen block, from D54 reads (§2.4); `frozen_sha256` and the file's sha256 are printed |
| 2. Re-check L1r's 3 mm, L2d's 30 mm and K1r's 0.02 on the same reads | Three rules with caps and STOPs (§2.5), in the same script and on the same D54 reads |
| 3. Confirm each class's read count and inter-read floor with the scorer of record | §2.6. The floor is `score_case` of the pinned scorer, reader against reader |
| 4. Apply Q-F2-1's and Q-F2-2's answers | §3. The seal is refused by the freeze and scored only in D27's look; no J1F-B; the 1.5× rule via `--raised` |
| 5. Re-derive F-A27's lines if a measured second-reader branch study exists before J1F-A is submitted | **None exists.** No second-reader ImageCAS-X branch study has been posted, and D22 keeps ImageCAS-X un-re-annotated. The pool's double D54 reads measure readers on **pool** CTs, under SegQueue's seed, so they are not F-A27's ImageCAS-X analyst model. F-A27 stands. If such a study arrives before J1F-A is submitted, F-A27's rule is re-run as Round 3 §7 says |
| Brief: D54/D56 in labels, loss, band, thresholds, L1r/L2d/K1r, counts | §2.1–§2.6 |
| Brief: what counts as drawn | §2.2 |
| Brief: D55 as it stands | §3 |
| Brief: the freeze procedure and command | §4 |
| Brief: convergence | §7 |

## 6. The stage-2 spec for the swe (a diff against `trillium/janus1f`)

It builds on J1F-A's guards; nothing in J1F-A changes.

| Part | Spec |
|---|---|
| Dataset | **Dataset 720 = the 620 + the J1F-2 reads** (D54 and D56 forms only), all through `split.refuse_training` for ImageCAS-X ids and `pool_seal.apply(REFUSE)` for pool names. D35, reserve and quarantined reads are refused by name. The locked 100 is never in it (F-A29) |
| Labels | A **set id** per voxel (uint8), with `j1f2_sets.json` mapping each id to its uint32 bitmask over the 19 classes. Ignore is max + 1 on disk (F-A29's rule). `prep` writes ids with `j1f2_labels` (D54/D56) and F-A21's table (ImageCAS-X), using the frozen band |
| Trainer | `nnUNetTrainer_janus1f2`: marginal CE plus per-sample leaf-Dice over sets (F-A21's three CPU tests), `batch_dice` False asserted, deep supervision on set ids (nearest-neighbour downsampling) |
| Heads | 19 outputs; a1's 13 copied bitwise; S1–S3 ← LAD and SN/Conus/RMA ← RCA by parent copy; the step-0 identity is that F′ at step 0 equals a1's F |
| Classes | only `trained` from the frozen block; every other stage-2 class is removed from every set (§2.3) |
| Fit check | K1r on the 20 fit-check training cases at each check, with the frozen run length and line; `LEAK` above the line at the last check |
| Decode | F′ and G′ (§3), marker, chunk hygiene as F-A20/F-A31 |
| Collect | the ledger's look 2 with readings F′ (+ T′ or T_L′ per what shipped); V′, B′, L1r, L2d and S with the frozen numbers; the frozen block's sha256 is pinned, as the four J1F-A pins are |
| Self-tests | a D54 read's sets (child over parent; undrawn → {bg}); a D56 read's sets; a quarantined read refused; a sealed name refused; a set-id round trip through nnU-Net's resampling; the frozen file's hash |

## 7. Convergence

**Stage 2's shape and procedure can be ruled converged now, with only its numbers left to the freeze.**
- **Shape.** The labels (§2.3), the loss (F-A21, unchanged), the heads, the gates (F-A30) and the look (F-A22 with F-A32's
  readings, §3) are written for every read form D54 and D56 create. No D-number is open.
- **Procedure.** The numbers come from one script with a pinned hash. It has a rule and a cap for each number, a STOP for
  each cap, and refusals for the seal and for every protected set. It is tested end to end on stand-ins and reproduces
  itself byte for byte. Nothing is chosen by hand after the reads are seen.
- **What is left is data and a build**, not a decision:
  1. the lead's freeze run on the real export;
  2. the swe's stage-2 build (§6).
- **What would reopen it:**
  - a STOP in the frozen block;
  - D54 absent shares that the PM judges too high to train on (§2.6). That is a reader-instruction question, not a
    plan question;
  - a change to D54 or D56.

## 8. Cost

| Job | GPU-h | When |
|---|---|---|
| The freeze | 0 (CPU, ≈ 25 min per 300 reads at 8 cores, ≈ 3 GB per worker) | when counts look close; repeatable |
| J1F-2 | ≈ 15 | after the freeze trains ≥ 1 class and the swe build |
| J1F-B | 0 (not run, D55) | — |

## 9. What would change this plan

| Observation | Then |
|---|---|
| The freeze writes `STOP` | That number goes to a round; nothing trains |
| The freeze trains no class | Nothing is submitted; re-run as reads arrive |
| D54 absent shares of D1, OM1 or PDA far above ImageCAS-X's | Reported (D56); the PM may ask readers to finish groups; the rule does not change without a D-number |
| Many quarantined reads | The residue rule's two numbers are checked against them by the PM; the reads are reworked, not retrained |
| The judge reads D54 as keeping old ticks as absence in branchless reads | One line in `classify`; the freeze's other rules are unchanged |
| A J1F-2 class fails with its count within 1.5× of the line | `--raised`; Q-F2-2 is revisited (D55) |
| T_L shipped from J1F-A | J1F-2 pre-registers T_L′ (§3) |

## 10. Proposed amendments

| # | Amends | Change |
|---|---|---|
| F4-1 | F-A21 "Extended reads", Master plan §4 | Replaced by §2.3: D54 / D56 / quarantine forms; ticks not read; materials dropped as D46 Q8 |
| F4-2 | F-A21's band; F-A11/F-A23's counts and floor | Measured on D54 reads only; the band applies to ImageCAS-X and D56 reads only |
| F4-3 | D56 | "Drawn" is §2.2's rule (20 voxels, 2 mm, seed residue quarantined, specks ignore) |
| F4-4 | F-A30, F-A21, F-A23 | The freeze is `j1f2_freeze.py` with §2.5's rules and caps. Its frozen block is copied to `configs/janus1/j1f2_frozen.json` and pinned |
| F4-5 | F-A22 (V′), F-A32 | J1F-2 warm-starts from a1, writes G′, and pre-registers T′ or T_L′ to match what shipped (§3) |
| F4-6 | §5 item 5 | No second-reader study exists; F-A27 stands |
| F4-7 | convergence | Stage 2's shape and procedure are converged; its numbers are the freeze's |
| — (swe) | `collect` | Refuse `J1F_Q_F2_3=no` now that D55 answered it (§1) |

## 11. Evidence and code (`experiments/Delta/j1f_r4/`)

| File | What |
|---|---|
| `j1f2_labels.py` | Stage-2 label sets: `classify` (drawn, specks, residue, form), `sets_D54`, `sets_D56`, the band sets; self-test |
| `j1f2_freeze.py` | The freeze (§4); `--selftest` covers the rules, ostium runs, gaps and the four refusals |
| `make_standins.py`, `fetch_standin40.py` | The 620-derived stand-in export (§4.3) |
| `test_freeze.py`, `test_freeze.log` | End to end on the stand-ins, forms, determinism, refusals |
| `standin_freeze.json`, `standin_freeze_clean.json` | The stand-in runs' outputs (aggregates; stand-in names only), with and without the planted far islands |
| `dice_terms_r4.py`, `dice_terms_r4.json` | §2.3's table |
