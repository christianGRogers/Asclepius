"""The Janus 1-L trainer (track 1-L; master plan - Janus 1-L §2, L-A21, L-A30, L-A38; #306).

A thin subclass of ``nnUNetTrainer_segtrain_finetune`` (A17a: full strict load of Janus 0, heads
included and bitwise-checked; 2500-iteration linear warm-up to 1e-2, then poly, stepped per
iteration; SGD Nesterov 0.99; no mirroring; sealed refusal; wall-clock pause and chain resume).
What it adds:

1. **250 epochs, fixed.** ``SEGTRAIN_EPOCHS`` and ``SEGTRAIN_ITERATIONS`` must be unset.
2. **The split nnU-Net reads is checked** (``do_split``): train = the D45 620, val = the 10
   lowest-id tuning cases, no locked-100 id (:mod:`segtrain.nnunet_ext.janus1l_rules`).
3. **Unweighted DiceCE** (L-A30): the parent's loss, with no CE weight. Nothing here sets one.
4. **Final validation is a no-op** (``perform_actual_validation``): nnU-Net validates nothing at
   the end, and ``checkpoint_best`` is never read (``predict`` names ``checkpoint_final.pth``).
"""

from __future__ import annotations

import os

import torch

from segtrain.nnunet_ext.janus1l_rules import J1L_EPOCHS, check_keys, load_split
from segtrain.nnunet_ext.nnUNetTrainer_segtrain_finetune import nnUNetTrainer_segtrain_finetune


class nnUNetTrainer_janus1l(nnUNetTrainer_segtrain_finetune):
    """Janus 1-L's a1 (fold 0) and a2 (fold 1): Janus 0 fine-tuned warm on the 620, 250 epochs."""

    def __init__(self, plans, configuration, fold, dataset_json, device=torch.device("cuda")):  # noqa: B008
        for var in ("SEGTRAIN_EPOCHS", "SEGTRAIN_ITERATIONS"):
            if os.environ.get(var):
                raise RuntimeError(
                    f"nnUNetTrainer_janus1l: {var} must be unset (250 x 250 is the recipe, L-A21)"
                )
        super().__init__(plans, configuration, fold, dataset_json, device)
        self.num_epochs = J1L_EPOCHS

    def do_split(self):
        tr, val = super().do_split()
        check_keys(tr, val, load_split())
        return tr, val

    def perform_actual_validation(self, save_probabilities: bool = False):
        self.print_to_log_file(
            "[janus1l] final validation skipped (L-A21): the locked 100 is scored only by `collect`"
        )
        return None
