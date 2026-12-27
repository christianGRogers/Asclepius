"""Models trained with a custom nnU-Net trainer (#494), against real nnU-Net 2.8.1.

Janus 0 (``nnUNetTrainerICX4``) and Janus 1-L (``nnUNetTrainer_janus1l``) name a trainer class
in their checkpoints that the module's stock nnunetv2 does not have, and a bundle carries no
code (D66). Here the #448 toy model plays that part: its checkpoint is rewritten to name
``nnUNetTrainer_e2eCustom``, a class that exists nowhere, and its folder renamed to match.

* The worker runs it when told ``--network-trainer nnUNetTrainer`` and predicts exactly what
  the stock-named model predicts; without it, it stops with ``TrainerNotAvailable``, a sentence
  a user can act on, not nnU-Net's traceback.
* ``model-release package`` writes ``network_trainer`` only after both classes build the same
  network: a trainer whose network differs is refused.
* The whole chain: the packaged bundle, parsed by the module, run by its ``Runner``.

Runs in CI's end-to-end job (torch, nnU-Net and the cached toy model); synthetic data only.
"""

import json
import os
import shutil
import sys
import time
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("torch")
pytest.importorskip("nnunetv2")

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
for extra in (REPO / "src", REPO / "slicer" / "InferenceEngine"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import inference_e2e_model as toymod  # noqa: E402
from InferenceEngineLib import manifest as mf  # noqa: E402
from InferenceEngineLib import predict_worker as pw  # noqa: E402
from InferenceEngineLib import runner as rn  # noqa: E402

from modelrelease import package as pk  # noqa: E402

CUSTOM = "nnUNetTrainer_e2eCustom"
#: Trainers for the packaging check, in an nnUNet_extTrainer folder as on Trillium.
SAME, WIDE = "nnUNetTrainer_e2eSame", "nnUNetTrainer_e2eWide"
EXT_TRAINERS = f'''
import torch
from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer


class {SAME}(nnUNetTrainer):
    """As the segtrain chain: training settings only, the network untouched."""

    def configure_optimizers(self):
        optimizer = torch.optim.SGD(self.network.parameters(), 1e-3, momentum=0.9)
        return optimizer, torch.optim.lr_scheduler.ConstantLR(optimizer, 1.0)


class {WIDE}(nnUNetTrainer):
    """A trainer that builds a wider network: the stock class would build the wrong one."""

    @staticmethod
    def build_network_architecture(plans_manager, configuration_manager, num_input_channels,
                                   num_output_channels, enable_deep_supervision=True):
        import copy

        cm = copy.deepcopy(configuration_manager)
        kw = dict(cm.network_arch_init_kwargs)
        kw["features_per_stage"] = [2 * f for f in kw["features_per_stage"]]
        cm.configuration["architecture"]["arch_kwargs"] = kw
        return nnUNetTrainer.build_network_architecture(
            plans_manager, cm, num_input_channels, num_output_channels,
            enable_deep_supervision)
'''


@pytest.fixture(scope="module")
def toy(tmp_path_factory):
    cache = os.environ.get("INFERENCE_E2E_MODEL_CACHE") or str(
        tmp_path_factory.mktemp("toy-model"))
    return toymod.build(cache, log=lambda *a: None)


def renamed_copy(toy, results, trainer):
    """The toy model as if trained by ``trainer``: folder renamed, each checkpoint's
    ``trainer_name`` rewritten. Returns the new trainer folder."""
    import torch

    src = toy["trainer_dir"]
    dst = Path(results) / toymod.DATASET / f"{trainer}__{toymod.PLANS}__{toymod.CONFIGURATION}"
    shutil.copytree(src, dst)
    for ckpt in dst.glob("fold_*/checkpoint_final.pth"):
        data = torch.load(ckpt, map_location="cpu", weights_only=False)
        assert data["trainer_name"] == toymod.TRAINER
        data["trainer_name"] = trainer
        torch.save(data, ckpt)
    return dst


@pytest.fixture(scope="module")
def custom(toy, tmp_path_factory):
    return renamed_copy(toy, tmp_path_factory.mktemp("custom-results"), CUSTOM)


def run_worker(model_folder, out, probe, *extra):
    import subprocess

    env = {k: v for k, v in os.environ.items() if k != "nnUNet_extTrainer"}
    env.update({"CUDA_VISIBLE_DEVICES": "", "nnUNet_compile": "false"})
    for key in ("nnUNet_raw", "nnUNet_preprocessed", "nnUNet_results"):
        env.setdefault(key, str(out))
    proc = subprocess.run(
        [sys.executable, "-u", pw.__file__, "--input", str(probe), "--output-dir", str(out),
         "--model-folder", str(model_folder), "--folds", "0", "--device", "cpu", *extra],
        capture_output=True, text=True, env=env, timeout=600)
    lines = proc.stdout.splitlines()
    return proc.returncode, lines, proc.stdout + proc.stderr


def _labels(path):
    import SimpleITK as sitk

    return sitk.GetArrayFromImage(sitk.ReadImage(str(path)))


def _result(lines):
    return json.loads(next(x for x in lines if x.startswith("RESULT "))[len("RESULT "):])


# ---------------------------------------------------------------- the worker


def test_worker_runs_a_custom_trainer_model_with_network_trainer(toy, custom, tmp_path):
    import numpy as np

    code, lines, log = run_worker(toy["trainer_dir"], tmp_path / "stock", toy["probe"])
    assert code == 0, log
    code, lines2, log = run_worker(custom, tmp_path / "custom", toy["probe"],
                                   "--network-trainer", "nnUNetTrainer")
    assert code == 0, log
    assert any(x.startswith("MESSAGE Building the network with nnU-Net's nnUNetTrainer")
               for x in lines2)
    stock, mine = _labels(_result(lines)["labels"]), _labels(_result(lines2)["labels"])
    assert set(np.unique(stock)) >= {1, 2}
    np.testing.assert_array_equal(mine, stock)


def test_worker_without_network_trainer_says_what_to_do(toy, custom, tmp_path):
    code, lines, log = run_worker(custom, tmp_path / "out", toy["probe"])
    assert code == 1, log
    errors = [x for x in lines if x.startswith("ERROR ")]
    assert len(errors) == 1, log
    assert errors[0].startswith("ERROR TrainerNotAvailable: This model was trained with an "
                                f"nnU-Net trainer ({CUSTOM})")
    assert "needs a newer Inference Engine" in errors[0]
    assert "nnUNet_extTrainer" not in errors[0]


# ---------------------------------------------------------------- packaging


def _package(toy, tmp_path, trainer, network_trainer="nnUNetTrainer"):
    results = tmp_path / "results"
    renamed_copy(toy, results, trainer)
    out = tmp_path / "out"
    toml = out / "models" / f"{toymod.NAME}.toml"
    toml.parent.mkdir(parents=True)
    text = toymod.TOML.format(name=toymod.NAME, version=toymod.VERSION, dataset=toymod.DATASET)
    text = text.replace('trainer = "nnUNetTrainer"', f'trainer = "{trainer}"'
                        + (f'\nnetwork_trainer = "{network_trainer}"' if network_trainer
                           else ""))
    text = text.replace('min_module_version = "0.1.0"', 'min_module_version = "0.5.0"')
    toml.write_text(text)
    return pk.package(toymod.NAME, results=results, out=out / "bundle", splits=toy["splits"],
                      released_at=toymod.RELEASED_AT, check_tags=False, toml=toml,
                      log=lambda *a: None)


@pytest.fixture
def ext_trainers(tmp_path, monkeypatch):
    folder = tmp_path / "ext_trainers"
    folder.mkdir()
    (folder / "e2e_trainers.py").write_text(EXT_TRAINERS)
    monkeypatch.setenv("nnUNet_extTrainer", str(folder))
    return folder


def test_package_writes_network_trainer_when_the_networks_match(toy, tmp_path, ext_trainers):
    rec = _package(toy, tmp_path, SAME)
    assert rec["manifest"]["network_trainer"] == "nnUNetTrainer"
    assert rec["manifest"]["trainer"] == SAME
    log = json.loads((rec["bundle"].parent / f"{toymod.NAME}-{toymod.VERSION}.package.json")
                     .read_text())
    assert log["network_trainer"]["trainer"] == SAME
    assert log["network_trainer"]["tensors"] > 0


def test_package_refuses_a_trainer_whose_network_differs(toy, tmp_path, ext_trainers):
    with pytest.raises(pk.PackageError, match="builds a different network.*shapes differ"):
        _package(toy, tmp_path, WIDE)
    assert not (tmp_path / "out" / "bundle" / f"{toymod.NAME}-{toymod.VERSION}.zip").exists()


def test_package_refuses_a_trainer_it_cannot_find(toy, tmp_path, monkeypatch):
    monkeypatch.delenv("nnUNet_extTrainer", raising=False)
    with pytest.raises(pk.PackageError, match="cannot find trainer.*nnUNet_extTrainer"):
        _package(toy, tmp_path, CUSTOM)


def _icx4_trainer():
    """Janus 0's trainer, from trillium/icx4 (on Trillium ./icx4 copies it into the venv)."""
    import importlib.util

    where = REPO / "trillium" / "icx4" / "lib" / "icx4_trainers.py"
    module_spec = importlib.util.spec_from_file_location("icx4_trainers_494", where)
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module.nnUNetTrainerICX4


@pytest.mark.parametrize("trainer", ["nnUNetTrainer_janus1l", "nnUNetTrainer_janus1f",
                                     "nnUNetTrainerICX4"])
def test_the_janus_trainers_build_the_stock_network(toy, trainer, monkeypatch):
    """What package checks on Trillium for Janus 0, 1-L and 1-F, on the toy model's plans: none
    of their trainers changes the network (they override training settings only). 1-L and
    1-F come from this checkout's src/segtrain/nnunet_ext, package's default trainer folder."""
    from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer

    monkeypatch.delenv("nnUNet_extTrainer", raising=False)
    cls = _icx4_trainer() if trainer == "nnUNetTrainerICX4" else pk._find_trainer(trainer)
    assert cls.__name__ == trainer and "nnUNet_extTrainer" not in os.environ
    plans = json.loads((toy["trainer_dir"] / "plans.json").read_text())
    dataset = json.loads((toy["trainer_dir"] / "dataset.json").read_text())
    ref = pk.network_shapes(nnUNetTrainer, plans, dataset, toymod.CONFIGURATION)
    assert pk.network_shapes(cls, plans, dataset, toymod.CONFIGURATION) == ref


# ---------------------------------------------------------------- the whole chain


class _Cached:
    def __init__(self, manifest, folder):
        self.manifest, self.modelFolder = manifest, folder


def test_a_packaged_custom_trainer_bundle_runs_through_the_modules_runner(
        toy, tmp_path, ext_trainers, monkeypatch):
    """The issue's "done when": a Janus-style bundle (custom trainer in the checkpoint),
    packaged by model-release, parsed by the module and run by its Runner."""
    rec = _package(toy, tmp_path, SAME)
    monkeypatch.delenv("nnUNet_extTrainer")         # the module's venv has no trainer code
    root = tmp_path / "cache"
    with zipfile.ZipFile(rec["bundle"]) as zf:
        zf.extractall(root)
        manifest = mf.parseManifest(json.loads(zf.read("model.json")))
    assert manifest.network_trainer == "nnUNetTrainer"
    mf.checkUsable(manifest, "0.5.0", ["argmax"])
    with pytest.raises(mf.ManifestError, match="needs Inference Engine 0.5.0"):
        mf.checkUsable(manifest, "0.4.0", ["argmax"])
    req = rn.requestFor(str(toy["probe"]), str(tmp_path / "run"),
                        _Cached(manifest, root / manifest.modelFolderRelPath), "cpu",
                        pythonExe=sys.executable)
    assert req.networkTrainer == "nnUNetTrainer"
    req.extraEnv = {"nnUNet_compile": "false"}
    runner = rn.Runner()
    runner.start(req)
    deadline = time.time() + 600
    while not runner.poll().finished and time.time() < deadline:
        time.sleep(0.2)
    status = runner.poll()
    assert status.state == "done", status.message + "\n" + status.log
    assert set(_labels(runner.result()["labels"]).ravel()) >= {1, 2}
