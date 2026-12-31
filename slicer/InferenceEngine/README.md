# Inference Engine

A 3D Slicer module that runs a released Bradensbay model on a CT, **on your own
computer**. The CT never leaves the computer: the module downloads the model and
runs it locally. It never uploads an image.

The contract it follows is issue #444 (D66). The module is version 0.5.0.

**User guide, with screenshots:** [docs/guides/inference-engine.md](../../docs/guides/inference-engine.md)
([PDF](../../docs/guides/Asclepius-Inference-Engine-Guide.pdf)).

## Install

**Slicer 5.8 or newer** (from download.slicer.org). Models run with nnU-Net 2.8.1,
which needs Python 3.10 or newer. Slicer 5.12 ships Python 3.12 and uses its own. Slicer
5.8 ships Python 3.9, so there **Set up** first downloads a separate Python 3.12 for the
module (about 35 MB, D74) and runs models with it; the rest of the module still runs in
Slicer's Python. See [CPU or GPU](#cpu-or-gpu).

1. Download `InferenceEngine-<version>-Slicer-5.8.zip` from the newest
   `inference-v<version>` release on GitHub. On macOS, use `-macOS.zip`. The
   file name says 5.8, the oldest Slicer the module runs in; it works in 5.12 too.
2. Unzip it, and in Slicer open **Edit > Application Settings > Modules**.
   Add the unzipped `qt-scripted-modules` folder to **Additional module paths**,
   then restart Slicer.
3. Open **Modules > Segmentation > Inference Engine**.

When a newer release is out, a banner at the top of the panel offers
**Update and restart**. **Check for updates** at the bottom asks right away.

## Log in

- The server is `https://janus.bradensbay.com`. **Change server** under the form
  sets another one. An address typed without `https://` or `http://` gets
  `https://`.
- A plain `http://` server is allowed (D76), but nothing is encrypted: your
  password and the session token can be read by anyone on the same network.
  Before the first login to an http server the panel says so and asks you to
  confirm; the answer is remembered for that server, and **Forget the http
  confirmation for this server** (under the server address) asks again next time.
  While logged in over http the panel shows "Not encrypted: this server uses
  http". With **Stay logged in on this computer**, the saved login is sent
  unencrypted too.
- Log in with your Girder username and password.
- Only members of the `inference-users` group can use models. Anyone else sees
  "You don't have access to models". Ask the project lead to add your account.
- **Stay logged in on this computer** is opt-in. It saves a revocable key in
  Slicer's settings, never your password. Only tick it on a computer that only
  you use. **Log out and forget me** deletes the key on this computer and on the
  server.

## Pick a model

- The list shows each model's title, version, size and status. Selecting a
  model shows its labels, the GPU memory it needs, its licence and any notes.
- Older (deprecated) releases are hidden unless **Show older models** is ticked.
- A model this module cannot run is marked **Not usable**, with the reason:
  it needs a newer Inference Engine. Update the module to use it.

## Run

1. Pick the input volume. It starts as the volume shown in the views.
2. Press **Run**. (On the first run, **Set up** is in its place: see below.)
   - The first time, the model is downloaded.
   - **Before every run** the model's files are checked again, as they are on
     disk then: exactly the files the model lists, each one's sha256, and a scan of
     each checkpoint (below). Only what that check returns is run. A few seconds
     per GB, in the background.
   - An interrupted download continues where it stopped.
3. nnU-Net runs in a separate process, so Slicer stays responsive. Progress is
   shown under the button, and **Cancel** stops the run.
4. The result is loaded as a segmentation named after the volume and the model,
   with the model's labels and colours.

**Downloaded models** (at the bottom) lists the models on this computer, with
their size and folder. Use it to download a model without running it, or to
delete one. Models are kept in Slicer's cache folder under
`InferenceEngine/models`.

## Why the checkpoint is scanned

nnU-Net's `checkpoint_final.pth` is a Python pickle, and loading a pickle can run
code. So, besides the sha256 checks, the module:

- scans each checkpoint's pickle before every run, without loading it, and
  refuses one that names anything outside a short list (tensors, numpy numbers,
  `OrderedDict`, `torch.device`). The list is shared with the server and the
  release tool (`src/inference_bundle/pickle_scan.py`, #444);
- loads every checkpoint in the nnU-Net process with PyTorch's
  `weights_only=True`, so nothing but weights can come out of it.

## CPU or GPU

- **Device** offers Auto, NVIDIA GPU and CPU.
- Under the menu, one line says where the model will run: the GPU and its memory
  next to the model's `min_vram_gb`, or the CPU and why. Hover it for the PyTorch
  and nnU-Net versions found.
- **Auto** uses the NVIDIA GPU when PyTorch can use it and it has enough memory.
  Otherwise it uses the CPU and says why.
- **Set up** replaces **Run** while PyTorch or the model's nnU-Net is missing.
  It installs both, in order, after one confirmation:
  - PyTorch through Slicer's PyTorch extension if you have it, otherwise pip
    with the CUDA or CPU wheel that matches your NVIDIA driver;
  - the exact nnU-Net v2 version the model names.
- **Slicer 5.8** (Python 3.9, too old for nnU-Net 2.8.1): **Set up** first installs a
  Python 3.12 of the module's own (D74), then PyTorch and nnU-Net into it, and the
  runs use it. That Python is python-build-standalone's CPython, pinned by release
  and sha256 for Windows x64, macOS (Apple silicon, and Intel for completeness) and
  Linux x86_64. The
  download is checked against that sha256 before anything is unpacked; a file that
  fails is deleted and never run. It lives in Slicer's cache folder under
  `InferenceEngine/python`. An interrupted Set up continues where it stopped, and a
  finished one is not repeated. **Remove the models' Python** (under the device
  line) deletes that folder, with its PyTorch and nnU-Net; Set up installs it again.
  On an Apple-silicon Mac it is the Apple-silicon Python, even though Slicer itself
  runs as Intel there, and the same happens on Slicer 5.12 on an Apple-silicon Mac:
  PyTorch for Slicer's Intel Python stops at 2.2. Elsewhere Slicer 5.12 needs none of
  this: it uses its own Python.
- **Intel Macs cannot run models.** Loading a model safely needs PyTorch 2.4 or newer
  (see [Why the checkpoint is scanned](#why-the-checkpoint-is-scanned)), and PyTorch
  stopped at 2.2 for Intel Macs. The device line says so and offers no **Set up**.
- **How long Set up takes** (D75). Before you start, the button says about how
  long (for example "Set up (about 9 to 25 min)"), and its tooltip and the
  confirmation add how much it downloads: about 3 GB with an NVIDIA GPU, about
  400 MB without, plus 35 MB for Slicer 5.8's own Python. While it runs the panel
  shows its steps, with the done ones ticked and the time each took, the one
  running and the ones left, for example "Step 4 of 5: PyTorch for NVIDIA GPU
  (CUDA 12.6). Downloading 1.2 GB of about 2.9 GB, 8.4 MB/s. About 6 min left."
  Downloads show their size and the measured speed. Steps that have nothing to
  count (unpacking, creating the environment, pip installing) say "working..."
  with the time so far and how long they usually take, never a made-up
  percentage. The time left follows your connection's measured speed.
- **When Set up ends** you are told even if the panel is not in view: in Slicer's
  status bar, in a small window that does not block Slicer, and by the taskbar
  or Dock. The panel keeps "Setup finished in N min. You can run models now."
  If a step fails, the same places say which step and what to do; the full log
  is under **Details**.
- **Cancel** stops Set up and says what it keeps: the finished steps, the Python
  download so far (it resumes), and the files pip finished downloading (pip's
  cache). Press **Set up** to continue.
- **macOS runs on the CPU**: PyTorch has no NVIDIA GPU support there.

## Troubleshooting

| What you see | What to do |
|---|---|
| You don't have access to models | Your account is not in `inference-users`. Ask the project lead. |
| Login failed | Check your username and password, and the server address. |
| Could not reach the server | Check your internet connection. A saved login is kept and works once you are online. |
| Saved login expired | The key was deleted or revoked. Log in with your password. |
| Not usable: needs a newer Inference Engine | Update the module (banner or **Check for updates**). |
| The server address must start with https:// (or http://) | Type the address with `https://` (or `http://`). |
| The server needs Inference Engine X or newer | Update the module. Run stays off until you do. |
| Download failed or paused | Press **Run** again: the download continues where it stopped. |
| This model's files are damaged or incomplete | A file failed its check (which one is under **Details**). For a new download, press **Run** to try again. For a downloaded model, delete it under **Downloaded models** first. If it happens again, tell the project lead. |
| The model's checkpoint holds more than weights | The checkpoint failed the safety check and was not loaded. Tell the project lead. |
| NVIDIA GPU requested, but ... running on the CPU | PyTorch cannot use the GPU, or it has too little memory for this model. Install the GPU build of PyTorch, or run on the CPU. |
| Models cannot run on a Mac with an Intel processor | PyTorch has no version for Intel Macs that loads models safely. Use a Mac with Apple silicon, or a Windows or Linux computer. |
| This Slicer's Python is 3.9, too old to run models, and setting up the module's own Python failed | Slicer 5.8 only. The message says which step failed. Check your internet connection and press **Set up** again: it continues where it stopped. If the downloaded Python failed its check, it was deleted; press **Set up** to download it again, and if that repeats, tell the project lead. Or install Slicer 5.12, which needs no separate Python. |
| Setup failed at step N (PyTorch ... or nnU-Net ...) | pip stopped. Open **Details** for its output, check your internet connection and press **Set up** again: the steps already finished are kept. If it fails again at the same step, send the project lead the text under **Details**. |
| This model was trained with an nnU-Net trainer (...) that this Inference Engine cannot load | The model's bundle does not say how to build its network without its training code. Update the module; if it still happens, tell the project lead. |
| The run failed | Open **Details** for the last lines of nnU-Net's output. A run on the CPU can take many minutes, and a large CT needs plenty of memory. |

## For developers

- **Tests:**
  - `pytest tests/test_inference_*.py` runs without Slicer, against a fake
    server and a tiny fake model (`tests/inference_fake.py`);
  - `tests/slicer_selftest_inference.py` runs inside Slicer, in CI;
  - `tests/slicer_selftest_inference_e2e.py` runs a real prediction inside Slicer
    5.8.1 (through the module's own Python) and the current release, on Linux and
    macOS, in CI.
- **Library:** `InferenceEngineLib/`.
  - `client.py`, `savedlogin.py`, `manifest.py` and `modelcache.py` handle
    login, models and the cache.
  - `device.py`, `runner.py`, `predict_worker.py` and `decoders.py` handle the
    device and the run.
  - `standalone.py` installs the module's own Python 3.12 on Slicer 5.8 (D74):
    the pins (`PINS`), the resumable download, the sha256 check, the checked
    unpack and the venv. To move to a newer python-build-standalone release, change
    `PBS_RELEASE`, `PYTHON_VERSION` and the four sha256 from that release's
    `SHA256SUMS`; `test_the_pins_match_the_release_checksums` checks them. The
    worker (`predict_worker.py`) runs in that Python and may use 3.10+ code; every
    other file still imports on 3.9.
- **Decoders** (`decoders.py`): `argmax` (Janus 0) and, from 0.2.0, `fg_threshold`
  (Janus 1-L, D69). `fg_threshold` reproduces the export 1-L was scored with: each
  fold runs on its own with mirroring off, the folds' softmax outputs are averaged as
  `nnUNetv2_ensemble` does, the probabilities stay float32, and a voxel is vessel
  where the summed vessel probability is at least `decode_params.t`. Its class is the
  most likely vessel. `tests/test_inference_janus1l.py` checks it against
  `threshold_export.py` bit for bit. A 1-L run takes about twice as long as a Janus 0 run.
  - `updater.py` handles updates.
- **Custom trainers** (from 0.5.0, #494): a model trained with its own nnU-Net trainer
  (Janus 0, Janus 1-L) names that class in its checkpoint, and the module's nnunetv2 does
  not have it (a bundle holds no code). When `model.json` has `network_trainer:
  "nnUNetTrainer"`, the worker builds the network with nnU-Net's stock class instead;
  `model-release package` writes that field only after checking that both classes build the
  same network. Without it the run stops with "needs a newer Inference Engine".
  `tests/test_inference_custom_trainer.py` runs such a model through the worker.
- **Stub runner:** `INFERENCE_ENGINE_STUB_RUNNER=1` swaps nnU-Net for a stub
  run that uses the same subprocess path and needs no torch.
- **Text:** no em dash anywhere in the module. A test checks it.
