"""The Trillium SBATCH headers (master plan §5.2; L-A38; D57 Q-R3-2): the one place they are written.

Every mode is a 1-GPU job on Trillium's GPU subcluster, `prepare`, `transfer` and `collect` included:
  --account=def-aso22 --nodes=1 --gpus-per-node=1 --time=<per job>
No --mem and no --partition: Trillium's documentation says not to set them; a 1-GPU job gets 24 cores and about
188 GiB (icx4's convention, `trillium/icx4/icx4`).

  python -m janus1l.sbatch <kind> <job-name> <log>
"""
import sys

ACCOUNT = 'def-aso22'
#: transfer (#302): 2:00:00 timed out twice (jobs 1634897, 1642012) at --np 8, in the reports, with UserCPU 8.6 h:
#: the whole job is > 2 h at 8 workers. 5:00:00 is > 2x that even if --np 20 gained nothing, and a rerun resumes.
TIME = {'prepare': '3:00:00', 'train': '23:50:00', 'predict': '6:00:00', 'transfer': '5:00:00',
        'collect': '3:00:00', 's-train': '23:50:00', 's-predict': '6:00:00'}
TRAIN_MAX_SECONDS = 84000        # 23:50:00 - 30 min (L-A35 #8)
NOTE = '# Trillium 1-GPU job: 24 cores and ~188 GiB. No --mem, no --partition (Trillium docs; icx4).'


def header(kind, name, log):
    if kind not in TIME:
        raise ValueError(f'unknown job kind {kind!r}')
    return '\n'.join(('#!/bin/bash', f'#SBATCH --job-name={name}', f'#SBATCH --account={ACCOUNT}',
                      '#SBATCH --nodes=1', '#SBATCH --gpus-per-node=1', f'#SBATCH --time={TIME[kind]}',
                      f'#SBATCH --output={log}', NOTE)) + '\n'


def check(text):
    """The lines every 1-L job script must carry and the ones it must not (a self-test target)."""
    errs = []
    for need in (f'#SBATCH --account={ACCOUNT}', '#SBATCH --nodes=1', '#SBATCH --gpus-per-node=1'):
        if need not in text.splitlines():
            errs.append(f'missing {need!r}')
    for bad in ('--mem', '--partition', 'def-aso22_gpu', 'h100', '--cpus-per-task'):
        if any(l.startswith('#SBATCH') and bad in l for l in text.splitlines()):
            errs.append(f'carries {bad!r} (not a Trillium header)')
    if not any(l.startswith('#SBATCH --time=') for l in text.splitlines()):
        errs.append('no --time')
    return errs


if __name__ == '__main__':
    sys.stdout.write(header(*sys.argv[1:4]))
