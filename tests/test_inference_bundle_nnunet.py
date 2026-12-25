"""The checkpoint pickle allowlist against a real nnU-Net 2.8.1 checkpoint (#444).

A stock ``nnUNetTrainer`` on CPU (the tiny plans of ``test_finetune``) runs its real
logging hooks for two epochs, takes one SGD step (so momentum buffers are saved), and
writes ``checkpoint_final.pth`` with its own ``save_checkpoint``. ``scan_checkpoint``
must pass it and must name every global it holds in the allowlist. If a newer nnU-Net
or torch writes a new global, this fails in CI before a release is refused on janus.

Runs in CI's nnU-Net 2.8.1 job, where a skip is a failure; skipped elsewhere.
"""

import io
import pickletools
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from inference_bundle import PICKLE_ALLOWED_GLOBALS, scan_checkpoint  # noqa: E402

torch = pytest.importorskip("torch")
np = pytest.importorskip("numpy")


def _globals(data):
    found, strings = set(), []
    for op, arg, _ in pickletools.genops(data):
        if "UNICODE" in op.name:
            strings.append(arg)
        elif op.name in ("GLOBAL", "INST"):
            found.add(arg)
        elif op.name == "STACK_GLOBAL":
            found.add(strings[-2] + " " + strings[-1])
    return found


def test_a_real_nnunet_checkpoint_passes_the_scan(tmp_path, monkeypatch):
    pytest.importorskip("nnunetv2")
    from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer
    from test_finetune import _tiny_plans

    plans, dj = _tiny_plans()
    dj["labels"].pop("ignore", None)
    for k in ("nnUNet_raw", "nnUNet_preprocessed", "nnUNet_results"):
        monkeypatch.setenv(k, str(tmp_path))
    data_dir = tmp_path / plans["dataset_name"] / plans["configurations"]["3d_fullres"][
        "data_identifier"]
    data_dir.mkdir(parents=True)
    (data_dir / "x.b2nd").write_bytes(b"")
    plans["continue_training"] = False
    t = nnUNetTrainer(plans, "3d_fullres", 0, dj, torch.device("cpu"))
    t.initialize()

    lm = t.label_manager
    n = len(lm.foreground_regions if lm.has_regions else lm.foreground_labels)
    for _ in range(2):
        t.on_epoch_start()
        t.on_train_epoch_start()
        t.on_train_epoch_end([{"loss": np.array(0.5)}, {"loss": np.array(0.4)}])
        t.on_validation_epoch_start()
        t.on_validation_epoch_end([{"loss": np.array(0.3), "tp_hard": np.arange(n) + 3,
                                    "fp_hard": np.ones(n), "fn_hard": np.ones(n)}])
        t.on_epoch_end()
    # One real step, so the optimizer state holds momentum buffers too.
    t.optimizer.zero_grad()
    out = t.network(torch.randn(1, 1, 16, 16, 16))
    (out[0] if isinstance(out, (list, tuple)) else out).mean().backward()
    t.optimizer.step()

    path = tmp_path / "checkpoint_final.pth"
    t.save_checkpoint(str(path))
    assert scan_checkpoint(str(path)) == []

    with zipfile.ZipFile(path) as zf:
        pkl = zf.read([i for i in zf.namelist() if i.endswith("/data.pkl")][0])
    held = _globals(pkl)
    assert held <= PICKLE_ALLOWED_GLOBALS, held - PICKLE_ALLOWED_GLOBALS
    assert {"collections OrderedDict", "torch._utils _rebuild_tensor_v2",
            "torch device"} <= held

    # And from inside a bundle zip, as check_bundle opens it.
    assert scan_checkpoint(io.BytesIO(path.read_bytes())) == []
