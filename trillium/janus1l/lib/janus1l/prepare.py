"""`prepare` (a 1-GPU Trillium job, 3:00:00; master plan §5.3): Dataset718_Janus1L, Janus 0's plans moved, preprocess.

  python -m janus1l.prepare <W> <J0 model dir> <cases dir> <ImageCAS-X label dir> <n_proc>

In order, each step refusing on doubt:
  1. the pinned split (janus1f.split), the tuning 60, val10 and D60; a Dataset718 this launcher did not make refuses;
  2. $nnUNet_raw/Dataset718_Janus1L: the 620 + the locked 100 (ids cNNNN), CT = <cases>/cNNNN/ct.nii.gz, label =
     ImageCAS-X as drawn collapsed by `trillium/icx4/lib/territory.py` to_four (D8, D25); CT and label on one grid;
     dataset.json with Janus 0's four classes. Only per-class case counts are written (prepare_census.json);
  3. Step T's plans.json (pinned) copied to $nnUNet_preprocessed/Dataset715_ICX4/<P>.json; the target folder
     created (move_plans does not, L-A35 #5); `nnUNetv2_move_plans_between_datasets -s 715 -t 718 -sp P -tp P`
     (L-A35 #6); Janus 0's dataset_fingerprint.json (pinned) placed; the plans check (`janus1l.plans1l`);
  4. raw dataset.json copied byte for byte to $nnUNet_preprocessed/Dataset718_Janus1L/ (nnU-Net's planning step
     would; an existing copy must be identical) and every input preprocess reads from there checked (#404), on every
     run, so a run resuming after .plans_done places it too; then `nnUNetv2_preprocess` only. **No fingerprint step
     and no plan step**: `run` refuses them by name;
  5. splits_final.json (two identical entries: the 620, val = the 10 lowest-id tuning cases) written and checked;
     the preprocessed ids are exactly the 720.
"""
import json
import os
import shutil
import subprocess
import sys
import time

from janus1f import pins, ppinputs, split

from . import cases, config, plans1l

FORBIDDEN = ('nnUNetv2_extract_fingerprint', 'nnUNetv2_plan_experiment', 'nnUNetv2_plan_and_preprocess')
OWN = '.janus1l_dataset'


class PrepareError(RuntimeError):
    pass


def paths(work):
    raw, pp, res = (os.path.join(work, d) for d in ('nnunet_raw', 'nnunet_preprocessed', 'nnunet_results'))
    return {'raw_root': raw, 'pp_root': pp, 'res_root': res, 'raw': os.path.join(raw, config.DS),
            'pp': os.path.join(pp, config.DS), 'src_pp': os.path.join(pp, config.SRC)}


def nnunet_env(work, base=None):
    p = paths(work)
    return dict(base if base is not None else os.environ, nnUNet_raw=p['raw_root'], nnUNet_preprocessed=p['pp_root'],
                nnUNet_results=p['res_root'])


def run(cmd, env=None, log=None):
    """Run one nnU-Net command. A fingerprint or planning command refuses before it starts (L-A21)."""
    exe = os.path.basename(cmd[0])
    if exe in FORBIDDEN:
        raise PrepareError(f'refusing: {exe} would re-fingerprint or re-plan; Janus 0\'s plans are moved, not made')
    if log is not None:
        log.append(list(cmd))
    print('[janus1l] +', ' '.join(cmd), flush=True)
    t = time.time()
    subprocess.run(cmd, check=True, env=env)
    print(f'[janus1l]   done in {time.time() - t:.0f}s', flush=True)


def refuse_used_id(work):
    p = paths(work)
    for root in (p['raw_root'], p['pp_root'], p['res_root']):
        if not os.path.isdir(root):
            continue
        for d in os.listdir(root):
            if d.startswith(f'Dataset{config.DS_ID}_') and (
                    d != config.DS or not os.path.exists(os.path.join(p['raw'], OWN))):
                raise PrepareError(f'refusing: dataset id {config.DS_ID} is already used by {os.path.join(root, d)}')


def dataset_json(n):
    return {'channel_names': {'0': 'CT'}, 'labels': dict(config.LABELS), 'numTraining': n, 'file_ending': '.nii.gz'}


def check_labels_match_janus0(j0_model_dir):
    """Janus 0's dataset.json labels must be the four classes 718 writes (finetune_load compares them too)."""
    f = os.path.join(j0_model_dir, 'dataset.json')
    if not os.path.exists(f):
        raise PrepareError(f'refusing: no {f} (Step T)')
    lab = {k: v for k, v in pins.load_json(f).get('labels', {}).items() if k != 'ignore'}
    if lab != config.LABELS:
        raise PrepareError(f"refusing: Janus 0's labels {lab} are not {config.LABELS}")


def _territory():
    import importlib.util
    spec = importlib.util.spec_from_file_location('icx4_territory', config.TERRITORY)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.to_four


def icx_path(icx_dir, c):
    return os.path.join(icx_dir, f'{int(c[1:]) + 1}.coronary.nii.gz')


def _one(job):
    import nibabel as nib
    import numpy as np
    c, raw, cases_dir, icx_dir = job
    img = os.path.join(raw, 'imagesTr', f'{c}_0000.nii.gz')
    dst = os.path.join(raw, 'labelsTr', f'{c}.nii.gz')
    ct_path = os.path.join(cases_dir, c, 'ct.nii.gz')
    if not os.path.lexists(img):
        os.symlink(ct_path, img)
    if os.path.exists(dst):
        lab = np.asarray(nib.load(dst).dataobj)
        return c, [int(v) for v in np.unique(lab) if v]
    ct, li = nib.load(ct_path), nib.load(icx_path(icx_dir, c))
    if ct.shape[:3] != li.shape[:3] or not np.allclose(ct.affine, li.affine, atol=1e-2):
        raise PrepareError(f'{c}: CT {ct.shape} and ImageCAS-X label {li.shape} grids differ')
    lab = np.asarray(li.dataobj).astype(np.int64)
    if lab.min() < 0 or lab.max() > 14:
        raise PrepareError(f'{c}: ImageCAS-X label values outside 0..14')
    lab = _territory()(lab, li.header.get_zooms()).astype(np.uint8)
    nib.save(nib.Nifti1Image(lab, ct.affine), dst + '.part.nii.gz')
    os.replace(dst + '.part.nii.gz', dst)
    return c, [int(v) for v in np.unique(lab) if v]


def write_raw(work, sp, cases_dir, icx_dir, n_proc):
    from multiprocessing import Pool
    p = paths(work)
    ids = cases.index718(sp)
    no_ct = [c for c in ids if not os.path.exists(os.path.join(cases_dir, c, 'ct.nii.gz'))]
    no_lab = [c for c in ids if not os.path.exists(icx_path(icx_dir, c))]
    if no_ct or no_lab:
        raise PrepareError(f'{len(no_ct)} of the 720 have no CT in {cases_dir} (e.g. {no_ct[:3]}) and '
                           f'{len(no_lab)} have no ImageCAS-X label in {icx_dir} (e.g. {no_lab[:3]}); fetch with '
                           'trillium/fetch_cases.py and icx4/lib/fetch_icx.py, and set JANUS1L_ICX to the label '
                           'directory (default $JANUS0/icx)')
    for d in ('imagesTr', 'labelsTr'):
        os.makedirs(os.path.join(p['raw'], d), exist_ok=True)
    open(os.path.join(p['raw'], OWN), 'w').write('made by trillium/janus1l (#306)\n')
    present = {}
    with Pool(n_proc) as pool:
        for c, v in pool.imap_unordered(_one, [(c, p['raw'], cases_dir, icx_dir) for c in ids]):
            present[c] = v
    with open(os.path.join(p['raw'], 'dataset.json'), 'w') as f:
        json.dump(dataset_json(len(present)), f, indent=1)
    counts = {k: sum(v in vals for vals in present.values()) for k, v in config.LABELS.items() if v}
    return {'cases': len(present), 'cases_with_class': counts}


def check_raw(work, sp):
    p = paths(work)
    img = sorted(f[:-len('_0000.nii.gz')] for f in os.listdir(os.path.join(p['raw'], 'imagesTr')))
    lab = sorted(f[:-len('.nii.gz')] for f in os.listdir(os.path.join(p['raw'], 'labelsTr')) if f.endswith('.nii.gz'))
    cases.index718(sp, img)
    cases.index718(sp, lab)
    return len(img), len(lab)


def place_plans(work, j0_model_dir, env=None, log=None):
    """Step T's plans as Dataset715_ICX4/<P>.json; target folder made; move to 718 with -tp = -sp; fingerprint
    placed; the plans check. Returns the check line."""
    p = paths(work)
    j0_plans = os.path.join(j0_model_dir, 'plans.json')
    j0_fp = os.path.join(j0_model_dir, 'dataset_fingerprint.json')
    pins.check_file(j0_plans, pins.PLANS_SHA256, "Janus 0's plans.json (Step T)")
    pins.check_file(j0_fp, pins.FINGERPRINT_SHA256, "Janus 0's dataset_fingerprint.json (Step T)")
    return place_plans_unpinned(work, j0_plans, j0_fp, env, log, pinned=True)


def place_plans_unpinned(work, j0_plans, j0_fp, env=None, log=None, pinned=False):
    p = paths(work)
    os.makedirs(p['src_pp'], exist_ok=True)
    shutil.copyfile(j0_plans, os.path.join(p['src_pp'], config.PLANS + '.json'))
    os.makedirs(p['pp'], exist_ok=True)                                     # L-A35 #5
    run(['nnUNetv2_move_plans_between_datasets', '-s', str(config.SRC_ID), '-t', str(config.DS_ID),
         '-sp', config.PLANS, '-tp', config.PLANS], nnunet_env(work, env), log)
    shutil.copyfile(j0_fp, os.path.join(p['pp'], 'dataset_fingerprint.json'))
    errs = plans1l.check(open(j0_plans, 'rb').read(), open(os.path.join(p['pp'], config.PLANS + '.json'), 'rb').read(),
                         open(j0_fp, 'rb').read(),
                         open(os.path.join(p['pp'], 'dataset_fingerprint.json'), 'rb').read(), pins=pinned)
    if errs:
        raise PrepareError('refusing: ' + plans1l.line(errs))
    return plans1l.line(errs)


def place_preprocess_inputs(work):
    """dataset.json placed in the preprocessed folder (an existing copy must be identical) and every file
    `nnUNetv2_preprocess` reads from there present, else refuse in seconds (#404)."""
    p = paths(work)
    msg = ppinputs.place_dataset_json(p['raw'], p['pp'])
    ppinputs.check_preprocess_inputs(p['pp'], config.PLANS)
    return msg


def preprocess(work, n_proc, env=None, log=None):
    place_preprocess_inputs(work)
    run(['nnUNetv2_preprocess', '-d', str(config.DS_ID), '-plans_name', config.PLANS, '-c', config.CONF,
         '-np', str(min(n_proc, 20))], nnunet_env(work, env), log)


def preprocessed_ids(work):
    p = paths(work)
    with open(os.path.join(p['pp'], config.PLANS + '.json')) as f:
        ident = json.load(f)['configurations'][config.CONF]['data_identifier']
    d = os.path.join(p['pp'], ident)
    return sorted({f.split('.')[0] for f in os.listdir(d) if not f.startswith('.')
                   and not f.endswith('_seg.b2nd') and f.split('.')[0].startswith('c')})


def prepare(work, j0_model_dir, cases_dir, icx_dir, n_proc):
    sp = cases.load()
    refuse_used_id(work)
    check_labels_match_janus0(j0_model_dir)
    p = paths(work)
    census = os.path.join(work, 'prepare_census.json')
    if not os.path.exists(os.path.join(work, '.raw_done')):
        c = write_raw(work, sp, cases_dir, icx_dir, n_proc)
        json.dump(c, open(census, 'w'), indent=1)
        open(os.path.join(work, '.raw_done'), 'w').write('ok')
    n_img, n_lab = check_raw(work, sp)
    print(f'[janus1l] {config.DS}: {n_img} images, {n_lab} labels (the 620 + the locked 100), no sealed id', flush=True)
    print(f'[janus1l] per-class case counts: {open(census).read().strip()}', flush=True)
    if not os.path.exists(os.path.join(work, '.plans_done')):
        msg = place_plans(work, j0_model_dir)
        open(os.path.join(work, '.plans_done'), 'w').write(msg)
    print('[janus1l] ' + open(os.path.join(work, '.plans_done')).read(), flush=True)
    print('[janus1l] ' + place_preprocess_inputs(work), flush=True)
    if not os.path.exists(os.path.join(work, '.preprocess_done')):
        preprocess(work, n_proc)
        open(os.path.join(work, '.preprocess_done'), 'w').write('ok')
    with open(os.path.join(p['pp'], 'splits_final.json'), 'w') as f:
        json.dump(cases.splits_final(sp), f, indent=1)
    cases.check_splits_final(pins.load_json(os.path.join(p['pp'], 'splits_final.json')), sp)
    cases.index718(sp, preprocessed_ids(work))
    print('[janus1l] preprocessed: the 720, none sealed; splits_final.json: two entries, train the 620, '
          f'val the 10 lowest-id tuning cases {sp["val10"][0]}..{sp["val10"][-1]}', flush=True)
    open(os.path.join(work, '.prepare_done'), 'w').write('ok')
    return 0


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) != 5:
        sys.exit(__doc__)
    try:
        sys.exit(prepare(a[0], a[1], a[2], a[3], int(a[4])))
    except (PrepareError, ppinputs.InputError, cases.CaseError, split.SplitError, pins.PinError) as e:
        sys.exit(f'[janus1l] {e}')
