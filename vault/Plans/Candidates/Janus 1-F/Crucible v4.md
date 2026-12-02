---
tags: [plans, candidate, track-1F, round-4, janus-1F, stage-2, J1F-2, D54, D55, D56, freeze, band, leakage-gates, fir]
author: Crucible
track: Janus 1-F
round: 4
version: 4
updated: 2026-11-28
issue: christianGRogers/Asclepius#303
---

# Crucible v4 (Janus 1-F): with D54 and D56, stage 2's labels need no complete groups, its loss finally punishes a head that eats its parent, and one frozen script turns a SegQueue14 export into every J1F-2 number. Stage 2's shape and procedure can be ruled converged now

**Status of the inputs.**
- **The plan in force is Delta v3, as amended by F-A27 to F-A36** ([[Janus 1-F Round 3]]), on top of F-A1 to F-A26
  and D47. Stage 1 (J1F-A) is ruled converged. This candidate answers Round 3 §5 and the round-4 brief, all about
  stage 2 (J1F-2).
- **Binding:** D45 to D50, and the three decisions made since round 3:
  - **D54:** in an extended read, an undrawn branch class is confirmed absent;
  - **D55:** every Round 3 §6 answer is as recommended;
  - **D56** (2026-11-28, arrived mid-round): an extended read with **no** branch drawn is trained as a four-class read
    for stage 2's branch labels. Where at least one branch is drawn, D54 applies as written. The freeze prints the
    number of such reads and the D1, OM1 and PDA absent shares.
  - Nothing here contradicts any of them. D56 settles the question I would have asked (it was my Q-F4-1 too, option
    B), so §7 no longer asks it.
- **What has run since round 3:**
  - the J1F-A launcher is on dev (`trillium/janus1f/`, #393). Stage 2 builds on its pins, its scorer copy and its
    refusal style;
  - nothing has run on Fir for 1-F; no extended pool read exists that this round may open.
- **Data used:**
  - the ImageCAS-X label files of **40 D45 training cases**, chosen by smallest
    sha256(`asclepius-j1f-r4-crucible-standins:` + id) from `configs/janus1/split-2026-11.json`'s `train620`, with its pin
    (`1350cb1f…1152`) asserted, and fetched by range request (`fetch_standin_cases.py`). No other member of the zip was
    read;
  - names only from the seal file, the D35 list and the pool list, for the guards and their tests.
  - No CT, no locked-100 label (counts only, as committed), no sealed, quality-0 or D60 file, no TotalSegmentator
    twin, no pool read, no model output. Nothing ran on Fir, SciNet or Trillium.
- **Independence.** I did not read the other round-4 candidates of this track, their notes or their branches. One
  `grep -l` for the word "complete" over `experiments/*/j1f_r*` listed three file **names** under
  `experiments/Atlas/j1f_r4/`, which had merged to dev. I opened none of them. D56's text names "Atlas v4's
  Q-F4-1"; I read D56 itself, nothing of Atlas v4.
- **Code:** `experiments/Crucible/j1f_r4/`. **Experiments note:**
  [[Crucible - Janus 1-F round 4, D54 in stage 2 and the J1F-2 freeze script]].

## 0. Thesis

1. **Every complete-group dependency is found and replaced (§1.1).** There are four in the plan text (F-A11, F-A21,
   master plan §4, and D47 Q3 as cited) and two in experiment code (Foxtrot's `dice_terms.py` and my own round-2
   `dice_toy.py`). No training or launcher code reads `completeGroups` (`grep` over `src/segtrain`, `tools`,
   `trillium`: 0 hits). The SegQueue export still writes the field; nothing downstream may use it.
2. **D54 turns an extended read into a fully labelled read (§1.2).** One function, `d54_target`, defines the stage-2
   training label from an extended read:
   - one claim is that class;
   - a branch over its own parent is the branch (D47 Q4);
   - any other overlap is ignore;
   - materials are dropped first;
   - an undrawn class is simply absent, with no set and no band.
   So marginal CE and leaf-Dice reduce to plain CE and Dice there. They are still needed for ImageCAS-X's background
   band and for four-class and branchless reads (D56).
3. **That change matters to the loss, measured on real geometry (§1.2, `dice_terms_d54.py`).** On 10 training patches,
   with Foxtrot's round-2 scenarios re-run:
   - **a head that eats its parent** (S1 at 0.5 over the whole LAD group) cost **nothing** under the old untick
     labelling: Δ leaf-Dice 0.000 on S1 and on the LAD group, Δ CE 6 × 10⁻⁵. Under D54 it costs **+0.37** on S1,
     **+0.37** on the LAD group and **29×** the CE;
   - **a phantom septal** painted where the read drew none costs 3.5× more leaf-Dice and 5× more CE;
   - **a missed septal** costs about the same either way (+0.52 vs +0.63).
   - Under the old labelling the LAD group had **no Dice term at all** in an extended read (all its voxels were sets).
4. **D54 leaves L1r, L2d and K1r as statistics, but makes their re-check exact (§1.4).** They are measured on
   ImageCAS-X (locked 100, fit-check 20) and do not change. What D54 changes is the evidence: under D54 a branch-drawn
   extended read is a complete "correct prediction". So the freeze can measure, on the reads themselves:
   - how long a correct ostium's run over its parent's centreline is (L1r's 3 mm);
   - how far a correct drawn piece sits from the rest of the tree (L2d's 30 mm);
   - and what a read-faithful model scores on L1r/K1r (the 0.02).
5. **Read counts gain negatives; the floor must gain presence (§1.5).**
   - Under D54 every branch-drawn extended read is a negative for each class it leaves undrawn. The count line stays
     on **positives** (≥ 30 patients from ≥ 3 sources with ≥ 5 each), and the negatives are printed.
   - A reader who skips a class now **teaches its absence**. So the inter-read floor adds **presence agreement
     ≥ 0.6** beside detection × naming ≥ 0.6. A pair where one reader draws SN and the other does not is a
     disagreement now, not a missing label.
6. **D55 in stage 2 (§2):**
   - the sealed pool's extended reads never reach the freeze: it refuses an `--acceptance-scoring` export and any
     sealed patient, by patient, before opening a file;
   - there is no J1F-B;
   - T_L carries into J1F-2: the second look pre-registers F2 and the composite of the vessels stage 1 shipped with
     J1F-2's names. `decode`'s G maps gain the stage-2 classes, with **SN in the LCx set** as well as the RCA set.
7. **The freeze is one script, tested (§4).** `j1f2_freeze.py` reads one SegQueue14 export and writes the band per
   group (with its sha256), L1r's run length, the L1r/K1r line check, L2d's distance, the counts and the floor per
   class, the trainable list, and D56's printout, each by a rule fixed before any read exists. It stops, rather than
   guesses, when a rule has no answer.
   - `test_freeze.py` has 48 checks, **ALL PASS**. Each refusal is tested beside a twin that must pass.
   - On a 620-derived stand-in export (40 training cases, 56 reads) it runs end to end (exit 0, 26 min on 2 cores):
     the band clamps or re-sets per group, L1r's run length rises to 3.5 mm, L2d keeps 30 mm, S1 and S2 are
     trainable, and SN fails the floor on presence alone (§4.3).
8. **Convergence (§6): yes for shape and procedure.** Only the freeze's outputs remain, and each has a rule and a stop.

## 1. D54 in stage 2

### 1.1 Every rule, script and gate that depended on complete groups

| Where | What it said | Replaced by (D54; D56 for branchless reads) |
|---|---|---|
| D47 Q3 as used in F-A11 ("an extended read: drawn classes are singletons; parents depend on Q3's flag") | parent of an unticked group = {parent ∪ children} | **Every extended read with ≥ 1 branch drawn: the parent is a singleton**, an undrawn class is absent. **A branchless extended read (D56): {parent ∪ children}**, as a four-class read |
| F-A21, "Extended reads" bullet 1 | "a complete group's parent is a singleton; an unmarked group's parent is {parent ∪ children}" | the same replacement; no group is "unmarked" any more |
| Master plan §4, "Extended reads" bullet 1 | as F-A21 | as F-A21; text in §5 |
| Master plan, binding decisions, D47 line ("the 'complete' flags") | cited as in force for training | D54 withdraws the tick as a signal; D56 refines it. Cite D54 and D56 instead |
| `experiments/Foxtrot/j1f_r2/dice_terms.py` | the extended sample built "without D47 Q3's complete flag": LAD group → {LAD-group, S1}, background → band | `experiments/Crucible/j1f_r4/dice_terms_d54.py`: the same patches and scenarios, built both ways (§1.2). Foxtrot's file stays as the record of round 2 |
| `experiments/Crucible/j1f_r2/dice_toy.py` | an extended read "complete: every voxel singleton" as one of three toy sources | that source is now **every** branch-drawn extended read. The toy's conclusion (leaf-Dice ≡ Dice on singletons) is what D54 makes general. No re-run needed |
| `src/segqueue14/labels.py` (`COMPLETE_GROUPS`, the instruction text "Tick a branch group complete …"), `labelfile.py` (`SegQueue14_CompleteGroups`), the export's `read.json` `completeGroups` | the tick travels with a read | **Not training code.** D54 keeps protocol 21 accepting ticks. The freeze and `d54_target` **never read the field**. The caution about the pinned hash is below |
| `src/segtrain`, `tools`, `trillium/janus1f` | — | `grep -rn completeGroups\|complete_groups`: **0 hits**. Nothing to change |

**One D54 consequence reaches stage 1 (it changes no rule):**
- `src/segqueue14/labels.py` is one of J1F-A's four pins (F-A17, sha256 `5f69b5be…0a4b`), and `check` refuses any other
  hash.
- Its `EXTENDED_INSTRUCTIONS` still tells annotators to "tick a branch group complete". D54 removed the tick-boxes
  (SegQueue14 0.25.8, commit `01bf717`, which did not touch `labels.py`).
- A tidy-up that deletes that sentence from `labels.py` would move the pin and **stop J1F-A's `check`**.
- **Recommendation:** leave `labels.py` byte-identical until J1F-A's `collect` has run. Put any instruction wording
  in the Slicer module. If it must change sooner, the swe re-issues the pin with a test that `collapse_to_four` and
  `assign_contact_branches` give byte-identical output on the scorer's six fixtures. That is a ruling's call, not a
  silent edit.

### 1.2 Stage-2 labels and loss

**The stage-2 training label from an extended read with ≥ 1 branch drawn (`d54_target` in `j1f2_freeze.py`):**

| Voxel | Label |
|---|---|
| claimed by exactly one of the 4 vessels + 14 branches | that class |
| claimed by one branch and its **own** parent only (fixed parent; for SN, PDA, PLB the vessel the component leaves, by SegQueue's `assign_contact_branches`, D47 Q1) | **the branch** (D47 Q4) |
| any other multi-claim (two branches; a branch and a foreign vessel) | **ignore** (D40; 255 in the scorer, 19 on disk as max + 1, the F-A29 rule at 18 classes) |
| claimed only by a material (stent, plaques) | **background** (materials are dropped first, as D46 Q8 does for 1-L) |
| claimed by nothing | **background**, a singleton: no band set, because every undrawn class is confirmed absent (D54) |

- An **undrawn class** needs no rule: its channel is empty (D51 d sends an untouched seed copy as empty), so its
  voxels fall to the parent or to background.
- **A branchless extended read (D56)** and a **four-class read** are labelled as four-class reads for branches:
  - each vessel → {vessel ∪ its stage-1 and stage-2 children};
  - background in the band → F-A21's band sets;
  - materials and vessels are unchanged.
  `read_kind` classes every read as `branch`, `nobranch` or `four`. Only `branch` reads take `d54_target`.
- **ImageCAS-X's labels are untouched:** traced classes are singletons, and background in the band takes F-A21's sets.

**The loss is unchanged as a formula** (marginal CE + per-sample leaf-Dice, smooth 1e-5, `batch_dice` False,
F-A21). On a fully labelled read it reduces to ordinary CE and Dice. What D54 changes is what an extended read
teaches. `dice_terms_d54.py` runs Foxtrot's round-2 patches (64 mm around the proximal LAD, a 30 mm septal tube of
radius 0.6 mm, 10 training cases) under both labellings:

| Scenario (vs "A right": the septal predicted S1) | Old untick labelling: Δ CE | Δ leaf-Dice S1 | Δ leaf-Dice LAD group | **D54**: Δ CE | Δ leaf-Dice S1 | Δ leaf-Dice LAD group |
|---|---|---|---|---|---|---|
| B miss: the septal predicted LAD | 4.7e-4 | +0.631 | 0.000 | 4.7e-4 | +0.518 | +0.026 |
| **C sprawl: S1 at 0.5 over the whole LAD group** | **6.1e-5** | **0.000** | **0.000** | **1.79e-3** | **+0.372** | **+0.370** |
| F phantom: S1 painted on a 30 mm tube where the read drew none | 9.5e-5 | +0.034 | 0.000 | 5.1e-4 | +0.119 | +0.001 |

- **Without the tick, an extended read could not see the error that L1r exists to catch.** The LAD group's voxels
  were {LAD-group, S1}, so "S1 everywhere in the LAD" satisfied both terms. Under D54 the same error is the most
  expensive of the three.
- Under the old labelling the LAD group's leaf-Dice was 1.000 (no singleton target) in every scenario: **no Dice
  supervision at all**. Under D54 it is 0.085 on a right prediction.
- So D54 helps J1F-2 most where its leakage gates were aimed. The band still governs ImageCAS-X background, where
  septals exist but were never traced.

### 1.3 The band and the read thresholds

- **The band is for ImageCAS-X (and four-class/branchless) background only.** An extended read with a branch drawn
  has no band: its background is confirmed.
- **Its re-set source is unchanged and now clean:** F-A21's 95th percentile of the drawn stage-2 voxels' distance
  from their host, per group, from the trainable branch-drawn extended reads, ≥ 10 reads per group, clamped to [8, 25]
  mm. Every voxel a reader drew is drawn, and every class not drawn is absent, so the distribution is not cut short by
  "not looked for".
- **The freeze fixes the groups and hosts** (F-A21's table):
  - `LAD`: S1–S3 around LAD ∪ D1–D3;
  - `RCA`: RMA around the RCA;
  - `pRCA`: Conus and SN leaving the RCA, around the RCA's first 30 mm;
  - `pLCx`: SN leaving the LCx, around the LCx's first 20 mm from the LM.
- **"Reads weighted equally":** each read contributes its 101 distance quantiles, so a long branch does not outweigh
  a short one by voxel count. A group with < 10 reads keeps 15 mm, flagged `reset: false`. Its classes cannot reach
  30 positive patients in any case.
- **Read thresholds:** §1.5.

### 1.4 L1r, L2d and K1r

These are measured on ImageCAS-X maps (locked 100 for L1r and L2d, fit-check 20 for K1r). **Their definitions and
lines do not change with D54** (F-A30 stands). What D54 gives the freeze is a set of **correct predictions to
calibrate on**: a branch-drawn extended read, labelled by `d54_target`, is what a perfect J1F-2 would paint on that
case.

| Number | Measured on the reads | Rule (fixed in the script) |
|---|---|---|
| **L1r's 3 mm** | per read and parent group, the 26-connected runs of the group's centreline (skeleton of the whole tree, inside parent ∪ stage-1 children) that `d54_target` labels stage-2: the ostia painted over the parent (D47 Q4). Length = points × mean voxel side (Foxtrot's `runs`, as F-A30) | p99 of all runs ≤ 3 mm → **3 mm**; ≤ 5 mm → p99 rounded up to 0.5 mm; > 5 mm → **STOP** (5 mm is half the 10 mm thief run that L1r must still catch) |
| **L1r / K1r's 0.02** | the same statistic, read-faithful, pooled over patients, runs longer than the run length only; one-sided 1.25 % bootstrap upper bound (2 000 patient resamples, seed fixed) | upper bound ≤ 0.02 in each group → **0.02 kept** for L1r and K1r; otherwise **STOP** |
| **L2d's 30 mm** | per read, each stage-2 26-component (≥ 20 voxels): distance from it to every other coronary voxel of the read (all classes, other stage-2 components included); the read's largest | the smallest of 30, 40, 50 mm with ≤ 1 % of reads beyond it; none → **STOP**. Septal length p95 and the count over 40 mm (Round 3 §7) are printed |

- **Why ≤ 1 %:** L2d needs ≥ 95 of 100 clean cases. If 1 % of correct cases fail, P(≥ 6 fail in 100) ≈ 0.0005. At 2 %
  it is ≈ 0.016, at 3 % ≈ 0.08.
- **Test evidence (`test_freeze.py`, synthetic tubes at 0.5 mm):**
  - a correct child-over-parent septal paints a **2.5 mm** run over the LAD (under 3 mm);
  - a thief that calls 10 mm of LAD a septal paints **12 mm**;
  - a connected septal's gap is one voxel (0.5 mm), and a septal cut by an 8 mm gap measures **9.0 mm**;
  - each rule's branches (keep, raise, stop) fire on rows built to hit them.

### 1.5 Read counts each class needs

- **Positives:** trainable patients (not sealed, not D35, not the seal's reserve, not spacing-suspect) with the class
  **present** in a branch-drawn extended read: centreline ≥ 5 mm, the scorer of record's presence.
- **The line stays F-A23's:** ≥ 30 such patients from ≥ 3 sources with ≥ 5 each; 45 after a near miss
  (`--raised`).
- **Negatives** (D54's confirmed absences) are counted and printed per class, never required. They are plentiful by
  construction: every branch-drawn read is a negative for each class it leaves undrawn.
- **A branchless extended read or a four-class read counts for nothing here** (D56).
- **The floor (F-A23, amended for D54):** patients with two branch-drawn extended reads (a read and its `__r2`). For
  each class drawn in either read, the scorer of record (F-A28, unchanged, pinned) scores reader against reader in
  both directions through a **slot map**:
  - the eight stage-1 branches in their own values;
  - the six stage-2 classes in values 5–10;
  - every other branch folded into its parent by SegQueue's collapse.
  - The scorer's detection and naming do not depend on which slot a class sits in.
  - **Line:** ≥ 10 such patients, pooled named/pieces ≥ 0.6 (detection × naming), **and presence agreement ≥ 0.6**.
- **Why presence joins the floor:** under D54 a reader who does not draw a class says it is absent. Two readers who
  disagree on presence feed the trainer contradictory labels on the same anatomy. With complete groups ticked, that
  disagreement was "not looked for" and cost nothing. Now it is a training label.
  - The test row is 5 agreeing pairs plus 6 where one reader drew the class and the other did not.
  - Named/pieces is 1.0 there, so detection × naming alone **passes** it.
  - Presence agreement is 0.45, so the amended floor fails it.

### 1.6 Extended reads with no branch drawn (D56)

D56 decides this. The freeze applies it (`NO_BRANCH_POLICY = 'four'`) and prints what D56 asks. Measured on the 40
stand-in training cases (`nobranch_cost.py`), here is what D54 read literally would have done:
| Parent group | Branch share of its voxels (median) | of its centreline (median) |
|---|---|---|
| LAD (D1–D3) | 0.248 | 0.36 |
| LCx (OM1, OM2, Ramus, left PDA/PLB) | 0.439 | 0.495 |
| RCA (PDA, PLB) | 0.236 | 0.498 |

- Prevalence on the 40 (presence ≥ 5 mm): D1 0.975, OM1 0.925, PDA 0.975, PLB 1.000, D2 0.525, OM2 0.475, Ramus 0.20,
  D3 0.05. **0 of 40 cases have no branch at all.**
- Read literally, D54 on a branchless read would have labelled a quarter to a half of each parent group's lumen, and
  a third to a half of its centreline, as "parent, confirmed no branch". That would be wrong in 40 of 40 cases.
- So a plaque-only read, made "confirmed absent", would have labelled the reader's diagonals, marginals and PDA as
  their parent in nearly every case. That is the labels ImageCAS-X contradicts on the same anatomy. D56 avoids it.
- **The partly drawn read stays D54's** (D56: "at least one branch class drawn"). An annotator who draws only septals
  makes D1 "absent".
- The printed D1/OM1/PDA absent shares are the monitor. With ImageCAS-X's prevalence at 0.985 (D1), 0.87 (OM1) and
  0.98 (PDA) on the 620, an absent share far above 0.02–0.13 says readers skip classes they could draw.
  - The plan names this as a **report** before J1F-2 is submitted, not a stop. D56 chose to print it, not to gate on
    it.
  - The floor's presence agreement (§1.5) is the gate that catches it per class.

## 2. D55 in stage 2: the plan as it now stands

| D55 answer | What it means for J1F-2 |
|---|---|
| **Q-F2-1 yes** | The 150 sealed pool patients are read in extended mode. Their extended classes are scored **only inside D27's single acceptance look**, as a report with n and CI by the scorer of record. They never decide J1F-2, never set the band, a run length, a distance or a read threshold. **Enforced by the freeze:** it refuses (exit 3, before any file of the case is opened) a sealed patient's volume, any other volume of that patient, its `__r2`, an export written with `--acceptance-scoring`, an export with no pool-seal record, and one whose seal hash is not D27's (`test_freeze.py`, 6 refusal checks beside a clean tree that passes) |
| **Q-F2-2 no** | **No J1F-B.** Fir's order: a1, a2 (D55 Q-F3-2), then J1F-2 when §1.5's counts and floor are met. Revisit only if a J1F-2 class fails S or L with its count within 1.5× of its line (F-A23); the freeze's `--raised` then carries the 1.5× line |
| **Q-F2-3 yes, F-A32 in force** | Stage 1 may ship **F**, **T** or **T_L**. J1F-2 starts from the stage-1 **network** (its heads by parent copy), but its V′ must be read against **the reading stage 1 shipped** (F-A22). So J1F-2's ledger pre-registers, before anything is scored, **F2** (its own vessels) and **the composite of the shipped vessel source with J1F-2's names**: T2 if T shipped, T2_L if T_L shipped, or if 1-L is adopted with its maps on Fir before J1F-2's `collect`. V′ compares F2 with the shipped stage-1 reading. F-A32's table chooses the reading, with V′ for V and B′ plus L1r/L2d for B. It is one look, and nothing new is adopted by the choice |

**What T2/T2_L need from `decode` (an amendment of F-A31 for stage 2 only):** G gains the stage-2 classes:
- within {LAD, D1, D2, D3, **S1, S2, S3**};
- within {LCx, OM1, OM2, Ramus, PDA, PLB, **SN**};
- within {RCA, PDA, PLB, **SN, Conus, RMA**}.

SN can leave the LCx (D47 Q1, about 20 % of SN arteries), so it must be nameable inside the LCx territory, exactly as
PDA and PLB are. Without it, a T2 composite would rename a left-sided SN as LCx.

## 3. Round 3 §5, item by item

| # | Item | Answer |
|---|---|---|
| 1 | Re-set the band per class group from the trainable extended reads, post it with its sha256 | `j1f2_freeze.py` writes `j1f2_band.json` and prints its sha256 (§1.3, §4). The band applies to ImageCAS-X and four-class/branchless background only (D54, D56) |
| 2 | Re-check L1r's 3 mm and L2d's 30 mm on the same reads, and K1r's 0.02 | The same script, three rules with stops (§1.4). D54 makes each read a correct prediction to calibrate on |
| 3 | Confirm each class's read count and inter-read floor with the scorer of record | Positives per F-A23, negatives printed; floor with the scorer of record through a slot map, **plus presence agreement ≥ 0.6** (§1.5) |
| 4 | Apply Q-F2-1's and Q-F2-2's answers | §2: the freeze refuses every sealed path; no J1F-B; the 1.5× rule is the only revisit |
| 5 | Re-derive F-A27's lines if a measured second-reader branch study exists before J1F-A is submitted | **None exists** (no extended read has been exported; ImageCAS-X has one reader per case). F-A27 stands; J1F-2's B′ uses it unchanged. If such a study arrives before J1F-A is submitted, F-A27's rule re-runs on it, as Round 3 §7 says. After J1F-A is submitted, it may inform only a later round |

## 4. The freeze procedure

### 4.1 The script

`experiments/Crucible/j1f_r4/j1f2_freeze.py`, **sha256 `f098ba2b3fa5182b14e71e9236ab199964943782bb387906df08139365f3b133`**. It imports the scorer of record from
`trillium/janus1f/lib/` (checked against `5221032f…2e5b`, which checks `tf1.py` and `labels.py` in turn), and
`segtrain.pool_seal` (checked against D27's `e71141b4…0690`). Every constant is module-level, so the hash freezes
every rule. If the judge adopts it, the swe copies it byte-identical to `trillium/janus1f/lib/j1f2_freeze.py` (same
depth, so its imports resolve unchanged) and J1F-2's `prep` imports `d54_target` from it: one converter, as F-A28.

**What it does, in order:**
1. **Screen, from names and the manifest only.** It refuses, exiting 3:
   - a scorer or `labels.py` off its pin;
   - no `manifest.json`;
   - a manifest not of kind `segqueue14-export`, not mode `exclude` with D27's seal hash, or written `--four-class`;
   - any sealed name, by patient (D27, D32, D33);
   - the annotator benchmark (D43) or an `ImageCAS__` name;
   - stand-in names in a real run, or real names in a `--standins` run.

   It excludes, counts and never opens: D35 decision patients (Delta r10's list, sha256 `1a75fe41…66b1`), the seal's
   extension-order reserve, and the 74 header-spacing-suspect volumes (their mm are wrong; D29).
2. **Per read:** `read_kind`. For `branch` reads: `d54_target`, presence and length per class, band quantiles per group,
   ostium runs per parent group, and L2d gaps.
3. **Per patient with two branch reads:** the floor, by the scorer of record.
4. **The rules of §1.3–§1.5,** then the trainable list (count **and** floor met), the D56 printout, and `stop`
   (non-empty → exit 4).
5. **Writes:**
   - `freeze.json`: every number, its inputs' counts, and the hashes of the script, the scorer, the seal, D35, the
     manifest and the band file;
   - `j1f2_band.json`;
   - `per_read.jsonl`: names and geometry summaries; no voxel data; stays on Fir.

### 4.2 Tests

`test_freeze.py` (no data: synthetic tubes and empty fake export trees): **48 checks, ALL PASS** (`test_freeze.log`).
- **`d54_target`:**
  - child over its own parent;
  - parent singleton;
  - background singleton;
  - two branches → ignore;
  - materials dropped, and material-only → background;
  - a PDA leaving the LCx, over the LCx → PDA.
- **`read_kind`:** four, branch and nobranch.
- **Geometry:** septal length, band p95, the correct ostium run (2.5 mm), the thief run (12 mm), and the L2d gap
  (0.5 mm connected, 9.0 mm with an 8 mm cut).
- **Each rule's every branch:**
  - band re-set, provisional and both clamps;
  - run kept, raised and stopped;
  - the 0.02 bound stopped;
  - L2d kept, moved and stopped;
  - counts met, raised and short of sources;
  - floor met, short of pairs, and failed on presence.
- **The screen:** 13 checks. Each refusal is tested on a tree that must refuse; the clean twin passes, and a D35 volume
  is excluded and counted. The sealed directories are **empty**, so a refusal that came after opening a file would
  crash instead of exiting 3.

### 4.3 The stand-in run (620-derived, CPU)

`make_standins.py` writes a SegQueue14 export from the 40 training cases: `Standin<A–D>__c####`, all 21 channels per
extended read, `read.json`, and a `segqueue.manifest` with a pool-seal record of mode `exclude`.
- The vessels and the eight traced branches are ImageCAS-X's.
- S1–S3, Conus, SN (off the RCA, or off the LCx in about 1 case in 4) and RMA are synthetic tubes painted child over
  parent. Each is left undrawn in some cases.
- 4 cases draw S2 in two pieces.
- 16 cases have a perturbed second read.
- 2 reads are branchless extended (plaque only), and 2 are four-class.

`j1f2_freeze.py --standins` on it:

**56 reads:** 52 branch-drawn, 2 branchless (D56), 2 four-class. 0 excluded, exit **0**. Wall time 26 min on 2
cores (`freeze_standins.out`, `freeze_standins/freeze.json`).

| Output | Stand-in value | Rule that fired |
|---|---|---|
| Band `LAD` (S1–S3) | **25.0 mm** (raw 30.4, 51 reads) | clamped above: the tubes are up to 45 mm long |
| Band `RCA` (RMA) | **25.0 mm** (raw 27.1, 35 reads) | clamped above |
| Band `pRCA` (SN, Conus) | **20.3 mm** (42 reads) | re-set |
| Band `pLCx` (SN off the LCx) | **19.3 mm** (13 reads) | re-set (≥ 10 reads) |
| Band file sha256 | `e4a8c427…a7bc` | printed for posting |
| L1r run length | **3.5 mm** (p99 3.21 mm, max 3.94 mm, 258 runs) | **raised**: p99 between 3 and 5 mm |
| L1r/K1r 0.02 | LAD 0 / LCx 0 / RCA 0.00075 (upper 0.0020) | kept |
| L2d | **30 mm** (largest gap 9.5 mm; 0 % of reads beyond 30) | kept. 20 septals over 40 mm, p95 46.2 mm: Round 3 §7's trigger, printed |
| D56 printout | 2 branchless reads; absent shares D1 0.000, OM1 0.058, PDA 0.019 | printed |
| Trainable | **S1, S2** | S1: 33 positives, 4 sources ≥ 5; S2: 30. S3 21, SN 27, Conus 28, RMA 27: under 30 |
| Floor, SN | detection × naming **0.667** (passes alone), presence agreement **0.50** | **fails on presence** (D54's amendment). S3 0.84/0.73, RMA 0.80/0.67, Conus 0.95/0.91 pass |

- **The L1r raise is a real finding about the stand-ins, not a defect.** A child drawn from its parent's centreline
  across a lumen of radius ≈ 1.5–2 mm paints runs up to 3.9 mm, above 3 mm.
  - The synthetic tubes start on the parent's axis, which is the worst case for D47 Q4's child-over-parent overlap.
  - Real reads that move the branch out of the parent at its wall will paint shorter runs.
  - The rule handles either: 3 mm is kept if the reads allow it; otherwise it moves inside [3, 5] mm, still well
    under the thief's 10–12 mm.
- **The floor's presence clause bites where it should.** The second readers dropped a class 15 % of the time. SN,
  with 10 pairs, kept detection × naming at 0.67 but lost presence agreement to 0.50. Under D54 those pairs teach
  contradictory absence.

- **What it shows:** the script runs end to end on the export layout, applies D56 to the branchless reads, and
  produces every number the freeze must post.
- **What it does not show:** the real numbers. The stand-in septals, SN, conus and RMA are straight tubes of chosen
  lengths, so their band and lengths are a sweep, not a measurement.

### 4.4 The lead's commands

The script reads an export, never the queue. It runs where the export sits, on CPU (0 GPU-h).

**1. On the Girder host,** once the counts look reachable (`segqueue14-export --dry-run` prints how many). Never
`--acceptance-scoring`, never `--four-class`:

```sh
segqueue14-export --out /srv/segqueue14/export-j1f2-freeze --replicas all    # leaves out sealed pool reads, says how many
```

**2. On Fir** (`fir.alliancecan.ca`, a login node for the fetch, inside `tmux`):

```sh
module load StdEnv/2023 python/3.11.5
source $HOME/icx14-venv/bin/activate
R=$SCRATCH/asclepius/repo
git -C $R fetch origin dev && git -C $R checkout dev && git -C $R pull --ff-only
segtrain scinet fetch --dest $SCRATCH/j1f2_export --remote <you>@<girder host>:/srv/segqueue14/export-j1f2-freeze
segtrain verify --root $SCRATCH/j1f2_export
srun --account=def-aso22 --time=6:00:00 --cpus-per-task=16 --mem=64G \
  python $R/experiments/Crucible/j1f_r4/j1f2_freeze.py --export $SCRATCH/j1f2_export --out $SCRATCH/j1f2_freeze --np 8
echo "exit $?"
sha256sum $R/experiments/Crucible/j1f_r4/j1f2_freeze.py $SCRATCH/j1f2_freeze/j1f2_band.json $SCRATCH/j1f2_freeze/freeze.json
```

- **Exit codes:**
  - **3** is a refusal; the reason is on stderr. Post it; fix the export, never the script;
  - **4** is a STOP; `freeze.json` `stop` says which rule. A ruling must decide; J1F-2 is not submitted;
  - **0** is a freeze.
- `--np 8` keeps memory under 64 G: a 21-channel read on a 512² × 300 grid is about 1.6 GB as booleans.
- If a J1F-2 class has already failed with a near miss, add `--raised <class>`.
- **Send back on #303:**
  - the stdout;
  - the three sha256 lines;
  - `freeze.json`. It holds counts, by-source counts and geometry quantiles, no voxel data.
- **Never send** `per_read.jsonl` or any volume.
- **When:** before J1F-2 is submitted (F-A21, F-A30), and never after. A second freeze on a later export replaces the
  first only if J1F-2 has not been submitted.

## 5. Stage 2 as it now stands (replaces master plan §4)

- **Loss:** marginal CE + leaf-Dice per sample, smooth 1e-5, `batch_dice: false` asserted (F-A21; Step T: False).
- **Labels by source:**
  - **ImageCAS-X (the 620):** stage-1 classes as traced (F-A28's converter). Background in the band → F-A21's sets:
    LAD and D1–D3 → {bg, S1, S2, S3}; RCA → {bg, RMA}; proximal RCA (30 mm) → {bg, RMA, SN, Conus}; proximal LCx
    (20 mm) → {bg, SN}; elsewhere {bg}. Traced voxels are never in a set.
  - **Extended pool read, ≥ 1 branch drawn (D54):** `d54_target`. Every class is a singleton; undrawn means absent;
    child over own parent is the child (D47 Q4); other overlaps are ignore; materials are dropped. No band.
  - **Extended pool read, no branch drawn (D56), and four-class pool reads:** each vessel → {vessel ∪ its children};
    background in the band → the sets above; materials and vessels unchanged.
  - **Excluded from training:** sealed pool (D27; scored only in D27's look, D55 Q-F2-1), D35, the seal's reserve,
    the benchmark (D43).
- **Band:** 15 mm until `j1f2_freeze.py` re-sets each of `LAD`, `RCA`, `pRCA` and `pLCx` (≥ 10 reads; p95, reads
  weighted equally; [8, 25] mm). Posted with its sha256.
- **Heads:** by parent copy from the shipped stage-1 network (S1–S3 ← LAD; SN, Conus, RMA ← RCA).
- **Train a class:** ≥ 30 positive patients from ≥ 3 sources with ≥ 5 each (45 after a near miss). Floor:
  detection × naming ≥ 0.6 **and** presence agreement ≥ 0.6 on ≥ 10 double-read patients, by the scorer of record.
- **No Job B** (D55 Q-F2-2).
- **During training, K1r:** L1r's statistic on the fit-check 20; above 0.02 at the last check → `LEAK`; the PM may
  cancel (F-A30).
- **Decode:** F2 plus G with the stage-2 classes (§2; SN in the LCx and RCA sets).
- **J1F-2's look** (the track's second; one-sided 1.25 %; readings F2 and the shipped vessel source's composite,
  pre-registered in the ledger, F-A32's table):
  1. V′ against the reading stage 1 shipped (Janus 0 reported);
  2. B′ on stage 1's shipped classes (F-A27's lines);
  3. L1r ≤ 0.02 with the frozen run length;
  4. L2d in ≥ 95 of 100 cases at the frozen distance;
  5. S on D35 (decide ≥ 30, report ≥ 20, else counts).
  - Failing V′ or B′: not adopted. A class failing L1r, L2d or S ships folded.
- **The freeze** (§4) sets the band, the run length, the distance and the trainable classes, or stops. It runs once
  before J1F-2 is submitted.

## 6. Convergence

**Stage 2's shape and procedure can be ruled converged now.**
- **Shape:** the loss, every label source (with D54 and D56 written as one function and one class rule), the heads,
  the gates and their definitions, the readings under F-A32, and the look are all fixed text. None waits on data.
- **Procedure:** one script with a hash, its tests, and the lead's exact commands turn an export into every remaining
  number. Each number has a rule for every outcome: keep, move within a pre-set range, or stop for a ruling.
- **Left to the freeze, by design:**
  - the four band widths;
  - L1r's run length (3–5 mm);
  - L2d's distance (30, 40 or 50 mm);
  - whether 0.02 holds (or a stop);
  - which of S1–S3, SN, Conus and RMA are trainable.
- **What would undo convergence:** a STOP from the freeze (exit 4), or a ruling that wants a different statistic,
  not a different number.
- **What a ruling must still do:** adopt the script by hash, and have the swe copy it into `trillium/janus1f/lib/` with
  the `labels.py` caution of §1.1.

## 7. Questions for the lead

**None.** D56 answered the only one (branchless extended reads); D54 and D55 answered the rest. Two recommendations
need no decision:
- keep `src/segqueue14/labels.py` byte-identical until J1F-A's `collect` (§1.1);
- run the export and freeze only when `segqueue14-export --dry-run` suggests ≥ 30 extended reads with branches. A
  freeze that finds nothing trainable is harmless but wastes a turn.

## 8. What would change this

| Observation | Then |
|---|---|
| The freeze exits 4 on L1r's run length (real ostia > 5 mm) | A ruling re-defines L1r's filter (for example, by radius); J1F-2 waits |
| The freeze exits 4 on 0.02 | Read-faithful theft exceeds the line: the ostium rule (D47 Q4) or the line needs a ruling |
| The freeze exits 4 on L2d (> 1 % of reads with gaps > 50 mm) | Readers draw distal pieces far from the tree. A ruling decides whether L2d measures the gap to the same class's pieces |
| D1/OM1/PDA absent shares far above ImageCAS-X's (0.02–0.13) | Readers skip classes; the floor's presence agreement will show which. A lead decision may follow; D56 chose to print, not gate |
| `labels.py` must change before J1F-A's `collect` | Re-issue F-A17's pin with the byte-identical collapse test (§1.1) |
| A second-reader branch study arrives before J1F-A is submitted | F-A27's rule re-runs (§3 item 5) |
