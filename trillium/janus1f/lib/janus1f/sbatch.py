"""The SBATCH headers, per cluster (F-A34; D64): the one place they are written.

  python -m janus1f.sbatch <kind> <name> <log> <fir|trillium>

Fir (F-A34, unchanged):
  GPU (train links, predict): --account=def-aso22_gpu --gpus-per-node=h100:1 --cpus-per-task=12 --mem=280G
  CPU (prep, collect):        --account=def-aso22 --cpus-per-task=16 --mem=64G
  CPU (identity):             --account=def-aso22 --cpus-per-task=8 --mem=32G (Foxtrot v3 §4.1's srun)

Trillium (D64; 1-L's values, trillium/janus1l/lib/janus1l/sbatch.py): every kind is a 1-GPU job on the GPU
subcluster, prep, identity and collect included, because that subcluster has no CPU-only partition and jobs on it
are scheduled by whole GPU or whole node:
  --account=def-aso22 --nodes=1 --gpus-per-node=1, no --mem and no --partition (Trillium's docs: memory requests
  are ignored and the scheduler picks the partition). A 1-GPU job is a quarter node: 24 cores, ~188 GiB.

Times are the same on both: train 23:50:00 per link, predict 6:00:00, prep 3:00:00, collect 4:00:00,
identity 1:00:00. Trillium's GPU limits are 15 min to 24 h.
"""
import sys

CLUSTERS = ('fir', 'trillium')
GPU = ('#SBATCH --account=def-aso22_gpu', '#SBATCH --gpus-per-node=h100:1', '#SBATCH --cpus-per-task=12',
       '#SBATCH --mem=280G')
CPU = ('#SBATCH --account=def-aso22', '#SBATCH --cpus-per-task=16', '#SBATCH --mem=64G')
CPU_SMALL = ('#SBATCH --account=def-aso22', '#SBATCH --cpus-per-task=8', '#SBATCH --mem=32G')
TRILLIUM = ('#SBATCH --account=def-aso22', '#SBATCH --gpus-per-node=1')
TRILLIUM_NOTE = '# Trillium 1-GPU job: 24 cores and ~188 GiB. No --mem, no --partition (Trillium docs; 1-L; D64).'
TIME = {'train': '23:50:00', 'predict': '6:00:00', 'prep': '3:00:00', 'collect': '4:00:00', 'identity': '1:00:00'}
KIND = {'train': GPU, 'predict': GPU, 'prep': CPU, 'collect': CPU, 'identity': CPU_SMALL}
TRAIN_MAX_SECONDS = 84000          # 23:50:00 - 30 min (F-A34)
#: cores a job may use: Fir's --cpus-per-task, Trillium's quarter node
CORES = {'fir': {'train': 12, 'predict': 12, 'prep': 16, 'collect': 16, 'identity': 8},
         'trillium': {k: 24 for k in TIME}}
#: the worker counts the job scripts use (nnUNet_n_proc_DA for train; -npp + -nps for predict; the Pool otherwise)
WORKERS = {'train': 10, 'predict': 4, 'prep': 16, 'collect': 16, 'identity': 8}


#: why each job fits Trillium's ~188 GiB (D64). `status` prints each job's measured MaxRSS (sacct) beside it.
MEMORY = {
    'train': "the plans and network are Janus 0's (60G ResEnc, 3d_fullres), which icx4 trained on Trillium 1-GPU jobs "
             "in this same 188 GiB with 22 augmentation workers; 1-F uses 10, and its 13 output channels add only "
             "the head and one-hot targets of a patch (Fir gave 280G, of which this does not need half)",
    'predict': "one case at a time per worker (-npp 2 -nps 2): 13 float32 channels of a ~512x512x300 export are "
               "~4 GiB per case, so ~4 cases in flight need ~20 GiB; 1-L predicts the same plans with "
               "--save_probabilities on Trillium",
    'prep': "16 preprocess workers of one ImageCAS-X CT and label each, ~2-3 GiB a worker (Fir gave 64G)",
    'collect': "16 workers each hold ~6 uint8 maps of one case plus the scorer's skeletons, ~1-2 GiB a worker "
               "(Fir gave 64G)",
    'identity': "8 r9 workers, one case each (Foxtrot v3 §4.1 gave 32G)",
}


def header(kind, name, log, cluster='fir'):
    if kind not in KIND:
        raise ValueError(f'unknown job kind {kind!r}')
    if cluster not in CLUSTERS:
        raise ValueError(f'unknown cluster {cluster!r} (J1F_CLUSTER=fir|trillium)')
    lines = KIND[kind] if cluster == 'fir' else TRILLIUM
    tail = (f'#SBATCH --time={TIME[kind]}', f'#SBATCH --output={log}')
    if cluster == 'trillium':
        tail += (TRILLIUM_NOTE,)
    return '\n'.join(('#!/bin/bash', f'#SBATCH --job-name={name}', '#SBATCH --nodes=1') + lines + tail) + '\n'


def check_trillium(text):
    """The lines every Trillium job script must carry and the ones it must not (1-L's check)."""
    errs = []
    sb = [ln for ln in text.splitlines() if ln.startswith('#SBATCH')]
    for need in ('#SBATCH --account=def-aso22', '#SBATCH --nodes=1', '#SBATCH --gpus-per-node=1'):
        if need not in sb:
            errs.append(f'missing {need!r}')
    for bad in ('--mem', '--partition', 'def-aso22_gpu', 'h100', '--cpus-per-task'):
        if any(bad in ln for ln in sb):
            errs.append(f'carries {bad!r} (not a Trillium header)')
    if not any(ln.startswith('#SBATCH --time=') for ln in sb):
        errs.append('no --time')
    return errs


def fits(cluster):
    """Every job's worker processes fit its cores."""
    return {k: WORKERS[k] <= CORES[cluster][k] for k in TIME}


if __name__ == '__main__':
    sys.stdout.write(header(*sys.argv[1:5]))
