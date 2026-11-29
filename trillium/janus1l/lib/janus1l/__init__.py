"""Janus 1-L launcher library (#306; L-A38 in `vault/Plans/Judgements/Janus 1-L Round 3.md`; the mode bodies are
`vault/Plans/Master plan - Janus 1-L.md` §5.3). The lead runs every job, on Trillium.

Reused from track 1-F by import, unchanged (L-A38, #393): `janus1f.pins` (hashes and pins), `janus1f.split` (the D45
split and its sealed and locked refusals), `janus1f.plans` (the plans check). Carried: `ledger` (1-F's
open-before-score semantics with 1-L's ORDER) and the `compile_flag` shell guard (in `trillium/janus1l/janus1l`).

  config    names, paths, pins of record for 1-L (TSTAR, SEL, the Rule T grid, D60)
  cases     the D45 split through janus1f.split, the tuning 60, val10, splits_final.json, the 718 index, D60
  plans1l   janus1f.plans.check plus L-A35 #6 (plans_name and every data_identifier unchanged)
  prepare   the `prepare` job body: Dataset718_Janus1L, plans moved with -tp = -sp, preprocess only
  inputs    predict's input folders (the locked 100 and D60 only)
  ledger    the looks ledger (Janus 1-L.1, then Janus 1-L.2)
  sbatch    the Trillium GPU headers (D57: every mode), the one place they are written
  jobs      the job scripts of every mode, written from §5.3
  guards    the refusals that read files: select / rule_t hashes, class-weighted CE lines, S's trigger
  selftest  self-tests 1-14; each first fails on a broken fixture
  cli       the modes `trillium/janus1l/janus1l` runs after its shell guards

Standard library + numpy at import. nibabel, scipy, torch and nnU-Net are imported only where a step needs them.
"""
