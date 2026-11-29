# Delta, Janus 1-F round 4: stage 2 under D54/D56, and the J1F-2 freeze

The plan is `vault/Plans/Candidates/Janus 1-F/Delta v4.md`, and the note is `vault/Plans/Experiments/Delta - Janus 1-F round 4, ...`.

| File | What |
|---|---|
| `j1f2_labels.py` | Stage-2 label sets: what counts as drawn (D56), and the D54, D56 and quarantine forms. `python j1f2_labels.py` runs its self-test |
| `j1f2_freeze.py` | The J1F-2 freeze. Run `--selftest` first, then `--export <segqueue14-export dir> --out j1f2_freeze.json --np N` |
| `make_standins.py`, `fetch_standin40.py` | A SegQueue14-shaped export built from 40 of the 620 training labels, for testing |
| `test_freeze.py`, `test_freeze.log` | The end-to-end test on the stand-ins: forms, determinism, L2d with and without planted far paint, refusals |
| `standin_freeze.json`, `standin_freeze_clean.json` | The stand-in runs' outputs |
| `dice_terms_r4.py`, `dice_terms_r4.json` | Foxtrot's round-2 Dice-term test with D54 and D56 label sets |

**Data:** ImageCAS-X segmentations of 40 of the 620 training cases only. No pool read, and no locked-100, sealed or quality-0 data.
