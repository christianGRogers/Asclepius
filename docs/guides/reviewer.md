# SegQueue: reviewer guide

This guide describes **SegQueue 0.26.1** in **3D Slicer 5.8.1**.

Reviewers check the cases annotators submit. In the SegQueue panel you can see every
case and every read, open a read, correct it, and approve it or send it back.

Installing SegQueue, logging in and the Segment Editor tools are the same for
reviewers as for annotators. They are in the [SegQueue annotator guide](annotator.md);
this guide covers what is different.

**Contents**

1. [Who sees the review panel](#who-sees-the-review-panel)
2. [The case list and the state filter](#the-case-list-and-the-state-filter)
3. [Open a read](#open-a-read)
4. [Edit and save](#edit-and-save)
5. [Approve or send back](#approve-or-send-back)
6. [Compare reads](#compare-reads)
7. [Assign a case](#assign-a-case)
8. [Defect cases](#defect-cases)
9. [Logins and live sessions](#logins-and-live-sessions)
10. [Settings you can change](#settings-you-can-change)
11. [Troubleshooting](#troubleshooting)

The pictures in this guide come from a test server. The scan is from the public ImageCAS dataset (Zeng et al., 2023), and the vessel outlines
on it are its ImageCAS-X annotation (CC BY 4.0), shown for illustration. The two reads compared
are that annotation and a changed copy of it. The usernames (`annotator1`, `annotator2`,
`reviewer1`, `admin1`) are test accounts.

---

## Who sees the review panel

Log in as in the annotator guide. If your account is a reviewer, two more sections
appear at the bottom of the panel: **Submissions** and **Logins and live sessions**.
Annotators never see them.

You cannot review while a case of your own is open. Submit it or give it back first,
because opening a read clears the scene.

---

## The case list and the state filter

Open the **Submissions** section. It lists every case in the project, newest submission
first, with five columns:

| Column | Meaning |
|---|---|
| Case | The case name. |
| Annotator | Who holds or submitted this read. |
| State | Where the read is (see below). A warning sign means the read has a flag; hover over the row to read it. A red **Defect** badge means the case is marked defect. |
| Submitted (ET) | When it was submitted, in US Eastern time. |
| # | How many submissions the case has. |

![The Submissions section with the case list, the filter and the history table](../images/guides/reviewer/01-queue.png)

*Figure 1. The case list. Selecting a row fills the history table below it.*

The list at the top is the **state filter**. It narrows the list to one stage:

| Filter | Shows |
|---|---|
| All cases | Everything. |
| Unassigned | Cases nobody has been given yet. |
| In progress | Cases an annotator holds now (assigned, downloaded, or sent back to them). |
| Waiting for review | Submitted reads, and reads a reviewer has open. |
| Approved | Approved reads. |

![The filter set to Waiting for review](../images/guides/reviewer/02-waiting-filter.png)

*Figure 2. The filter set to **Waiting for review**.*

- **Search cases by name** narrows the list as you type. The order does not change. The
  line under the list says how many cases are shown.
- **Defect only** shows only cases marked defect.
- **Refresh** reloads the list.

Below the case list, the **history table** shows every submission ever made on the
selected case: when, by whom, in which role, which attempt, and its automatic Dice score
when there is one.

---

## Open a read

1. Select the case in the list.
2. In the history table, select the read you want. If you select none, the case's latest
    submission opens.
3. Click **Open submission**.

The scan and the read load into the scene. The panel says
`Reviewing <case> by <annotator>. Edit it in the Segment Editor if you want to correct
it.` A read that uses the extended classes opens with all its classes, and the panel
says **(extended classes)**.

![Slicer with a read open for review: the classes in the slice views and in 3D](../images/guides/reviewer/03-review-open.png)

*Figure 3. A read open for review.*

If the annotator typed a note when they submitted, it shows at the top of **Case notes**
as *Annotator's note: ...*, above the case's note thread. Reviewers read the thread but
do not post in it.

---

## Edit and save

The read opens in the panel's **Segment Editor**, the same editor annotators use, with
the same tools (Scissors, Inverse cut, Paint, Erase, Draw tube, Islands and the rest).
The annotator guide explains them: see [The drawing tools](annotator.md#the-drawing-tools).

![The Segment Editor with the read's classes, including D1 from the extended classes](../images/guides/reviewer/04-review-editor.png)

*Figure 4. Editing a read. This read uses the extended classes, so its extended classes
are shown whatever your own Extended classes setting is.*

- With a branch class selected, **Copy from <parent>** works as for annotators.
- A branch left as an exact copy of its parent is saved empty.
- Turning **Extended classes** off only hides classes. It never removes one.

---

## Approve or send back

Under the history table, three buttons act on the read that is open:

![The review section with the reviewing line and the Approve, Save changes & approve and Return to pool buttons](../images/guides/reviewer/05-review-section.png)

*Figure 5. What to do with the read that is open.*

| Button | What it does |
|---|---|
| **Approve** | Accepts the read as it is. Only approved reads go into training. |
| **Save changes & approve** | Uploads what is in the scene now as your own corrected version, and approves it. The annotator's read is kept exactly as they sent it; yours is stored beside it, in your name. SegQueue asks first. |
| **Return to pool** | Takes the case from the annotator and gives it back to the pool for someone else. Their read stays on record. SegQueue asks first. |

None of these adds a comment to the case thread.

---

## Compare reads

When a case has two or more annotator reads, **Compare reads** loads them all onto the
scan together, read-only, each in its own colour (A red, B blue, C yellow, and so on).

1. Select the case in the list.
2. Click **Compare reads**. Tick **Include reopened** first to also see reads that were
    reopened or replaced.

![Two reads of one case compared: outlines in the slice views and surfaces in 3D](../images/guides/reviewer/06-compare.png)

*Figure 6. Two reads, A (red) and B (blue), on one scan.*

![The comparison controls: reads, agreement, class and the Dice per class](../images/guides/reviewer/07-compare-panel.png)

*Figure 7. The comparison controls.*

- **Show:** side by side (a colour per read), or the agreement map.
- **Reads:** a show box and an opacity slider per read.
- **Agreement:** pick two reads. The map shows the voxels in both (white), and those in
  only one read (in that read's colour).
- **Class:** one class, or all.
- Under the controls: the Dice and voxel counts per class, and the mean Dice (the same
  pair score the server uses). An extended read against a four-class read is compared
  after folding the branches into the four vessels.
- **Open A for revision** opens the first read through the normal review, where you can
  edit, approve or return it.
- **Close comparison** clears it. Comparing never changes or saves anything.

---

## Assign a case

At the bottom of **Submissions**, you can hand the selected case to a person straight
away, without waiting for them to ask for one. Choose the annotator (the number beside
each name is how many cases they hold now) and click **Assign case**. The server refuses
if the case is retired, already out, or was theirs before.

---

## Defect cases

Some scans cannot be annotated (wrong body part, broken image). Mark them **defect**:

1. Select the case.
2. Click **Mark defect…** under the case list.
3. SegQueue asks first and says how many annotators hold the case now (they keep it and
    can finish). Type a short reason if you like, and click **Mark defect**.

![The Mark defect question with an optional reason](../images/guides/reviewer/08-mark-defect.png)

*Figure 8. Marking a case defect.*

A defect case keeps all its data but is not given to anyone, by Get next case or by
Assign, until you select it and click **Unmark defect**. Hover over the red **Defect**
badge to see who marked it, when and why. The benchmark case cannot be marked.

---

## Logins and live sessions

This section shows each annotator's activity: whether they are online now, their last
login and last activity, time active and online, cases opened and submitted, and the
case they have open. It is only fetched when you open the section, and when you click
**Refresh**.

![Logins and live sessions with four test accounts](../images/guides/reviewer/09-logins-and-sessions.png)

*Figure 9. Logins and live sessions.*

Select an annotator to see every case they opened, and their sessions. Where an
annotator has a draft on the server, **Open draft (not submitted)** opens it read-only.

---

## Settings you can change

Reviewers have the same settings as annotators (see the annotator guide's
[Settings you can change](annotator.md#settings-you-can-change)). The review sections
remember nothing between sessions: the filter starts at **All cases**.

---

## Troubleshooting

| What you see | What to do |
|---|---|
| No **Submissions** section | Your account is not a reviewer. Ask the project lead. |
| "You have a case of your own open. Submit it or give it back before reviewing ..." | Submit or give back your own case first. |
| "Select a submission first." / "Select a case first." | Select a row in the case list (and in the history table) first. |
| "This case has fewer than two annotator reads to compare." | Compare reads needs two reads. Tick **Include reopened** to add reopened ones. |
| "Update SegQueue14 to review this read" | The read uses the extended classes. Update SegQueue (**Check for updates**, then **Update and restart**). |
| "Could not save the revision: ..." | Check your connection and click **Save changes & approve** again. |
| "There is nobody to assign to." | The annotator group has no members. Tell the project lead. |
| "The reads downloaded but could not be compared: ..." | Send the project lead a screenshot. |
| "Could not reach the server at ..." | Check your internet connection. If it keeps happening, tell the project lead. |
