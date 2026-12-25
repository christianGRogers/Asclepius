# Inference Engine

A 3D Slicer module that runs a released Bradensbay model on a CT, **on your own
computer**. The CT never leaves the computer: the module downloads the model and
runs it locally. It never uploads an image.

The contract it follows is issue #444 (D66). The module is version 0.1.0 and
needs Slicer 5.8 or newer.

## Install

1. Download `InferenceEngine-<version>-Slicer-5.8.zip` from the newest
   `inference-v<version>` release on GitHub. On macOS, use `-macOS.zip`.
2. Unzip it, and in Slicer open **Edit > Application Settings > Modules**.
   Add the unzipped `qt-scripted-modules` folder to **Additional module paths**,
   then restart Slicer.
3. Open **Modules > Segmentation > Inference Engine**.

When a newer release is out, a banner at the top of the panel offers
**Update and restart**. **Check for updates** at the bottom asks right away.

## Log in

- The server is `https://janus.bradensbay.com` unless you change it.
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
  - it needs a decoder this version does not have; or
  - it needs a newer Inference Engine.

  Update the module to use it.

## Run

1. Pick the input volume. It starts as the volume shown in the views.
2. Press **Run**.
   - The first time, the model is downloaded and every file is checked against
     its sha256 before use.
   - An interrupted download continues where it stopped.
3. nnU-Net runs in a separate process, so Slicer stays responsive. Progress is
   shown under the button, and **Cancel** stops the run.
4. The result is loaded as a segmentation named after the volume and the model,
   with the model's labels and colours.

**Downloaded models** (at the bottom) lists the models on this computer, with
their size and folder. Use it to download a model without running it, or to
delete one. Models are kept in Slicer's cache folder under
`InferenceEngine/models`.

## CPU or GPU

- **Device** offers Auto, NVIDIA GPU and CPU.
- Under the menu, the panel shows what it found:
  - the GPU and its memory, next to the model's `min_vram_gb`;
  - the PyTorch version;
  - the nnU-Net version.
- **Auto** uses the NVIDIA GPU when PyTorch can use it and it has enough memory.
  Otherwise it uses the CPU and says why.
- **Install PyTorch** is offered on Windows and Linux when PyTorch is missing,
  or cannot use your GPU.
  - It uses Slicer's PyTorch extension if you have it installed.
  - Otherwise it uses pip with the CUDA or CPU wheel that matches your NVIDIA
    driver.
- **Install nnU-Net** installs the exact nnU-Net v2 version the model names.
  Install PyTorch first.
- Installs download packages from the internet and can take several minutes.
  Their output is under **Details**.
- **macOS runs on the CPU**: PyTorch has no NVIDIA GPU support there.

## Troubleshooting

| What you see | What to do |
|---|---|
| You don't have access to models | Your account is not in `inference-users`. Ask the project lead. |
| Login failed | Check your username and password, and the server address. |
| Could not reach the server | Check your internet connection. A saved login is kept and works once you are online. |
| Saved login expired | The key was deleted or revoked. Log in with your password. |
| Not usable: needs the ... decoder, or a newer Inference Engine | Update the module (banner or **Check for updates**). |
| The server needs Inference Engine X or newer | Update the module. Run stays off until you do. |
| Download failed or paused | Press **Run** again: the download continues where it stopped. |
| ... does not match its checksum | The download was damaged or changed. It was deleted. Press **Run** to download it again. |
| Install PyTorch and nnU-Net first | Use the install buttons under **Device**, then press **Run**. |
| NVIDIA GPU requested, but ... running on the CPU | PyTorch cannot use the GPU, or it has too little memory for this model. Install the GPU build of PyTorch, or run on the CPU. |
| The run failed | Open **Details** for the last lines of nnU-Net's output. A run on the CPU can take many minutes, and a large CT needs plenty of memory. |

## For developers

- **Tests:**
  - `pytest tests/test_inference_*.py` runs without Slicer, against a fake
    server and a tiny fake model (`tests/inference_fake.py`);
  - `tests/slicer_selftest_inference.py` runs inside Slicer, in CI.
- **Library:** `InferenceEngineLib/`.
  - `client.py`, `savedlogin.py`, `manifest.py` and `modelcache.py` handle
    login, models and the cache.
  - `device.py`, `runner.py`, `predict_worker.py` and `decoders.py` handle the
    device and the run.
  - `updater.py` handles updates.
- **Stub runner:** `INFERENCE_ENGINE_STUB_RUNNER=1` swaps nnU-Net for a stub
  run that uses the same subprocess path and needs no torch.
- **Text:** no em dash anywhere in the module. A test checks it.
