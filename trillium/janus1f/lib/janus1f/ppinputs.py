"""What `nnUNetv2_preprocess` reads from nnUNet_preprocessed/<DS>/, placed and checked before it runs (#404).

nnU-Net 2.8.1 copies raw/<DS>/dataset.json to nnUNet_preprocessed/<DS>/ in its planning step
(ExperimentPlanner.plan_experiment). Both launchers forbid that step (L-A21; F-A series: the plans are moved from
Janus 0, not made), so they copy the file themselves, byte for byte, as nnU-Net's own step does.

nnU-Net 2.8.1 reads from nnUNet_preprocessed/<DS>/ (read from its source):
  nnUNetv2_preprocess  preprocess_dataset: PlansManager(<P>.json); DefaultPreprocessor.run: <P>.json (asserted),
                       dataset.json (load_json, no check); run_case / run_case_npy read nothing from the folder
                       (images and labels come from nnUNet_raw/<DS>/, everything else from the plans).
  the trainer          run_training: <P>.json, dataset.json; nnUNetTrainer.on_train_start copies
                       dataset_fingerprint.json to the model folder; splits_final.json (written after preprocess).
So the guard asks for <P>.json and dataset.json, which preprocess reads, and dataset_fingerprint.json, which the
trainer reads and the launchers place with the plans.
"""
import filecmp
import os
import shutil

DATASET_JSON = 'dataset.json'
FINGERPRINT = 'dataset_fingerprint.json'


class InputError(RuntimeError):
    pass


def needed(plans):
    """The files that must be in nnUNet_preprocessed/<DS>/ before `nnUNetv2_preprocess` (see the module doc)."""
    return (DATASET_JSON, FINGERPRINT, plans + '.json')


def place_dataset_json(raw_ds, pp_ds):
    """raw/<DS>/dataset.json -> nnUNet_preprocessed/<DS>/dataset.json, byte for byte. An existing copy is accepted
    only when it is identical; a differing one refuses (it is never overwritten). Returns what was done."""
    src, dst = os.path.join(raw_ds, DATASET_JSON), os.path.join(pp_ds, DATASET_JSON)
    if not os.path.isfile(src):
        raise InputError(f'refusing: no {src} (the raw dataset is not complete)')
    if not os.path.isdir(pp_ds):
        raise InputError(f'refusing: no {pp_ds} (the plans were not placed)')
    if os.path.lexists(dst):
        if os.path.isfile(dst) and filecmp.cmp(src, dst, shallow=False):
            return f'{dst} already present, identical to {src}'
        raise InputError(f'refusing: {dst} differs from {src}; it is not overwritten. Compare the two and remove the '
                         'wrong one by hand')
    shutil.copyfile(src, dst + '.part')
    os.replace(dst + '.part', dst)
    return f'{src} copied to {dst}'


def check_preprocess_inputs(pp_ds, plans):
    """Refuse, before `nnUNetv2_preprocess` starts, if any file it (or the trainer) reads from pp_ds is missing."""
    missing = [f for f in needed(plans) if not os.path.isfile(os.path.join(pp_ds, f))]
    if missing:
        raise InputError(f'refusing before nnUNetv2_preprocess: {pp_ds} lacks {", ".join(missing)}')
    return f'{pp_ds} holds {", ".join(needed(plans))}'
