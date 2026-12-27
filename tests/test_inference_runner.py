"""Inference Engine runner: the real child process with ``predict_worker.py --stub``.

No torch, no nnU-Net, no GPU. Inputs are ``.npy`` volumes so a plain venv with
only numpy runs the whole subprocess path; a SimpleITK round trip is checked
too when SimpleITK is installed.
"""

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

_MODULE = Path(__file__).resolve().parents[1] / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))

from InferenceEngineLib import decoders, predict_worker, runner  # noqa: E402


def volume(tmp_path, name="ct.npy"):
    arr = np.arange(4 * 5 * 6, dtype=np.int16).reshape(4, 5, 6) - 50
    path = tmp_path / name
    np.save(path, arr)
    return path, arr


def request(tmp_path, inputPath, **kw):
    kw.setdefault("pythonExe", sys.executable)
    return runner.RunRequest(inputPath=str(inputPath), outputDir=str(tmp_path / "out"), **kw)


def test_lib_imports_without_numpy_slicer_or_qt():
    code = (
        "import sys; sys.path.insert(0, %r)\n"
        "from InferenceEngineLib import runner, device, decoders, predict_worker\n"
        "bad = [m for m in ('numpy', 'slicer', 'qt', 'vtk', 'torch', 'SimpleITK')"
        " if m in sys.modules]\n"
        "assert not bad, bad\n" % str(_MODULE)
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_stub_run_writes_deterministic_labels(tmp_path):
    inp, arr = volume(tmp_path)
    r = runner.StubRunner()
    r.start(request(tmp_path, inp, stubClasses=3))
    st = r.wait(timeout=60)
    assert st.state == "done", st.log
    assert st.progress == 1.0 and st.message == "Done"
    out = r.result()
    assert out["labels"].endswith("labels.npy") and out["probabilities"] is None
    labels = np.load(out["labels"])
    assert labels.shape == arr.shape
    np.testing.assert_array_equal(labels, predict_worker.stubLabels(arr, 3))
    assert set(np.unique(labels)) == {0, 1, 2, 3}
    assert "Stub runner" in st.log


def test_stub_run_with_probabilities_and_decode(tmp_path):
    inp, arr = volume(tmp_path)
    r = runner.StubRunner()
    r.start(request(tmp_path, inp, stubClasses=2, needsProbabilities=True))
    assert r.wait(timeout=60).state == "done"
    out = r.result()
    probs = predict_worker.readProbabilities(out["probabilities"])
    assert probs.shape == (3,) + arr.shape

    manifest = SimpleNamespace(decode="argmax")
    assert runner.decodeOutputs(out, manifest) == out["labels"]  # passthrough: no rewrite

    class FromProbs(decoders.Decoder):
        name = "test_from_probs"
        needsProbabilities = True

        def decode(self, labelArray, probabilities, manifest):
            return np.argmax(probabilities, axis=0) * 10

    decoders.register(FromProbs())
    try:
        path = runner.decodeOutputs(out, SimpleNamespace(decode="test_from_probs"))
        assert path.endswith("labels_decoded.npy")
        np.testing.assert_array_equal(np.load(path), np.load(out["labels"]) * 10)
        with pytest.raises(runner.RunError, match="needs class probabilities"):
            runner.decodeOutputs({"labels": out["labels"], "probabilities": None},
                                 SimpleNamespace(decode="test_from_probs"))
    finally:
        decoders._REGISTRY.pop("test_from_probs", None)
    with pytest.raises(KeyError):
        runner.decodeOutputs(out, SimpleNamespace(decode="janus1f_hierarchical"))


def test_poll_does_not_block_and_cancel_stops_child(tmp_path):
    inp, _ = volume(tmp_path)
    r = runner.StubRunner()
    r.start(request(tmp_path, inp, stubDelay=60))
    t0 = time.time()
    st = r.poll()
    assert time.time() - t0 < 0.5 and st.state == "running"
    deadline = time.time() + 30
    while (r.poll().progress or 0) < 0.1 and time.time() < deadline:
        time.sleep(0.05)
    t0 = time.time()
    r.cancel()
    assert time.time() - t0 < 0.5  # cancel returns at once
    st = r.wait(timeout=20)
    assert st.state == "cancelled" and st.message == "Cancelled"
    with pytest.raises(runner.RunError):
        r.result()


@pytest.mark.skipif(os.name == "nt", reason="SIGTERM is not ignorable on Windows")
def test_cancel_escalates_to_kill(tmp_path):
    class Stubborn(runner.Runner):
        killAfter = 0.5

        def buildCommand(self, request):
            code = ("import signal, sys, time\n"
                    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                    "print('PROGRESS 0.5', flush=True)\n"
                    "time.sleep(60)\n")
            return [sys.executable, "-c", code]

    r = Stubborn()
    r.start(request(tmp_path, tmp_path / "unused.npy"))
    deadline = time.time() + 20
    while r.poll().progress != 0.5 and time.time() < deadline:
        time.sleep(0.05)
    r.cancel()
    time.sleep(0.3)
    assert r.poll().state == "running"  # SIGTERM ignored, still within grace
    st = r.wait(timeout=10)
    assert st.state == "cancelled"


def test_failures_are_reported(tmp_path):
    r = runner.StubRunner()
    r.start(request(tmp_path, tmp_path / "missing.npy"))
    st = r.wait(timeout=60)
    assert st.state == "failed"
    assert "Input volume not found" in st.message

    inp, _ = volume(tmp_path)
    real = runner.Runner()
    real.start(request(tmp_path, inp, modelFolder=str(tmp_path / "no-model")))
    st = real.wait(timeout=60)
    assert st.state == "failed" and "Model folder not found" in st.message

    bad = runner.Runner()
    with pytest.raises(runner.RunError):
        bad.start(request(tmp_path, inp, pythonExe=str(tmp_path / "no-python")))
    assert bad.status().state == "failed"


def test_build_command_and_env(tmp_path):
    req = request(tmp_path, "/in/ct.nii.gz", modelFolder="/m", folds=[0, 2],
                  checkpoint="checkpoint_best.pth", device="cuda", needsProbabilities=True)
    cmd = runner.Runner().buildCommand(req)
    assert cmd[0] == sys.executable and cmd[2] == runner.WORKER_SCRIPT
    assert os.path.isfile(runner.WORKER_SCRIPT)
    joined = " ".join(cmd)
    assert "--folds 0,2" in joined and "--device cuda" in joined
    assert "--checkpoint checkpoint_best.pth" in joined and "--probabilities" in joined
    assert "--stub" not in cmd
    assert "--stub" in runner.StubRunner().buildCommand(req)
    assert runner._foldsArg("all") == "all"
    env = runner.Runner().buildEnv(request(tmp_path, "x", device="cpu"))
    assert env["CUDA_VISIBLE_DEVICES"] == "" and env["PYTHONUNBUFFERED"] == "1"
    assert "nnUNet_results" in env


def test_line_protocol_parsing():
    r = runner.Runner()
    r._state = "running"
    for line in ["PROGRESS 0.25", "MESSAGE Loading the model", "some nnU-Net print",
                 "PROGRESS nan?", 'RESULT {"labels": "/x/labels.nii.gz"}']:
        r._handleLine(line)
    st = r.status()
    assert st.progress == 0.25 and st.message == "Loading the model"
    assert "some nnU-Net print" in st.log
    r._finish(0)
    assert r.status().state == "done" and r.result()["labels"] == "/x/labels.nii.gz"

    r2 = runner.Runner()
    r2._handleLine("ERROR RuntimeError: CUDA out of memory")
    r2._finish(1)
    assert r2.status().message == "Inference failed: RuntimeError: CUDA out of memory"


def test_request_for_cached_model_and_env_switch():
    manifest = SimpleNamespace(decode="argmax", folds=[0, 1], checkpoint="checkpoint_final.pth",
                               labels={1: "LM", 2: "LAD", 5: "RCA"})
    cached = SimpleNamespace(manifest=manifest, modelFolder="/cache/m/nnunet_results/x")
    req = runner.requestFor("/in.nii.gz", "/out", cached, "cuda", pythonExe="py")
    assert req.folds == [0, 1] and req.stubClasses == 5 and not req.needsProbabilities
    assert req.modelFolder == "/cache/m/nnunet_results/x" and req.pythonExe == "py"
    assert isinstance(runner.runnerFromEnvironment({"INFERENCE_ENGINE_STUB_RUNNER": "1"}),
                      runner.StubRunner)
    assert type(runner.runnerFromEnvironment({})) is runner.Runner


def test_progress_tqdm_maps_folds():
    seen = []
    orig = predict_worker.progress
    predict_worker.progress = seen.append
    try:
        predict_worker._ProgressTqdm.passes = 2
        predict_worker._ProgressTqdm.started = 0
        for _ in predict_worker._ProgressTqdm(range(4)):
            pass
        bar = predict_worker._ProgressTqdm(total=4)
        bar.update(4)
    finally:
        predict_worker.progress = orig
    assert seen[0] > 0.25 and abs(seen[-1] - 0.9) < 1e-9
    assert seen == sorted(seen)
    assert predict_worker._parseFolds("0,1,4") == (0, 1, 4)
    assert predict_worker._parseFolds("all") == ("all",)


def test_simpleitk_roundtrip_keeps_geometry(tmp_path):
    sitk = pytest.importorskip("SimpleITK")
    arr = np.arange(3 * 4 * 5, dtype=np.int16).reshape(3, 4, 5)
    img = sitk.GetImageFromArray(arr)
    img.SetSpacing((0.5, 0.7, 2.0))
    img.SetOrigin((10.0, -3.0, 7.0))
    inp = tmp_path / "ct.nii.gz"
    sitk.WriteImage(img, str(inp))
    r = runner.StubRunner()
    r.start(request(tmp_path, inp, stubClasses=2))
    assert r.wait(timeout=60).state == "done"
    out = sitk.ReadImage(r.result()["labels"])
    assert out.GetSize() == img.GetSize()
    assert np.allclose(out.GetSpacing(), img.GetSpacing())
    assert np.allclose(out.GetOrigin(), img.GetOrigin())


def _fakeTorch(failWith=None):
    """A stand-in for torch with ``load`` and ``serialization.add_safe_globals``."""
    import pickle
    import types

    calls, allowed = [], []

    def load(f, *args, **kwargs):
        calls.append(kwargs)
        if failWith == "unsafe":
            raise pickle.UnpicklingError(
                "Weights only load failed. Long text.\n\nTrying to load unsupported GLOBAL "
                "posix.system whose module posix is blocked.\n\nCheck the documentation")
        if failWith == "missing":
            raise FileNotFoundError(f)
        return {"network_weights": {}}

    torch = types.SimpleNamespace(load=load, serialization=types.SimpleNamespace(
        add_safe_globals=allowed.extend))
    return torch, calls, allowed


def test_the_worker_forces_weights_only_on_every_torch_load():
    """#444 PM decision 2: nnU-Net's own weights_only=False load becomes weights_only=True."""
    pytest.importorskip("numpy")
    from InferenceEngineLib import predict_worker as pw

    torch, calls, allowed = _fakeTorch()
    pw.restrictTorchLoad(torch)
    assert torch.load("ckpt.pth", map_location="cpu", weights_only=False) == {
        "network_weights": {}}
    assert calls == [{"map_location": "cpu", "weights_only": True}]
    names = {getattr(g, "__module__", "") + "." + getattr(g, "__name__", "") for g in allowed}
    assert "_codecs.encode" in names
    assert any(n.endswith(".scalar") for n in names)
    pw.restrictTorchLoad(torch)  # twice: still one wrapper around the real load
    torch.load("ckpt.pth")
    assert len(calls) == 2


def test_the_worker_refuses_a_checkpoint_that_is_not_only_weights():
    pytest.importorskip("numpy")
    from InferenceEngineLib import predict_worker as pw

    torch, _calls, _allowed = _fakeTorch("unsafe")
    pw.restrictTorchLoad(torch)
    with pytest.raises(pw.UnsafeCheckpoint, match="posix.system"):
        torch.load("ckpt.pth")
    torch, _calls, _allowed = _fakeTorch("missing")
    pw.restrictTorchLoad(torch)
    with pytest.raises(FileNotFoundError):
        torch.load("ckpt.pth")


def test_the_worker_refuses_a_torch_without_safe_globals():
    import types

    from InferenceEngineLib import predict_worker as pw

    with pytest.raises(pw.UnsafeCheckpoint, match="too old"):
        pw.restrictTorchLoad(types.SimpleNamespace(load=lambda *a, **k: None,
                                                   serialization=types.SimpleNamespace()))


def test_the_worker_restricts_torch_load_before_nnunet_loads_anything():
    body = Path(predict_worker.__file__).read_text().split("def runNnunet(args):", 1)[1]
    assert body.index("restrictTorchLoad(torch)") < body.index("from nnunetv2")


def test_network_trainer_reaches_the_worker_command():
    """#494: the manifest's network_trainer becomes --network-trainer; none, no flag."""
    manifest = SimpleNamespace(decode="argmax", folds=[0], checkpoint="checkpoint_final.pth",
                               labels={1: "LM"}, network_trainer="nnUNetTrainer")
    cached = SimpleNamespace(manifest=manifest, modelFolder="/m")
    req = runner.requestFor("/in.nii.gz", "/out", cached, "cpu", pythonExe="py")
    cmd = runner.Runner().buildCommand(req)
    assert cmd[cmd.index("--network-trainer") + 1] == "nnUNetTrainer"
    manifest.network_trainer = ""
    req = runner.requestFor("/in.nii.gz", "/out", cached, "cpu", pythonExe="py")
    assert "--network-trainer" not in runner.Runner().buildCommand(req)
    args = predict_worker.buildParser().parse_args(cmd[3:])
    assert args.network_trainer == "nnUNetTrainer"


def _fake_pfr():
    class Stock:
        pass

    def find(name):
        if name == "nnUNetTrainer":
            return Stock
        raise RuntimeError("Could not find requested nnunet trainer %s" % name)

    return SimpleNamespace(recursive_find_trainer_class_by_name=find), Stock


def test_trainer_fallback_uses_the_declared_stock_class(monkeypatch):
    messages = []
    monkeypatch.setattr(predict_worker, "message", messages.append)
    pfr, stock = _fake_pfr()
    predict_worker.installTrainerFallback(pfr, "nnUNetTrainer")
    assert pfr.recursive_find_trainer_class_by_name("nnUNetTrainer_janus1l") is stock
    assert "nnUNetTrainer_janus1l is not installed" in messages[0]
    assert pfr.recursive_find_trainer_class_by_name("nnUNetTrainer") is stock
    # Installed twice (two runs in one process) still wraps nnU-Net's own lookup once.
    predict_worker.installTrainerFallback(pfr, "")
    with pytest.raises(predict_worker.TrainerNotAvailable):
        pfr.recursive_find_trainer_class_by_name("nnUNetTrainer_janus1l")


def test_trainer_fallback_without_network_trainer_says_update(monkeypatch):
    pfr, stock = _fake_pfr()
    predict_worker.installTrainerFallback(pfr, "")
    assert pfr.recursive_find_trainer_class_by_name("nnUNetTrainer") is stock
    with pytest.raises(predict_worker.TrainerNotAvailable,
                       match=r"trained with an nnU-Net trainer \(nnUNetTrainerICX4\).*needs a "
                             r"newer Inference Engine") as e:
        pfr.recursive_find_trainer_class_by_name("nnUNetTrainerICX4")
    assert "nnUNet_extTrainer" not in str(e.value)
