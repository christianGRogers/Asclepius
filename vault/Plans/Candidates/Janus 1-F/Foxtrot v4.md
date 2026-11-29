---
tags: [plans, candidate, track-1-F, round4, janus1-f, D54, D55, D56, stage2, freeze, partial-labels, convergence]
author: Foxtrot
track: 1-F
round: 4
version: 4
updated: 2026-11-29
issue: christianGRogers/Asclepius#303
---

# Foxtrot v4 (Janus 1-F): stage 2 rewritten on D54 and D56, the J1F-2 freeze as one frozen script that refuses the seal, and stage 2's shape and procedure ready to rule converged

**What this is.** Round 4's answers on stage 2 (J1F-2), on top of the plan in force (Delta v3 as amended by F-A1 to
F-A36) and D45 to D57. It answers [[Janus 1-F Round 3]] §5, items 1–5, and the round-4 brief: D54 and D56 in stage 2,
D55 in stage 2, the freeze procedure and convergence. Stage 1 (J1F-A) is ruled converged and is not reopened (§1).

**Evidence.** CPU only, on D45's 620 training labels (shard 0/8 of the fetch, 78 cases) and on committed per-case
counts: [[Foxtrot - The J1F-2 freeze as one script, tested on a 620-derived export, and D54's labels in the loss]].
Code: `experiments/Foxtrot/j1f_r4/`.

**Data rules kept.**
- Only training labels were fetched (`j1f_r3/fetch_620.py`, which asserts the 620's pin and requests no other member).
  The locked-100 numbers below are counts already in the record.
- No locked-100 label, sealed ImageCAS-X case, quality-0 case, D60 CT, TotalSegmentator twin, pool CT or pool read was
  opened. **No pool read exists in this container.** The freeze was tested on a stand-in export built from ImageCAS-X
  training labels with synthetic stage-2 branches, written under non-sealed pool names so the guards run unmodified.
- Nothing ran on Fir, SciNet or Trillium. Every job is the lead's (§4.4).

**Independence.** I read no round-4 candidate of this track, no `exp/j1f-r4-*` branch and no other advocate's
`j1f_r4` folder. One thing reached me without being opened: a repository-wide `grep` for the export command's name
printed one line each from `Atlas v4.md` and `Bridge v4.md`. Both lines were the same `segqueue14-export … --replicas
all` command as the wave-1 note's, which is where mine comes from. I read nothing else of either file. D56's own text
names Atlas v4's Q-F4-1; I used only what D56 says.

## 0. The answers in one table, and convergence

| Item | Answer | State |
|---|---|---|
| Stage 1 under D54, D55, D56 | **No change.** Stage 1 trains on ImageCAS-X only, which has no extended reads; D55's answers are already the launcher's defaults (§1) | Converged (round 3) |
| **D54/D56: what depended on complete groups** | Five places: F-A11's and F-A21's extended-read rule, the master plan §4 line, my round-2 `dice_terms.py`, and the "complete flags" item in the plan's D47 list. No code on dev reads the ticks for training. All are replaced by one rule in one file (`stage2_labels.py`) (§2.1) | Settled |
| **"Drawn" (D56)** | A branch channel of the exported submission with a 26-component ≥ 20 voxels whose centreline is ≥ 3 mm, and < 50 % of its voxels in a non-parent vessel channel. A seed copy (untouched or half-cut) and a speck are not drawn; their unclaimed voxels are ignore. Edits count on the exported submission only (the reviewer's revision if any, #331) (§2.2) | Settled |
| **Labels and loss** | Four-class and D56 reads: parent = {parent ∪ trained children}. D54 reads: every class singleton, parent singleton, undrawn branches absent read-wide. Materials dropped first. Ignore 19 on disk, sets as fixed codes ≥ 20. **D54 makes the loss see a sprawling septal** that round 2's unflagged sets let pass for free (§2.3) | Settled |
| **Band, L1r, L2d, K1r, read counts** | Band: from D54 reads only. L1r/K1r: run length re-checked on the reads' own ostial runs. L2d: on the reads' own component gaps. Counts: positives from D54 reads; floors from D54–D54 pairs; confirmed-absent counts printed (§2.4) | Rules settled; numbers at the freeze |
| **D55 in stage 2** | Q-F2-1 yes: sealed extended reads only at D27's single look, as a report; the freeze refuses any sealed patient. Q-F2-2 no: no J1F-B. F-A32 in force: J1F-2's look carries the same vessel-source table, against the shipped stage-1 vessels and, if adopted in time, 1-L's (§3) | Settled |
| **The freeze** | `j1f2_freeze.py`, one script, one command; refuses before opening; computes the band, L1r's run, L2d's distance, K1r's line, the counts, the floors and D56's line. **Tested on a 620-derived export: every refusal holds before a file opens; band, run (3 → 4 mm), gap (30 mm), floors and counts all computed; exit 4 (not ready: 2 sources with ≥ 5)** (§4) | Settled |
| Round 3 §5 items 1–5 | 1–3: the freeze. 4: §3. 5: no measured second-reader branch study exists; F-A27's lines stand, and the item closes when J1F-A is submitted (§5) | Settled |
| **Converged?** | **Yes: stage 2's shape and procedure can be ruled converged now.** What is left is numbers the frozen script prints and a stop table for every outcome (§6) | §6 |

## 1. Stage 1: nothing changes

**D54, D55 and D56 do not force a change in J1F-A.**
- **D54 and D56** are about extended pool reads. J1F-A trains on Dataset 719, ImageCAS-X's 620, through the scorer of
  record's `stage1_labels` (F-A28). No pool read enters stage 1.
- **D55 Q-F2-1** (sealed pool in extended mode) touches the seal's acceptance look, not J1F-A.
- **D55 Q-F2-2** (no J1F-B): J1F-A was never waiting for it.
- **D55 Q-F2-3** (T_L) is F-A32, already in the launcher: `J1F_Q_F2_3` defaults to `yes`, and `collect` applies the
  table when `J1F_JANUS1L_ADOPTED=1` (trillium/janus1f README, `collect`).
- **D55 Q-F3-1 to Q-F3-3** are the launcher's wait, the a1/a2 release and the build priority; all are on dev (#393).
- **D57** prioritises 1-L's launcher so that its verdict can land inside the 14-day window. Nothing in 1-F's spec
  moves.

## 2. D54 and D56 in stage 2

### 2.1 Every rule that depended on complete groups, and its replacement

| Where | Text that depends on "complete" | Replaced by |
|---|---|---|
| F-A11 (Round 1), label sets | "An extended read: drawn classes are singletons; parents depend on Q3's flag" | §2.3's kinds: D54 → singleton parents; D56 → four-class parents |
| F-A21 (Round 2), extended reads | "D47 Q3: a complete group's parent is a singleton; an unmarked group's parent is {parent ∪ children}" | the same |
| [[Master plan - Janus 1-F]] §4 | "a complete group's parent is a singleton, otherwise {parent ∪ children} (D47 Q3)" | the same; text in §7 |
| Master plan, binding list (D47) | "the 'complete' flags" | "D54 withdrew D47 Q3's ticks; D54/D56 decide absence" |
| `experiments/Foxtrot/j1f_r2/dice_terms.py` | its extended sample was built "without D47 Q3's complete flag", so the LAD group was {LAD-group, S1} | `j1f_r4/dice_terms_r4.py`: the same sample as D54 and as D56 (§2.3) |

**What does not depend on it, checked:**
- **No code on dev reads the ticks for training.** `grep -i complete` over `trillium/janus1f`, `src/segtrain` and my
  `j1f_r2`/`j1f_r3` finds only `dice_terms.py`'s docstring and unrelated uses of the word.
- **SegQueue still carries them.** `labels.COMPLETE_GROUPS`, `labelfile.COMPLETE_KEY` and `read.json`'s
  `completeGroups` stay: old reads have ticks and protocol 21 accepts them (D54). The stage-2 rule records them in
  `classify_read`'s output as `complete_groups_ignored` and never uses them. The self-test checks that a read's labels
  are identical with and without ticks.
- **D53's "a tick counts as work"** only decides whether a read is exported with 21 classes. A ticked read with no
  branch drawn is D56; with one drawn, D54. The tick itself changes no label.

### 2.2 What counts as "drawn" (D56)

D56 turns on one predicate: does an extended read draw a branch class? It is defined once, in
`stage2_labels.classify_read`, and the trainer and the freeze both call it.

**A branch class (one of D44's 14) is drawn in a read when all of these hold:**
1. **The read is extended.** It has 21 channels. A four-class read draws nothing.
2. **Minimum size.** Its channel has a 26-connected component of **≥ 20 voxels** (the scorer of record's
   `MIN_PIECE_VOX`) whose centreline is **≥ 3 mm** long (L1r's run length; the scorer's skeleton and length).
   - A smaller mark is a **speck**: a stray click, a brush touch. It says nothing about the branch.
3. **Not a seed copy.** **Less than half** of its voxels lie in a vessel channel (LM, LAD, LCx, RCA) other than its
   own parent or parents (SN, PDA and PLB: LCx or RCA).
   - An untouched copy of the whole-tree seed (D26, D51) holds the other territories, so it fails this.
   - So does a copy the annotator began to cut and left mostly whole.
   - D51 (d) already sends an untouched copy as an empty channel. This catches one an older module sent, and the
     half-cut case D51 (d) cannot see.
   - It needs no seed file: the read's own vessel channels are the test.
4. **Edits are judged on the exported submission.** That is the reviewer's revision when there is one, else the
   annotator's read (#331, `exportedSubmission`). A draft, or a class the reviewer emptied, is not drawn.

**What the other states do:**

| Channel state | Status | Its voxels |
|---|---|---|
| drawn | the class trains as itself (singleton) | the class |
| empty, in a read with ≥ 1 class drawn (D54) | **absent** | (none) |
| empty, in a read with none drawn (D56) | unknown | (none) |
| speck | not drawn, counted | ignore, where no kept channel claims them |
| seed-like | not drawn, counted | ignore, where no kept channel claims them |

- **A read whose only "branches" are specks or seed copies is D56.** D56 says such a read draws no branch.
- The freeze prints how many reads carry a speck or a seed-like channel, so a client that misbehaves is visible.

### 2.3 Stage 2's labels and loss

**Classes.** J1F-2 has 19 outputs: stage 1's 13 plus S1, S2, S3, SN, Conus and RMA (13–18). nnU-Net's rule puts the
ignore label at **19** (max + 1, F-A29). Label sets are stored as fixed codes from **20** (`set_table()`), which the
stage-2 trainer decodes into membership masks before its marginal CE and leaf-Dice (F-A21).

**The kinds of read and their labels** (`label_sets`):

| Read | Vessel voxel | Drawn branch voxel | Undrawn branch |
|---|---|---|---|
| **Four-class** | {parent ∪ its trained children}, e.g. LAD → {LAD, D1, D2, D3, S1, S2, S3} | — | not looked for |
| **D56** (extended, no branch drawn) | {parent ∪ its trained children}, exactly as four-class | — | not looked for (D56) |
| **D54** (extended, ≥ 1 drawn) | **{parent}**, a singleton | the class, a singleton | **confirmed absent** (D54) |
| ImageCAS-X (traced) | the traced class | the traced class | stage-2 classes: background sets in the band (F-A21, unchanged) |

**The children sets.** LAD: D1–D3, S1–S3. LCx: OM1, OM2, Ramus, PDA, PLB, SN. RCA: PDA, PLB, SN, Conus, RMA. LM:
none. SN, PDA and PLB appear under both LCx and RCA, because a four-class read may have them in either (D47 Q1).

**In order, for one read:**
1. **Materials are dropped first.** A vessel voxel also marked plaque or stent stays vessel. A voxel marked only as
   material is background. This is D46 Q8's rule for 1-L, and D56 says a branchless read's "materials and vessels are
   unchanged".
2. **A drawn class without a J1F-2 head** (it failed its read rule, F-A22) is folded into its parent channel.
3. **SN, PDA and PLB** take the vessel they leave, by SegQueue's contact rule (`assign_contact_branches`, the pinned
   `labels.py`).
4. **Overlaps (D47 Q4):** a branch over its own parent is the branch. Any other shared voxel is ignore: two vessels,
   two branches, or a branch over a vessel it does not leave.
5. **Labels by kind**, as in the table. Background is {bg}.

**D54 is read-wide.** A read that draws only an OM1 makes the LAD's voxels the singleton {LAD}, so a septal the
annotator left inside the LAD trains as LAD. That is what D54 says ("every extended read that draws at least one
branch class"). It is also the reason D56 asks the freeze to print the D1, OM1 and PDA absent shares: those branches
are nearly always there, so a high absent share means the absence is often not real. ImageCAS-X's own rates on the
620 (`j1f_r3/results/pass_r3_620.jsonl`, centreline ≥ 5 mm): **D1 absent in 1.5 % of cases, OM1 in 12.9 %, PDA in
2.1 %.** The freeze prints these beside the reads' shares, and an **alert above 30 %** (§4.2). The alert changes no
number. It sends the question to the lead (Q-F4-F1, §8), because only the lead can change D54.

**What D54 does to the loss: the Dice term now sees a sprawl** (`dice_terms_r4.py`, 10 training cases, round 2's
scenarios). Mean loss over the cases; "sprawl" puts S1 at 0.5 on every LAD-group voxel, "right" predicts only the
drawn septal as S1.

| Same sample, labelled as | Leaf-Dice loss, S1: right / sprawl | Leaf-Dice loss, LAD group: right / sprawl | Marginal CE: right / sprawl |
|---|---|---|---|
| Round 2's rule, no flag (now withdrawn) | 0.379 / **0.379** | 1.000 / 1.000 (no singleton: no Dice term) | 0.00079 / 0.00086 |
| **D54** (the read drew S1) | 0.478 / **0.859** | 0.080 / **0.451** | 0.00086 / **0.00315** |
| D56 (no branch drawn) | 1.000 / 1.000 (no singleton) | 1.000 / 1.000 | 0.00078 / 0.00086 |

- **Under round 2's sets a sprawl was free.** S1 painted over the whole LAD group cost nothing in leaf-Dice and almost
  nothing in CE, because every LAD voxel's set held S1.
- **Under D54 it is penalised by both terms**: S1's leaf-Dice loss rises 0.48 → 0.86, the LAD group's 0.08 → 0.45,
  and CE 3.7-fold. That is the gain D54 buys: every D54 read is a negative for every
  undrawn branch and for the parent's own lumen. It also gives the parent a Dice term at all: under the unflagged
  sets every LAD-group voxel was a set, so the LAD group had no singleton and its leaf-Dice was constant.
- **Under D56 the read is neutral** on S1, as intended: it says nothing about branches.
- The loss's definition does not change (F-A21): marginal CE plus per-sample leaf-Dice, `batch_dice` False.

### 2.4 The band, the read thresholds, L1r, L2d, K1r and the read counts

| Number | Rule as ruled | What D54/D56 change |
|---|---|---|
| **Band** (F-A21) | 95th percentile of drawn voxels' distance from the host, ≥ 10 trainable extended reads per group, clamped [8, 25] mm | Only **D54 reads that draw the group's class** contribute (a D56 read draws none). Voxels are pooled per group; SN goes to the RCA or LCx group by contact. ImageCAS-X's band sets are unchanged |
| **Read count** (F-A11, F-A23) | ≥ 30 trainable patients with the class drawn, ≥ 3 sources with ≥ 5 each | Counted on **D54 reads**, patients by the ingest's patient id (`pool_seal.ingest_patient`). The **confirmed-absent** count is printed beside it but never counts towards the 30 |
| **Inter-read floor** (F-A23) | detection × naming ≥ 0.6 on ≥ 10 double-read patients, scorer of record | **Pairs of two D54 reads** of the same volume, at least one drawing the class; one volume per patient. A D56 read is not a reading of any branch, so it is never in a pair. Both directions are pooled |
| **L1r's 3 mm** (F-A30) | stolen centreline in runs longer than 3 mm | Re-checked on the D54 reads' own ostial runs: their parent-group centreline points that lie inside a drawn stage-2 channel |
| **L2d's 30 mm** (F-A30) | stage-2 component > 30 mm from every other coronary voxel, ≥ 95 of 100 clean | Re-checked on the D54 reads' own stage-2 components |
| **K1r's 0.02** (F-A30) | L1r's statistic on the fit-check 20 | Same run length as L1r; its 0.02 confirmed with L1r's |

**The floor with the scorer of record, unmodified.** The scorer scores stage-1 classes. For a stage-2 class c, the
freeze builds both reads' 13-class maps with every other branch folded into the four vessels (SegQueue's collapse) and
c drawn in the scorer's slot with the same parent set: **D1's slot (parent LAD) for S1–S3, PDA's slot (parent LCx or
RCA) for SN, Conus and RMA.** Then `score_case` gives c's pieces, detections and namings, reader against reader. A
reader who called the other's S1 an S2 has S2 folded into the LAD, so the piece is named wrong, as it should be.

**Who counts.** Trainable = pool patients not sealed (D27/D32), not D35 (A33), not in the reserve (A34). Geometry
(band, runs, gaps) leaves out the D29 strata (ImageCHD, ImageALCAPA: anomalous anatomy) and the 74 header-spacing-
suspect volumes (their millimetres are not trusted). Counts and floors use every trainable read.

## 3. D55 in stage 2: the plan as it now stands

### 3.1 Q-F2-1 yes: the sealed pool in extended mode

- The 150 sealed patients are read in extended mode like any other case. Their reads are **left out of every
  export** by default (`segqueue14-export`, `pool_seal`).
- **They are scored once, inside D27's single acceptance look** (A19), as a report. For each stage-2 class it gives n
  (patients with the class drawn), and pooled recall, naming and presence agreement with 95 % CIs, from the scorer of
  record with the slot mapping of §2.4. The shipped Janus 1-F is scored against the sealed reads.
- **Never earlier, never deciding J1F-2, never setting the band or a read threshold.** The freeze refuses any export
  that holds a sealed name, before it opens a file (exit 2), and refuses a manifest written with
  `--acceptance-scoring`.
- **S on D35 is unchanged:** decide at n ≥ 30, report at ≥ 20, else counts (F-A22). The freeze prints each class's D35
  count and tier, from D35 reads opened for counts only.

### 3.2 Q-F2-2 no: no J1F-B

- **J1F-B is not run.** Fir's order is a1, a2, then J1F-2 when counts allow (D55).
- F-A23's rule stands, including the near-miss rule: a class that fails S or L with its count within 1.5× of its
  threshold has its threshold raised to 1.5× before any later try. The freeze takes these classes with
  `--prior-failures` (none for the first freeze).
- **Revisit (D55):** if a J1F-2 class fails with its count within 1.5× of its threshold, J1F-B comes back to the lead
  as a question. The track has no third look (F-A22), so a retry would need a new decision set in any case.

### 3.3 F-A32 (T_L) in force, in J1F-2's look

J1F-2 is the track's second and last look (F-A22). F-A32 governs which vessels ship in J1F-A's look. J1F-2 replaces the
shipped stage-1 model, so its look needs the same vessel-source rule, pre-registered now.

**Readings, all of one J1F-2 prediction, named in the ledger before anything is scored:**
- **F2:** J1F-2's own map;
- **R2:** J1F-2's names (its G maps, F-A31's sets with SN added to LCx and RCA, Conus and RMA to RCA, S1–S3 to LAD)
  selected by the **shipped stage-1 vessels** (a1's own if F shipped, Janus 0's if T, 1-L's if T_L);
- **T_L2:** J1F-2's names selected by **Janus 1-L's** shipped map, when 1-L is adopted and its maps are on Fir before
  J1F-2's `collect` opens the ledger (F-A32's condition, applied to this look). If stage 1 shipped T_L, R2 is T_L2.

**V′** is V's four clauses against the shipped stage-1 vessels; **V_L′** against 1-L's maps; both one-sided 1.25 %
(F-A22). B′ is F-A27's lines on stage 1's shipped classes; L1r, L2d and S are per stage-2 class.

| V′ (F2 vs shipped vessels) | V_L′ (F2 vs 1-L) | B′ | Ships |
|---|---|---|---|
| pass | pass, or 1-L not in time | on F2 | **F2** |
| pass | fail | on T_L2 | **T_L2** |
| pass | fail | fails on T_L2, passes on F2 | **F2**, with "vessels below Janus 1-L" in `DECISION.md` |
| fail | — | on T_L2 (1-L in time) | **T_L2** |
| fail | — | on R2 | **R2** |
| any | — | fails on every reading | not adopted; stage 1's shipped model stays |

- **On the reading that ships**, each stage-2 class must pass L1r, L2d and its S tier. A class that fails ships folded
  into its parent (F-A22).
- **R2 and T_L2 carry vessels already adopted** (bit-equal to the shipped stage-1 or 1-L map), so V′ holds for them
  by construction, as T and T_L do in F-A32.
- **No wait.** Q-F3-1's 14 days are J1F-A's. By J1F-2, 1-L's verdict is long in, or it is a report.

## 4. The freeze procedure

### 4.1 The script

`experiments/Foxtrot/j1f_r4/j1f2_freeze.py`, with the rule it imports, `stage2_labels.py`. Neither reads a CT. It
pins the rule (`stage2_labels.py`, `128e7c75…3833`; the stand-in run checked the rule's hash by value, and the
pin was written into the script after it), the scorer of record (`5221032f…2e5b`), `labels.py` (`5f69b5be…0a4b`), the seal (`e71141b4…0690`, through
`pool_seal`) and the D35 file (`1a75fe41…66b1`), and refuses any other.

**Refusals (exit 2), all before any read file is opened:**
- a name the D27/D32 guard calls sealed, by volume or by patient (`__r2` included);
- a manifest that says `--acceptance-scoring` or `--four-class`;
- a name not in the D23 pool list, the annotator benchmark, an ImageCAS case;
- an altered seal, D35 file or `labels.py`.
- A reserve patient's read is **never opened** (counted). A D35 read is opened for **counts only**.

**What it computes, from a SegQueue14 export:**

| Output | Rule (frozen in the script) |
|---|---|
| Reads by kind | four-class, D56, D54 (§2.2) |
| **D56's line** | the number of branchless extended reads; the D1, OM1 and PDA absent shares among trainable D54 reads, beside ImageCAS-X's 1.5 %, 12.9 %, 2.1 %; an **ALERT** above 30 % |
| Per stage-2 class | trainable patients drawn, sources with ≥ 5, confirmed-absent share; **inter-read floor** (pieces, recall, naming, their product, patients); **train** = ≥ 30 (× 1.5 after a near miss), ≥ 3 sources with ≥ 5, floor ≥ 0.6 on ≥ 10 patients; the D35 count and tier |
| **Band per group** (LAD, RCA, LCx) | pooled 95th percentile of drawn voxels' distance from the host; ≥ 10 reads; rounded up to 0.5 mm; clamped [8, 25]. Fewer reads: 15 mm, marked unfrozen |
| **L1r's run** | the smallest of 3.0, 3.5, 4.0, 4.5, 5.0 mm that ≥ 99 % of the reads' ostial runs do not exceed; above 5 mm: **STOP** |
| **L1r's and K1r's 0.02** | confirmed if the reads' own pooled L1r at that run is ≤ 0.01 (half the line, leaving room for the model's own error); otherwise **STOP** |
| **L2d's distance** | the smallest of 30, 35, 40, 45 mm that ≤ 1 % of D54 reads exceed with any stage-2 component's gap; above 45: **STOP**. At ≤ 1 %, 100 correct locked cases have more than 5 dirty ones with probability < 0.001 |
| Reports | stage-2 centreline lengths (median, 95th percentile, maximum), the runs' 99th percentile and maximum, the share of reads with a gap over 30 mm |

**Exit codes:** 0 frozen; 2 refused; **3 STOP** (a re-check exceeds its cap: the judge rules before J1F-2); **4 not
ready** (fewer than 30 geometry reads, no class passes, or a needed band has < 10 reads: J1F-2 waits, F-A23).
The output file holds only counts and statistics: no case name, no patient id, no voxel.

**Why these grids and caps.** They keep the ruled numbers unless the reads show otherwise, and they move only
upward, in steps fixed now:
- 3 mm can rise to 5 mm. The thief's runs are ≈ 10 mm (round 3), so L1r keeps its power at 5 mm.
- 30 mm can rise to 45 mm. A detached blob 45 mm from everything is still far paint.
- Neither can fall: a lower line would only add false fails.

### 4.2 Tested on a 620-derived export

`make_standins.py` builds a SegQueue14-style export from the 78 training cases: ImageCAS-X's vessels and stage-1
branches, synthetic S1–S3, Conus, RMA and SN (15–45 mm tubes, half with the ostium painted over the parent), a mix of
D54 (70 %), D56 (15 %) and four-class (15 %) first reads, seed copies (3 %), specks (5 %), legacy ticks (20 %), and
a perturbed second reader on 45 % of cases. Names are trainable pool volumes, plus 4 D35 names, 2 reserve names and
one ImageCHD name. `test_freeze.py` runs the freeze on it and on altered copies.

**Every check passed** (`results/test_freeze.json`, `ALL: true`; log `results/test_freeze.log`): the rule's 19
self-test checks, the freeze's name-guard self-test, the run on the stand-ins (exit 4, as expected: see below), and
five refusals, each exiting 2 with `load_read` replaced by a function that fails if called (a sealed volume; a sealed
volume as `__r2`; a manifest saying `--acceptance-scoring`; one saying `--four-class`; a name outside the pool). The 4
reserve reads were never opened; the 6 D35 reads were opened for counts only.

**The freeze on the stand-ins** (79 reads: 69 trainable, 6 D35, 4 reserve; `results/freeze_standin.json`, sha256
`36c9bc9e…d754`):

| Output | Value on the stand-ins | What it shows |
|---|---|---|
| Reads by kind (trainable) | D54 55, D56 5, four-class 9 | the classifier; 3 % seed copies and 5 % specks did not make a read D54 |
| D56's line | 5 branchless extended reads; D1 / OM1 / PDA absent in 5.5 % / 9.1 % / 12.7 % of D54 reads (ImageCAS-X: 1.5 / 12.9 / 2.1 %) | the reader model drops each branch with p = 0.08–0.10; no alert (all < 30 %) |
| Band | LAD p95 29.5 mm → **25** (clamped); RCA 19.1 → **19.5**; LCx (SN) 18.2 → **18.5**; 54 / 54 / 19 reads | the clamp and the rounding; septals traced to 45 mm push the LAD group to the cap |
| L1r's run | runs: 161, 99th percentile **3.11 mm**, max 11.2 mm → run **4.0 mm**; the reads' own L1r at 4.0 mm **0.00038** (cap 0.01) → 0.02 confirmed for L1r and K1r | the grid moves when the reads' ostia are longer than 3 mm: some synthetic septals leave the LAD at a shallow angle and lie along it for a few mm |
| L2d | 54 reads, gap 99th percentile 0.5 mm, 0 % over 30 mm → **30 mm** | connected branches never trip it |
| Counts | 35–38 trainable patients per class, **sources with ≥ 5: 2** | → **not ready (exit 4)**, though every floor but S1's is well above 0.6 |
| Floors | S1 0.615, S2 0.903, S3 0.897, SN 0.929, Conus 0.815, RMA 0.968 (15–16 patients, recall 1.0 each) | the S1/S2 swap (p = 0.08) lands on S1's naming; a missed piece would lower recall |
| Lengths (report) | S1–S3 median 25–32 mm, max 49 mm; Conus 25 / 35; RMA 18 / 34; SN 20 / 27 | synthetic, as built |

- **Exit 4 is the right answer here.** The stand-in names come from trainable pool patients outside the D29 strata and
  the suspect-spacing set, and only two sources there have ≥ 5 patients.
- **That is also a finding about the real pool** (counts only, from the seal, D35 and pool lists). The trainable
  pool is **185 patients**: ImageCHD 63, Taiwan 34, ImageALCAPA 30, HOCMvalvesSeg 24, CCA200-HF 20,
  Mendeley-SDN-cy54ttk3fj 8, Figshare-EpicardialFat-CE 4, VMR 1, Kaggle-CAD 1.
  - **Without ImageCHD, ImageALCAPA, HOCMvalvesSeg and CCA200-HF, no stage-2 class can reach "≥ 3 sources with
    ≥ 5"** until the reserve (78 patients) is released after A35.
  - The freeze counts them, as the rule's "trainable patients" does (D29 governs acceptance strata; the spacing set
    is held out of geometry only). Q-F4-F2 (§8) asks the lead to confirm that.

### 4.3 The trainer's side (for the stage-2 `role:swe` issue, later)

- The label writer calls `stage2_labels.label_sets` (pinned by sha256) and writes `label_sets.json` (the code table)
  beside `dataset.json`, whose labels are 0–18 and `"ignore": 19`.
- nnU-Net's `verify_dataset_integrity` would reject codes ≥ 20, so the stage-2 dataset step checks labels against
  {0…19} ∪ the table instead, and the trainer decodes codes into sets before the loss.
- The trainer refuses a freeze file whose sha256 is not the pinned one (`configs/janus1/j1f2_freeze.json`, a byte
  copy of what the lead posted), and reads its band, run, gap and trained classes from it.
- F-A21's CPU tests stand (marginal CE = CE on singletons; finite-difference gradient; leaf-Dice drops a set voxel
  only from its members). Add: D54, D56 and four-class reads of `stage2_labels`' self-test round-trip through the
  code table.

### 4.4 The lead's commands

The freeze runs once J1F-A has a verdict and the reads may suffice (`status` is cheap: run it whenever). It costs
0 GPU-h.

**On the Girder host (janus):**

```sh
segqueue14-export --out /srv/segqueue14/export-j1f2 --replicas all   # default: sealed reads left out and counted
                                                                     # no --four-class, no --acceptance-scoring
```

**Copy it to Fir without the CTs** (the freeze never opens one), then on `fir.alliancecan.ca`:

```sh
rsync -a --exclude 'ct.nii.gz' <girder-host>:/srv/segqueue14/export-j1f2/ $SCRATCH/j1f2/export/
module load StdEnv/2023 python/3.11.5
source $HOME/icx14-venv/bin/activate
R=$SCRATCH/asclepius/repo
git -C $R fetch origin dev && git -C $R checkout dev && git -C $R pull --ff-only
python $R/experiments/Foxtrot/j1f_r4/stage2_labels.py selftest      # "selftest ok (rule sha256 ...)"
python $R/experiments/Foxtrot/j1f_r4/j1f2_freeze.py selftest        # "selftest ok (pool 675, ...)"
srun --account=def-aso22 --time=8:00:00 --cpus-per-task=4 --mem=32G \
  python $R/experiments/Foxtrot/j1f_r4/j1f2_freeze.py --export $SCRATCH/j1f2/export \
  --out $SCRATCH/j1f2/j1f2_freeze.json | tee $SCRATCH/j1f2/freeze.txt
sha256sum $SCRATCH/j1f2/j1f2_freeze.json
```

- **Send back on #303:** `freeze.txt` (its last line is the file's sha256 and the exit code), the `sha256sum` line,
  and `j1f2_freeze.json`. It holds counts and statistics only.
- **Exit 2:** the export holds a sealed or unknown name, or was written in the wrong mode. Re-export as above.
- **Exit 3 (STOP):** a re-check exceeded its cap. Post it; the judge rules before J1F-2.
- **Exit 4:** too few reads. Post it; run again when more reads are approved. Re-running reads training reads only,
  never a locked, sealed or D35 score, so it is not a look.
- **Exit 0:** the PM copies the file to `configs/janus1/j1f2_freeze.json` in one PR and pins its sha256. J1F-2 is
  submitted on that file, and the numbers never move after submission.
- Run time: 79 stand-in reads (24 double-read volumes) took about 35 min on one core here, most of it the
  inter-read pairs. A 300-read export is a few hours, inside the 8-hour `srun`.

## 5. Round 3 §5, item by item

1. **Re-set the band per class group from the trainable extended reads, and post it with its sha256:** the freeze,
   §4.1 (band rows), posted with the file's sha256.
2. **Re-check L1r's 3 mm and L2d's 30 mm on the same reads, and K1r's 0.02:** the freeze, §4.1, with the grids and
   caps and the STOP rule.
3. **Confirm each class's read count and inter-read floor, with the scorer of record:** the freeze, §2.4 and §4.1. The
   floor uses the scorer of record's `score_case` unmodified, through the slot mapping.
4. **Apply Q-F2-1's and Q-F2-2's answers:** §3.1 and §3.2, and F-A32 in J1F-2's look, §3.3.
5. **Re-derive F-A27's lines if a measured second-reader branch study exists before J1F-A is submitted:** none exists.
   No ImageCAS-X second-analyst branch study has been posted, and pool double reads are not one: they are SegQueue
   annotators on pool CTs, while F-A27's lines are about a model against ImageCAS-X's analyst on the locked 100.
   **F-A27's lines stand. The item closes when J1F-A is submitted** (round 3 §7). B′ in J1F-2 uses the same lines on
   the same locked 100.

## 6. Convergence

**Stage 2's shape and procedure can be ruled converged now.** Every remaining item is a number the frozen script
prints, with a pre-written outcome for each value:

| Was open | Now |
|---|---|
| Absence in extended reads | D54/D56 as one rule, with "drawn" defined, in a hashed file (§2) |
| Labels and loss | §2.3; the loss definition unchanged (F-A21) |
| Band | rule frozen; value printed (§4.1) |
| L1r's 3 mm, L2d's 30 mm, K1r's 0.02 | grids, caps and STOP rule frozen; values printed |
| Read counts and floors | rule frozen; values printed; the scorer of record unmodified |
| Q-F2-1, Q-F2-2, Q-F2-3 | answered by D55; written into stage 2 (§3) |
| The look's sequence | F-A22, as amended by F-A30, plus §3.3's vessel-source table |
| The freeze itself | one script and one command; tested on a 620-derived export; refuses the seal |

**What remains, none of it a design choice:**
- the freeze's numbers (exit 0), or its STOP (exit 3: the judge rules on a fixed question, "a re-check exceeds its
  cap"), or "not ready" (exit 4: J1F-2 waits);
- the stage-2 `role:swe` issue, filed from §4.3 when the PM chooses;
- the J1F-A verdict that names the shipped stage-1 model.

**What would send stage 2 back to a round:** a STOP, the D56 alert firing (the lead's question Q-F4-F1), or the swe
finding that §4.3 cannot be built as written.

## 7. Text for the master plan §4 (replaces the "Extended reads" lines)

> - **Extended reads (D54, D56):** a branch class is *drawn* by `stage2_labels.classify_read` (≥ 20 voxels and
>   ≥ 3 mm of centreline in one component; not a seed copy; the exported submission). A read drawing ≥ 1 branch
>   class (D54) trains every drawn class as a singleton and its parents as singletons; every undrawn branch is
>   confirmed absent. An extended read drawing none (D56) trains as a four-class read: each parent is {parent ∪ its
>   trained children}. Materials are dropped first. A child over its own parent is the child; other overlaps are
>   ignore (19 on disk). The ticks of D47 Q3 are recorded, never used.
> - **The J1F-2 freeze** (`j1f2_freeze.py`): band, L1r's run, L2d's distance, K1r's line, read counts, floors and
>   D56's line, from one SegQueue14 export, posted with its sha256 and pinned as `configs/janus1/j1f2_freeze.json`.
>   It refuses any sealed-pool patient.

## 8. Questions for the lead

**Q-F4-F1. If the freeze's D1, OM1 or PDA absent share among D54 reads exceeds 30 %, should D54 apply per group?**
- **The problem.** D54 is read-wide. A read that draws only an OM1 makes every septal left inside the LAD a negative
  for S1–S3. If annotators often draw one group and not the others, many "absent" branches are not absent, and
  stage 2 learns that common branches are not there.
- **The option.** Per group: in a D54 read, a branch group (LAD, LCx, RCA branches) with ≥ 1 drawn class has its
  undrawn classes absent; a group with none drawn is treated as four-class (D56's rule, per group).
- **Recommended: keep D54 as it is unless the alert fires.** ImageCAS-X's rates (1.5 %, 12.9 %, 2.1 %) give the
  scale: a share far above them is evidence the absence is not real. The freeze prints all three, so the lead decides
  on numbers, before J1F-2 is submitted. Nothing else changes.

**Q-F4-F2. Do ImageCHD, ImageALCAPA, HOCMvalvesSeg and CCA200-HF patients count towards a stage-2 class's
"≥ 3 sources with ≥ 5 trainable patients"?**
- **The problem.** Of the 185 trainable pool patients, 137 are in those four sources. The rest give only two sources
  with ≥ 5 patients (Taiwan 34, cy54ttk3fj 8). Without them no stage-2 class can pass the rule before the reserve is
  released (A35).
- **Recommended: yes, for counts.** They are trainable reads. D29 governs how acceptance is reported, not what
  trains. The spacing-suspect volumes stay out of the band, run and gap statistics, as the freeze does now, because
  their millimetres are not trusted. If the lead says no, the freeze gains one exclusion line, and J1F-2 waits for the
  reserve.

## 9. What would change this plan

| Observation | Change |
|---|---|
| The freeze exits 3 | the judge rules on the capped re-check before J1F-2 |
| The D56 alert fires | Q-F4-F1 to the lead before J1F-2 is submitted |
| Many reads carry seed-like channels | the PM checks the client versions in the export (D51 d); the rule stands |
| A J1F-2 class fails with its count within 1.5× of its line | its threshold rises to 1.5× (F-A23); J1F-B returns to the lead (D55) |
| 1-L is adopted after J1F-2's `collect` opens its ledger | T_L2 is a report only |
| The stage-2 swe build cannot store sets as codes ≥ 20 | the swe proposes another encoding with the same membership; the rule's tests decide |

## 10. Files in this PR

`experiments/Foxtrot/j1f_r4/`:
- `stage2_labels.py`: the stage-2 label rule (D54, D56, "drawn", sets, ImageCAS-X band sets), with its self-test;
- `j1f2_freeze.py`: the freeze, with its name-guard self-test;
- `make_standins.py`: the 620-derived stand-in export;
- `test_freeze.py`: the freeze on the stand-ins and its refusals;
- `dice_terms_r4.py`: round 2's Dice-term check under D54 and D56;
- `results/`: `freeze_standin.json`, `test_freeze.json`, `dice_terms_r4.json`, `standin_log.json`.

Note: [[Foxtrot - The J1F-2 freeze as one script, tested on a 620-derived export, and D54's labels in the loss]].
