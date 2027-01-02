# Inference Engine guide

This guide describes the **Inference Engine 0.5.0** module in **3D Slicer 5.8.1**
(Slicer 5.12 is covered where it differs).

The Inference Engine runs a released coronary model on a CT scan, **on your own
computer**. The scan never leaves your computer: the module downloads the model and runs
it locally. It never uploads an image. The result appears in Slicer as a segmentation.

It is for clinicians and researchers who have been given access to the models.

**Contents**

1. [What you need](#what-you-need)
2. [Install](#install)
3. [Log in](#log-in)
4. [Choose a model](#choose-a-model)
5. [Choose the scan](#choose-the-scan)
6. [CPU or GPU](#cpu-or-gpu)
7. [Set up (first time only)](#set-up-first-time-only)
8. [Run a model](#run-a-model)
9. [The result](#the-result)
10. [Downloaded models](#downloaded-models)
11. [Update the module](#update-the-module)
12. [Settings you can change](#settings-you-can-change)
13. [Troubleshooting](#troubleshooting)

The pictures in this guide come from a test server. The scan is from the public ImageCAS
dataset (Zeng et al., 2023), cropped to the heart, and its vessel outlines are its
ImageCAS-X annotation (CC BY 4.0), shown for illustration. The **demo model** in the
pictures was trained on this one scan and its annotation only, and is run here on the same
scan: it is not a medical model, and its result says nothing about how a real model does
on a new scan. The usernames are test accounts.

---

## What you need

- **3D Slicer 5.8 or newer**, from https://download.slicer.org. On Windows or Linux any
  computer works. On a Mac you need **Apple silicon** (M1 or later): see
  [Troubleshooting](#troubleshooting) for Intel Macs.
- Your username and password, and access to the models (the project lead adds you).
- An internet connection for the first setup (about 455 MB without an NVIDIA graphics
  card, about 3 GB with one) and for each model you download.
- Disk space for the models (each model's size is shown in the list).

---

## Install

1. Download `InferenceEngine-<version>-Slicer-5.8.zip` from the newest
    `inference-v<version>` release at
    https://github.com/christianGRogers/Asclepius/releases. On a Mac, take the one ending
    in `-macOS.zip`. The name says 5.8, the oldest Slicer it runs in; it works in 5.12
    too.
2. Unzip it. Keep the folder somewhere permanent, such as your home folder.
3. In Slicer, open **Edit > Application Settings**, and choose **Modules** on the left.
4. Next to **Additional module paths**, click the **>>** button, then **Add**, and
    choose the folder `qt-scripted-modules` inside the unzipped folder
    (`.../lib/Slicer-5.8/qt-scripted-modules`).
5. Click **OK** and restart Slicer.

![Application Settings, Modules page, with the module's folder under Additional module paths](../images/guides/inference-engine/01-module-paths.png)

*Figure 1. The module's folder added under Additional module paths. Slicer asks for a
restart.*

6. Open the module: in the module list choose **Segmentation > Inference Engine**.

Each Slicer you install keeps its own settings: after installing a new Slicer, add the
folder again.

---

## Log in

![The login form: username, hidden password, Stay logged in on this computer, Log in](../images/guides/inference-engine/02-login.png)

*Figure 2. The login form. Your password shows as dots.*

1. Type your username and password.
2. Click **Log in**.

The server is `https://janus.bradensbay.com`; you do not need to type it. **Change
server** shows the address, if the project lead asks you to use another one.

**Stay logged in on this computer** is off unless you tick it. It saves a key in
Slicer's settings, never your password, and logs you in by itself next time. Only tick
it on a computer that only you use. **Log out and forget me** deletes that key, on your
computer and on the server.

If your account does not have access to the models yet, the panel says so:

![You don't have access to models. Ask the project lead to add your account](../images/guides/inference-engine/03-no-access.png)

*Figure 3. Logged in, but not yet given access. Ask the project lead.*

**Plain http servers.** If you are told to use a server whose address starts with
`http://`, nothing is encrypted: your password can be read by anyone on the same
network. The panel warns you and asks you to confirm before the first login, and shows
"Not encrypted: this server uses http" while you are logged in.

---

## Choose a model

After you log in, the **Model** list shows the models you can use: title, version, size
and status. Click a model to see its labels, the graphics memory it needs, its licence
and any notes.

![The Model list with the demo model selected and its details below](../images/guides/inference-engine/04-models.png)

*Figure 4. The model list. The details under the list are for the selected model.*

**Older versions are hidden.** When a model is replaced by a newer version, the old one
is marked older and hidden. Tick **Show older models** to see them, for example to repeat
an earlier result.

![Show older models ticked: version 0.1.0 is listed as Older](../images/guides/inference-engine/05-older-models.png)

*Figure 5. With **Show older models** ticked, the older version 0.1.0 is listed too.*

A model the module cannot run is marked **Not usable**, with the reason (it needs a newer
Inference Engine). Update the module to use it.

**Refresh** reloads the list.

---

## Choose the scan

Load your CT in Slicer as usual (for example **File > Add Data**, or drag the file into
Slicer). Under **Input**, the module picks the volume shown in the views. Choose another
from the list if needed.

---

## CPU or GPU

Under **Device**, choose **Auto**, **NVIDIA GPU** or **CPU**. Leave it on **Auto** unless
you have a reason.

- The line under the list says where the model will run: your NVIDIA graphics card and
  its memory, or the CPU and why. Hover over it to see the versions found.
- **Auto** uses the NVIDIA graphics card when it has enough memory for the model, and the
  CPU otherwise.
- **Macs** always run on the CPU.
- On the **CPU** a run can take many minutes.

![Model, input, device and the Set up button, before the first setup](../images/guides/inference-engine/06-before-setup.png)

*Figure 6. Before the first run: the device line says CPU, and **Set up** is where Run
will be. The button says how long setup usually takes.*

---

## Set up (first time only)

The first time, the module needs PyTorch and nnU-Net, the programs that run the models.
Until they are installed, a **Set up** button takes the place of **Run**. It says about
how long it takes, for example **Set up (about 2 to 6 min)** without an NVIDIA graphics
card. With one, it takes longer (about 3 GB to download).

1. Click **Set up**.
2. Read the question (what it installs and how much it downloads) and click **OK**.

![The Set up question: what it installs, how long, how much it downloads](../images/guides/inference-engine/07-setup-confirm.png)

*Figure 7. One question before anything is downloaded.*

**On Slicer 5.8** the module first installs a separate Python 3.12 of its own (about
35 MB), because Slicer 5.8's Python is too old for the models. Slicer 5.12 needs no
separate Python, except on Apple silicon Macs, which also get it.

While setup runs you can keep using Slicer. The panel shows each step: the finished ones
ticked with the time they took, the one running with its download size and speed, and
the time left.

![Set up running: steps 1 to 4 ticked, step 5 nnU-Net downloading](../images/guides/inference-engine/08-setup-running.png)

*Figure 8. Set up at step 5 of 5. **Cancel** stops it; the finished steps are kept.*

**When setup ends, you are told even if the panel is not in view:** in Slicer's status
bar, in a small window that does not block Slicer, and by the taskbar or Dock.

![The small window: Setup finished in less than 1 min. You can run models now.](../images/guides/inference-engine/09-setup-done-notice.png)

*Figure 9. The notice when setup is done.*

![The panel after setup: Run in place of Set up, all five steps ticked, Setup finished](../images/guides/inference-engine/10-setup-done.png)

*Figure 10. After setup, **Run** is back. (Setup took under a minute here, on a fast
connection.)*

- **Cancel** stops setup and keeps what is finished. Click **Set up** again to carry on
  where it stopped.
- If a step fails, the same places say which step and what to do. The full log is under
  **Details**.
- On Slicer 5.8, **Remove the models' Python** (under the device line) deletes the
  module's own Python with its PyTorch and nnU-Net. Set up installs it again.

---

## Run a model

1. Check the model, the input scan and the device.
2. Click **Run**.

What happens:

- The first time you use a model, it is downloaded. An interrupted download continues
  where it stopped.
- **Before every run**, the model's files are checked (a few seconds per GB). A damaged
  or changed file is never used.
- The model runs in a separate process, so Slicer stays responsive. The bar under the
  button shows progress, the line below it the time so far. **Cancel** stops the run.

![A run in progress: the progress bar and Loading nnU-Net (0:06)](../images/guides/inference-engine/11-running.png)

*Figure 11. A run in progress on the CPU.*

**How long it takes** depends on the scan, the model and the computer. With an NVIDIA
graphics card, usually a minute or two. On the CPU, a real model on a full scan takes many
minutes and needs plenty of memory. (The small demo model in these pictures took under
half a minute, but only because it is tiny and the scan is cropped to the heart.) Some
models (such as Janus 1-L) take about twice as long as others.

---

## The result

When the run is done, the line says, for example, `Done in 0:26. Added ImageCAS-0011 (Demo
model (one scan only) 0.2.0).` The result is added to the scene as a **segmentation**
named after the scan and the model, with the model's labels and colours. Use it like any
Slicer segmentation: show or hide labels in the **Data** or **Segmentations** module, edit
it in the **Segment Editor**, or save it with **File > Save**.

![Slicer with the demo model's result over the scan, in the slice views and in 3D](../images/guides/inference-engine/12-result.png)

*Figure 12. The result in the scene. (The demo model was trained on this one scan; it is
not a medical model.)*

**Details**, at the right of the status line, shows the run's last messages.

![Done in 0:26, with Details open showing the run's messages](../images/guides/inference-engine/13-after-run.png)

*Figure 13. After the run, with **Details** open.*

---

## Downloaded models

**Downloaded models**, at the bottom of the panel, lists the models on this computer with
their size and folder (Slicer's cache folder, under `InferenceEngine/models`; the folder
differs on your computer).

![Downloaded models with the demo model, its size and folder, and Delete](../images/guides/inference-engine/14-downloaded-models.png)

*Figure 14. Downloaded models.*

- **Download selected model** downloads the model selected in the list above, without
  running it (for example before you go offline).
- **Delete** removes a downloaded model from this computer.

---

## Update the module

When a newer Inference Engine is out, a banner appears at the top of the panel.

![The banner: Inference Engine 0.6.0 is available, Update and restart](../images/guides/inference-engine/15-update-banner.png)

*Figure 15. A newer version is available (0.6.0 here is an example).*

Click **Update and restart**. **What changed** opens the release notes, **Not now** hides
the banner. **Check for updates**, at the bottom of the panel, asks straight away.

If the server needs a newer module ("The server needs Inference Engine X or newer"),
**Run** stays off until you update.

---

## Settings you can change

| Setting | Where | What it does |
|---|---|---|
| Server | **Change server**, under the login form | Another model server. An address without `https://` or `http://` gets `https://`. |
| Stay logged in on this computer | login form | Saves a revocable key (never your password). |
| Log out and forget me | next to your name, when logged in that way | Deletes the saved key, here and on the server. |
| Forget the http confirmation for this server | under the server address, for an http server | Asks again before the next login. |
| Show older models | **Model** | Lists older versions. Remembered. |
| Device | **Device** | Auto, NVIDIA GPU or CPU. Remembered. |
| Remove the models' Python | under the device line (Slicer 5.8) | Deletes the module's own Python, PyTorch and nnU-Net. |

---

## Troubleshooting

| What you see | What to do |
|---|---|
| You don't have access to models. | Your account has not been given access. Ask the project lead. |
| Login failed | Check your username, password and the server address. |
| Could not reach the server | Check your internet connection. A saved login is kept and works once you are online. |
| Saved login expired | The key was deleted. Log in with your password. |
| Not usable: needs a newer Inference Engine | Update the module (banner or **Check for updates**). |
| The server needs Inference Engine X or newer | Update the module. Run stays off until you do. |
| The server address must start with https:// (or http://) | Type the address with `https://`. |
| Download failed or paused | Click **Run** again: the download continues where it stopped. |
| This model's files are damaged or incomplete | For a new download, click **Run** to try again. For a downloaded model, delete it under **Downloaded models** first. If it happens again, tell the project lead. |
| The model's checkpoint holds more than weights | The model failed a safety check and was not loaded. Tell the project lead. |
| NVIDIA GPU requested, but ... running on the CPU | The graphics card cannot be used, or has too little memory for this model. Run on the CPU, or ask for help installing the GPU version of PyTorch. |
| Models cannot run on a Mac with an Intel processor | There is no safe PyTorch for Intel Macs. Use an Apple silicon Mac, or a Windows or Linux computer. |
| This Slicer's Python is 3.9, too old to run models, and setting up the module's own Python failed | Slicer 5.8 only. Check your internet connection and click **Set up** again: it continues where it stopped. If it repeats, tell the project lead, or install Slicer 5.12. |
| Setup failed at step N | Open **Details**, check your internet connection and click **Set up** again; finished steps are kept. If it fails again at the same step, send the project lead the text under **Details**. |
| This model was trained with an nnU-Net trainer (...) that this Inference Engine cannot load | Update the module. If it still happens, tell the project lead. |
| The run failed | Open **Details** for the last messages. On the CPU a run can take many minutes, and a large scan needs plenty of memory. |
| The result could not be loaded | Send the project lead the text under **Details**. |
