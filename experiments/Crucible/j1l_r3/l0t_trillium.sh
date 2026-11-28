#!/bin/bash
# Crucible, Janus 1-L round 3: D50's short identity check on Trillium (L0-T). Run ONLY if Job 0 ran on Fir.
# If Job 0 ran on Trillium, its own L0 (master plan §5) is already the identity check and this job is not needed.
#
# Janus 0 (Step T's copy, sha256-checked) re-predicts the val 80 on Trillium at argmax, exactly as Fir's stored
# predictions were made (no TTA, checkpoint_final). The r9 scorer scores both runs on the same cases (--pair), and
# l0t_check.py reads L0's three clauses: Fir's 0.909 +- 0.003, each class within 0.01, >= 95 % of cases within 0.01
# of Fir's own predictions. Exit 3 on FAIL. The locked 20 are not predicted or scored here; no sealed case is touched.
# About 0.5 GPU-h (80 cases; Job 0's 160 cases with probabilities took 1:05-1:15).
#
# Submit from the Trillium GPU login node, after `git -C $SCRATCH/asclepius/repo pull --ff-only`:
#   sbatch $SCRATCH/asclepius/repo/experiments/Crucible/j1l_r3/l0t_trillium.sh
#SBATCH --job-name=j1l-l0t
#SBATCH --account=def-aso22
#SBATCH --gpus-per-node=1
#SBATCH --time=02:00:00
#SBATCH --output=%x-%j.out
set -euo pipefail
R=$SCRATCH/asclepius/repo
J0=$SCRATCH/janus0
W=$SCRATCH/j1l_l0t
E=$R/experiments/Crucible/j1l_r1
module load StdEnv/2023 python/3.11.5
source $HOME/icx14-venv/bin/activate
(cd $J0 && sha256sum -c SHA256SUMS)
python $R/experiments/Crucible/j1l_r3/l0t_check.py --selftest
export nnUNet_raw=$W/raw nnUNet_preprocessed=$W/pre nnUNet_results=$J0/nnunet_results nnUNet_compile=f
mkdir -p $W/in $W/pred $W/scores
python - "$E/lists.json" "$R/trillium/sealed_test.json" "$W" "$SCRATCH/asclepius/cases" <<'PY'
import json, sys
L = json.load(open(sys.argv[1])); S = json.load(open(sys.argv[2])); W = sys.argv[3]; C = sys.argv[4]
val80 = [c for c in L['locked100'] if c not in L['locked20_of_open36']]
assert len(val80) == 80 and not set(val80) & (set(S['sealed_icx_test']) | set(S['sealed_quality0']))
json.dump({'val': val80}, open(f'{W}/split_val80.json', 'w'))
json.dump({'cases': {c: {'ct': f'{C}/{c}/ct.nii.gz'} for c in val80}}, open(f'{W}/layout.json', 'w'))
open(f'{W}/val80.txt', 'w').write('\n'.join(val80) + '\n')
PY
for c in $(cat $W/val80.txt); do ln -sf $SCRATCH/asclepius/cases/$c/ct.nii.gz $W/in/${c}_0000.nii.gz; done
nnUNetv2_predict -i $W/in -o $W/pred -d 715 -c 3d_fullres -f 0 -tr nnUNetTrainerICX4 \
  -p nnUNetResEncUNetPlans_60G_iso05 -chk checkpoint_final.pth --disable_tta -npp 6 -nps 6 -device cuda
python $R/experiments/Atlas/r9_score_icx4.py --pred $W/pred --pair $J0/pred_fir --icx $J0/icx --aorta $J0/aorta \
  --layout $W/layout.json --splits $W/split_val80.json --set val --np 20 --out $W/scores/identity_val80_trillium.json > /dev/null
python $R/experiments/Crucible/j1l_r3/l0t_check.py --mode identity --scores $W/scores/identity_val80_trillium.json \
  --out $W/l0t.json
