"""Every self-test `check` runs (L-A21 1-9, L-A38 10-14). Each first shows that a broken fixture fails, then that
the real thing passes. Synthetic data only: no CT, label, prediction or score of any case is read.

  python -m janus1l.selftest            # all; exit 1 on the first failure (a missing torch / nnU-Net is a failure)
  python -m janus1l.selftest <name>...  # some

 1 split          the D45 pins (janus1f.split); a locked or sealed id in training refuses; val10 inside the tuning 60
 2 sealed         a sealed id refuses at index, prepare, trainer, predict, transfer and decomposition
 3 no_plan_step   a mocked PATH: no fingerprint or planning call; the plans check passes; a changed percentile refuses
 4 strict_load    finetune_load: bitwise, heads included (nnU-Net's own loader would leave the heads random)
 5 fingerprint    the fingerprint check refuses a missing or changed file; the sealed list resolves from segtrain
 6 trainer_diff   nnUNetTrainer_janus1l against the recipe, from live objects on a toy dataset (the stock trainer fails)
 7 t_applied      exports at t are threshold_export.py's, byte for byte, in folders that carry their t
 8 ensemble       nnUNetv2_ensemble --save_npz of two copies of one fold reproduces it (no --save_npz: no npz)
 9 gate           gate.py --selftest (14 cases) and pipeline_check.py S1-S5 (S5: six mutants killed)
10 compile        the copied compile_flag guard refuses an unset or malformed JANUS0_COMPILE
11 folders15      L-A33's 15 folders t0.600 ... t0.250, 0.425 not rounded to t0.42, read back by rule_t.py
12 ledger_first   the looks ledger opens before any locked-100 export is scored; a second or third look refuses
13 tp_equals_sp   nnU-Net's move_plans with -tp = -sp keeps plans_name and data_identifier; -tp != -sp refuses
14 select_pin     collect refuses a select.json that is not 73d6717b...462f
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

from . import cases, config, guards, jobs, ledger, plans1l, prepare


class Skip(Exception):
    """A dependency (torch, nnU-Net) is missing. `check` counts this as a failure; CI's janus1l job installs them."""


def _need(*mods):
    for m in mods:
        if importlib.util.find_spec(m) is None:
            raise Skip(f'{m} is not installed')


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m                         # so a worker pool can unpickle its functions by module name
    sys.path.insert(0, os.path.dirname(path))
    try:
        spec.loader.exec_module(m)
    finally:
        sys.path.pop(0)
    return m


def _refuses(fn, *a, exc=Exception, **k):
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            fn(*a, **k)
    except SystemExit as e:
        return e.code not in (0, None)
    except exc:
        return True
    return False


def _ctx(tmp):
    return dict(R=config.ROOT, J0=os.path.join(tmp, 'janus0'), W0=os.path.join(tmp, 'j1l_job0'),
                W=os.path.join(tmp, 'j1l'), VENV=os.path.join(tmp, 'venv'), CASES=os.path.join(tmp, 'cases'),
                COMPILE='f', A1_ONLY=False, RTS='0' * 64)


def _softmax(z):
    e = np.exp(z - z.max(0, keepdims=True))
    return e / e.sum(0, keepdims=True)


def _toy_plans():
    return {'dataset_name': config.SRC, 'plans_name': config.PLANS, 'image_reader_writer': 'SimpleITKIO',
            'configurations': {config.CONF: {'batch_dice': False, 'spacing': [0.5, 0.5, 0.5],
                                             'patch_size': [256, 256, 256], 'batch_size': 2,
                                             'data_identifier': f'{config.PLANS}_{config.CONF}'}},
            'foreground_intensity_properties_per_channel': {'0': {'percentile_00_5': -100.0,
                                                                  'percentile_99_5': 900.0}}}


# ---------------------------------------------------------------------------------------------------- 1
def t_split():
    """1. Split pins; a locked or sealed id in training refuses; val10 inside the tuning 60."""
    from janus1f import split
    sp = cases.load()
    with tempfile.TemporaryDirectory() as d:
        bad = json.load(open(os.path.join(config.ROOT, 'configs', 'janus1', 'split-2026-11.json')))
        bad['train620'] = sorted(bad['train620'])[1:] + [sorted(bad['locked100'])[0]]
        p = os.path.join(d, 'split.json')
        json.dump(bad, open(p, 'w'))
        assert _refuses(split.load, p), 'a split with a locked id in training loaded'
    assert _refuses(split.refuse_training, sp['train620'] + [sp['locked100'][0]], sp), 'locked id trained on'
    assert _refuses(split.refuse_training, sp['train620'] + [sorted(sp['sealed'])[0]], sp), 'sealed id trained on'
    wrong = [{'train': sp['train620'], 'val': sorted(sp['train620'])[:10]}] * 2
    assert _refuses(cases.check_splits_final, wrong, sp), 'val = the 10 lowest of the 620 passed'
    assert len(sp['train620']) == 620 and len(sp['locked100']) == 100 and len(sp['val10']) == 10
    assert set(sp['val10']) <= set(sp['tuning60']) and not set(sp['train620']) & set(sp['locked100'])
    assert not (set(sp['train620']) | set(sp['locked100'])) & sp['sealed']
    cases.check_splits_final(cases.splits_final(sp), sp)
    return 'pins hold (620 / 100, val 10 inside the tuning 60); a locked, sealed or wrong-val split refuses'


# ---------------------------------------------------------------------------------------------------- 2
def t_sealed():
    """2. A sealed id refuses at index, prepare, trainer, predict, transfer and decomposition."""
    from segtrain.nnunet_ext.sealed_guard import refuse_sealed
    sp = cases.load()
    s = sorted(sp['sealed'])[0]
    stages = {}
    stages['index'] = _refuses(cases.index718, sp, sorted(set(cases.index718(sp)) - {sp['locked100'][0]}) + [s])
    with tempfile.TemporaryDirectory() as d:
        raw = prepare.paths(d)['raw']
        for sub in ('imagesTr', 'labelsTr'):
            os.makedirs(os.path.join(raw, sub))
        ids = cases.index718(sp)
        for c in ids:
            open(os.path.join(raw, 'imagesTr', f'{c}_0000.nii.gz'), 'w').close()
            open(os.path.join(raw, 'labelsTr', f'{c}.nii.gz'), 'w').close()
        assert prepare.check_raw(d, sp) == (720, 720)
        open(os.path.join(raw, 'imagesTr', f'{s}_0000.nii.gz'), 'w').close()
        stages['prepare'] = _refuses(prepare.check_raw, d, sp)
    stages['trainer'] = _refuses(refuse_sealed, [sp['train620'][0], s])
    assert refuse_sealed(sp['train620'][:5]) == 5
    stages['predict'] = _refuses(cases.refuse_predict, sp['locked100'][1:] + [s], sp, 'locked100')
    rt = _module('rule_t', config.RT)
    stages['transfer'] = _refuses(rt.check, sp['d60'][:3] + [s])
    rt.check(sp['d60'][:3])
    ed = _module('error_decomp', os.path.join(config.ROOT, 'experiments', 'Bridge', 'j1l_r2', 'error_decomp.py'))
    stages['decomposition'] = _refuses(ed.run, [s], '/nonexistent', '/nonexistent', '/nonexistent', {}, 1)
    missed = [k for k, v in stages.items() if not v]
    assert not missed, f'a sealed id was not refused at {missed}'
    return 'sealed id refused at ' + ', '.join(stages)


# ---------------------------------------------------------------------------------------------------- 3
_STUB_MOVE = r'''#!/usr/bin/env python3
import json, os, sys
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
pp = os.environ['nnUNet_preprocessed']
p = json.load(open(os.path.join(pp, 'Dataset715_ICX4', a['-sp'] + '.json')))
p['dataset_name'] = 'Dataset718_Janus1L'; p['image_reader_writer'] = 'NibabelIOWithReorient'; p['plans_name'] = a['-tp']
if os.environ.get('STUB_MUTATE'):
    p['foreground_intensity_properties_per_channel']['0']['percentile_00_5'] = -99.0
json.dump(p, open(os.path.join(pp, 'Dataset718_Janus1L', a['-tp'] + '.json'), 'w'))
'''
_STUB_FORBIDDEN = '#!/bin/sh\ntouch "$STUB_CALLED"\nexit 1\n'


def t_no_plan_step():
    """3. Mocked PATH: no fingerprint or planning call; the plans check passes; a changed percentile refuses."""
    with tempfile.TemporaryDirectory() as d:
        bin_ = os.path.join(d, 'bin')
        os.makedirs(bin_)
        for n, body in [('nnUNetv2_move_plans_between_datasets', _STUB_MOVE)] + [(f, _STUB_FORBIDDEN)
                                                                                 for f in prepare.FORBIDDEN]:
            open(os.path.join(bin_, n), 'w').write(body)
            os.chmod(os.path.join(bin_, n), 0o755)
        called = os.path.join(d, 'CALLED')
        env = dict(os.environ, PATH=bin_ + os.pathsep + os.environ.get('PATH', ''), STUB_CALLED=called)
        j0p, j0f = os.path.join(d, 'plans.json'), os.path.join(d, 'fp.json')
        json.dump(_toy_plans(), open(j0p, 'w'))
        open(j0f, 'w').write('{"spacings": []}')
        # broken: a planning call is refused before it runs (the stub never fires)
        assert _refuses(prepare.run, ['nnUNetv2_plan_experiment', '-d', '718'], env), 'a planning call ran'
        assert _refuses(prepare.run, ['nnUNetv2_extract_fingerprint', '-d', '718'], env), 'a fingerprint call ran'
        assert not os.path.exists(called)
        w = os.path.join(d, 'w')
        log = []
        with contextlib.redirect_stdout(io.StringIO()):
            line = prepare.place_plans_unpinned(w, j0p, j0f, env, log)
        assert 'OK' in line and not os.path.exists(called)
        assert [c[0] for c in log] == ['nnUNetv2_move_plans_between_datasets'] and log[0][-2:] == ['-tp', config.PLANS]
        w2 = os.path.join(d, 'w2')
        env2 = dict(env, STUB_MUTATE='1')
        assert _refuses(prepare.place_plans_unpinned, w2, j0p, j0f, env2), 'a changed percentile passed'
    return 'no fingerprint or plan call (refused by name); moved plans pass the check; a changed percentile refuses'


# ---------------------------------------------------------------------------------------------------- 4
def _tiny_net(seed, features=(4, 8, 8)):
    import torch
    from dynamic_network_architectures.architectures.unet import PlainConvUNet
    torch.manual_seed(seed)
    return PlainConvUNet(1, len(features), list(features), torch.nn.Conv3d, 3, [1, 2, 2], 1, 5, 1, conv_bias=True,
                         norm_op=torch.nn.InstanceNorm3d, norm_op_kwargs={'eps': 1e-5, 'affine': True},
                         nonlin=torch.nn.LeakyReLU, deep_supervision=True)


def t_strict_load():
    """4. finetune_load: strict and bitwise, heads included; nnU-Net's own loader would leave the heads random."""
    _need('torch', 'dynamic_network_architectures')
    import torch
    from segtrain.nnunet_ext.finetune_load import load_finetune_source
    plans = {'configurations': {config.CONF: {'spacing': [0.5] * 3, 'patch_size': [16] * 3}},
             'foreground_intensity_properties_per_channel': {'0': {'percentile_00_5': -1.0, 'percentile_99_5': 1.0}},
             'transpose_forward': [0, 1, 2], 'transpose_backward': [0, 1, 2]}
    dj = {'labels': dict(config.LABELS)}
    src, dst = _tiny_net(1), _tiny_net(2)
    heads = [k for k in src.state_dict() if '.seg_layers.' in k]
    with tempfile.TemporaryDirectory() as d:
        ck = os.path.join(d, 'checkpoint_final.pth')
        torch.save({'network_weights': src.state_dict(), 'current_epoch': 1000, 'trainer_name': config.J0_TRAINER,
                    'init_args': {'plans': plans, 'configuration': config.CONF, 'fold': 0, 'dataset_json': dj}}, ck)
        if importlib.util.find_spec('nnunetv2') is not None:      # broken: the stock loader skips the heads
            from nnunetv2.run.load_pretrained_weights import load_pretrained_weights
            stock = _tiny_net(2)
            with contextlib.redirect_stdout(io.StringIO()):
                load_pretrained_weights(stock, ck, verbose=False)
            assert not all(torch.equal(stock.state_dict()[k], src.state_dict()[k]) for k in heads), \
                'the stock loader copied the heads (premise of A17a gone)'
        other = json.loads(json.dumps(dj))
        other['labels']['ramus'] = 5
        assert _refuses(load_finetune_source, _tiny_net(3), ck, plans, config.CONF, other), 'other classes loaded'
        s = load_finetune_source(dst, ck, plans, config.CONF, dj)
    assert all(torch.equal(dst.state_dict()[k], v) for k, v in src.state_dict().items())
    assert s['heads_loaded'] and s['n_head_tensors'] == len(heads)
    return f'{len(src.state_dict())} tensors bitwise ({len(heads)} head tensors); stock loader leaves heads; ' \
           'other classes refused'


# ---------------------------------------------------------------------------------------------------- 5
def t_fingerprint():
    """5. The fingerprint is present and pinned (a missing or changed one refuses); the sealed list resolves."""
    from janus1f import pins, split
    from segtrain import proxy
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, 'dataset_fingerprint.json')
        assert _refuses(pins.check_file, f, pins.FINGERPRINT_SHA256, 'fingerprint'), 'a missing fingerprint passed'
        open(f, 'w').write('{}')
        assert _refuses(pins.check_file, f, pins.FINGERPRINT_SHA256, 'fingerprint'), 'a changed fingerprint passed'
        open(f, 'w').write('{}')
        assert pins.check_file(f, pins.sha256_file(f), 'fingerprint')
        assert _refuses(proxy.load_sealed, os.path.join(d, 'nope.json')), 'a missing sealed list passed'
    got = proxy.load_sealed()                                     # the path a training run resolves
    assert got == split.load_sealed() and len(got) == 100
    env = os.environ.get('SEGTRAIN_SEALED_LIST')
    if env:
        assert proxy.load_sealed(env) == got, f'SEGTRAIN_SEALED_LIST={env} is not the sealed list of record'
    return 'missing / changed fingerprint refused; sealed list resolves from segtrain (100 ids) = janus1f.split\'s'


# ---------------------------------------------------------------------------------------------------- 6
def _tiny_trainer_plans():
    p = os.path.join(config.ROOT, 'trillium-results', 'round5', 'atlas', 'results')
    plans = json.load(open(os.path.join(p, 'nnUNetResEncUNetPlans_60G_iso05.json')))
    dj = json.load(open(os.path.join(p, 'dataset.json')))
    c = plans['configurations'][config.CONF]
    c['patch_size'] = [16, 16, 16]
    c['architecture'] = {
        'network_class_name': 'dynamic_network_architectures.architectures.unet.PlainConvUNet',
        'arch_kwargs': {'n_stages': 3, 'features_per_stage': [4, 8, 8], 'conv_op': 'torch.nn.modules.conv.Conv3d',
                        'kernel_sizes': [[3, 3, 3]] * 3, 'strides': [[1, 1, 1], [2, 2, 2], [2, 2, 2]],
                        'n_conv_per_stage': [1, 1, 1], 'n_conv_per_stage_decoder': [1, 1], 'conv_bias': True,
                        'norm_op': 'torch.nn.modules.instancenorm.InstanceNorm3d',
                        'norm_op_kwargs': {'eps': 1e-5, 'affine': True}, 'dropout_op': None,
                        'dropout_op_kwargs': None, 'nonlin': 'torch.nn.LeakyReLU', 'nonlin_kwargs': {'inplace': True}},
        '_kw_requires_import': ['conv_op', 'norm_op', 'dropout_op', 'nonlin']}
    return plans, dj


def trainer_diff(t, stock_scales):
    """The recipe (master plan §2), read from a live trainer. Returns the list of differences."""
    import torch
    errs = []
    def want(name, got, exp):
        if got != exp:
            errs.append(f'{name}: {got!r} != {exp!r}')
    inner = getattr(t.loss, 'loss', t.loss)
    want('loss', (type(t.loss).__name__, type(inner).__name__), ('DeepSupervisionWrapper', 'DC_and_CE_loss'))
    want('CE weight', getattr(getattr(inner, 'ce', None), 'weight', 'absent'), None)
    want('oversample', t.oversample_foreground_percent, 0.33)
    want('probabilistic oversampling', t.probabilistic_oversampling, False)
    want('iterations', (t.num_iterations_per_epoch, t.num_val_iterations_per_epoch), (250, 50))
    want('epochs', t.num_epochs, 250)
    want('batch', t.batch_size, t.configuration_manager.batch_size)
    want('patch', list(t.configuration_manager.patch_size), list(t.plans_manager.plans['configurations'][
        config.CONF]['patch_size']))
    want('DS scales', [list(map(float, s)) for s in t._get_deep_supervision_scales()],
         [list(map(float, s)) for s in stock_scales])
    o = t.optimizer
    want('optimizer', type(o).__name__, 'SGD')
    g = o.param_groups[0]
    want('SGD', (g['momentum'], g['nesterov'], g['weight_decay']), (0.99, True, 3e-5))
    want('mirror (training)', t.configure_rotation_dummyDA_mirroring_and_inital_patch_size()[3], None)
    want('mirror (inference)', t.inference_allowed_mirroring_axes, None)
    want('save_every', t.save_every, 10)
    d = t.lr_scheduler.describe() if hasattr(t.lr_scheduler, 'describe') else {}
    want('LR peak / warm-up / total', (d.get('peak_lr'), d.get('warmup_iters'), d.get('total_iters')),
         (1e-2, 2500, 62500))
    if d:
        want('LR first', round(d['lr_first'], 12), round(1e-2 / 2500, 12))
        want('LR end of warm-up', round(d['lr_end_of_warmup'], 12), 1e-2)
        if not 0 < d['lr_last'] < 1e-4:
            errs.append(f"LR last {d['lr_last']} not in (0, 1e-4)")
    del torch
    return errs


def t_trainer_diff():
    """6. nnUNetTrainer_janus1l from live objects on a toy dataset; the stock nnUNetTrainer differs."""
    _need('torch', 'nnunetv2')
    import torch
    from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer
    from segtrain.nnunet_ext.nnUNetTrainer_janus1l import nnUNetTrainer_janus1l
    from segtrain.nnunet_ext.nnUNetTrainer_segtrain_coronary import nnUNetTrainer_segtrain_coronary
    plans, dj = _tiny_trainer_plans()
    keep = {k: os.environ.get(k) for k in ('nnUNet_raw', 'nnUNet_preprocessed', 'nnUNet_results', 'SEGTRAIN_EPOCHS',
                                           'SEGTRAIN_ITERATIONS', 'SEGTRAIN_WARMUP_ITERS', 'SEGTRAIN_SAVE_EVERY',
                                           'SEGTRAIN_FINETUNE_FROM')}
    with tempfile.TemporaryDirectory() as d:
        try:
            for k in ('nnUNet_raw', 'nnUNet_preprocessed', 'nnUNet_results'):
                os.environ[k] = d
            for k in ('SEGTRAIN_EPOCHS', 'SEGTRAIN_ITERATIONS', 'SEGTRAIN_WARMUP_ITERS'):
                os.environ.pop(k, None)
            os.environ['SEGTRAIN_SAVE_EVERY'] = '10'
            ident = plans['configurations'][config.CONF]['data_identifier']
            os.makedirs(os.path.join(d, plans['dataset_name'], ident))
            open(os.path.join(d, plans['dataset_name'], ident, 'x.b2nd'), 'wb').close()
            cpu = torch.device('cpu')

            def build(cls):
                p = json.loads(json.dumps(plans))
                p['continue_training'] = False
                with contextlib.redirect_stdout(io.StringIO()):
                    t = cls(p, config.CONF, 0, dj, cpu)
                    t.initialize()
                return t
            torch.manual_seed(1)
            master = build(nnUNetTrainer_segtrain_coronary)
            ck = os.path.join(d, 'checkpoint_final.pth')
            torch.save({'network_weights': master.network.state_dict(), 'init_args': master.my_init_kwargs,
                        'trainer_name': config.J0_TRAINER, 'current_epoch': 1000}, ck)
            os.environ['SEGTRAIN_FINETUNE_FROM'] = ck
            stock = build(nnUNetTrainer)
            scales = stock._get_deep_supervision_scales()
            bad = trainer_diff(stock, scales)
            assert len(bad) >= 4, f'the stock trainer passed the recipe diff: {bad}'
            os.environ['SEGTRAIN_EPOCHS'] = '5'
            assert _refuses(build, nnUNetTrainer_janus1l), 'SEGTRAIN_EPOCHS set was not refused'
            os.environ.pop('SEGTRAIN_EPOCHS')
            torch.manual_seed(2)
            t = build(nnUNetTrainer_janus1l)
            errs = trainer_diff(t, scales)
            assert not errs, errs
            src, got = master.network.state_dict(), t.network.state_dict()
            assert all(torch.equal(src[k], got[k]) for k in src), 'Janus 0 not loaded bitwise'
            with contextlib.redirect_stdout(io.StringIO()):
                assert t.perform_actual_validation() is None
            assert not os.path.exists(os.path.join(t.output_folder, 'validation'))
        finally:
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    return f'recipe holds on the live trainer (CE weight None, no mirroring, SGD 0.99 Nesterov, 250 x 250/50, ' \
           f'save 10, LR {1e-2 / 2500:.0e} -> 1e-2 -> poly); the stock trainer differs in {len(bad)} items'


# ---------------------------------------------------------------------------------------------------- 7
def _write_member(folder, case, prob, sp=(0.5, 0.5, 0.5)):
    import nibabel as nib
    os.makedirs(folder, exist_ok=True)
    np.savez_compressed(os.path.join(folder, case + '.npz'), probabilities=prob.transpose(0, 3, 2, 1))
    nib.save(nib.Nifti1Image(prob.argmax(0).astype(np.uint8), np.diag(list(sp) + [1])),
             os.path.join(folder, case + '.nii.gz'))


def t_t_applied():
    """7. Exports at t are threshold_export.py's, byte for byte, and every file sits in its t's folder."""
    import nibabel as nib
    te = _module('threshold_export', config.TE)
    rng = np.random.default_rng(7)
    prob = _softmax(rng.normal(size=(5, 8, 9, 10)).astype(np.float32) * 2).astype(np.float32)
    case = cases.load()['d60'][0]
    with tempfile.TemporaryDirectory() as d:
        _write_member(os.path.join(d, 'p'), case, prob)
        row = te.one((os.path.join(d, 'p', case + '.npz'), os.path.join(d, 'out'), [0.35, 0.5], 3))
        got = np.asarray(nib.load(os.path.join(d, 'out', 't0.350', case + '.nii.gz')).dataobj)
        want = te.threshold(prob, 0.35)
        argmax = np.asarray(nib.load(os.path.join(d, 'out', 't0.500', case + '.nii.gz')).dataobj)
        assert not np.array_equal(argmax, want), 'broken fixture: the argmax export equals the t = 0.35 export'
        assert np.array_equal(got, want) and got.dtype == np.uint8
        assert np.array_equal(argmax, prob.argmax(0))
        assert set(row) == {'case', '0.350', '0.500'} and row['0.350'] == int((want > 0).sum())
        assert sorted(os.listdir(os.path.join(d, 'out'))) == ['t0.350', 't0.500']
    return f"t0.350 export = threshold(prob, 0.35) byte for byte ({row['0.350']} vs {row['0.500']} vessel voxels " \
           'at argmax); folders carry their t'


# ---------------------------------------------------------------------------------------------------- 8
def t_ensemble():
    """8. nnUNetv2_ensemble --save_npz of two copies of one fold reproduces that fold; without --save_npz no npz."""
    _need('nnunetv2', 'SimpleITK')
    from nnunetv2.ensembling.ensemble import ensemble_folders
    import pickle
    rng = np.random.default_rng(8)
    dj = {'channel_names': {'0': 'CT'}, 'labels': dict(config.LABELS), 'file_ending': '.nii.gz'}
    plans = {'image_reader_writer': 'SimpleITKIO', 'configurations': {}, 'dataset_name': config.DS,
             'plans_name': config.PLANS}
    props = {'sitk_stuff': {'spacing': (0.5, 0.5, 0.5), 'origin': (0.0, 0.0, 0.0),
                            'direction': (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)}, 'spacing': [0.5] * 3}
    with tempfile.TemporaryDirectory() as d:
        f0, f1 = os.path.join(d, 'f0'), os.path.join(d, 'f1')
        for f, seed in ((f0, 0), (f1, 1)):
            os.makedirs(f)
            json.dump(dj, open(os.path.join(f, 'dataset.json'), 'w'))
            json.dump(plans, open(os.path.join(f, 'plans.json'), 'w'))
            for c in ('c9001', 'c9002'):
                p = _softmax(np.random.default_rng(seed * 10 + int(c[-1])).normal(size=(5, 6, 7, 8)) * 2)
                np.savez_compressed(os.path.join(f, c + '.npz'), probabilities=p.astype(np.float32))
                pickle.dump(props, open(os.path.join(f, c + '.pkl'), 'wb'))
        copy = os.path.join(d, 'f0copy')
        shutil.copytree(f0, copy)
        with contextlib.redirect_stdout(io.StringIO()):
            ensemble_folders([f0, copy], os.path.join(d, 'nosave'), save_merged_probabilities=False, num_processes=1)
            ensemble_folders([f0, copy], os.path.join(d, 'E'), save_merged_probabilities=True, num_processes=1)
            ensemble_folders([f0, f1], os.path.join(d, 'E01'), save_merged_probabilities=True, num_processes=1)
        assert not [x for x in os.listdir(os.path.join(d, 'nosave')) if x.endswith('.npz')], \
            'ensemble without --save_npz wrote probabilities'
        for c in ('c9001', 'c9002'):
            a = np.load(os.path.join(f0, c + '.npz'))['probabilities']
            e = np.load(os.path.join(d, 'E', c + '.npz'))['probabilities']
            e01 = np.load(os.path.join(d, 'E01', c + '.npz'))['probabilities']
            b = np.load(os.path.join(f1, c + '.npz'))['probabilities']
            assert not np.allclose(e01, a), 'broken fixture: two different folds reproduced fold 0'
            assert np.allclose(e01, (a + b) / 2, atol=1e-6), 'E is not the mean softmax'
            assert np.array_equal(e, a), 'ensemble of two copies of a fold did not reproduce it'
    del rng
    return 'two copies of a fold reproduce it bitwise; two folds give the mean softmax; no --save_npz, no .npz'


# ---------------------------------------------------------------------------------------------------- 9
def t_gate():
    """9. gate.py --selftest (14) and pipeline_check.py S1-S5 (S5: six mutants killed)."""
    _need('scipy', 'skimage', 'nibabel')
    r = subprocess.run([sys.executable, config.GATE, '--selftest'], capture_output=True, text=True)
    assert r.returncode == 0, 'gate.py --selftest failed: ' + (r.stdout + r.stderr)[-400:]
    out = os.path.join(os.path.dirname(config.PIPELINE_CHECK), 'pipeline_check.json')
    before = open(out, 'rb').read() if os.path.exists(out) else None
    try:
        r2 = subprocess.run([sys.executable, config.PIPELINE_CHECK], capture_output=True, text=True,
                            cwd=tempfile.gettempdir())
        res = json.load(open(out))
    finally:
        if before is not None:
            open(out, 'wb').write(before)                    # pipeline_check.json is the judge's file of record
    assert r2.returncode == 0 and all(v['passed'] for v in res.values()), r2.stdout[-600:]
    m = res['S5 gate self-test kills every mutant']['mutants']
    assert len(m) == 6 and all(m.values()), m
    return f'gate.py --selftest passed ({r.stdout.strip().splitlines()[-1][:60]}...); pipeline_check S1-S5 pass, ' \
           '6 of 6 mutants killed'


# ---------------------------------------------------------------------------------------------------- 10
def _compile_fn():
    src = open(os.path.join(config.HERE, 'janus1l')).read()
    a = src.index('compile_flag() {')
    b = src.index('\n}\n', a) + 3
    return src[a:b]


def compile_guard(value):
    """Run the launcher's own compile_flag function (copied as is from 1-F) with JANUS0_COMPILE=value."""
    env = {k: v for k, v in os.environ.items() if k != 'JANUS0_COMPILE'}
    if value is not None:
        env['JANUS0_COMPILE'] = value
    sh = ('say() { printf "[janus1l] %s\\n" "$*"; }\n'
          'die() { printf "[janus1l] REFUSE: %s\\n" "$*" >&2; exit 1; }\n' + _compile_fn() + 'compile_flag\n')
    return subprocess.run(['bash', '-c', sh], capture_output=True, text=True, env=env)


def t_compile():
    """10. The JANUS0_COMPILE refusal (L-A31): unset or not t/f refuses; t and f pass."""
    f1f = open(os.path.join(config.ROOT, 'trillium', 'janus1f', 'janus1f')).read()
    assert _compile_fn() in f1f, 'the compile_flag guard is not 1-F\'s, copied as is'
    for bad in (None, '', 'false', 'T', '0'):
        r = compile_guard(bad)
        assert r.returncode != 0 and 'REFUSE' in r.stderr, f'JANUS0_COMPILE={bad!r} was not refused'
    for ok in ('t', 'f'):
        r = compile_guard(ok)
        assert r.returncode == 0 and f'nnUNet_compile = JANUS0_COMPILE = {ok}' in r.stdout, r.stderr
    assert _refuses(guards.compile_value, {}) and guards.compile_value({'JANUS0_COMPILE': 'f'}) == 'f'
    return "unset, '', 'false', 'T', '0' refused; t and f pass (the guard is 1-F's, byte for byte)"


# ---------------------------------------------------------------------------------------------------- 11
def _tube(r_half, shape=(24, 30, 40)):
    x, y, z = np.indices(shape) * 0.5
    d = np.hypot(x - 6, y - 7.5)
    pv = np.clip(0.5 - (d - r_half) / 1.5, 0.0, 1.0)
    p = np.zeros((5,) + shape, np.float32)
    p[2], p[3], p[0] = pv * 0.9, pv * 0.1, 1 - pv
    return p


def t_folders15():
    """11. L-A33's 15 folders: t0.600 ... t0.250, 0.425 not rounded, read back by rule_t.py --grid."""
    _need('scipy', 'skimage', 'nibabel')
    te = _module('threshold_export', config.TE)
    rt = _module('rule_t', config.RT)
    grid = list(config.GRID)
    assert len(grid) == 15 and grid[0] == 0.6 and grid[-1] == 0.25 and 0.425 in grid
    assert te.folder(0.425, 2) == 't0.42', 'broken fixture: two digits do not misname 0.425'
    d60 = cases.load()['d60'][:2]
    with tempfile.TemporaryDirectory() as d:
        for c in d60:
            _write_member(os.path.join(d, 'j0'), c, _tube(1.2))
            _write_member(os.path.join(d, 'E'), c, _tube(1.6))
        for c in d60:
            te.one((os.path.join(d, 'E', c + '.npz'), os.path.join(d, 'thrE'), grid, 3))
            te.one((os.path.join(d, 'j0', c + '.npz'), os.path.join(d, 'thr0'), [config.TSTAR], 3))
            te.one((os.path.join(d, 'E', c + '.npz'), os.path.join(d, 'thr2'), grid, 2))
        names = sorted(os.listdir(os.path.join(d, 'thrE')))
        assert names == sorted('t%.3f' % t for t in grid) and 't0.425' in names and 't0.42' not in names, names
        assert _refuses(rt.run, os.path.join(d, 'thr0'), os.path.join(d, 'thr2'), config.TSTAR, d60, 1,
                        grid=grid, digits=3), 'rule_t read a two-digit export set as the 0.025 grid'
        res = rt.run(os.path.join(d, 'thr0'), os.path.join(d, 'thrE'), config.TSTAR, d60, 1, grid=grid, digits=3)
    assert len(res['dr_mm']) == 15 and '0.425' in res['dr_mm'] and res['t_C'] <= 0.5
    assert set(res['dr_zero_share']) == set(res['dr_mm'])
    return f"15 folders t0.600..t0.250 (t0.425 kept); rule_t reads them: t_C {res['t_C']} on a wider E; " \
           'a 2-digit set is refused'


# ---------------------------------------------------------------------------------------------------- 12
def t_ledger_first():
    """12. The ledger opens before any locked-100 export is made or scored; a repeat or third look refuses."""
    with tempfile.TemporaryDirectory() as d:
        ctx = _ctx(d)
        for a1 in (False, True):
            text = jobs.collect(dict(ctx, A1_ONLY=a1))
            assert not guards.script_order(text), guards.script_order(text)
        lines = jobs.collect(ctx).splitlines()
        i = next(k for k, l in enumerate(lines) if 'janus1l.ledger open' in l)
        j = next(k for k, l in enumerate(lines) if l.startswith('$SC '))
        bad = '\n'.join(lines[:i] + [lines[j]] + lines[i:j] + lines[j + 1:])
        assert guards.script_order(bad), 'broken fixture: a scorer before the ledger passed'
        assert guards.script_order(jobs.s_collect(ctx), 'janus1l.ledger open') == []
        p = os.path.join(d, 'looks.json')
        assert _refuses(ledger.open_look, p, config.MODEL_S), 'S opened before C'
        ledger.open_look(p, config.MODEL_C)
        assert _refuses(ledger.open_look, p, config.MODEL_C), 'a second C look opened'
        ledger.open_look(p, config.MODEL_S)
        assert _refuses(ledger.open_look, p, 'Janus 1-L.3'), 'a third model opened'
        assert [e['model'] for e in ledger.read(p)] == [config.MODEL_C, config.MODEL_S]
        for name in ('predict', 'transfer'):
            text = getattr(jobs, name)(ctx)
            assert not guards.scores_nothing(text), (name, guards.scores_nothing(text))
    return 'collect: hashes -> ledger -> exports and scorer (C, fallback, S); a moved scorer fails; ' \
           'repeat / out-of-order / third look refused; predict and transfer score nothing'


# ---------------------------------------------------------------------------------------------------- 13
_MOVE = r'''
import sys
from nnunetv2.experiment_planning.plans_for_pretraining.move_plans_between_datasets import move_plans_between_datasets
move_plans_between_datasets(715, 718, sys.argv[1], sys.argv[2])
'''


def t_tp_equals_sp():
    """13. nnU-Net 2.8.1's move_plans with -tp = -sp keeps plans_name and data_identifier; -tp != -sp refuses."""
    _need('nnunetv2', 'nibabel')
    import nibabel as nib
    j0 = _toy_plans()
    j0b = json.dumps(j0).encode()
    out = {}
    with tempfile.TemporaryDirectory() as d:
        for tp in (config.PLANS, 'nnUNetResEncUNetPlans_60G_iso05_X'):
            w = os.path.join(d, tp)
            p = prepare.paths(w)
            os.makedirs(os.path.join(p['raw'], 'imagesTr'))
            os.makedirs(p['src_pp'])
            os.makedirs(p['pp'])
            json.dump(prepare.dataset_json(1), open(os.path.join(p['raw'], 'dataset.json'), 'w'))
            nib.save(nib.Nifti1Image(np.zeros((4, 4, 4), np.int16), np.eye(4)),
                     os.path.join(p['raw'], 'imagesTr', 'c0000_0000.nii.gz'))
            open(os.path.join(p['src_pp'], config.PLANS + '.json'), 'wb').write(j0b)
            r = subprocess.run([sys.executable, '-c', _MOVE, config.PLANS, tp], env=prepare.nnunet_env(w),
                               capture_output=True, text=True)
            assert r.returncode == 0, r.stderr[-400:]
            out[tp] = plans1l.check(j0b, open(os.path.join(p['pp'], tp + '.json'), 'rb').read(), pins=False)
    bad = out['nnUNetResEncUNetPlans_60G_iso05_X']
    assert any('plans_name' in e for e in bad) and any('data_identifier' in e for e in bad), bad
    assert out[config.PLANS] == [], out[config.PLANS]
    return '-tp = -sp: plans check OK (only dataset_name and image_reader_writer rewritten); ' \
           '-tp != -sp: plans_name and data_identifier rewritten, refused'


# ---------------------------------------------------------------------------------------------------- 14
def t_select_pin():
    """14. collect refuses a look whose select.json is not 73d6717b...462f."""
    from janus1f import pins
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'select.json')
        json.dump({'chosen_t': '0.35', 'per_threshold': {}}, open(p, 'w'))
        assert _refuses(guards.select_ok, p, {}), 'a select.json that is not of record passed'
        assert _refuses(guards.select_ok, p, {'JANUS1L_SELECT_SHA256': pins.sha256_file(p)}), \
            'an exported hash other than the one of record passed'
        assert _refuses(guards.select_ok, os.path.join(d, 'nope.json'), {})
        sel, config.SEL = config.SEL, pins.sha256_file(p)          # the same function accepts the file of record
        try:
            assert guards.select_ok(p, {}) == config.SEL
        finally:
            config.SEL = sel
        text = jobs.collect(_ctx(d))
        assert f'SEL={sel}' in text and 'echo "$SEL  $W0/select.json" | sha256sum -c' in text
        r = subprocess.run(['bash', '-c', f'SEL={sel}; W0={d}; echo "$SEL  $W0/select.json" | sha256sum -c --quiet'],
                           capture_output=True, text=True)
        assert r.returncode != 0, "the collect script's own hash line accepted a wrong select.json"
        assert _refuses(guards.rule_t_ok, p, None) and _refuses(guards.rule_t_ok, p, '0' * 64)
    return f'a select.json other than {sel[:8]}...{sel[-4:]} refused (guard and the job\'s sha256sum -c line); ' \
           'a missing or wrong rule_t hash refused'


TESTS = (t_split, t_sealed, t_no_plan_step, t_strict_load, t_fingerprint, t_trainer_diff, t_t_applied, t_ensemble,
         t_gate, t_compile, t_folders15, t_ledger_first, t_tp_equals_sp, t_select_pin)


def run(names=None, strict=True):
    failed = 0
    for i, t in enumerate(TESTS, 1):
        if names and t.__name__[2:] not in names:
            continue
        try:
            msg = t()
            print(f'[janus1l] self-test {i:2d} {t.__name__[2:]:14s} PASS  {msg}', flush=True)
        except Skip as e:
            print(f'[janus1l] self-test {i:2d} {t.__name__[2:]:14s} {"FAIL" if strict else "SKIP"}  {e}', flush=True)
            failed += strict
        except Exception as e:  # noqa: BLE001
            print(f'[janus1l] self-test {i:2d} {t.__name__[2:]:14s} FAIL  {e.__class__.__name__}: {e}', flush=True)
            failed += 1
    return failed


if __name__ == '__main__':
    sys.exit(1 if run(sys.argv[1:]) else 0)
