# SegQueue: annotator guide

This guide describes **SegQueue 0.26.1** in **3D Slicer 5.8.1**.

SegQueue is a module for 3D Slicer. It gives you coronary CT scans one at a time. For
each scan you mark four coronary arteries, then send your work back to the server. A
reviewer checks it later.

This guide is for annotators. Reviewers have their own guide:
[SegQueue reviewer guide](reviewer.md).

**Contents**

1. [What you need](#what-you-need)
2. [Install](#install)
3. [Log in](#log-in)
4. [Get a case](#get-a-case)
5. [The four classes and the seed](#the-four-classes-and-the-seed)
6. [Cut the classes down](#cut-the-classes-down)
7. [The drawing tools](#the-drawing-tools)
8. [Extended classes (optional)](#extended-classes-optional)
9. [Case notes](#case-notes)
10. [Save a draft](#save-a-draft)
11. [Submit](#submit)
12. [My submissions, and reopened reads](#my-submissions-and-reopened-reads)
13. [Update SegQueue](#update-segqueue)
14. [Settings you can change](#settings-you-can-change)
15. [Troubleshooting](#troubleshooting)

The pictures in this guide come from a test server. The scan is from the public ImageCAS dataset (Zeng et al., 2023), and the vessel outlines
on it are its ImageCAS-X annotation (CC BY 4.0), shown for illustration. Your scans look different,
and the seed on your cases is an automatic outline that needs more editing than this one. The usernames in the pictures (`annotator1`, `reviewer1`) are test accounts.

---

## What you need

- A Windows computer or a Mac.
- **3D Slicer 5.8.1.** Other versions are possible (see [Other Slicer
  versions](#other-slicer-versions)), but 5.8.1 is the one we support.
- Your username and password. The project lead sends them to you.
- The server address: `https://janus.bradensbay.com`
- A mouse with a scroll wheel. A trackpad works, but it is slow and tiring.

You do not need admin rights. If something on your screen does not match this guide,
stop and send the project lead a screenshot.

---

## Install

You install three things, in this order: 3D Slicer 5.8.1, the Draw tube extension,
and SegQueue.

### Step 1. Install 3D Slicer 5.8.1

The big download buttons on the Slicer site give you a newer version. Use the list of
older releases instead.

1. Go to https://download.slicer.org.
2. Under **Stable Release**, click the small link **access older releases**.
3. In the first list choose **Slicer 5.8.1**. In the second list choose your system,
    then click **Download**:
    - Windows: **Windows**.
    - Mac (any Mac, Intel or Apple chip): **macOS Intel (amd64)**. It runs on Apple
     chip Macs through Rosetta, which your Mac offers to install the first time.

    ![The older releases list set to Slicer 5.8.1 and Windows](../images/guides/annotator/01-slicer-download.png)

    *Figure 1. The older releases list, set to Slicer 5.8.1.*

4. Install it:
    - **Windows:** run the installer and accept the defaults. If a blue box says
     "Windows protected your PC", click **More info**, then **Run anyway**.
    - **Mac:** open the `.dmg` file and drag **Slicer** into **Applications**. The
     first time, right-click Slicer, choose **Open**, and confirm.
5. Start Slicer once. The first start takes about a minute.

### Step 2. Install the Draw tube extension

1. In Slicer, open **View**, then **Extensions Manager**.
2. Search for **SegmentEditorExtraEffects** and click **Install**.
3. Restart Slicer when it asks.

![The Extensions Manager with SegmentEditorExtraEffects and its Install button](../images/guides/annotator/02-extraeffects.png)

*Figure 2. Installing SegmentEditorExtraEffects, which adds Draw tube.*

### Step 3. Install SegQueue

1. Open https://github.com/christianGRogers/Asclepius/releases/latest and scroll down
    to **Assets**.
2. Download the right zip file and leave it as a zip:
    - Windows: `SegQueue-<version>-Slicer-5.8.zip` (the one **without** `macOS`).
    - Mac: `SegQueue-<version>-Slicer-5.8-macOS.zip` (the one **with** `macOS`).

    ![The release page's Assets list with the two SegQueue zip files](../images/guides/annotator/03-release-assets.png)

    *Figure 3. The two SegQueue zip files on the release page.*

3. **Mac with Safari:** Safari unzips downloads by itself, and Slicer needs the zip.
    Before you download, open **Safari > Settings > General** and untick **Open "safe"
    files after downloading**. If you find a folder called `SegQueue` in Downloads
    instead of a zip, delete it and download again.
4. In Slicer, open **View > Extensions Manager**, click **Install from file** at the
    bottom, choose the zip, and restart Slicer.

    ![The Extensions Manager with the Install from file button](../images/guides/annotator/04-install-from-file.png)

    *Figure 4. Install from file, at the bottom of the Extensions Manager.*

5. Open SegQueue: in the module list at the top of Slicer, choose **Segmentation >
    SegQueue**.

    ![The module list open at Segmentation, with SegQueue](../images/guides/annotator/05-module-menu.png)

    *Figure 5. SegQueue in the module list.*

### Other Slicer versions

If you have a newer Slicer, or Install from file fails with "Failed to copy
directory", use this route instead. It works in any Slicer version:

1. Download `SegQueue-<version>-Slicer-5.8.zip` (not the `-macOS` one) and unzip it.
    You get a folder called `SegQueue`. Put it somewhere you keep, such as your home
    folder.
2. In Slicer, open **Edit > Application Settings > Modules**. Next to **Additional
    module paths**, click **Add** and choose the folder
    `SegQueue/lib/Slicer-5.8/qt-scripted-modules`. Click **OK** and restart Slicer.
3. Install SegmentEditorExtraEffects (Step 2) if you have not already.

Use only one route in one Slicer. Each new Slicer you install needs step 2 again.

---

## Log in

1. Open **Segmentation > SegQueue**.
2. Check that **Server** says `https://janus.bradensbay.com`. If not, type it.
3. Type your username and password, and click **Log in**.

![The Server section with the server address, a username and a hidden password](../images/guides/annotator/06-login.png)

*Figure 6. The login form. Your password shows as dots.*

The first time you log in, SegQueue asks whether to open when Slicer starts and keep
you logged in on this computer.

![The question: open SegQueue when Slicer starts and keep you logged in](../images/guides/annotator/07-stay-logged-in.png)

*Figure 7. Only choose Yes on a computer that only you use.*

- **Yes:** Slicer opens on SegQueue from now on and logs you in by itself. Your
  password is never saved. SegQueue saves a separate key for this computer instead.
  Anyone who can open Slicer as you can then submit work in your name, so choose Yes
  only on your own computer.
- **No:** nothing changes, and you are asked again next time. Tick **Don't show this
  again** first to stop the question.

After you log in, the **Server** section folds away and your username shows at the
start of the status line.

---

## Get a case

Click **Get next case**.

![The Case section with the Get next case button](../images/guides/annotator/08-get-next-case.png)

*Figure 8. Logged in, ready to get a case.*

SegQueue downloads the scan and opens it. If you already have a case open on the
server (for example a draft from yesterday), you get that case back first.

![Slicer with the scan in three slice views and the vessel outline in 3D](../images/guides/annotator/09-case-open.png)

*Figure 9. A case just opened: the scan in the slice views, the yellow vessel outline in
the 3D view.*

The line under the button names the case and says when it is due, for example
`Sample__ImageCAS-0011-01 | attempt 1 | due in 7 day(s)`. The clock on the right counts
the time you spend on the case.

![The Case section: the case name, the due date, the timer and the case notes](../images/guides/annotator/10-case-section.png)

*Figure 10. The Case section with a case open.*

---

## The four classes and the seed

Every case has four **classes**, one for each coronary artery:

| Class | Artery | Must it be filled in? |
|---|---|---|
| LM | Left main | No. Some people have no left main. |
| LAD | Left anterior descending | Yes |
| LCx | Left circumflex | Yes |
| RCA | Right coronary artery | Yes |

The scan comes with a yellow **vessel seed** (in the list: `~ vessel seed (not
submitted)`). It is an automatic, rough outline of the whole coronary tree in one
colour. It is only a help. It is never sent.

Each of the four classes **starts as a full copy of the seed, hidden**. So at the start
LM, LAD, LCx and RCA each hold the whole tree. Your job is to cut each one down to its
own artery.

![The Segment Editor with the four classes and the seed in the list](../images/guides/annotator/11-segment-editor.png)

*Figure 11. The Segment Editor in the SegQueue panel. The eye next to each name shows
or hides it.*

---

## Cut the classes down

Work on one class at a time.

1. **Click the class name** in the list. This selects it and shows it. The other
    classes keep their eyes as they were.

    ![LAD selected and shown; it is still the whole tree](../images/guides/annotator/12-class-selected.png)

    *Figure 12. LAD selected. It still holds the whole tree, because every class starts
    as the whole seed.*

2. **Erase everything that is not that artery.** Use the tools in the next section.
3. **Add** any part of the artery the seed missed, and remove anything that is not a
    coronary artery.
4. Keep the outline on the bright, contrast-filled inside of the vessel.
5. Select the next class and repeat.

**Side branches go with the artery they come off:**

- Diagonals and septals: **LAD**.
- Obtuse marginals: **LCx**.
- A ramus intermedius: always **LCx**.
- A posterior descending (PDA) or posterolateral branch: whichever artery it comes from
  (RCA or LCx).

When you are done, each class holds only its own artery:

![The four classes cut down, each in its own colour in 3D](../images/guides/annotator/13-classes-trimmed.png)

*Figure 13. The four classes after cutting: LM red, LAD green, LCx blue, RCA yellow.*

Classes may overlap where two arteries meet. That is allowed: each class is sent whole.
Nothing checks your drawing when you submit. An empty class is accepted too, so look
over every class yourself before you submit.

Tips:

- **Undo:** Ctrl+Z (Cmd+Z on a Mac), or the arrows under the tools.
- **Show 3D** builds the 3D view of the classes. It updates as you edit.
- **Masking > Modify other segments** is set to **Allow overlap** whenever a case
  opens, so editing one class never takes voxels out of another. If you change it, it
  stays changed until the next case.

---

## The drawing tools

The tools are the buttons to the left of the class list. Hover over a button to see
its name. The ones you use most:

| Tool | What it does |
|---|---|
| **Scissors** | Cut away what is inside (or outside) a shape you draw, through every slice. The fastest way to remove large parts. |
| **Inverse cut** (yellow shape with scissors) | Keep only what is inside the shape you draw. See below. |
| **Erase** | Rub out voxels with a round brush. |
| **Paint** | Add voxels with a round brush. |
| **Draw tube** | Click points along a vessel; it fills a tube through them. Good for vessel the seed missed. |
| **Islands** | Remove small loose pieces, or keep only the piece you click. |
| **Threshold**, **Level tracing**, **Grow from seeds** | Slicer's standard tools, also available. |

### Scissors

![The Scissors tool selected, with its options](../images/guides/annotator/14-scissors.png)

*Figure 14. Scissors. Choose **Erase inside** or **Erase outside**, then hold the left
mouse button and draw a shape in a slice view or the 3D view.*

### Inverse cut

Inverse cut keeps a small part instead of erasing everything around it.

1. Select a class.
2. Click **Inverse cut**.
3. Hold the left mouse button and draw around the part you want to keep, in a slice
    view or the 3D view.
4. Let go. The class keeps only what is inside your shape, through every slice.

If the class is empty, it gets the part of the yellow seed inside your shape instead.
No other class changes. Ctrl+Z undoes it. If your shape holds none of the class,
nothing changes and the status bar says so.

![The Inverse cut tool selected, with its instructions](../images/guides/annotator/15-inverse-cut.png)

*Figure 15. Inverse cut.*

### Draw tube

![The Draw tube tool selected, with its options](../images/guides/annotator/16-draw-tube.png)

*Figure 16. Draw tube (from the SegmentEditorExtraEffects extension). Place points along
the vessel, set the radius, and click **Apply**.*

If Draw tube is missing from the tools, install SegmentEditorExtraEffects (see
[Step 2](#step-2-install-the-draw-tube-extension)) and restart Slicer.

---

## Extended classes (optional)

Above the Segment Editor there is a box called **Extended classes**. It is off unless
you turn it on, and SegQueue remembers your choice for your login. If you leave it off,
the four classes are the whole job.

Turned on, it adds 17 more classes, grouped under the artery they belong to:

| Group | Classes |
|---|---|
| LAD branches | D1, D2, D3 (diagonals); S1, S2, S3 (septals) |
| LCx branches | OM1, OM2 (obtuse marginals) |
| Other | Ramus (ramus intermedius) |
| RCA branches | SN (sinus node), Conus, RMA (right marginal), PDA, PLB (posterolateral) |
| Materials | Stent, Calcified plaque, Non-calcified plaque |

![Extended classes turned on, D1 selected, with the Copy from LAD button](../images/guides/annotator/17-extended-classes.png)

*Figure 17. Extended classes on. The **Show** ticks hide or show a whole group. With D1
selected, **Copy from LAD** appears.*

How they work:

- A **branch class** becomes a copy of the seed the first time you select it, like the
  four classes. If you erase it, it stays erased.
- **Stent and plaque** always start empty. Paint them where you see them. They may
  overlap the artery.
- **Copy from <parent>** (for example **Copy from LAD** when D1 is selected) fills the
  branch with its parent's current voxels. For SN, PDA and PLB you choose RCA or LCx
  first. If the branch already has your edits, SegQueue asks whether to **Replace** it
  or **Add** the parent to it. Then trim the branch with Inverse cut.
- To use a branch class, move that branch out of its parent and into its class. For
  example, erase the first diagonal from LAD and keep it in D1.
- Trace septals, SN, conus and RMA as far as you can see them, even past the seed.
- Some cases open with the box already on and a note asking you to use the extended
  classes. Please do.
- Use only the classes you want. Empty is fine. A branch left as an untouched copy of
  the seed, or as an exact copy of its parent, is sent empty (SegQueue warns you before
  you submit).
- **Turning the box off only hides the classes.** Nothing is deleted. If any extended
  class holds your work, the case is sent with all 21 classes whether the box is on or
  off. Otherwise it is sent with the four.

---

## Case notes

Under the case line there is a **Case notes** thread for this case.

- Type in the box and click **Post** to add a note now. Everyone who works on the case
  sees it with your name. A posted note cannot be edited or deleted.
- Text you leave in the box without posting is kept with the case, and goes to the
  reviewer when you submit. Use it for things like "Distal RCA is faint below the
  crux."

---

## Save a draft

Click **Save draft** to keep your work and carry on later, even on another day. SegQueue
also saves a draft by itself every 2 minutes when something changed.

![The Submit section: Submit case, Save draft, Give this case back, and "Draft saved."](../images/guides/annotator/18-save-and-submit.png)

*Figure 18. The Submit section, after Save draft.*

Next time you log in and click **Get next case**, your draft opens where you left it.

**Give this case back** returns a case you cannot finish to the pool, for someone else.
Your work on it is discarded, so SegQueue asks first.

---

## Submit

When all four classes are done, click **Submit case** and confirm.

![The submit question](../images/guides/annotator/19-submit-confirm.png)

*Figure 19. Submitting. The copy on your computer is deleted once the server has it.*

The case line then says **Submitted**. Click **Get next case** when you are ready for
the next one.

If you leave a branch class as an exact copy of its parent, the question names it
first (for example "D1 is still an exact copy of LAD"). Trim it, or it is sent empty.

---

## My submissions, and reopened reads

**My submissions**, at the foot of the Case section, lists your submitted cases that are
not approved yet, newest first, with the time you submitted them (US Eastern time).

![My submissions with one case and its Revise button](../images/guides/annotator/20-my-submissions.png)

*Figure 20. My submissions.*

- **Revise** takes a case back and opens it from what you submitted. Change it and
  submit again; it goes to review like any read.
- While a revised case is open, **Give this case back** reads **Discard changes and
  close**. It puts your submission back for review exactly as you sent it.
- A greyed-out row cannot be revised now. Hover over it to see why (for example, a
  reviewer is looking at it, or you hold another case).

**Reopened reads.** Sometimes the project lead reopens one of your submitted reads so you
can correct it. **Get next case** then gives you that case first. It opens from what you
submitted, with every class you drew shown. Change it and submit it again.

**Returned cases.** If a reviewer returns a case with a comment, the comment shows in
orange under the case line when the case comes back to you.

---

## Update SegQueue

Each time you open SegQueue it checks for a newer version. When there is one, a banner
appears at the top of the panel.

![The update banner with Update and restart, What changed and Not now](../images/guides/annotator/21-update-banner.png)

*Figure 21. A newer SegQueue is available.*

Click **Update and restart**. Your draft is saved first. That is the whole update: you
never need to download a zip again. **Check for updates**, next to the status line,
asks straight away.

---

## Settings you can change

All in the SegQueue panel:

| Setting | Where | What it does |
|---|---|---|
| Server | **Server** section | The server address. Remembered. |
| Open SegQueue when Slicer starts | **Server** section | Makes SegQueue the module Slicer opens with. Untick to go back. |
| Log out and forget me on this computer | **Server** section, when you chose Yes to stay logged in | Logs out, deletes the saved key (on the server too) and the cases cached on this computer. Next time you log in with your password. |
| Extended classes | above the Segment Editor | Shows the 17 extra classes. Remembered per login. |
| Show (per group) | under Extended classes | Hides or shows a group of extended classes. |
| Modify other segments | Segment Editor, **Masking** | Allow overlap by default when a case opens. |

**Log out** deletes every case cached on this computer. Save or submit your work first.

---

## Troubleshooting

| What you see | What to do |
|---|---|
| "Failed to copy directory" while installing | You are not on Slicer 5.8.1. Install 5.8.1 from the older releases list, or use [Other Slicer versions](#other-slicer-versions). |
| A folder called SegQueue appeared instead of a zip (Mac) | Safari unzipped it. Delete the folder, turn off "Open safe files after downloading" in Safari, and download again. |
| SegQueue is not in the module list | Restart Slicer after installing. If it is still missing, install the zip again. |
| Draw tube is not among the tools | Install SegmentEditorExtraEffects ([Step 2](#step-2-install-the-draw-tube-extension)) and restart Slicer. |
| "Could not reach the server at ..." | Check your internet connection and the **Server** box. If it keeps happening, tell the project lead. |
| "Login failed." | Check your username, password and the server address. |
| "Saved login expired, please log in." | Your saved key no longer works. Log in with your password. Nothing is lost. |
| "Update the SegQueue14 module" | Click **Check for updates**, then **Update and restart**, and log in again. |
| "There are no cases available for you right now." | The pool is finished, or you have seen every remaining case. Ask the project lead. |
| "Finish or give back the case you already have before asking for another one." | Submit, or give back, the case that is open. |
| "The submission failed: ... Your work is still saved locally; try again." | Check your connection and click **Submit case** again. |
| "The server refused the upload's chunk size (a server setting)." | Nothing was submitted and your work is still saved. Tell the project lead. |
| The server's proxy refused the upload size | Nothing was submitted and your work is still saved. Tell the project lead. |
| "The autosaved draft for this case could not be reopened ..." | The draft was damaged. The case starts again from the seed. Tell the project lead if it happens twice. |
| "A reviewer is looking at this case now." (Revise) | Try again later. |

Still stuck? Send the project lead a screenshot, your Slicer version (**Help > About 3D
Slicer**), and whether you use Windows, an Intel Mac or an Apple chip Mac.
