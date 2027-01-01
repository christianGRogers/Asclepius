"""SegQueue14 -- divide one case's coronary tree into LM, LAD, LCx and RCA, send it
back, and keep nothing.

Shown in Slicer as **SegQueue**; the module name SegQueue14 is historical (it was
built for 14 ImageCAS-X classes, D9, reversed by D25). Decisions:
vault/Plans/Human decisions.md, D8-D25. It talks only to ``/api/v1/segqueue14`` on
the same server, keeps its own settings (``SegQueue14/...``) and its own cache
(``~/.segqueue14``), and its library is ``SegQueue14Lib`` so the two modules
cannot shadow each other's code.

What an annotator sees:

* **Get next case** downloads the CT and its yellow *vessel seed* (D23: an
  automatic, uncorrected one-colour mask of the coronary tree), shown beside the
  four empty project segments LM, LAD, LCx and RCA. The annotator divides the seed
  into them -- every side branch takes its parent's class (D1), a ramus
  intermedius is LCx (D1b) -- and corrects the outline (D12). The four segments
  are what is submitted; the seed never is. A case with a model *prelabel*
  instead has it loaded straight into the four segments.
* The heart mask still ships, as a helper segment that is never submitted.
* **Submit** sends whatever the four segments hold. Since the project lead's
  instruction of 2026-11-02 (#270) nothing about the segmentation is checked
  before submit or a reviewer's save, client or server: an empty LAD, LCx or RCA
  (D13), classes sharing voxels (D26) and even an all-empty scene go through, and
  the voxel counts and geometry are recorded with the submission, not enforced.
* **Every class is saved whole, overlaps included** (D39, 0.17.0): the upload is
  a class stack (``segqueue14.labelfile``), one 0/1 channel per class on the CT
  grid, not one label volume -- which kept one class per voxel and turned an
  untouched seeded case into all RCA (#275).
* **Extended classes** (D44, 0.18.0, protocol 18): an optional per-annotator
  toggle, off by default, adds 17 empty classes -- stent, calcified and
  non-calcified plaque, D1-D3, S1-S3, OM1-OM2, SN, conus, RMA, PDA, PLB and the
  ramus -- grouped under their parent vessel. Turning it off only hides them
  (D53, 0.25.6): nothing is removed, and on shows them as they were. A read whose
  extended classes hold no work (empty, or untouched seed copies) is submitted
  as the four classes exactly as before; one with work in any, as all 21,
  whatever the toggle shows.
* **Reopened cases** (#315, 0.19.0, protocol 19): a case the lead reopened for the
  annotator's own revision opens from their submitted read, every class whole
  (D39), instead of the prelabel or the seed. Submitting it unchanged is fine (D38).
  0.25.14 (#424): it opens with every class holding work shown; untouched seed
  copies and empty classes stay hidden, as D26 starts them.
* **Compare reads** (#335, 0.21.0, reviewers): two or more annotators' reads of one
  case loaded together, read-only, each in its own colour, with an agreement map of
  any two (both / A only / B only per class, and the Dice, ``segqueue14.compare``).
* **Inverse cut** (D51, 0.25.0): a Segment Editor effect of its own, with its own
  icon beside Scissors in the embedded editor. The annotator outlines a region and
  the selected class keeps only what is inside it; an empty class takes the vessel
  seed inside it instead (``SegQueue14Lib/SegmentEditorInverseCutEffect.py``).
  0.25.1: the outline is converted as Slicer's Scissors converts it (a lightbox
  outline used to land elsewhere and wipe the class), a cut that would empty the
  class changes nothing, and the icon is the cursor over the 3D view too.
  0.25.2: the cut is written through the editor (``modifySelectedSegmentByLabelmap``)
  so the 3D view keeps showing the classes; adding seeded extended classes keeps
  them too (``SegQueue14Lib/surfaces.py``).
* **Seeded extended classes** (D51, 0.25.0): on the annotator's own seeded case,
  a branch class the panel adds starts as a hidden copy of the seed, as the four
  do (D26). A reviewer's added classes stay empty. Turning the toggle off removes
  untouched seed copies too, and an untouched seed copy is submitted as an empty
  channel. 0.25.4 (D52): stent, calcified and non-calcified plaque always start
  empty, also on a seeded case; the toggle adds every extended class empty, and a
  branch becomes its copy of the seed when it is first selected for editing, one
  class at a time (``seedOnFirstSelection``), not 14 at once.
* **Selecting a class shows it** (D52, 0.25.4): the class selected for editing in
  the panel's editor -- clicked in the segment list, or picked by the editor when a
  case or submission is bound -- is made visible, so Slicer's "segment is hidden"
  question never takes the first stroke (``SegQueue14Lib/selection.py``). Other
  classes keep their visibility; a seeded case's classes still start hidden.
* **Overlap while editing** (D39, D44, D52, 0.25.4): "Modify other segments: Allow
  overlap" is the default for every Segment Editor node in the scene, Slicer's own
  Segment Editor module's included, and is set on each case or submission opened,
  so a stent or plaque painted inside an artery keeps the artery's voxels
  (``SegQueue14Lib/overlap.py``). A different choice in the Masking panel is kept
  until the next case opens.

The server owns the protocol, local data is a lease, nothing the client says is
trusted: those three decisions are the live module's and are kept unchanged.

From 0.14.0 SegQueue14 *is* the SegQueue release line (project lead, 2026-10-17):
it is published as ``SegQueue-<v>-Slicer-<x.y>.zip`` under ``segqueue-v<v>``,
continuing SegQueue's version numbers, so the update button of SegQueue 0.13
installs it, and the archive's ``SegQueue.py`` is a stub that retires the old
module. Its own update button (``SegQueue14Lib.updater``) only accepts archives
that carry SegQueue14. The server still refuses a module whose protocol is out
of date (``segqueue14.PROTOCOL_VERSION``).
"""

import json
import os
import shutil
import socket
import sys
import tempfile
import time
import traceback

import ctk
import qt
import slicer
import vtk
from slicer.ScriptedLoadableModule import (
    ScriptedLoadableModule,
    ScriptedLoadableModuleLogic,
    ScriptedLoadableModuleWidget,
)

# The shared packages, found the same two ways as the live module finds its own:
#
#   checkout   <repo>/slicer/SegQueue14/SegQueue14.py  with  <repo>/src/segqueue14
#   packaged   .../qt-scripted-modules/SegQueue14.py   with  .../segqueue14 beside it
_MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(os.path.dirname(_MODULE_DIR))
_SRC = os.path.join(_REPO_ROOT, "src")
_SEARCHED = (os.path.join(_MODULE_DIR, "segqueue14"), _SRC)

_RESOURCES = os.path.join(_MODULE_DIR, "Resources")

_LOGO_LABEL_NAME = "LogoLabel"
_PANEL_DOCK_NAME = "PanelDockWidget"
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)

try:
    # Only names the live `segqueue` already had are imported from it: in an
    # installed Slicer the live module's vendored copy may be the one found first.
    from segqueue import states as st
    from segqueue.checksum import sha256_file, verify_file
    from segqueue.dataset import sniff_suffix, suffix_for
    from segqueue.segcheck import Geometry
    from segqueue import release as rel
    from segqueue14 import activity as act
    from segqueue14 import compare
    from segqueue14 import labelfile
    from segqueue14 import labels
    from segqueue14 import protocol
    from segqueue14.protocol import SubmissionMeta
    _IMPORT_ERROR = None
except ImportError as exc:  # pragma: no cover - surfaced in the UI instead
    st = None
    rel = None
    protocol = None
    labels = None
    labelfile = None
    compare = None
    act = None
    _IMPORT_ERROR = str(exc)

from SegQueue14Lib import (
    CacheError,
    CaseCache,
    UpdateError,
    defaultRoot,
    updater,
)
from SegQueue14Lib import SegQueue14Client as SegQueueClient
from SegQueue14Lib import inversecut, surfaces
from SegQueue14Lib import extendedview
from SegQueue14Lib import overlap, selection
from SegQueue14Lib import copyparent
from SegQueue14Lib import background, draftstate
from SegQueue14Lib import savedlogin
from SegQueue14Lib import activitylog
from SegQueue14Lib import SegQueue14Error as SegQueueError

#: Continues SegQueue's numbering (0.13.0 was the last 4-class release). The
#: release tag is ``segqueue-v`` + this; bump it to publish.
__version__ = "0.26.2"

#: Where the module's help points.
HELP_URL = "https://github.com/christianGRogers/Asclepius"

#: How often the startup update check may ask GitHub, as in the live module.
UPDATE_CHECK_HOURS = 6
#: Delay before that check, so the panel is on screen first.
UPDATE_CHECK_DELAY_MS = 1200

AUTOSAVE_SECONDS = 120
#: D63: the view events that count as interaction for the active-time counter.
ACTIVITY_VIEW_EVENTS = (
    "LeftButtonPressEvent", "RightButtonPressEvent", "MiddleButtonPressEvent",
    "MouseWheelForwardEvent", "MouseWheelBackwardEvent", "KeyPressEvent",
)
NOTES_REFRESH_SECONDS = 90
HEARTBEAT_SECONDS = 300
#: How often the panel collects the answers of its worker-thread calls (#417).
BACKGROUND_DRAIN_MS = 250
#: The draft's ``saveNode`` properties (#417): cropped to the extent the segments
#: occupy, not padded to the CT. Passed on every save: Slicer's writer sets the
#: storage node's crop from this property each time (off when it is absent), in
#: 5.8.1 and 5.12.4 alike; setting it on the storage node instead is undone.
DRAFT_WRITE = {"cropToMinimumExtent": True}

#: Window/level for contrast-enhanced coronary CT, as in the live module.
CTA_WINDOW = 800
CTA_LEVEL = 300

#: The reviewer's state filter: a label and the assignment states it shows.
#: ``None`` is every case; ``"unassigned"`` is the cases nobody holds. A given-
#: back (``released``) read is not a group of its own: the case is back in the
#: pool and still shows under "All cases".
REVIEW_FILTERS = (
    ("All cases", None),
    ("Unassigned", "unassigned"),
    ("In progress", ("assigned", "downloaded", "rejected")),
    ("Waiting for review", ("submitted", "under_review")),
    ("Approved", ("approved",)),
)
REVIEW_DECIDED_STATES = frozenset({"approved", "released"})
#: The states in which an annotator holds a case (``segqueue.states.OPEN_STATES``):
#: what the "Mark defect" confirmation counts (protocol 21).
REVIEW_HOLDING_STATES = frozenset({"assigned", "downloaded", "rejected"})
#: The "Defect" badge in the case list (protocol 21): white on a red that reads in
#: both of Slicer's themes.
DEFECT_BADGE_BACKGROUND = "#b3261e"
DEFECT_BADGE_TEXT = "#ffffff"

#: The "Compare reads" display modes (#335): a label and the logic's mode.
COMPARE_MODES = (
    ("Side by side, a colour per read", "side"),
    ("Agreement map of two reads", "agreement"),
)

#: Opacity of the classes in the 3D view when a case opens: solid enough to
#: read which branch is which, the question a correction starts from.
PRELABEL_3D_OPACITY = 0.85
#: The binary vessel seed (D23): yellow, a light fill in 2D, faint in 3D, so the
#: classes painted over it stand out against it.
SEED_COLOR = (0.95, 0.85, 0.20)
SEED_FILL = 0.25
SEED_3D_OPACITY = 0.30
#: The heart-region helper: a muted red with a barely-there fill, context only.
REGION_COLOR = (0.85, 0.55, 0.55)
REGION_FILL = 0.08

#: Settings keys: SegQueue14's own, so the two modules can point at different
#: servers or caches without either overwriting the other's.
_SETTING_SERVER = "SegQueue14/serverUrl"
_SETTING_CACHE = "SegQueue14/cacheRoot"
#: Kept solely so that, as in the live module, a remembered username is cleared.
_SETTING_LEGACY_USER = "SegQueue14/lastUser"
_SETTING_UPDATE = "SegQueue14/updateCheck"
#: The "Extended classes" toggle (D44), per login: ``SegQueue14/extendedClasses/<login>``.
#: Off when never set, so an annotator who does not use them keeps the four.
_SETTING_EXTENDED = "SegQueue14/extendedClasses"


def extendedSettingKey(login):
    """The settings key for one login's "Extended classes" toggle (D44)."""
    return "{}/{}".format(_SETTING_EXTENDED, (login or "").strip().lower() or "_")


def settingIsOn(value):
    """A QSettings value as a bool: QSettings hands back "true"/"false" strings."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)
#: The retired module's server setting, read (never written) so an annotator who
#: updated from SegQueue 0.13 finds their server already filled in.
_LIVE_SETTING_SERVER = "SegQueue/serverUrl"

#: The project's server (#99), shown on a fresh install. A saved server address
#: (this module's, else the one SegQueue 0.13 saved) always wins.
DEFAULT_SERVER_URL = "https://janus.bradensbay.com"


def initialServerUrl(settingsValue):
    """The Server field's starting text, from ``slicer.util.settingsValue``."""
    return settingsValue(_SETTING_SERVER,
                         settingsValue(_LIVE_SETTING_SERVER, DEFAULT_SERVER_URL))


#: The Inverse cut Segment Editor effect (D51), shipped with the module.
INVERSE_CUT_EFFECT_NAME = "Inverse cut"
INVERSE_CUT_EFFECT_SOURCE = os.path.join(
    _MODULE_DIR, "SegQueue14Lib", "SegmentEditorInverseCutEffect.py")


def registerInverseCutEffect():
    """Register the Inverse cut effect with Slicer's Segment Editor (D51), once.

    Called when Slicer finishes starting up and again before the module's panel
    builds its editor, so the effect is in the factory before any editor widget
    lists its effects. Returns whether it is registered; never raises -- a Slicer
    that refuses the effect still gets a working panel, without the one tool.
    """
    try:
        factory = slicer.qSlicerSegmentEditorEffectFactory.instance()
        if any(effect.name == INVERSE_CUT_EFFECT_NAME
               for effect in factory.registeredEffects()):
            return True
        import qSlicerSegmentationsEditorEffectsPythonQt as effects

        instance = effects.qSlicerSegmentEditorScriptedEffect(None)
        instance.setPythonSource(INVERSE_CUT_EFFECT_SOURCE.replace("\\", "/"))
        instance.self().register()
        return True
    except Exception:
        traceback.print_exc()
        return False


class SegQueue14(ScriptedLoadableModule):
    def __init__(self, parent):
        ScriptedLoadableModule.__init__(self, parent)
        self.parent.title = "SegQueue"
        self.parent.categories = ["Segmentation"]
        self.parent.dependencies = []
        self.parent.contributors = ["Christian Rogers"]
        # How to annotate lives in the repository, not in the panel.
        self.parent.helpText = (
            'Documentation: <a href="{0}">{0}</a>'.format(HELP_URL))
        self.parent.acknowledgementText = ""
        _icon = os.path.join(_RESOURCES, "Icons", "SegQueue14.png")
        if os.path.isfile(_icon):
            self.parent.icon = qt.QIcon(_icon)
        # D51: Inverse cut joins the Segment Editor's effects once Slicer is up
        # (the effect factory and the editor's Python base classes exist by then).
        slicer.app.connect("startupCompleted()", registerInverseCutEffect)


# =============================================================================
#  Logic
# =============================================================================


class SegQueue14Logic(ScriptedLoadableModuleLogic):
    """Everything the module does, with no Qt in sight."""

    def __init__(self, cacheRoot=None):
        ScriptedLoadableModuleLogic.__init__(self)
        self.client = None
        self.cache = CaseCache(cacheRoot or _storedCacheRoot())
        self.project = None
        self.assignment = None

        self.volumeNode = None
        self.segmentationNode = None
        self._sessionStart = None
        #: Segment id of the heart helper, when the case ships one.
        self.regionSegmentId = None
        #: Segment id of the binary vessel seed (D23), when the case ships one.
        self.seedSegmentId = None
        #: Whether this case opened from an autosaved draft rather than fresh.
        self.resumedDraft = False
        #: How many of the classes the prelabel filled on this open.
        self.prelabelClasses = 0
        #: How many classes were filled with a copy of the seed on this open (D26).
        self.seedPrefilled = 0
        #: The branch classes that have had their first selection in this read
        #: (D52): given their copy of the seed then, or found already drawn. Never
        #: filled again, so a class emptied on purpose stays empty. Kept in the
        #: draft's manifest as ``seedFirstSelected``.
        self.seedFirstSelected = set()
        #: The extended classes the last ``addExtendedClasses`` created, by name.
        self.lastAddedExtended = []
        #: The extended classes the last export wrote as empty channels because
        #: they were still an untouched copy of the seed (D51 d).
        self.seedCopiesBlanked = []
        #: ``[(branch, parent), ...]`` the last export wrote as empty channels
        #: because the branch was still an exact copy of its parent (#406).
        self.parentCopiesBlanked = []
        #: The annotator's "Extended classes" toggle (D44): new scenes get the 17
        #: extended classes, empty. Off by default; set from the per-login setting.
        self.extendedClasses = False
        #: The open case is flagged to be read in extended mode (D47 Q6): the
        #: extended classes are on for it, whatever the per-login toggle says.
        self.caseExtendedMode = False
        #: The open case is flagged for extended mode (D47 Q6), kept apart from
        #: ``caseExtendedMode`` because the toggle off clears that one (it only
        #: decides what is shown). A flagged case is always submitted as 21
        #: classes (D53, amended): see ``submitsExtended``.
        self.caseFlaggedExtended = False
        #: The read just opened (a draft, a reopened read, a reviewer's
        #: submission) has work in its extended classes (D53): they are shown for
        #: it, whatever the per-login toggle says, until it is turned off.
        self.extendedWorkOpened = False
        #: The toggle off hides the extended classes and remembers their eyes; on
        #: shows them as they were (D53). Nothing is ever removed by it.
        self.extendedView = extendedview.ExtendedView()
        #: The branch groups ticked complete on the open read (D47 Q3), a subset of
        #: ``labels.COMPLETE_GROUPS``. Saved in the class-stack header on submit.
        #: D54: never set from the panel; only carried from a draft or a read
        #: that already had them, so new reads have none.
        self.completeGroups = set()
        #: The reviewer's "Compare reads" scene (#335), or None: see
        #: ``loadComparison``. Read-only: nothing in it is ever uploaded.
        self.comparison = None
        #: The segmentation's state at the last draft save (#417): ``autosave``
        #: skips a save that would write the same draft again.
        self.draftState = draftstate.DraftState()
        #: D63: the seconds in a minute with an edit, effect use or view
        #: interaction, taken by each heartbeat (``segqueue14.activity``).
        self.activeMinutes = act.ActiveMinutes() if act is not None else None
        #: D63: which drafts still have to go to the server, and when they may.
        self.draftUploads = activitylog.DraftUploads()
        #: Whether the last ``autosave`` wrote a new draft (not "unchanged").
        self.autosaveWrote = False

    # ------------------------------------------------------------ session

    def connect(self, serverUrl, username, password):
        """Log in and fetch the project. Returns the Girder user document."""
        self.client = SegQueueClient(serverUrl, extensionVersion=__version__)
        user = self.client.login(username, password)
        self.project = self.client.project()
        self.cache.maxCases = max(1, int(self.project.max_concurrent))
        return user

    def connectWithApiKey(self, serverUrl, key):
        """Log in with a saved login's API key (D62) and fetch the project, as
        ``connect`` does. Returns the Girder user document."""
        client = SegQueueClient(serverUrl, extensionVersion=__version__)
        user = client.loginWithApiKey(key)
        self.client = client
        self.project = self.client.project()
        self.cache.maxCases = max(1, int(self.project.max_concurrent))
        return user

    def disconnect(self):
        """Log out and leave nothing on disk.

        Purging at logout, not just at submit, is what makes a shared teaching
        laptop safe: the next person to sit down cannot open the previous
        student's case out of the cache.
        """
        self.closeCase(purge=True)
        if self.client is not None:
            self.client.logout()
        self.cache.purgeAll()

    @property
    def loggedIn(self):
        return self.client is not None and self.client.loggedIn

    def isReviewer(self):
        """Whether the server lets this user see the review queue.

        Asked by trying, rather than by reading roles out of the user document:
        the server is the only authority on it, and a client-side guess that
        disagrees produces a menu item that always errors.
        """
        if not self.loggedIn:
            return False
        try:
            self.client.reviewQueue(limit=1)
            return True
        except SegQueueError:
            return False

    # --------------------------------------------------------------- cases

    def outstanding(self):
        """Assignments the server still expects work on, newest first."""
        if not self.loggedIn:
            return []
        return [a for a in self.client.myAssignments() if st.is_open(a.state)]

    def requestNext(self):
        """Ask for a case. Returns an ``AssignmentInfo`` or None if none is free."""
        return self.client.nextCase()

    def supportsRecall(self):
        """Whether the server has "My submissions" (protocol 20). An older server
        reports an older protocol at login, and the section stays hidden."""
        return bool(self.loggedIn and self.project is not None
                    and protocol.supports_recall(self.project.protocol_version))

    def supportsDefect(self):
        """Whether the server keeps defect cases out of the pool (protocol 21). An
        older server reports an older protocol at login, and the controls stay
        hidden: there, a case marked by hand would still be served."""
        return bool(self.loggedIn and self.project is not None
                    and protocol.supports_defect(self.project.protocol_version))

    def supportsActivity(self):
        """Whether the server records activity for reviewers (protocol 22, D63).
        An older server reports an older protocol at login: then nothing is
        recorded and the reviewer's "Logins and live sessions" stays hidden."""
        return bool(self.project is not None and act is not None
                    and protocol.supports_activity(self.project.protocol_version)
                    and self.loggedIn)

    def markActive(self):
        """An edit, an effect use or a view interaction just happened (D63). One
        integer comparison; called from observers, so it never raises."""
        if self.activeMinutes is not None:
            self.activeMinutes.mark()

    def sessionStartCall(self):
        """Recording this login (D63) as a call for a worker thread, or None."""
        if not self.supportsActivity():
            return None
        client = self._workerClient()
        # Activity before this login is not this session's.
        self.activeMinutes = act.ActiveMinutes()
        return client.startSession

    def caseOpenedCall(self, kind):
        """Recording the case just opened (D63) as a call for a worker, or None."""
        if self.assignment is None or not self.supportsActivity():
            return None
        client = self._workerClient()
        assignmentId = self.assignment.assignment_id
        return lambda: client.caseOpened(assignmentId, kind)

    def draftUploadCall(self, now=None):
        """``(assignmentId, call)`` uploading the latest draft (D63) on a worker
        thread, or None when there is nothing new or it is too soon. The draft is
        copied first, here on the UI thread, so the next autosave can never
        rewrite the file under the upload."""
        if self.assignment is None or not self.supportsActivity():
            return None
        assignmentId = self.assignment.assignment_id
        if not self.draftUploads.due(assignmentId, now=now):
            return None
        path = self.cache.workPath(assignmentId)
        folderId = getattr(self.project, "upload_folder_id", "") or ""
        if not folderId or not os.path.isfile(path):
            return None
        handle, copy = tempfile.mkstemp(suffix=".seg.nrrd", prefix="segqueue14-draft-")
        os.close(handle)
        try:
            shutil.copyfile(path, copy)
        except OSError:
            _removeQuietly(copy)
            return None
        self.draftUploads.started(assignmentId, now=now)
        client = self._workerClient()

        def upload():
            try:
                return client.saveDraft(assignmentId, copy, folderId,
                                        labelFormat="slicer-seg-nrrd")
            finally:
                _removeQuietly(copy)

        return assignmentId, upload

    def mySubmissions(self, offset=0):
        """``(rows, total)``: my submitted, not yet approved reads, newest first."""
        if not self.supportsRecall():
            return [], 0
        return self.client.mySubmissions(offset=offset)

    def recall(self, assignmentId):
        """Take one of my submitted reads back to revise; the assignment to open.
        Raises ``SegQueueError`` with the server's sentence when it is refused."""
        return self.client.recall(assignmentId)

    def openCase(self, assignment, progress=None):
        """Fetch, verify and load a case, then set the scene up to work on it.

        Resumes rather than re-downloads when the cached volume already matches
        the case checksum -- which is both the crash-recovery path and, for a
        rejected case coming back for rework, the difference between a click and
        another 400 MB.
        """
        self.closeCase(purge=False)
        self.cache.checkRoomFor(assignment.size_bytes)
        manifest = self.cache.open(assignment)
        self.assignment = assignment

        # Named from the server's own filename, because Slicer chooses its
        # reader from the extension. A gzipped NIfTI saved as `.nrrd` downloads
        # cleanly, verifies its checksum cleanly, and then fails to open with an
        # error that says nothing about the name.
        suffix = suffix_for(assignment.volume_name, default=".nrrd")
        volumePath = self.cache.volumePath(
            assignment.assignment_id, assignment.case_name, suffix)

        cached = manifest.get("volumePath")
        if cached and cached != volumePath and os.path.isfile(cached):
            # A copy left by an older build under the wrong name. The bytes are
            # right -- it is only the name Slicer objects to -- so rename rather
            # than make the annotator wait for the same 400 MB twice.
            try:
                os.replace(cached, volumePath)
            except OSError:
                pass

        if not self._cachedVolumeIsGood(volumePath, assignment):
            self.client.downloadCase(assignment.case_id, volumePath, progress=progress)
            # Verify before loading, not after. A truncated NRRD often loads
            # perfectly well and is simply missing its last slices, which is
            # exactly the kind of silent data loss requirement N3 forbids.
            verify_file(volumePath, assignment.checksum)

        # Last line of defence on the name. A server too old to send
        # `volumeName` leaves the suffix guessed, and a guessed suffix that
        # disagrees with the file's own magic number produces a load failure
        # whose message never mentions the filename. The checksum has already
        # proved the bytes; only the name can still be wrong.
        volumePath = self.correctSuffix(volumePath)
        self.cache.update(assignment.assignment_id, volumePath=volumePath)

        self.volumeNode = slicer.util.loadVolume(volumePath)
        self.volumeNode.SetName(assignment.case_name or "case")
        if getattr(assignment, "start_from_own", False):
            manifest = self._startFromOwn(assignment, manifest)
        self._applyCaseFlags(assignment, manifest)
        self._loadOrCreateSegmentation(manifest)
        self._loadHelpers(assignment)
        # D53: a draft or reopened read with work in its extended classes opens
        # with them on (the toggle shows them; whatever is missing is added empty,
        # and is new to _restoreFirstSelected).
        if self.showExtendedIfWorked():
            self.addExtendedClasses()
        # A fresh case starts from the model's prediction; a reopened draft is
        # the annotator's own correction and is left alone.
        self.prelabelClasses = 0
        self.seedPrefilled = 0
        self._restoreFirstSelected(manifest)
        if not self.resumedDraft and assignment.has_prelabel:
            self.prelabelClasses = self._loadPrelabel(assignment)
        elif not self.resumedDraft and assignment.has_seed:
            # D26: every class starts as the whole seed, for the annotator to cut
            # down to that class. The extended classes the toggle added stay
            # empty: a branch gets its copy of the seed when it is first
            # selected (D52, ``seedOnFirstSelection``); materials never do.
            self.seedPrefilled = self._prefillClassesFromSeed(assignment)
        slicer.util.setSliceViewerLayers(background=self.volumeNode, fit=True)
        self.applyViewPreset()
        if getattr(assignment, "start_from_own", False) and self.resumedDraft:
            # #424: their own read, back for revision, is trimmed work, not four
            # identical copies: hidden as D26's start, it looked empty.
            self.showWorkedClasses()
        elif assignment.has_seed and not assignment.has_prelabel:
            # Four identical copies on screen at once would hide each other; the
            # annotator shows one class at a time and trims it (D26).
            self.setClassesVisible(False)
        self._sessionStart = time.time()
        return manifest

    def _startFromOwn(self, assignment, manifest):
        """A case reopened for the annotator's own revision (#315): their submitted
        read becomes the draft, so it opens exactly as a resumed draft does --
        every class whole (D39), no prelabel or seed laid over it. A draft already
        on disk is work done since the reopen, and wins. A read that cannot be
        fetched stops the case from opening, rather than opening it from the seed:
        submitted from there, it would replace their work.
        """
        draft = manifest.get("workPath")
        if draft and os.path.isfile(draft):
            return manifest
        stem = os.path.join(self.cache.caseDir(assignment.assignment_id),
                            protocol.ASSET_OWN)
        path = self._cachedHelper(stem) or self.client.downloadAsset(
            assignment.case_id, protocol.ASSET_OWN, stem)
        if not path:
            raise SegQueueError(
                "This case was reopened so you can revise your own submission, but "
                "your submission could not be fetched. Nothing has changed; try "
                "again, and tell the project lead if it keeps happening.")
        self._openedFromOwn = True
        return self.cache.update(assignment.assignment_id, workPath=path) or dict(
            manifest, workPath=path)

    def _applyCaseFlags(self, assignment, manifest):
        """D47 for the case being opened: extended mode from the case's flag (Q6),
        and the branch-group ticks the draft or the reopened read had (Q3)."""
        self.caseExtendedMode = bool(getattr(assignment, "extended_mode", False))
        self.caseFlaggedExtended = self.caseExtendedMode
        self.completeGroups = set(self._savedCompleteGroups(manifest))
        # Into the manifest now: the next autosave replaces the read they came from.
        self.cache.update(assignment.assignment_id,
                          completeGroups=labels.clean_complete_groups(self.completeGroups))

    def _savedCompleteGroups(self, manifest):
        """The ticks to start from (D47 Q3): the draft's own, else those in the
        header of the read the draft came from (a reopened case's own read)."""
        if "completeGroups" in (manifest or {}):
            return labels.clean_complete_groups(manifest.get("completeGroups"))
        draft = (manifest or {}).get("workPath")
        if draft and os.path.isfile(draft):
            return labelfile.complete_groups(labelfile.read_header(draft)) or []
        return []

    # ------------------------------------------------------- helper masks

    def _loadHelpers(self, assignment):
        """Bring the case's heart mask and vessel seed into the scene, as helpers.

        Scaffolding only: ``exportSubmission`` reads the project's own segments,
        so a helper is structurally unable to reach the server. The live
        project's ImageCAS seed is never shipped (D8); a pooled new-dataset case
        may ship its own binary vessel seed (D23) -- an automatic outline of the
        whole tree, with no classes, for the annotator to divide into the project's classes
        (Segment Editor: Islands to pick a branch, Logical operators to add it to
        a class).
        """
        self.regionSegmentId = self._helperId(protocol.REGION_SEGMENT_NAME)
        if assignment.has_region and self.regionSegmentId is None:
            self.regionSegmentId = self._fetchHelper(
                assignment, protocol.ASSET_REGION,
                protocol.REGION_SEGMENT_NAME, REGION_COLOR, fill=REGION_FILL)
        self.seedSegmentId = self._helperId(protocol.SEED_SEGMENT_NAME)
        if assignment.has_seed and self.seedSegmentId is None:
            self.seedSegmentId = self._fetchHelper(
                assignment, protocol.ASSET_SEED,
                protocol.SEED_SEGMENT_NAME, SEED_COLOR, fill=SEED_FILL)

    # ------------------------------------------------------------ prelabel

    def _loadPrelabel(self, assignment):
        """Download the case's prediction and fill the project segments.

        Returns how many classes it filled. Never raises: a case whose prelabel
        cannot be fetched or read is still a case the annotator can draw from
        scratch -- a worse start, never a blocked one.
        """
        stem = os.path.join(self.cache.caseDir(assignment.assignment_id),
                            protocol.ASSET_PRELABEL)
        try:
            path = self._cachedHelper(stem)
            if path is None:
                path = self.client.downloadAsset(
                    assignment.case_id, protocol.ASSET_PRELABEL, stem)
            if path is None:
                return 0
            return self.importLabelsIntoProject(path)
        except Exception:
            return 0

    def importLabelsIntoProject(self, path, segmentationNode=None, icx14=False):
        """Load an integer label volume into the project's segments, by value.

        A voxel of value 3 goes into the segment whose label is 3 (LCx), and so
        on for each of the project's four classes (D25): the prelabel and the
        submission use the project's label values, so the value *is* the class.
        Values the project does not know are dropped rather than becoming
        segments nobody asked for.

        ``icx14`` says the volume is an ImageCAS-X reference, in its own 14
        values: it is first collapsed to the four exactly as the server scores
        it (``labels.icx14_to_four``, D25; #68). Only the reviewer's reference
        button sets it, because the reference asset always is ImageCAS-X;
        prelabels and submissions keep the strict by-value import.

        One class at a time, as a 0/1 mask imported into exactly one named
        segment. Slicer's import resamples into the segmentation's geometry when
        the grids differ, and with one value and one target segment there is no
        question of how values map to segments -- a prediction with no IM, say,
        cannot shift every later class into the wrong segment. Returns how many
        classes ended up with voxels.
        """
        import numpy as np

        segmentationNode = segmentationNode or self.segmentationNode
        if segmentationNode is None or self.project is None:
            return 0
        specs = sorted(self.project.segments, key=lambda spec: int(spec.label))

        labelNode = scratch = None
        filled = 0
        try:
            labelNode = slicer.util.loadLabelVolume(path)
            values = slicer.util.arrayFromVolume(labelNode).copy()
            if icx14:
                # arrayFromVolume is (k, j, i); the spacing is (i, j, k).
                values = labels.icx14_to_four(
                    values, tuple(reversed(labelNode.GetSpacing())))
            scratch = slicer.mrmlScene.AddNewNodeByClass(
                "vtkMRMLLabelMapVolumeNode", "SegQueue14PrelabelClass")
            logic = slicer.modules.segmentations.logic()
            for spec in specs:
                mask = (values == int(spec.label)).astype(np.uint8)
                segmentId = _segmentIdIn(segmentationNode, spec.name)
                if segmentId is None:
                    segmentId = segmentationNode.GetSegmentation().AddEmptySegment(
                        spec.name, spec.name, list(spec.color))
                if not mask.any():
                    continue
                slicer.util.updateVolumeFromArray(scratch, mask)
                scratch.CopyOrientation(labelNode)
                target = vtk.vtkStringArray()
                target.InsertNextValue(segmentId)
                logic.ImportLabelmapToSegmentationNode(scratch, segmentationNode, target)
                # No SetLabelValue here: the import leaves the voxels in a layer
                # under the value it chose, and changing the segment's value
                # afterwards makes them unreadable -- every class but the first
                # came back empty (Slicer 5.12, found with #68). Nothing needs it:
                # exportSubmission reads the classes by name, in project order.
                segment = segmentationNode.GetSegmentation().GetSegment(segmentId)
                if segment is not None:
                    segment.SetName(spec.name)
                    segment.SetColor(*spec.color)
                if _segmentHasContent(segmentationNode, spec.name):
                    filled += 1
        finally:
            for node in (labelNode, scratch):
                if node is not None:
                    slicer.mrmlScene.RemoveNode(node)
        return filled

    def _prefillClassesFromSeed(self, assignment):
        """Fill every project class with a copy of the case's vessel seed (D26).

        The annotator then cuts each class down to its own vessel, instead of
        building it up from nothing. Copied from the seed helper segment
        ``_loadHelpers`` just added, which is already on the CT's grid. Returns
        how many classes were filled; never raises -- a case whose seed cannot be
        copied still opens, with empty classes and the seed shown as a guide.
        """
        try:
            return self.copySegmentIntoEveryClass(self.seedSegmentId)
        except Exception:
            return 0

    def copySegmentIntoEveryClass(self, sourceSegmentId):
        """Put a full copy of one segment's voxels into every project segment."""
        if self.project is None:
            return 0
        return self.copySegmentIntoClasses(
            sourceSegmentId,
            sorted(self.project.segments, key=lambda spec: int(spec.label)))

    def copySegmentIntoClasses(self, sourceSegmentId, specs):
        """Put a full copy of one segment's voxels into each class of ``specs``.

        One in-place write per class (``copySegmentInto``, the
        ``SetBinaryLabelmapToSegment`` write D52 uses for a branch's copy), so
        each copy's labelmap layer covers the seed's own extent, not the CT's.
        0.25.5: these four copies used to be written through
        ``updateSegmentBinaryLabelmapFromArray`` against the CT, which put each in a
        layer the size of the whole CT -- about 315M voxels at open and 1.5 GB peak
        on a 512 x 512 x 300 CT -- for the same voxels. The copies stay overlapping
        segments in separate layers either way: trimming one leaves the others
        whole. (Importing one label volume into several target segments does not:
        only the first gets the voxels -- checked in Slicer 5.8.) Returns how many
        classes have voxels.
        """
        if (not sourceSegmentId or self.segmentationNode is None
                or self.volumeNode is None or self.project is None):
            return 0
        filled = 0
        # An in-place write keeps the other segments' closed surfaces; the guard
        # stays so a Slicer that drops them still has them rebuilt (0.25.2).
        with surfaces.keeping_closed_surface(self.segmentationNode):
            for spec in specs:
                segmentId = self.segmentIdFor(spec.name)
                if segmentId is None:
                    segmentId = self.segmentationNode.GetSegmentation().AddEmptySegment(
                        spec.name, spec.name, list(spec.color))
                if self.copySegmentInto(sourceSegmentId, segmentId):
                    filled += 1
        return filled

    # ----------------------------------------------------- extended classes

    def extraSpecs(self):
        """The 17 extended classes (D44) as ``SegmentSpec``s, in label order."""
        return labels.extra_segment_specs()

    def hasExtendedSegments(self, segmentationNode=None):
        """Whether the scene has any extended class (D44), drawn in or not."""
        node = segmentationNode or self.segmentationNode
        if node is None:
            return False
        return any(_segmentIdIn(node, name) for name in labels.EXTRA_NAMES)

    def classSpecs(self):
        """Every class the open read has, in label order: the project's four,
        plus all 17 extended ones when the toggle is on or any is in the scene.

        This is what is hidden, checked for overlap and named. The export starts
        from it and keeps the 17 only when one holds work (D53,
        ``exportSubmission``): an extended read always carries all 21 channels
        (``labels.ALL_NAMES``), never a subset of the painted ones.
        """
        if self.project is None:
            return []
        specs = sorted(self.project.segments, key=lambda spec: int(spec.label))
        if self.extendedOn() or self.hasExtendedSegments():
            have = {spec.name for spec in specs}
            specs += [spec for spec in self.extraSpecs() if spec.name not in have]
        return specs

    def extendedOn(self):
        """Whether the extended classes are on for the open read: the annotator's
        toggle, a case flagged for extended mode (D47 Q6), or a read that opened
        with work in them (D53)."""
        return bool(self.extendedClasses or self.caseExtendedMode
                    or self.extendedWorkOpened)

    def extendedWork(self, seed=None):
        """The extended classes that hold an annotator's work, in label order (D53).

        Work is any voxel in an extended class, except a class that is still an
        untouched copy of the seed (D51 d), or a branch still an exact copy of
        its parent (#406): empty classes and untouched copies are not work. This
        alone decides whether a read is submitted with four classes or 21 --
        never the toggle, which only shows or hides them.
        """
        node = self.segmentationNode
        if node is None:
            return []
        if seed is None:
            seed = self.seedMask()
        # #406: a branch still an exact copy of its parent is treated as an
        # untouched seed copy is: not work.
        return [name for name in labels.EXTRA_NAMES
                if _segmentHasContent(node, name)
                and not (seed is not None and self.isUntouchedSeedCopy(name, seed))
                and not self.parentCopyOf(name)]

    def submitsExtended(self, work):
        """Whether the read is submitted with all 21 classes (D53, amended so
        D47 stands): when an extended class holds work (``work``), when a branch
        group is ticked complete (D47 Q3: a ticked group with no branches is
        information), or when the case is flagged for extended mode (D47 Q6),
        whatever was drawn. Otherwise the four, exactly as before. Never the
        toggle."""
        return bool(work or labels.clean_complete_groups(self.completeGroups)
                    or self.caseFlaggedExtended)

    def showExtendedIfWorked(self):
        """At open (D53): a read with work in its extended classes has them on for
        it, so nobody opens their own work hidden. Not saved to the login's toggle.
        Returns whether it turned them on."""
        if self.extendedOn() or not self.hasExtendedSegments():
            return False
        if not (self.extendedWork() or labels.clean_complete_groups(self.completeGroups)):
            return False
        self.extendedWorkOpened = True
        return True

    def extendedSegmentIds(self):
        """Segment ids of the extended classes in the open segmentation."""
        node = self.segmentationNode
        if node is None:
            return []
        return [s for s in (_segmentIdIn(node, n) for n in labels.EXTRA_NAMES) if s]

    def setExtendedShown(self, shown):
        """Show or hide the extended classes, and nothing else (D53).

        Hiding remembers each class's eye; showing gives it back, so the classes
        come back exactly as they were. No segment is added, removed, emptied,
        refilled or re-seeded here. Returns how many segments changed.
        """
        node = self.segmentationNode
        display = node.GetDisplayNode() if node is not None else None
        if shown:
            return self.extendedView.show(display, self.extendedSegmentIds())
        return self.extendedView.hide(display, self.extendedSegmentIds())

    def setCompleteGroups(self, groups):
        """Replace the ticks (a read opened for review or revision). Not saved.

        D54: the panel no longer shows or sets ticks. Those a read or a draft
        already has are kept here, out of sight, so a revision or a resubmitted
        draft carries them through unchanged."""
        self.completeGroups = set(labels.clean_complete_groups(groups or ()))

    def completeGroupsForExport(self, names=None):
        """What goes in the class-stack header (D47 Q3): the ticked groups for a
        read with the extended classes ([] when none is ticked), ``None`` for a
        four-class read, which has no branch classes to be complete about.
        ``names`` are the classes being written (default: ``classSpecs``)."""
        if names is None:
            names = [spec.name for spec in self.classSpecs()]
        if not labels.is_extended(names):
            return None
        return labels.clean_complete_groups(self.completeGroups)

    def addExtendedClasses(self, segmentationNode=None):
        """Add whichever of the 17 extended classes are missing (D44).

        Each new segment gets its pinned label value (``labels.ALL_LABEL_VALUES``)
        and colour once, on creation; an existing one is never re-pinned (#270).
        They are added empty, always (D52): no seed voxels are written here, so
        turning the toggle on is quick. On the annotator's own seeded case a
        branch gets its copy of the seed when it is first selected
        (``seedOnFirstSelection``); the materials stay empty. Returns how many
        were added; ``lastAddedExtended`` names them.
        """
        self.lastAddedExtended = []
        node = segmentationNode or self.segmentationNode
        if node is None:
            return 0
        segmentation = node.GetSegmentation()
        added = 0
        for spec in self.extraSpecs():
            if _segmentIdIn(node, spec.name):
                continue
            segmentId = segmentation.AddEmptySegment(spec.name, spec.name, list(spec.color))
            segment = segmentation.GetSegment(segmentId)
            try:
                segment.SetLabelValue(int(spec.label))
            except AttributeError:  # pragma: no cover - old Slicer
                pass
            self.lastAddedExtended.append(spec.name)
            added += 1
        self.orderSegments(node)
        return added

    def seedOnFirstSelection(self, segmentId):
        """Give a branch class its copy of the seed on its first selection (D52).

        D51 starts each branch class as a copy of the seed, as D26 does for the
        four; D52 makes the copy when the class is first selected for editing,
        one class at a time, instead of 14 at once when the toggle is turned on
        (which lagged: 14 full copies, each in a labelmap layer of its own, and
        every 3D surface rebuilt).

        Only a branch (``labels.MATERIALS`` -- stent and plaque -- always start
        empty), only on the annotator's own case (a reviewer's never, D51 b),
        only with the seed in the scene, and only the *first* time in this read:
        the class is then recorded in ``seedFirstSelected``, filled or not, so a
        class that already has voxels is left as drawn, and one emptied on
        purpose afterwards is never refilled. The record is kept in the draft.
        Returns whether the class was filled; never raises -- a class left
        empty is a worse start, not a blocked one.
        """
        if (self.assignment is None or self.segmentationNode is None
                or not segmentId):
            return False
        segment = self.segmentationNode.GetSegmentation().GetSegment(segmentId)
        name = segment.GetName() if segment is not None else None
        if name not in labels.PARENT or name in self.seedFirstSelected:
            return False
        self.seedFirstSelected.add(name)
        self._saveFirstSelected()
        if _segmentHasContent(self.segmentationNode, name):
            return False
        seedId = self._seedIdInScene()
        if not seedId:
            return False
        try:
            return self.copySegmentInto(seedId, segmentId)
        except Exception:
            return False

    def copySegmentInto(self, sourceSegmentId, segmentId):
        """Copy one segment's voxels into one other segment, in place (D52).

        Through ``SetBinaryLabelmapToSegment``, the segment-level write the
        Segment Editor's effects use, from the source's own labelmap: no array
        round trip over the CT, the other segments untouched, and only this
        segment's 3D surface built, and only if the segmentation shows surfaces
        (``copySegmentIntoClasses`` re-imports through ``slicer.util``, which
        drops every segment's surface; in Slicer 5.8.1 and 5.12.4 alike).
        Returns whether the segment has voxels afterwards.
        """
        node = self.segmentationNode
        if node is None or not sourceSegmentId or not segmentId:
            return False
        module = slicer.vtkSlicerSegmentationsModuleLogic
        source = _segmentLabelmap(node, sourceSegmentId)
        if source is None:
            return False
        with _segmentOrderKept(node):
            module.SetBinaryLabelmapToSegment(source, node, segmentId, module.MODE_REPLACE)
        name = node.GetSegmentation().GetSegment(segmentId).GetName()
        return _segmentHasContent(node, name)

    def _saveFirstSelected(self):
        if self.assignment is not None:
            self.cache.update(self.assignment.assignment_id,
                              seedFirstSelected=sorted(self.seedFirstSelected))

    def _restoreFirstSelected(self, manifest):
        """``seedFirstSelected`` for the read being opened (D52).

        A fresh case starts with none. A draft has its own. A draft saved before
        0.25.4 -- or a submitted read reopened for revision -- has no record: every
        extended class already in it counts as selected, so what the annotator
        left empty there is not refilled.
        """
        saved = (manifest or {}).get("seedFirstSelected")
        if saved is not None:
            self.seedFirstSelected = {n for n in saved if n in labels.PARENT}
        elif self.resumedDraft and self.segmentationNode is not None:
            # Not those the toggle added to it just now, at open: they are new.
            new = set(self.lastAddedExtended)
            self.seedFirstSelected = {
                n for n in labels.PARENT
                if n not in new and _segmentIdIn(self.segmentationNode, n)}
        else:
            self.seedFirstSelected = set()
        self._saveFirstSelected()

    def _seedIdInScene(self):
        """The vessel seed's segment id, if it is in the open segmentation."""
        if not self.seedSegmentId or self.segmentationNode is None:
            return None
        if self.segmentationNode.GetSegmentation().GetSegment(self.seedSegmentId) is None:
            return None
        return self.seedSegmentId

    def seedMask(self):
        """The seed as a 0/1 array on the CT grid, or None (no seed, or empty)."""
        seedId = self._seedIdInScene()
        if not seedId or self.volumeNode is None:
            return None
        shape = slicer.util.arrayFromVolume(self.volumeNode).shape
        mask = self._segmentMask(seedId, shape, "the vessel seed")
        return mask if mask.any() else None

    def isUntouchedSeedCopy(self, name, seed=None, mask=None):
        """Whether class ``name`` is still exactly the seed, voxel for voxel (D51).

        The one test behind D51 d (it is submitted as an empty channel) and D53
        (it is not work, so it alone never makes a read extended). Exact, on the CT grid
        (``inversecut.is_untouched_copy``); ``seed`` and ``mask`` are passed in
        when the caller already has them. Without ``mask``, a class whose stored
        voxel count differs from the seed's is answered without reading it whole.
        """
        import numpy as np

        if seed is None:
            seed = self.seedMask()
        if seed is None:
            return False
        if mask is None:
            segmentId = self.segmentIdFor(name)
            if not segmentId:
                return False
            try:
                stored = slicer.util.arrayFromSegmentBinaryLabelmap(
                    self.segmentationNode, segmentId)
            except Exception:
                stored = None
            if stored is not None and int(np.count_nonzero(stored)) != int(
                    np.count_nonzero(seed)):
                return False
            mask = self._classMask(name, seed.shape)
        return inversecut.is_untouched_copy(mask, seed)

    # ------------------------------------------------ copy from parent (#406)

    def _storedVoxels(self, name):
        """How many voxels class ``name`` has, read from its own cropped labelmap
        (cheap); 0 when it is missing or empty, None when it cannot be read so."""
        import numpy as np

        segmentId = self.segmentIdFor(name)
        if not segmentId or self.segmentationNode is None:
            return 0
        try:
            stored = slicer.util.arrayFromSegmentBinaryLabelmap(
                self.segmentationNode, segmentId)
        except Exception:
            return None
        return 0 if stored is None else int(np.count_nonzero(stored))

    def parentCopyOf(self, name, mask=None, masks=None):
        """The parent branch ``name`` is still an exact copy of (#406), or None.

        Voxel for voxel on the CT grid (``copyparent.is_copy``), against each
        parent it can be copied from (``copyparent.parents_for``: RCA or LCx for
        SN, PDA and PLB). ``mask`` (the branch) and ``masks`` (``{name: mask}``)
        are passed in when the caller already has them; otherwise a branch whose
        stored voxel count differs from a parent's is answered without reading
        either whole. Never for the four or the materials.
        """
        parents = copyparent.parents_for(name)
        if not parents or self.segmentationNode is None or self.volumeNode is None:
            return None
        masks = masks or {}
        count = None if mask is not None else self._storedVoxels(name)
        if count == 0:
            return None
        shape = None
        for parent in parents:
            if parent not in masks and count is not None:
                theirs = self._storedVoxels(parent)
                if theirs is not None and theirs != count:
                    continue
            if shape is None:
                shape = (mask.shape if mask is not None
                         else slicer.util.arrayFromVolume(self.volumeNode).shape)
            if mask is None:
                mask = self._classMask(name, shape)
            theirs = masks.get(parent)
            if theirs is None:
                theirs = self._classMask(parent, shape)
            if copyparent.is_copy(mask, theirs):
                return parent
        return None

    def parentCopies(self):
        """``[(branch, parent), ...]``: the branches still an exact copy of their
        parent, in label order (#406). What the submit confirmation warns about;
        an untouched seed copy is not listed (D51 d says it already)."""
        node = self.segmentationNode
        if node is None:
            return []
        seed = None
        out = []
        for name in labels.EXTRA_NAMES:
            if name not in labels.PARENT or not _segmentHasContent(node, name):
                continue
            parent = self.parentCopyOf(name)
            if not parent:
                continue
            if seed is None:
                seed = self.seedMask()
            if seed is not None and self.isUntouchedSeedCopy(name, seed):
                continue
            out.append((name, parent))
        return out

    def branchState(self, branch, parent):
        """What a press of *Copy from <parent>* finds in ``branch`` (#406):
        ``copyparent.EMPTY``, ``SEED_COPY`` (D51 d), ``SAME`` (already exactly
        ``parent``) or ``EDITED`` -- the one state that asks first."""
        node = self.segmentationNode
        if node is None or not _segmentHasContent(node, branch):
            return copyparent.EMPTY
        if self.isUntouchedSeedCopy(branch):
            return copyparent.SEED_COPY
        if self.volumeNode is not None:
            shape = slicer.util.arrayFromVolume(self.volumeNode).shape
            if copyparent.is_copy(self._classMask(branch, shape),
                                  self._classMask(parent, shape)):
                return copyparent.SAME
        return copyparent.EDITED

    def copyParentInto(self, branch, parent, mode=copyparent.REPLACE):
        """*Copy from <parent>* (#406): ``branch`` becomes ``parent``'s current
        voxels (``copyparent.REPLACE``) or gains them (``ADD``, a union that keeps
        the annotator's edits).

        In place, through ``SetBinaryLabelmapToSegment`` from the parent's own
        labelmap, as ``copySegmentInto`` writes a seed copy (D52): the parent and
        every other class are left as they are, overlaps included, and the other
        segments keep their 3D surfaces. Only a branch, only from one of its own
        parents (``copyparent.parents_for``). The undo step is the caller's
        (the panel saves the editor's state first). The branch is shown, in 3D
        too with no Show in 3D press (#411, ``surfaces.show_in_3d``), so it can
        be trimmed with Inverse cut. Changes no seeding record (D51/D52).
        Returns whether the branch has voxels afterwards.
        """
        node = self.segmentationNode
        if node is None or parent not in copyparent.parents_for(branch):
            return False
        sourceId, targetId = self.segmentIdFor(parent), self.segmentIdFor(branch)
        if not sourceId or not targetId:
            return False
        module = slicer.vtkSlicerSegmentationsModuleLogic
        merge = module.MODE_MERGE_MAX if mode == copyparent.ADD else module.MODE_REPLACE
        # The parent alone, as 0/1 (#414): not its labelmap layer, which after a
        # draft save holds other classes too.
        source = _segmentLabelmap(node, sourceId)
        if source is None:
            return False
        with surfaces.keeping_closed_surface(node), _segmentOrderKept(node):
            module.SetBinaryLabelmapToSegment(source, node, targetId, merge)
        # Straight into the 3D view (#411): surfaces built if there were none,
        # visible, and the parent's 3D opacity (a class added after the case
        # opened has 0, and Show in 3D was the only way to see it).
        surfaces.show_in_3d(node, targetId, like=sourceId,
                            default_opacity=PRELABEL_3D_OPACITY)
        return _segmentHasContent(node, branch)

    def orderSegments(self, segmentationNode=None):
        """Put the classes in panel order: each vessel followed by its branches,
        then the materials (``labels.DISPLAY_ORDER``), then the helpers.

        Order only: ids, names, values and voxels are untouched. A Slicer without
        ``SetSegmentIndex`` keeps the order the segments were added in.
        """
        node = segmentationNode or self.segmentationNode
        if node is None:
            return False
        segmentation = node.GetSegmentation()
        position = 0
        for name in labels.DISPLAY_ORDER:
            segmentId = _segmentIdIn(node, name)
            if not segmentId:
                continue
            try:
                segmentation.SetSegmentIndex(segmentId, position)
            except AttributeError:  # pragma: no cover - old Slicer
                return False
            position += 1
        return True

    def setGroupVisible(self, group, visible):
        """Show or hide every class of one group (``labels.GROUPS``). Returns how many."""
        if self.segmentationNode is None:
            return 0
        display = self.segmentationNode.GetDisplayNode()
        if display is None:
            return 0
        changed = 0
        for name in labels.ALL_NAMES:
            if labels.GROUP_OF.get(name) != group:
                continue
            segmentId = self.segmentIdFor(name)
            if segmentId:
                display.SetSegmentVisibility(segmentId, bool(visible))
                changed += 1
        return changed

    def setClassesVisible(self, visible):
        """Show or hide the project's class segments, leaving the helpers alone.

        Returns how many segments changed. The per-segment eye in the Segment
        Editor turns each one back on.
        """
        if self.segmentationNode is None or self.project is None:
            return 0
        display = self.segmentationNode.GetDisplayNode()
        if display is None:
            return 0
        changed = 0
        for spec in self.classSpecs():
            segmentId = self.segmentIdFor(spec.name)
            if segmentId:
                display.SetSegmentVisibility(segmentId, bool(visible))
                changed += 1
        return changed

    def showWorkedClasses(self):
        """Show every class holding work; hide the rest (#424). Returns how many shown.

        For a read reopened for the annotator's own revision: a class with voxels
        that is not an untouched copy of the seed is shown. Empty classes and
        untouched seed copies stay hidden, as D26 starts them, so identical copies
        still never cover each other. The helpers are left alone.
        """
        if self.segmentationNode is None or self.project is None:
            return 0
        display = self.segmentationNode.GetDisplayNode()
        if display is None:
            return 0
        seed = self.seedMask()
        shown = 0
        for spec in self.classSpecs():
            segmentId = self.segmentIdFor(spec.name)
            if not segmentId:
                continue
            visible = (_segmentHasContent(self.segmentationNode, spec.name)
                       and not self.isUntouchedSeedCopy(spec.name, seed=seed))
            display.SetSegmentVisibility(segmentId, visible)
            shown += int(visible)
        return shown

    def classOverlaps(self):
        """``[(name, name, voxels), ...]``: every pair of classes sharing voxels.

        On the source grid, one class at a time: each voxel carries a bit per class
        it is in, so memory stays at one mask plus one bit volume however large
        the CT is. A seed-prefilled class that has not been cut down yet overlaps
        every other one (D26). Informational only: since #270 nothing refuses a
        submission for overlapping classes.
        """
        import numpy as np

        if self.segmentationNode is None or self.volumeNode is None or self.project is None:
            return []
        specs = self.classSpecs()
        dtype = np.uint8 if len(specs) <= 8 else np.uint32
        bits = None
        seen = []          # (bit index, name) of classes already folded in
        pairs = []
        for index, spec in enumerate(specs):
            segmentId = self.segmentIdFor(spec.name)
            if not segmentId:
                continue
            try:
                mask = slicer.util.arrayFromSegmentBinaryLabelmap(
                    self.segmentationNode, segmentId, self.volumeNode)
            except Exception:
                continue
            if mask is None or not mask.size:
                continue
            mask = mask > 0
            if bits is None:
                bits = np.zeros(mask.shape, dtype)
            if mask.shape != bits.shape:
                continue
            here = bits[mask]
            for other, name in seen:
                shared = int(((here >> other) & 1).sum())
                if shared:
                    pairs.append((name, spec.name, shared))
            bits[mask] |= dtype(1 << index)
            seen.append((index, spec.name))
        return pairs

    def _helperId(self, name):
        """Segment id for a helper already in the scene -- e.g. from a draft."""
        return self.segmentIdFor(name)

    def _fetchHelper(self, assignment, kind, name, color, fill):
        stem = os.path.join(self.cache.caseDir(assignment.assignment_id), kind)
        try:
            path = self._cachedHelper(stem)
            if path is None:
                # downloadAsset appends the server's own extension and hands
                # back the path it actually wrote.
                path = self.client.downloadAsset(assignment.case_id, kind, stem)
                if path is None:
                    return None
            return self._importHelper(path, name, color, fill)
        except Exception:
            # A missing or unreadable helper is a degraded experience, never a
            # blocked case: the annotator can still segment, just without the
            # head start. Failing the whole case load over scaffolding would be
            # the wrong trade every time.
            return None

    def _cachedHelper(self, stem):
        """An already-downloaded helper, whatever extension it arrived with.

        A ``.part`` file is a download that never finished (Slicer closed
        mid-transfer), so it is never a hit (#64).
        """
        directory, prefix = os.path.dirname(stem), os.path.basename(stem)
        try:
            names = os.listdir(directory)
        except OSError:
            return None
        for filename in sorted(names):
            if filename.startswith(prefix + ".") and not filename.endswith(".part"):
                return os.path.join(directory, filename)
        return None

    def _importHelper(self, path, name, color, fill):
        """Load a binary mask and add it to the working segmentation, named."""
        segmentation = self.segmentationNode.GetSegmentation()
        before = {segmentation.GetNthSegmentID(i)
                  for i in range(segmentation.GetNumberOfSegments())}

        labelNode = None
        try:
            labelNode = slicer.util.loadLabelVolume(path)
            slicer.modules.segmentations.logic().ImportLabelmapToSegmentationNode(
                labelNode, self.segmentationNode)
        finally:
            if labelNode is not None:
                slicer.mrmlScene.RemoveNode(labelNode)

        after = [segmentation.GetNthSegmentID(i)
                 for i in range(segmentation.GetNumberOfSegments())]
        added = [s for s in after if s not in before]
        if not added:
            return None

        # A mask carrying more than one label value would arrive as several
        # segments. Keep the first and discard the rest rather than leaving
        # debris named Label_2 in the annotator's segment list.
        for extra in added[1:]:
            segmentation.RemoveSegment(extra)

        segmentId = added[0]
        segment = segmentation.GetSegment(segmentId)
        segment.SetName(name)
        segment.SetColor(*color)

        display = self.segmentationNode.GetDisplayNode()
        if display is not None:
            display.SetSegmentOpacity2DFill(segmentId, fill)
            display.SetSegmentOpacity2DOutline(segmentId, 0.6)
            display.SetSegmentOpacity3D(segmentId, 0.0)
        return segmentId

    def helperIds(self):
        return [s for s in (self.regionSegmentId, self.seedSegmentId) if s]

    def showPrelabelIn3d(self, on=True):
        """Show the classes in the 3D view and keep the heart helper out of it.

        Which branch is which is a question about the *shape* of the tree, and the
        3D view is where a wrong name is obvious at a glance. Returns how many
        segments are showing.
        """
        if self.segmentationNode is None:
            return 0
        display = self.segmentationNode.GetDisplayNode()
        if display is None:
            return 0
        if on:
            self.segmentationNode.CreateClosedSurfaceRepresentation()
        shown = 0
        helpers = set(self.helperIds())
        segmentation = self.segmentationNode.GetSegmentation()
        for i in range(segmentation.GetNumberOfSegments()):
            segmentId = segmentation.GetNthSegmentID(i)
            if segmentId == self.seedSegmentId:
                # The seed's shape is the whole point of it: faint, but in 3D.
                display.SetSegmentOpacity3D(segmentId, SEED_3D_OPACITY if on else 0.0)
                continue
            visible = bool(on) and segmentId not in helpers
            display.SetSegmentOpacity3D(segmentId, PRELABEL_3D_OPACITY if visible else 0.0)
            shown += int(visible)
        return shown

    # ------------------------------------------------------------- viewing

    def applyViewPreset(self):
        """Window/level for CTA, and centre the views on the heart.

        Slicer's automatic window/level on a whole-chest CT lands somewhere that
        makes a 3 mm opacified vessel look much like myocardium. Every annotator
        would otherwise dial the same numbers in on every case, and some would
        not bother.
        """
        if self.volumeNode is None:
            return
        display = self.volumeNode.GetDisplayNode()
        if display is not None:
            display.SetAutoWindowLevel(False)
            display.SetWindowLevel(CTA_WINDOW, CTA_LEVEL)
        self.jumpToHeart()


    def jumpToHeart(self):
        """Centre the slice views on the heart mask, when the case has one."""
        if self.segmentationNode is None or not self.regionSegmentId:
            return False
        try:
            centre = self.segmentationNode.GetSegmentCenterRAS(self.regionSegmentId)
        except Exception:
            return False
        if centre is None:
            return False
        slicer.modules.markups.logic().JumpSlicesToLocation(
            centre[0], centre[1], centre[2], True)
        return True

    def applyProjectNames(self):
        """Put the project's names and colours back onto a loaded submission.

        A submission from 0.17.0 on (D39) is a class stack whose header names
        every class, so Slicer loads it as LM, LAD, LCx and RCA already -- four
        overlapping segments, one per layer, all with value 1. Those are matched
        by name and only given the project's colours.

        An older submission is stored as a *labelmap*: integers on the source grid, with
        no names and no colours, because that is the one form whose geometry
        matches the CT voxel for voxel and that ``segtrain convert`` can read
        without re-registering anything. The cost is that loading one back gives
        ``Segment_1``, ``Segment_2`` and whatever colours Slicer picked, which
        tells a reviewer nothing about which artery they are looking at.

        The label values do survive, and they are the protocol's -- that is what
        ``_applyTemplate`` pins them to -- so they are enough to put the names
        back. Done on the way in rather than by changing what is stored: the
        stored form is correct, and every submission ever made can be read this
        way, including the ones already on the server.

        It also makes the reviewer's own edits exportable. ``exportSubmission``
        looks segments up *by name*, so without this a revision saved from a
        submission would find nothing to export and silently write an empty file.

        Returns how many segments were matched.
        """
        if self.segmentationNode is None or self.project is None:
            return 0
        byLabel = {int(spec.label): spec for spec in self.project.segments}
        # By name: the four and the 17 extended classes (D44). An old labelmap
        # submission only ever holds the four, so by value stays the four.
        byName = {spec.name: spec for spec in list(self.project.segments) + self.extraSpecs()}
        segmentation = self.segmentationNode.GetSegmentation()
        display = self.segmentationNode.GetDisplayNode()

        def recolour(segmentId, segment, spec):
            segment.SetName(spec.name)
            segment.SetColor(*spec.color)
            if display is not None:
                # The display node caches the colour it was given when the
                # segment was created, so setting it on the segment alone leaves
                # the slice views showing the old one.
                try:
                    display.SetSegmentOverrideColor(segmentId, *spec.color)
                except AttributeError:  # pragma: no cover - old Slicer
                    pass

        ids = [segmentation.GetNthSegmentID(i)
               for i in range(segmentation.GetNumberOfSegments())]
        named = [i for i in ids if segmentation.GetSegment(i).GetName() in byName]
        if named:
            # A class stack (D39): named by its header; never renamed by value,
            # which would give all four (value 1 each) one name.
            for segmentId in named:
                segment = segmentation.GetSegment(segmentId)
                recolour(segmentId, segment, byName[segment.GetName()])
            self.orderSegments()
            return len(named)

        # Only when the label values actually tell the segments apart. A label
        # value is unique within a *layer*, not within a segmentation: a working
        # scene can hold four segments that all carry 1 in four separate layers,
        # and renaming by value there would give every one of them the same name
        # and wipe the template. A submission loaded from a labelmap is the case
        # this is for, and there the values are distinct by construction.
        values = [_labelValueOf(segmentation.GetSegment(segmentation.GetNthSegmentID(i)),
                                segmentation.GetNthSegmentID(i))
                  for i in range(segmentation.GetNumberOfSegments())]
        known = [v for v in values if v in byLabel]
        if len(known) != len(set(known)):
            return 0

        matched = 0
        for i in range(segmentation.GetNumberOfSegments()):
            segmentId = segmentation.GetNthSegmentID(i)
            segment = segmentation.GetSegment(segmentId)
            spec = byLabel.get(_labelValueOf(segment, segmentId))
            if spec is None:
                continue
            recolour(segmentId, segment, spec)
            matched += 1
        return matched

    def showSubmissionIn3d(self):
        """Put every segment of the open segmentation into the 3D view.

        The opposite of what a case open does. An annotator starts with four
        identical copies of one mask, so they are hidden and only the mask shows:
        stacked on the same voxels they are not a picture of anything. A reviewer
        is looking at the finished division, where every segment is a different
        vessel and the arrangement between them is the thing being judged -- so
        all of them show, and the surface is built rather than waited for.

        Returns how many segments were made visible.
        """
        if self.segmentationNode is None:
            return 0
        self.segmentationNode.CreateClosedSurfaceRepresentation()
        display = self.segmentationNode.GetDisplayNode()
        if display is None:
            return 0

        display.SetVisibility(True)
        for setter in ("SetVisibility3D", "SetVisibility2DFill",
                       "SetVisibility2DOutline"):
            try:
                getattr(display, setter)(True)
            except AttributeError:  # pragma: no cover - old Slicer naming
                pass

        segmentation = self.segmentationNode.GetSegmentation()
        shown = 0
        for i in range(segmentation.GetNumberOfSegments()):
            segmentId = segmentation.GetNthSegmentID(i)
            display.SetSegmentVisibility(segmentId, True)
            try:
                display.SetSegmentOpacity3D(segmentId, 1.0)
            except AttributeError:  # pragma: no cover - old Slicer
                pass
            shown += 1
        return shown

    def centre3d(self):
        """Frame the 3D view on what is in it. Returns whether a view moved.

        The 3D camera belongs to Slicer, not to the case: it keeps the focal
        point and the zoom it was left with, which after the case before this one
        is a point in space this patient does not occupy. The surface builds
        correctly and is simply not on screen -- so the annotator learns to reach
        for the view controller's centre button on every case, and the one who
        does not know that button exists concludes the 3D view is broken.

        The render is forced first because the camera is fitted to the bounds of
        the actors actually in the renderer, and a segment's surface actor does
        not exist until something has drawn it. Then the focal point, as the
        centre button does, and then the distance -- a tree correctly centred and
        two metres away is still not in view.
        """
        layoutManager = slicer.app.layoutManager()
        if layoutManager is None:  # pragma: no cover - no main window
            return False
        try:
            count = layoutManager.threeDViewCount
        except AttributeError:  # pragma: no cover - old Slicer naming
            return False

        moved = False
        for index in range(count):
            widget = layoutManager.threeDWidget(index)
            view = widget.threeDView() if widget is not None else None
            if view is None:
                continue
            try:
                view.forceRender()
                view.resetFocalPoint()
                view.resetCamera()
            except AttributeError:  # pragma: no cover - old Slicer naming
                # Never fail a case open over a camera. A build that spells these
                # differently costs the annotator one click on the centre button;
                # raising here would cost them the case.
                continue
            moved = True
        return moved

    def segmentIdFor(self, name):
        """The id of the open case's segment called ``name``, or None."""
        if self.segmentationNode is None:
            return None
        return _segmentIdIn(self.segmentationNode, name)

    def correctSuffix(self, path):
        """Rename a volume to match what its bytes actually are.

        Returns the path to use. A no-op in the normal case, where the server
        told us the name; it earns its keep against a server too old to send
        one, where the alternative is Slicer refusing to open a file that
        downloaded and verified perfectly.
        """
        actual = sniff_suffix(path)
        if not actual or path.lower().endswith(actual):
            return path

        current = suffix_for(path, default="")
        corrected = (path[: -len(current)] if current else path) + actual
        try:
            os.replace(path, corrected)
        except OSError:
            return path
        return corrected

    def _cachedVolumeIsGood(self, path, assignment):
        if not path or not os.path.isfile(path):
            return False
        if assignment.size_bytes and os.path.getsize(path) != assignment.size_bytes:
            return False
        if not assignment.checksum:
            return True
        return sha256_file(path) == assignment.checksum

    def _loadOrCreateSegmentation(self, manifest):
        """Reopen the autosaved draft, or lay out a fresh set of template segments.

        Sets ``resumedDraft``, which is what stops the prelabel overwriting an
        annotator's own corrections when they come back to a case tomorrow.
        """
        self.resumedDraft = False
        openedFromOwn = getattr(self, "_openedFromOwn", False)
        self._openedFromOwn = False
        draft = manifest.get("workPath")
        if draft and os.path.isfile(draft):
            try:
                self.segmentationNode = slicer.util.loadSegmentation(draft)
                self.resumedDraft = self.segmentationNode is not None
                if self.resumedDraft and openedFromOwn:
                    # Their submitted read (#315): named and coloured as the
                    # project's, an old labelmap read included, before the
                    # template adds whatever classes it lacks.
                    self.applyProjectNames()
            except Exception:
                # A corrupt autosave must not lock the annotator out of the case.
                # Losing the draft is bad; losing the case is worse.
                slicer.util.errorDisplay(
                    "The autosaved draft for this case could not be reopened, so "
                    "it has been discarded and the case reset to empty segments.\n\n"
                    + traceback.format_exc())
                self.segmentationNode = None
                self.resumedDraft = False
        if self.segmentationNode is None:
            self.segmentationNode = slicer.mrmlScene.AddNewNodeByClass(
                "vtkMRMLSegmentationNode", "Segmentation")

        self.segmentationNode.CreateDefaultDisplayNodes()
        self.segmentationNode.SetReferenceImageGeometryParameterFromVolumeNode(
            self.volumeNode)
        self._applyTemplate()

    def _applyTemplate(self):
        """Make the scene's segments exactly the project's segments.

        This is the single most valuable thing the extension does for data
        quality. With thirty annotators, free-text segment names produce
        "LAD", "lad", "Left Anterior Descending" and "Segment_2" within a week,
        and no downstream conversion can safely guess which is which. Here the
        names, label values and colours are the server's, created before the
        annotator can type anything.
        """
        segmentation = self.segmentationNode.GetSegmentation()
        existing = {}
        for i in range(segmentation.GetNumberOfSegments()):
            segmentId = segmentation.GetNthSegmentID(i)
            existing[segmentation.GetSegment(segmentId).GetName()] = segmentId

        for spec in self.project.segments:
            segmentId = existing.get(spec.name)
            created = segmentId is None
            if created:
                segmentId = segmentation.AddEmptySegment(spec.name, spec.name,
                                                         list(spec.color))
            segment = segmentation.GetSegment(segmentId)
            segment.SetColor(*spec.color)
            if not created:
                # Never re-pin the label value of a segment that already exists
                # (a reopened draft). Its voxels are stored in its layer under its
                # current value; changing the value leaves them unreadable, so the
                # segment reads as empty and drops out of the export. That was the
                # false "LAD, LCx and RCA are empty" of #270: a draft autosaved
                # while the classes still overlapped keeps each class at value 1
                # in its own layer. exportSubmission reads the classes by name, so
                # the submitted channels do not depend on this.
                continue
            # A new, empty segment: pin its label value to the protocol's. Older
            # Slicer builds lack this setter; the export order gives the same
            # values there.
            try:
                segment.SetLabelValue(int(spec.label))
            except AttributeError:  # pragma: no cover - old Slicer
                pass

        # D44: the 17 extended classes when the annotator has turned them on. A
        # draft that already has them keeps them as they are (never re-pinned),
        # toggle or not; one from 0.17.x gets them added, empty. They are added
        # empty here: the seed is not in the scene yet, and openCase fills the
        # ones added now from it on a fresh seeded case (D51).
        self.lastAddedExtended = []
        if self.extendedOn():
            self.addExtendedClasses()
        else:
            self.orderSegments()

    def closeCase(self, purge=False):
        """Take the case out of the scene, banking any elapsed time first."""
        self.bankTime()
        self.closeComparison()
        for node in (self.segmentationNode, self.volumeNode):
            if node is not None:
                slicer.mrmlScene.RemoveNode(node)
        self.segmentationNode = None
        self.volumeNode = None
        self.draftState.forget()
        if purge and self.assignment is not None:
            self.cache.purge(self.assignment.assignment_id)
            self.draftUploads.forget(self.assignment.assignment_id)
        self.assignment = None
        self._sessionStart = None
        self.caseExtendedMode = False
        self.caseFlaggedExtended = False
        self.extendedWorkOpened = False
        self.extendedView.reset()
        self.completeGroups = set()
        self.seedFirstSelected = set()

    # ---------------------------------------------------------------- time

    def bankTime(self):
        """Move time spent this session into the manifest. Returns the total."""
        if self.assignment is None or self._sessionStart is None:
            return 0.0
        elapsed = max(0.0, time.time() - self._sessionStart)
        self._sessionStart = time.time()
        return self.cache.addElapsed(self.assignment.assignment_id, elapsed)

    def elapsedSeconds(self):
        if self.assignment is None:
            return 0.0
        banked = self.cache.elapsed(self.assignment.assignment_id)
        if self._sessionStart is not None:
            banked += max(0.0, time.time() - self._sessionStart)
        return banked

    # ------------------------------------------------------------ autosave

    def autosave(self):
        """Write the draft and bank the clock. Never raises: it runs on a timer.

        A failing autosave that threw would pop a modal dialogue over the Segment
        Editor every two minutes, which is a far more effective way to lose an
        annotator than losing their draft would be.

        It runs on the UI thread, so it is kept short (#417, 0.25.12):

        * **Nothing changed, nothing written.** When the segmentation is as it was
          at the last save to the same file (``draftstate``), the file is left as
          it is. Before, every two minutes wrote the same draft again.
        * **Cropped to the classes.** The ``.seg.nrrd`` is written cropped to the
          extent the segments occupy (``CropToMinimumExtent``), not padded to the
          CT: with the extended classes on, 7 s became about 1.5 s. Slicer keeps
          the CT's geometry in the file, so the draft reopens voxel for voxel the
          same, on the CT. The submission is not this file (``exportSubmission``).
        * **No redraws while it writes.** Slicer's save redrew every view five
          times while writing (Slicer 5.8.1 and 5.12.4); with the classes shown in
          3D each redraw is a full 3D render. Rendering is paused for the write
          and the views are drawn once after it.

        Returns True when the draft on disk is the scene's: written now, or
        already written and unchanged since.
        """
        if self.segmentationNode is None or self.assignment is None:
            return False
        self.bankTime()
        path = self.cache.workPath(self.assignment.assignment_id)
        segmentation = self.segmentationNode.GetSegmentation()
        self.autosaveWrote = False
        if self.draftState.unchanged(segmentation, path):
            return True
        try:
            with _renderingPaused():
                written = slicer.util.saveNode(self.segmentationNode, path, DRAFT_WRITE)
            if not written:
                self.draftState.forget()
                return False
        except Exception:
            self.draftState.forget()
            return False
        self.draftState.saved(segmentation, path)
        self.cache.update(self.assignment.assignment_id, workPath=path)
        self.autosaveWrote = True
        # D63: a changed draft also goes to the server, off the UI thread and at
        # most every five minutes (``draftUploadCall``).
        self.draftUploads.changed(self.assignment.assignment_id)
        return True

    # ------------------------------------------------------------- notes

    def noteDraft(self):
        """Whatever the annotator had typed and not posted, from the manifest."""
        if self.assignment is None:
            return ""
        manifest = self.cache.manifest(self.assignment.assignment_id) or {}
        return manifest.get("noteDraft", "") or ""

    def saveNoteDraft(self, text):
        """Keep an unposted note with the case rather than in the widget.

        A half-written note is the kind of thing that is only written once. It
        rides along with the segmentation draft -- same directory, same purge --
        so a crash costs nothing and a submitted case takes it with it.
        """
        if self.assignment is None:
            return False
        self.cache.update(self.assignment.assignment_id,
                          noteDraft=(text or "")[:protocol.NOTE_MAX_CHARS])
        return True

    def caseNotes(self, limit=None):
        if self.assignment is None or not self.loggedIn:
            return []
        return self.client.caseNotes(self.assignment.case_id, limit=limit)

    def caseNotesFor(self, caseId, limit=None):
        """The thread on any case by id: the one a reviewer has open for review,
        who holds no assignment of their own. Read-only; posting stays with
        ``addCaseNote``, which needs an assignment."""
        if not caseId or not self.loggedIn:
            return []
        return self.client.caseNotes(caseId, limit=limit)

    def addCaseNote(self, text):
        if self.assignment is None:
            raise SegQueueError("There is no case open to add a note to.")
        return self.client.addCaseNote(self.assignment.case_id, text)

    def heartbeat(self):
        if self.assignment is None or not self.loggedIn:
            return False
        return self.client.heartbeat(self.assignment.assignment_id)

    def _workerClient(self):
        """A client a worker thread may use (#417): its own HTTP session."""
        detach = getattr(self.client, "detached", None)
        return detach() if detach is not None else self.client

    def heartbeatCall(self):
        """``heartbeat`` as a call for a worker thread (#417), or None when there is
        nothing to send. Everything it needs is read now, on the UI thread.

        On a protocol-22 server (D63) it carries the active seconds since the last
        one, and is sent with no case open too (``sessionHeartbeat``), so time
        online counts. On an older server it is exactly what it was.
        """
        if not self.supportsActivity():
            # The old call, in the old order: nothing to send without a case.
            if self.assignment is None or not self.loggedIn:
                return None
            client = self._workerClient()
            assignmentId = self.assignment.assignment_id
            return lambda: client.heartbeat(assignmentId)
        active = self.activeMinutes.take() if self.activeMinutes is not None else 0
        client = self._workerClient()
        if self.assignment is None:
            return lambda: client.sessionHeartbeat(active)
        assignmentId = self.assignment.assignment_id
        return lambda: client.heartbeat(assignmentId, active)

    def caseNotesCall(self, caseId, limit=None):
        """``caseNotesFor`` as a call for a worker thread (#417), or None."""
        if not caseId or not self.loggedIn:
            return None
        client = self._workerClient()
        return lambda: client.caseNotes(caseId, limit=limit)

    # ---------------------------------------------------------- validation

    def exportSubmission(self, path):
        """Write every project class, whole, to a class-stack file on the CT grid.

        D39 (#275): each class is saved in its entirety, overlaps included. The
        file is ``segqueue14.labelfile``'s class stack: one 0/1 channel per class
        in project order, voxel for voxel on the CT. It replaced a single label
        volume (``ExportSegmentsToLabelmapNode``), which can hold one value per
        voxel and so kept one class wherever classes overlapped -- the last, RCA:
        an untouched seeded case (D26, every class a full copy of the seed) was
        uploaded as an all-RCA tree.

        **Not a plain ``saveNode``.** Slicer stores a ``.seg.nrrd`` cropped to the
        segments' own extent, so its grid is *not* the CT's, and downstream code
        would have to re-register every submission against its CT. Each class is
        read here against the CT (``arrayFromSegmentBinaryLabelmap`` with the
        volume as reference), which also walks Slicer's labelmap layers -- the
        layers overlapping segments live in.

        **Named segments, not everything in the scene.** The heart mask and the
        vessel seed are helpers and must never be submitted as if an annotator had
        drawn them; only the project's own classes are read, by name -- which
        excludes the helpers structurally, not by convention.

        **Four classes or 21** (D53, amending D44; ``submitsExtended``): decided
        here, never by the toggle. All 21 in label order -- the empty ones as
        empty channels, the branch groups ticked complete in the header (D47 Q3,
        ``completeGroupsForExport``) -- when an extended class holds an
        annotator's work, when any group is ticked complete, or when the case is
        flagged for extended mode (D47 Q6), toggle on or off. Otherwise the file
        is the four, exactly as 0.17.x writes it.

        **An untouched seed copy is not a read** (D51 d): an extended class still
        exactly the seed (``isUntouchedSeedCopy``) is written as an empty channel,
        and named in ``seedCopiesBlanked``, and is not work (D53): a read whose
        extended classes are all empty or untouched copies is sent as the four.
        Only branches start as seed copies (D52); the test stays on every
        extended class, so a material left as the seed by a 0.25.0-0.25.3 draft
        is never submitted as the whole tree. The four classes are written as
        they are, seed copies or not (D26, D38).

        **Nor is a branch that is still its parent** (#406): a branch voxel for
        voxel identical to its parent (``parentCopyOf``; for SN, PDA and PLB to RCA
        or LCx), typically from *Copy from <parent>* and never trimmed, would label
        the whole LAD as D1. It is written as an empty channel, named in
        ``parentCopiesBlanked``, and is not work, exactly as an untouched seed copy.

        Returns ``(voxelCounts, sourceGeometry, segmentationGeometry)``; the
        counts are per class, each counted whole, from the masks written.
        """
        import numpy as np

        if self.volumeNode is None or self.project is None:
            raise RuntimeError("There is no case open to export.")
        shape = slicer.util.arrayFromVolume(self.volumeNode).shape
        # Every class the scene has; then the four alone unless an extended class
        # holds work (D53). The toggle does not enter into it.
        specs = self.classSpecs()
        extra = set(labels.EXTRA_NAMES)
        if self.caseFlaggedExtended or labels.clean_complete_groups(self.completeGroups):
            # Sent as 21 whatever is in the scene (a flagged case or a tick):
            # classes not in it go as empty channels.
            have = {spec.name for spec in specs}
            specs = specs + [spec for spec in self.extraSpecs() if spec.name not in have]
        seed = self.seedMask() if any(s.name in extra for s in specs) else None
        masks, blanked, copies, work = [], [], [], False
        # The masks as read, by name: a branch is compared with its parent's
        # (#406). The four come first in label order, so they are read already.
        read = {}
        for spec in specs:
            mask = self._classMask(spec.name, shape)
            read[spec.name] = mask
            if spec.name in extra:
                if seed is not None and self.isUntouchedSeedCopy(spec.name, seed, mask):
                    mask = np.zeros(shape, np.uint8)
                    blanked.append(spec.name)
                elif mask.any():
                    parent = self.parentCopyOf(spec.name, mask, read)
                    if parent:
                        mask = np.zeros(shape, np.uint8)
                        copies.append((spec.name, parent))
                    else:
                        work = True
            masks.append(mask)
        if not self.submitsExtended(work):
            kept = [i for i, spec in enumerate(specs) if spec.name not in extra]
            specs = [specs[i] for i in kept]
            masks = [masks[i] for i in kept]
            blanked, copies = [], []
        self.seedCopiesBlanked = blanked
        self.parentCopiesBlanked = copies

        matrix = vtk.vtkMatrix4x4()
        self.volumeNode.GetIJKToRASMatrix(matrix)
        ijkToRas = [[matrix.GetElement(r, c) for c in range(4)] for r in range(4)]
        names = [spec.name for spec in specs]
        try:
            labelfile.write_class_stack(
                path, masks, names, labelfile.ras_to_lps(ijkToRas),
                colors=[tuple(spec.color) for spec in specs],
                # D47 Q3: the branch groups ticked complete, for an extended read.
                complete_groups=self.completeGroupsForExport(names))
        except (OSError, ValueError) as exc:
            raise RuntimeError(
                "Could not write the segmentation to {}: {}".format(path, exc)) from exc
        counts = {name: int(np.count_nonzero(mask)) for name, mask in zip(names, masks)}
        geometry = self.sourceGeometry()
        return counts, geometry, geometry

    def _classMask(self, name, shape):
        """One class as a 0/1 uint8 array on the CT grid; zeros if it has none."""
        return self._segmentMask(self.segmentIdFor(name), shape, name)

    def _segmentMask(self, segmentId, shape, name):
        """One segment as a 0/1 uint8 array on the CT grid; zeros if it has none."""
        import numpy as np

        mask = None
        if segmentId:
            mask = slicer.util.arrayFromSegmentBinaryLabelmap(
                self.segmentationNode, segmentId, self.volumeNode)
        if mask is None or tuple(mask.shape) != tuple(shape):
            # An empty segment can come back with no extent at all.
            if mask is not None and mask.size and mask.any():
                raise RuntimeError(
                    "Slicer returned {} on a {} grid, not the CT's {}.".format(
                        name, tuple(mask.shape), tuple(shape)))
            return np.zeros(shape, np.uint8)
        return (mask != 0).astype(np.uint8)

    def sourceGeometry(self):
        return _geometryOf(self.volumeNode)

    # -------------------------------------------------------------- submit

    def submit(self, note="", progress=None):
        """Export, upload and hand over. Returns the server's response.

        Nothing about the segmentation is checked first (#270): empty classes,
        overlapping classes and an empty scene are all submitted as they are.
        Raises ``SegQueueError`` with the annotator-facing text on any refusal.
        On success the local copy is gone before this returns.
        """
        assignment = self.assignment
        if assignment is None:
            raise SegQueueError("There is no case open to submit.")

        self.bankTime()
        path = os.path.join(self.cache.caseDir(assignment.assignment_id),
                            "submission.seg.nrrd")
        counts, sourceGeom, segGeom = self.exportSubmission(path)

        meta = SubmissionMeta(
            checksum=sha256_file(path),
            size_bytes=os.path.getsize(path),
            annotation_seconds=self.elapsedSeconds(),
            voxel_counts=counts,
            slicer_version=slicer.app.applicationVersion,
            extension_version=__version__,
            annotator_note=note,
        )
        uploaded = self.client.uploadFile(
            path, self.project.upload_folder_id,
            name="{}_attempt{}.seg.nrrd".format(
                assignment.case_name or "case", assignment.attempt),
            progress=progress)

        response = self.client.submit(
            assignment.assignment_id, meta, uploaded["_id"],
            geometry={
                "source": sourceGeom.to_dict() if sourceGeom else None,
                "segmentation": segGeom.to_dict() if segGeom else None,
            },
            labelFormat=labelfile.FORMAT_CLASS_STACK)

        # Only now is the data safely on the server, so only now is it safe to
        # delete the local copy. Marking the manifest first means that if the
        # purge is interrupted, the leftovers are not offered back as resumable
        # work.
        self.cache.update(assignment.assignment_id, submitted=True)
        self.closeCase(purge=True)
        return response

    def reviseSubmission(self, submissionId, note="", seconds=None, progress=None):
        """Upload the open scene as a reviewer's corrected version of a submission.

        The annotator's upload is never touched. This adds another submission on
        the same assignment, credited to the reviewer, and the server approves the
        case on the strength of it -- see the ``revise`` endpoint for why the
        authorship matters more than it looks.

        Like ``submit``, nothing about the segmentation is checked first (#270).
        """
        if self.segmentationNode is None or self.volumeNode is None:
            raise SegQueueError("There is no segmentation open to save.")
        if self.client is None or self.project is None:
            raise SegQueueError("You are not logged in.")

        path = os.path.join(self.reviewDir(), "revision.seg.nrrd")
        counts, sourceGeom, segGeom = self.exportSubmission(path)

        meta = SubmissionMeta(
            checksum=sha256_file(path),
            size_bytes=os.path.getsize(path),
            # The reviewer's own time on it, not the annotator's. Recording the
            # annotator's here would put their minutes on the reviewer's row.
            annotation_seconds=float(seconds or 0.0),
            voxel_counts=counts,
            slicer_version=slicer.app.applicationVersion,
            extension_version=__version__,
            annotator_note=note,
        )
        uploaded = self.client.uploadFile(
            path, self.project.upload_folder_id,
            name="revision_{}.seg.nrrd".format(submissionId),
            progress=progress)
        return self.client.reviseSubmission(
            submissionId, meta, uploaded["_id"],
            labelFormat=labelfile.FORMAT_CLASS_STACK)

    # ------------------------------------------------- compare reads (#335)

    def loadComparison(self, volumePath, reads, progress=None):
        """Load a case's CT and several annotator reads of it, read-only, together.

        ``reads`` is ``[{"key": "A", "label": ..., "path": ..., "row": {...}}, ...]``
        (``compare.comparable_reads`` rows plus the downloaded file). Each read is
        loaded into its own segmentation node, every class in the read's colour
        (``compare.read_colour``), and its classes are kept as masks cropped to the
        union of all the reads: the agreement map is computed from those
        (``setAgreementPair``). Nothing is bound to the Segment Editor, nothing is
        ``self.segmentationNode``, and nothing here uploads: comparing never
        changes a submission, a draft, a review state or a claim.

        Returns the comparison dict (also ``self.comparison``).
        """
        import numpy as np

        if len(reads) < 2:
            raise ValueError("Comparing needs two reads or more.")
        self.closeComparison()
        slicer.mrmlScene.Clear(False)
        self.segmentationNode = None
        volumeNode = slicer.util.loadVolume(volumePath)
        self.volumeNode = volumeNode
        shape = tuple(slicer.util.arrayFromVolume(volumeNode).shape)

        loaded = []
        for done, read in enumerate(reads):
            node = slicer.util.loadSegmentation(read["path"])
            node.SetName("Read {} (compare, read-only)".format(read["label"]))
            names, pieces = self._readClassPieces(node, volumeNode)
            self._paintRead(node, compare.read_colour(read["key"]))
            loaded.append((read, node, names, pieces))
            if progress is not None:
                progress(done + 1, len(reads))

        box = compare.union_box([b for _r, _n, _names, pieces in loaded
                                 for b, _sub in pieces], shape)
        boxShape = tuple(s.stop - s.start for s in box)
        state = {"shape": shape, "box": box, "reads": {}, "order": [],
                 "mode": "side", "pair": None, "result": None,
                 "selected": compare.ALL_CLASSES, "agreementNode": None}
        for read, node, names, pieces in loaded:
            masks = np.zeros((len(names),) + boxShape, np.uint8)
            for channel, (pieceBox, sub) in enumerate(pieces):
                if pieceBox is None:
                    continue
                where = tuple(slice(p.start - b.start, p.stop - b.start)
                              for p, b in zip(pieceBox, box))
                masks[channel][where] = sub
            state["reads"][read["key"]] = {"read": read, "node": node, "names": names,
                                           "masks": masks}
            state["order"].append(read["key"])
        self.comparison = state
        slicer.util.setSliceViewerLayers(background=volumeNode, fit=True)
        self.applyViewPreset()
        self.setAgreementPair(state["order"][0], state["order"][1])
        self.setCompareMode("side")
        return state

    def _readClassPieces(self, node, volumeNode):
        """``(names, [(box, mask in box), ...])``: a loaded read's classes on the CT grid.

        The names are put back as a reviewer's open does (``applyProjectNames``: a
        class stack by its header, an old labelmap by value). Each class is cut to
        its own bounding box straight away, so a whole CT is never held per class.
        """
        keep = self.segmentationNode
        self.segmentationNode = node
        try:
            self.applyProjectNames()
        finally:
            self.segmentationNode = keep
        known = labels.ALL_NAMES
        present = [n for n in known if _segmentIdIn(node, n)]
        names = labels.stack_names(labels.is_extended(present))
        pieces = []
        for name in names:
            segmentId = _segmentIdIn(node, name)
            if not segmentId:
                pieces.append((None, None))
                continue
            array = slicer.util.arrayFromSegmentBinaryLabelmap(node, segmentId, volumeNode)
            box = compare.bounding_box(array, margin=2)
            pieces.append((box, None if box is None else (array[box] != 0)))
        return names, pieces

    def _paintRead(self, node, colour):
        """Every class of a read in the read's own colour, surfaces built."""
        segmentation = node.GetSegmentation()
        display = node.GetDisplayNode()
        for i in range(segmentation.GetNumberOfSegments()):
            segmentId = segmentation.GetNthSegmentID(i)
            segmentation.GetSegment(segmentId).SetColor(*colour)
            if display is not None:
                try:
                    display.SetSegmentOverrideColor(segmentId, *colour)
                except AttributeError:  # pragma: no cover - old Slicer
                    pass
                display.SetSegmentVisibility(segmentId, True)
        node.CreateClosedSurfaceRepresentation()
        if display is not None:
            display.SetVisibility2DFill(False)
            display.SetVisibility2DOutline(True)

    def setAgreementPair(self, keyA, keyB):
        """Compare read ``keyA`` with read ``keyB`` and rebuild the agreement map.

        Returns ``compare.compare_reads``'s result (also kept on the comparison).
        """
        state = self.comparison
        if state is None:
            return None
        if keyA == keyB or keyA not in state["reads"] or keyB not in state["reads"]:
            raise ValueError("Pick two different reads.")
        a, b = state["reads"][keyA], state["reads"][keyB]
        result = compare.compare_reads(a["masks"], a["names"], b["masks"], b["names"])
        state["pair"] = (keyA, keyB)
        state["result"] = result
        if state["selected"] not in result["names"]:
            state["selected"] = compare.ALL_CLASSES
        self._buildAgreementNode()
        self._applyCompareVisibility()
        return result

    def agreementSegmentName(self, name, category):
        """``LAD: both`` / ``LAD: A only`` / ``LAD: C only``, after the pair's keys."""
        keyA, keyB = self.comparison["pair"]
        label = {compare.BOTH: "both", compare.A_ONLY: keyA + " only",
                 compare.B_ONLY: keyB + " only"}[category]
        return "{}: {}".format(name, label)

    def _buildAgreementNode(self):
        """One segment per class and category (both, A only, B only), on the CT grid."""
        import numpy as np

        state = self.comparison
        old = state.get("agreementNode")
        if old is not None:
            slicer.mrmlScene.RemoveNode(old)
        keyA, keyB = state["pair"]
        node = slicer.mrmlScene.AddNewNodeByClass(
            "vtkMRMLSegmentationNode",
            "Agreement {} vs {} (compare, read-only)".format(keyA, keyB))
        node.CreateDefaultDisplayNodes()
        node.SetReferenceImageGeometryParameterFromVolumeNode(self.volumeNode)
        colours = {compare.BOTH: compare.CATEGORIES[0][2],
                   compare.A_ONLY: compare.read_colour(keyA),
                   compare.B_ONLY: compare.read_colour(keyB)}
        names, a, b = state["result"]["masks"]
        full = np.zeros(state["shape"], np.uint8)
        box = state["box"]
        segmentation = node.GetSegmentation()
        ids = {}
        for channel, name in enumerate(names):
            if not (a[channel].any() or b[channel].any()):
                continue
            for category, mask in compare.category_masks(a[channel], b[channel]).items():
                if not mask.any():
                    continue
                segmentId = segmentation.AddEmptySegment(
                    "", self.agreementSegmentName(name, category), colours[category])
                full[box] = mask
                slicer.util.updateSegmentBinaryLabelmapFromArray(
                    full, node, segmentId, self.volumeNode)
                ids[(name, category)] = segmentId
        full[box] = 0
        node.CreateClosedSurfaceRepresentation()
        state["agreementNode"] = node
        state["agreementIds"] = ids

    def setCompareMode(self, mode):
        """``"side"``: each read in its colour; ``"agreement"``: the map."""
        if self.comparison is None:
            return
        self.comparison["mode"] = "agreement" if mode == "agreement" else "side"
        self._applyCompareVisibility()

    def setAgreementClass(self, name):
        """Show one class of the map, or ``compare.ALL_CLASSES``."""
        if self.comparison is None:
            return
        self.comparison["selected"] = name or compare.ALL_CLASSES
        self._applyCompareVisibility()

    def setReadVisible(self, key, visible):
        """Show or hide one read in the side-by-side view."""
        entry = (self.comparison or {}).get("reads", {}).get(key)
        if entry is None:
            return
        entry["visible"] = bool(visible)
        self._applyCompareVisibility()

    def setReadOpacity(self, key, opacity):
        """One read's opacity in the side-by-side view, 0-1."""
        entry = (self.comparison or {}).get("reads", {}).get(key)
        if entry is None:
            return
        display = entry["node"].GetDisplayNode()
        if display is not None:
            display.SetOpacity(max(0.0, min(1.0, float(opacity))))

    def _applyCompareVisibility(self):
        state = self.comparison
        if state is None:
            return
        side = state["mode"] == "side"
        for entry in state["reads"].values():
            display = entry["node"].GetDisplayNode()
            if display is not None:
                display.SetVisibility(side and entry.get("visible", True))
        node = state.get("agreementNode")
        if node is None:
            return
        display = node.GetDisplayNode()
        if display is None:
            return
        display.SetVisibility(not side)
        for (name, _category), segmentId in state.get("agreementIds", {}).items():
            display.SetSegmentVisibility(
                segmentId, state["selected"] in (compare.ALL_CLASSES, name))

    def closeComparison(self):
        """Take the comparison's nodes out of the scene and forget its masks."""
        state = self.comparison
        self.comparison = None
        if state is None:
            return
        nodes = [entry["node"] for entry in state["reads"].values()]
        nodes.append(state.get("agreementNode"))
        for node in nodes:
            if node is not None and slicer.mrmlScene.IsNodePresent(node):
                slicer.mrmlScene.RemoveNode(node)

    def fetchDraft(self, case):
        """Download an annotator's latest draft and its CT for a reviewer (D63):
        ``(volumePath, draftPath, DraftInfo)``. Read-only: nothing is ever written
        back to the annotator's draft or assignment."""
        info = self.client.draftInfo(case.assignment_id)
        directory = self.reviewDir()
        volumePath = os.path.join(directory, "draft-volume.nii.gz")
        draftPath = os.path.join(directory, "draft.seg.nrrd")
        self.client.downloadCaseVolume(info.case_id or case.case_id, volumePath)
        self.client.downloadDraft(case.assignment_id, draftPath)
        return self.correctSuffix(volumePath), draftPath, info

    def reviewDir(self):
        """The scratch directory under the cache root that review work goes to."""
        directory = os.path.join(self.cache.root, "review")
        try:
            os.makedirs(directory)
        except OSError:
            pass
        return directory

    def release(self, reason=""):
        """Give a case back to the pool and purge it locally."""
        assignment = self.assignment
        if assignment is None:
            return None
        response = self.client.releaseCase(assignment.assignment_id, reason=reason)
        self.closeCase(purge=True)
        return response


def _labelValueOf(segment, segmentId):
    """The label value a loaded segment carries, however this Slicer exposes it.

    ``GetLabelValue`` is the answer on 5.2 and later. Older builds do not have
    it, and there the name Slicer generated -- ``Segment_3`` for label 3 -- is
    the only record of it, which is exactly the name this is being used to
    replace.
    """
    try:
        return int(segment.GetLabelValue())
    except (AttributeError, TypeError, ValueError):
        pass
    for text in (segment.GetName() or "", segmentId or ""):
        tail = text.rsplit("_", 1)[-1]
        if tail.isdigit():
            return int(tail)
    return None


def _keepSpaceWhenHidden(widget):
    """Make ``widget`` keep its place in its layout while hidden (#426), so showing
    or hiding it never moves the widgets after it. Returns whether it was set."""
    try:
        policy = widget.sizePolicy
        policy = policy() if callable(policy) else policy
        policy.setRetainSizeWhenHidden(True)
        widget.setSizePolicy(policy)
    except Exception:  # pragma: no cover - a Qt without the flag
        return False
    return True


class _segmentOrderKept:
    """Keep the order of the segments in a segmentation across a write (#426).

    The segment list's rows follow that order, and a row that moved during a
    click would leave the selection on the wrong class. Slicer 5.8.1 and 5.12.4
    move none in the writes the module makes (``copySegmentInto``,
    ``copyParentInto``); this puts back any order a write does change, by id."""

    def __init__(self, segmentationNode):
        self.node = segmentationNode

    def _ids(self):
        segmentation = self.node.GetSegmentation()
        return [segmentation.GetNthSegmentID(i)
                for i in range(segmentation.GetNumberOfSegments())]

    def __enter__(self):
        try:
            self.before = self._ids() if self.node is not None else None
        except Exception:  # pragma: no cover - never in the way of the write
            self.before = None
        return self

    def __exit__(self, *exc):
        if self.before is None:
            return False
        try:
            if self._ids() != self.before:
                segmentation = self.node.GetSegmentation()
                kept = [s for s in self.before if segmentation.GetSegment(s) is not None]
                for position, segmentId in enumerate(kept):
                    segmentation.SetSegmentIndex(segmentId, position)
        except Exception:  # pragma: no cover - a Slicer without SetSegmentIndex
            pass
        return False


class _renderingPaused:
    """Pause Slicer's view rendering for a block (#417): ``slicer.app.pauseRender``,
    and ``resumeRender`` after, whatever the block raises. Nothing when the
    application has neither (no main window, older Slicer)."""

    def __enter__(self):
        self.app = getattr(slicer, "app", None)
        self.paused = False
        try:
            if self.app is not None and hasattr(self.app, "pauseRender"):
                self.app.pauseRender()
                self.paused = True
        except Exception:
            self.paused = False
        return self

    def __exit__(self, *exc):
        if self.paused:
            try:
                self.app.resumeRender()
            except Exception:
                pass
        return False


def _segmentIdIn(segmentationNode, name):
    """The id of the segment called ``name`` in any segmentation node, or None."""
    segmentation = segmentationNode.GetSegmentation()
    for i in range(segmentation.GetNumberOfSegments()):
        segmentId = segmentation.GetNthSegmentID(i)
        if segmentation.GetSegment(segmentId).GetName() == name:
            return segmentId
    return None


def _segmentLabelmap(segmentationNode, segmentId):
    """One segment's voxels as a 0/1 ``vtkOrientedImageData``, or None (#414).

    What a segment-to-segment copy writes from. Not
    ``vtkSlicerSegmentationsModuleLogic.GetSegmentBinaryLabelmapRepresentation``:
    that returns the segment's whole labelmap *layer*, and once several classes
    share one -- a draft save merges every class that does not overlap another
    into one layer, in Slicer 5.8.1 and 5.12.4 alike -- ``SetBinaryLabelmapToSegment``
    reads it as label 1 and copies whichever class has that value (the LM), not
    the one asked for. The node's own ``GetBinaryLabelmapRepresentation`` extracts
    the segment alone, as the Segment Editor's Logical operators do.
    """
    image = slicer.vtkOrientedImageData()
    if not segmentationNode.GetBinaryLabelmapRepresentation(segmentId, image):
        return None
    return image


def _segmentHasContent(segmentationNode, name):
    """Whether a segment has any voxels, cheaply.

    Reads the internal labelmap, which Slicer keeps cropped to the segment's own
    extent -- for a coronary branch that is a few hundred kilobytes, far cheaper
    than re-exporting the whole volume.
    """
    segmentId = _segmentIdIn(segmentationNode, name)
    if not segmentId:
        return False
    try:
        array = slicer.util.arrayFromSegmentBinaryLabelmap(segmentationNode, segmentId)
    except Exception:
        # A segmentation loaded from a file (a reviewer's submission) has no
        # reference geometry, and slicer.util refuses to read it without one.
        # This used to answer "empty" there, and the toggle off then removed
        # every extended class of the read, the annotator's work included (D53).
        # Read the stored labelmap instead; if even that fails, say "has content":
        # a class must never be taken for empty because it could not be read.
        try:
            from vtk.util import numpy_support

            image = slicer.vtkOrientedImageData()
            logic = slicer.vtkSlicerSegmentationsModuleLogic
            if not logic.GetSegmentBinaryLabelmapRepresentation(
                    segmentationNode, segmentId, image):
                return True
            scalars = image.GetPointData().GetScalars()
            if scalars is None or not image.GetNumberOfPoints():
                return False
            return bool(numpy_support.vtk_to_numpy(scalars).any())
        except Exception:
            return True
    return array is not None and array.size > 0 and bool(array.any())


def _geometryOf(node):
    """A ``segcheck.Geometry`` for a Slicer volume node, or None."""
    if node is None:
        return None
    image = node.GetImageData()
    if image is None:
        return None
    return Geometry(size=tuple(image.GetDimensions()),
                    spacing=tuple(node.GetSpacing()),
                    origin=tuple(node.GetOrigin()))


def _removeQuietly(path):
    """Delete a scratch file; a file already gone, or locked, is not an error."""
    try:
        os.remove(path)
    except OSError:
        pass


def _storedCacheRoot():
    return slicer.util.settingsValue(_SETTING_CACHE, defaultRoot())


def _reviewListing(client, states):
    """The cases and the (case, assignment) rows the submission viewer shows.

    One row per *assignment*, not per case: a case can be out with two
    annotators at once, and each of them has their own state to show.

    ``states`` is a ``REVIEW_FILTERS`` entry. ``None`` and ``"unassigned"`` show
    every assignment of every case they fetch, plus one row for a case nobody
    holds, because "nothing has happened to this one" is the most useful thing
    the viewer can say about it. A group of states shows only the assignments
    in it: the server returns a case with *any* assignment in a state, with all
    of its assignments, so a two-read case with one read submitted would
    otherwise list its downloaded read under "Waiting for review" too.

    Every case, not the first page (``allCases`` pages): a thousand-case
    project would otherwise show its first two hundred and look complete. A
    group is fetched whole and filtered here, which is one paging loop and
    works against any server.

    Rows come newest submission first, rows with no submission last
    (``_newestFirst``; the lead, #280).
    """
    if states is None or states == "unassigned":
        cases = client.allCases(unassigned=(states == "unassigned"))
        rows = []
        for case in cases:
            assignments = case.get("assignments") or []
            if not assignments:
                rows.append((case, None))
            for assignment in assignments:
                rows.append((case, assignment))
        return cases, _newestFirst(rows)

    wanted = frozenset(states)
    cases, rows = [], []
    for case in client.allCases():
        matching = [a for a in case.get("assignments") or []
                    if a.get("state") in wanted]
        if matching:
            cases.append(case)
            rows.extend((case, a) for a in matching)
    return cases, _newestFirst(rows)


def _parseUtc(value):
    """An ISO timestamp from the server as an aware UTC ``datetime``, or None.

    The server writes Mongo's dates with ``isoformat()``: UTC, with or without
    ``+00:00``. A naive one is UTC too.
    """
    import datetime

    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        stamp = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        return stamp.replace(tzinfo=datetime.timezone.utc)
    return stamp.astimezone(datetime.timezone.utc)


def _easternTime(value):
    """A server timestamp in US Eastern time (America/Toronto), ``2026-11-10 14:32 ET``.

    DST by the US/Canada rule (since 2007): EDT (UTC-4) from 02:00 local on the
    second Sunday of March to 02:00 local on the first Sunday of November, EST
    (UTC-5) otherwise. Worked out here rather than with ``zoneinfo``, which has
    no time-zone data in Slicer's Python on Windows. ``--`` for no time.
    """
    import datetime

    utc = _parseUtc(value)
    if utc is None:
        return "--"

    def sunday(year, month, nth):
        first = datetime.datetime(year, month, 1, tzinfo=datetime.timezone.utc)
        return first + datetime.timedelta(days=(6 - first.weekday()) % 7 + 7 * (nth - 1))

    year = utc.year
    starts = sunday(year, 3, 2) + datetime.timedelta(hours=7)    # 02:00 EST
    ends = sunday(year, 11, 1) + datetime.timedelta(hours=6)     # 02:00 EDT
    hours = -4 if starts <= utc < ends else -5
    local = utc + datetime.timedelta(hours=hours)
    return local.strftime("%Y-%m-%d %H:%M") + " ET"


def _epochIso(seconds):
    """Unix seconds from the server as an ISO UTC timestamp, or None."""
    import datetime

    if seconds is None:
        return None
    try:
        return datetime.datetime.fromtimestamp(
            float(seconds), datetime.timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _releaseWording(assignment):
    """``(button label, tooltip, confirmation)`` for the release button, for the
    open ``assignment`` (or None). A case the annotator took back with Revise and
    has not resubmitted (``recalled``) is not given back to the pool: releasing it
    discards the changes and puts the submission back for review as it was. The
    confirmation has one ``{}``, the case name.
    """
    if bool(getattr(assignment, "recalled", False)):
        return (
            "Discard changes and close",
            "Discards the changes you made since you took this case back and closes "
            "it. Your submission goes back for review exactly as you submitted it.",
            "Discard your changes to '{}'?\n\nYour submission goes back for review "
            "exactly as you submitted it.")
    return (
        "Give this case back",
        "Returns the case to the pool for someone else. Your work on it is "
        "discarded.",
        "Give '{}' back to the pool?\n\nAnything you have segmented on it will be "
        "discarded.")


def _mySubmissionRows(rows):
    """"My submissions" rows (``protocol.MySubmission``) as ``(case, submitted in
    US Eastern time, Revise enabled, tooltip)``. A row that cannot be revised now
    carries the server's reason as its tooltip; one that can says what Revise does.
    """
    shown = []
    for row in rows:
        enabled = bool(row.can_recall)
        tip = ("Take this case back and open it from what you submitted."
               if enabled else (row.reason or "This case can't be revised now."))
        shown.append((row.case_name or row.case_id, _easternTime(_epochIso(row.submitted_at)),
                      enabled, tip))
    return shown


def _reviewRowShown(case, query, defectOnly=False):
    """Whether a case-list row passes the search box and the "Defect only" toggle.

    The search is ``protocol.name_matches``: a case-insensitive substring of the
    case name, the same rule as the server's ``name`` filter. Filtered here, over
    every case the list loaded (``allCases`` reads every page), so typing never
    waits on the server.
    """
    case = case or {}
    if defectOnly and not case.get("defect"):
        return False
    return protocol.name_matches(case.get("caseName", ""), query)


def _defectHolders(case):
    """How many annotators hold ``case`` now (an open lease): the server's count
    when it sent one, else counted from the row's assignments."""
    case = case or {}
    if case.get("holders") is not None:
        return int(case["holders"])
    return sum(1 for a in case.get("assignments") or []
               if (a or {}).get("state") in REVIEW_HOLDING_STATES)


def _defectPrompt(caseName, holders):
    """The "Mark defect" confirmation: what it does, and who holds the case now."""
    if holders == 1:
        held = "1 annotator holds it now. They keep it and can finish it."
    elif holders:
        held = "{} annotators hold it now. They keep it and can finish it.".format(holders)
    else:
        held = "Nobody holds it now."
    return ("Mark '{}' defect?\n\nIt stays in the system with all its data, but is "
            "not given to any annotator until it is unmarked. {}\n\n"
            "Reason (optional):".format(caseName, held))


def _defectTooltip(case):
    """The badge's tooltip: who marked the case defect, when (US Eastern) and why."""
    case = case or {}
    who = case.get("defectBy") or "a reviewer"
    text = "Defect: marked by {} on {}".format(who, _easternTime(case.get("defectAt")))
    if case.get("defectReason"):
        text += ": " + case["defectReason"]
    return text + ". Not given to anyone new until it is unmarked."


def _newestFirst(rows):
    """``(case, assignment)`` rows by submission time, newest first; none last.

    Stable, so rows with no submission (nothing sent yet, or nobody holds the
    case) keep the server's order among themselves.
    """
    def key(row):
        stamp = _parseUtc((row[1] or {}).get("submittedAt"))
        return (stamp is None, -stamp.timestamp() if stamp is not None else 0.0)

    return sorted(rows, key=key)


# =============================================================================
#  Widget
# =============================================================================


class SegQueue14Widget(ScriptedLoadableModuleWidget):
    def __init__(self, parent=None):
        # D63, before the base class: without a parent it calls ``setup`` from
        # its own ``__init__``, and ``setup`` adds observers to the first list.
        #: ``[(vtk object, observer tag)]`` feeding the active-time counter
        #: from the slice and 3D views and the segmentation being edited.
        self._activityObservations = []
        #: D63, reviewers: the "Logins and live sessions" rows, the sort the header
        #: asked for, the selected annotator's cases, and the draft on screen.
        self._activityRows = []
        self._activitySort = (1, False)
        self._activityCases = []
        self._viewingDraft = None
        self._segmentActivityObservation = None
        ScriptedLoadableModuleWidget.__init__(self, parent)
        self.logic = None
        self.editorWidget = None
        self.editorNode = None
        #: D52: shows the class selected for editing (``SegQueue14Lib/selection.py``),
        #: and the ``(node, observer tag)`` that drives it.
        self._showSelected = selection.ShowSelected(self._onClassSelected)
        self._selectionObservation = None
        self.autosaveTimer = None
        self.heartbeatTimer = None
        self.clockTimer = None
        self.notesTimer = None
        #: The heartbeat and the timed notes refresh run on worker threads (#417);
        #: ``drainTimer`` hands their results back on the UI thread.
        self.background = background.Background()
        self.drainTimer = None
        self._reviewRows = []
        self._reviewCases = []
        self._annotators = []
        self._historyRows = []
        self._claimedSubmission = None
        #: The case of the submission open for review (the row's ``caseId``), so
        #: "Case notes" can show its thread; "" whenever nothing is open.
        self._reviewCaseId = ""
        #: The opened submission's own note from its annotator (``annotatorNote``),
        #: shown in "Case notes" while it is open for review; "" when none.
        self._reviewNote = ""
        self._reviewStart = None
        self._slicerLogo = None
        #: The reads in the open comparison (#335), and their panel rows.
        self._compareReads = []
        self._compareReadWidgets = []
        self._compareSyncing = False
        #: Who is logged in, for the per-login "Extended classes" setting (D44).
        self._login = ""

    # ------------------------------------------------------------------ setup

    def setup(self):
        ScriptedLoadableModuleWidget.setup(self)

        if _IMPORT_ERROR:
            label = qt.QLabel(
                "Could not import the segqueue package:\n{}\n\nLooked in:\n"
                "  {}\n\nInstall the extension package, or load this module from "
                "inside a checkout of the Asclepius repository with src/ beside "
                "slicer/.".format(_IMPORT_ERROR, "\n  ".join(_SEARCHED)))
            label.setWordWrap(True)
            self.layout.addWidget(label)
            return

        self.logic = SegQueue14Logic()

        # Sections sit directly against each other by default, which is what
        # made six collapsible buttons read as one undifferentiated list.
        self.layout.setSpacing(10)

        # Older versions remembered the username. Drop anything they stored, so
        # upgrading actually stops the autofill instead of merely not adding to
        # it. Harmless when the key is already absent.
        qt.QSettings().remove(_SETTING_LEGACY_USER)

        self._buildUpdateBanner()
        self._buildLoginSection()
        self._buildCaseSection()
        self._buildEditorSection()
        self._buildSubmitSection()
        self._buildReviewSection()
        self._buildActivitySection()
        self.layout.addStretch(1)

        self._startTimers()
        self._watchActivity()
        # D63: views a layout change creates are watched too. No layout manager
        # without a main window (--no-main-window): nothing to watch then.
        layoutManager = slicer.app.layoutManager()
        if layoutManager is not None:
            layoutManager.layoutChanged.connect(self._onLayoutChanged)
        self._updateEnabled()
        # A saved login (D62): deferred so the panel is drawn before the network call.
        if savedlogin.hasSavedLogin(self._settings()):
            qt.QTimer.singleShot(0, self._autoLogin)










    # ------------------------------------------------------------------ notes

    def _renderNotes(self, notes):
        """Draw the thread. Newest at the bottom, and scrolled to it.

        Chronological rather than newest-first because the thread is read as a
        history of one case -- what was tried, what the reviewer said, what was
        done about it -- and that only makes sense forwards.
        """
        if not notes:
            self.notesBrowser.setHtml(
                "<span style='color:{}'>No notes on this case yet.</span>".format(
                    _themeColours()["muted"]))
            return
        blocks = []
        for note in notes:
            # US Eastern, like every absolute time in the panel (0.25.8).
            when = _easternTime(_epochIso(note.created_at)) if note.created_at else ""
            if when == "--":
                when = ""
            colour = "#6a6a6a" if note.system else "#1466D8"
            blocks.append(
                "<p style='margin:0 0 8px 0'>"
                "<b style='color:{colour}'>{author}</b>"
                "<span style='color:#8a8a8a'>  {when}</span><br>{text}</p>".format(
                    colour=colour, author=_escape(note.author or "unknown"),
                    when=_escape(when),
                    text=_escape(note.text).replace("\n", "<br>")))
        self.notesBrowser.setHtml("".join(blocks))
        # The newest note is the one worth reading; a thread that opens at the
        # top hides it behind three months of history.
        scrollBar = self.notesBrowser.verticalScrollBar()
        scrollBar.setValue(scrollBar.maximum)

    def onRefreshNotes(self, quiet=True):
        """Refetch the thread. Silent on failure when it was the timer asking.

        A note thread that cannot be fetched is a missing panel. It is never a
        reason an annotator cannot get on with the case, so the timer swallows
        everything and only a deliberate press reports.
        """
        if self.logic is None:
            self._renderNotes([])
            return
        if self.logic.assignment is not None:
            fetch = self.logic.caseNotes
        elif self._claimedSubmission and self._reviewCaseId:
            # A reviewer holds no assignment: the thread is the reviewed case's.
            caseId = self._reviewCaseId

            def fetch():
                return self.logic.caseNotesFor(caseId)
        else:
            self._renderNotes([])
            return
        try:
            notes = fetch()
        except SegQueueError as exc:
            if not quiet:
                slicer.util.errorDisplay(str(exc))
            return
        except Exception:
            if not quiet:
                slicer.util.errorDisplay(
                    "Could not fetch the notes:\n\n" + traceback.format_exc())
            return
        self._renderNotes(notes)

    def onPostNote(self):
        """Send what is in the box. One press, and it is on the server."""
        if self.logic is None or self.logic.assignment is None:
            return
        text = protocol.clean_note(self.noteInput.text)
        if not text:
            return
        with _busy():
            try:
                self.logic.addCaseNote(text)
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return
            except Exception:
                slicer.util.errorDisplay(
                    "The note could not be posted, so it has been left in the "
                    "box:\n\n" + traceback.format_exc())
                return
        # Only now: an unsent note must survive a failed send.
        self.noteInput.setText("")
        self.logic.saveNoteDraft("")
        self.onRefreshNotes()

    def _showAnnotatorNote(self, note):
        """Show the opened submission's note from its annotator in "Case notes",
        labelled as theirs; nothing at all when there is none.

        Plain text (the label's format is ``PlainText``): the note is whatever the
        annotator typed, so it is never read as markup. Hidden again once nothing
        is under review (``_updateEnabled``).
        """
        note = (note or "").strip() if isinstance(note, str) else ""
        self._reviewNote = note
        self.annotatorNoteLabel.setText("Annotator's note: " + note if note else "")
        self.annotatorNoteLabel.setVisible(bool(note) and bool(self._claimedSubmission))

    def _clearNotes(self):
        """Empty the thread and the compose box when the case goes away."""
        self.noteInput.setText("")
        self._renderNotes([])

    def onNotesTimer(self):
        """The timed refresh, on a worker thread (#417). The thread is redrawn only
        if the same case is still open when the answer comes; a failure is silent,
        as it always was for the timer. The Refresh button still fetches at once."""
        if self.logic is None:
            return
        caseId = self._notesCaseId()
        if not caseId:
            return
        call = self.logic.caseNotesCall(caseId)
        if call is None:
            return

        def done(notes, error):
            if error is None and notes is not None and self._notesCaseId() == caseId:
                self._renderNotes(notes)

        self.background.run("notes", call, done)

    def _notesCaseId(self):
        """The case whose thread "Case notes" shows: the open assignment's, else the
        submission open for review's; "" when neither."""
        if self.logic is None:
            return ""
        if self.logic.assignment is not None:
            return str(getattr(self.logic.assignment, "case_id", "") or "")
        if self._claimedSubmission and self._reviewCaseId:
            return self._reviewCaseId
        return ""

    def _endReview(self):
        """Nothing is open for review any more: forget the submission and its
        case, and empty the thread unless a case of one's own is showing it."""
        self._claimedSubmission = None
        self._reviewCaseId = ""
        self._viewingDraft = None
        label = getattr(self, "draftLabel", None)
        if label is not None:
            label.setVisible(False)
        if self.logic is None or self.logic.assignment is None:
            self._renderNotes([])

    def _saveNoteDraft(self):
        """Persist the unposted note. Cheap, and called wherever work is saved."""
        if self.logic is not None and self.logic.assignment is not None:
            try:
                self.logic.saveNoteDraft(self.noteInput.text)
            except Exception:
                pass

    # ----------------------------------------------------------------- update

    def _buildUpdateBanner(self):
        """A strip that stays hidden until there is something to install.

        Hidden rather than showing "you are up to date", because the panel's job
        is to get an annotator into a case and every permanent widget is a small
        tax on that. It appears when it has something to say and not before.
        """
        frame = qt.QFrame()
        frame.setFrameShape(qt.QFrame.StyledPanel)
        frame.setVisible(False)
        self.updateBanner = frame

        layout = qt.QVBoxLayout(frame)
        layout.setContentsMargins(8, 6, 8, 6)

        self.updateLabel = qt.QLabel()
        self.updateLabel.setWordWrap(True)
        layout.addWidget(self.updateLabel)

        row = qt.QHBoxLayout()
        self.updateButton = qt.QPushButton("Update and restart")
        self.updateButton.setToolTip(
            "Downloads the new version, installs it over this one and restarts "
            "Slicer. Your draft is saved first and the case you are on is "
            "waiting when Slicer comes back.")
        self.updateButton.clicked.connect(self.onUpdateNow)
        row.addWidget(self.updateButton)

        self.updateNotesButton = qt.QPushButton("What changed")
        self.updateNotesButton.setToolTip("Opens the release notes in a browser.")
        self.updateNotesButton.clicked.connect(self.onOpenReleaseNotes)
        row.addWidget(self.updateNotesButton)

        self.updateLaterButton = qt.QPushButton("Not now")
        self.updateLaterButton.setToolTip(
            "Hides this until the next time you open the module.")
        self.updateLaterButton.clicked.connect(
            lambda: self.updateBanner.setVisible(False))
        row.addWidget(self.updateLaterButton)
        layout.addLayout(row)

        self.updateProgress = qt.QProgressBar()
        self.updateProgress.setVisible(False)
        layout.addWidget(self.updateProgress)

        self.layout.addWidget(frame)

    def _updateSlicerVersion(self):
        """The archive's Slicer version to update from: the installed one.

        Every install, on any Slicer, holds the archive built for 5.8 under
        ``lib/Slicer-5.8``; asking for the running Slicer's version instead
        finds no archive on 5.10 and later, so no update is ever offered (#97).
        """
        return updater.packagedSlicerVersion(_MODULE_DIR) or self._slicerMinorVersion()

    def _slicerMinorVersion(self):
        """``"5.8"`` -- the version extensions are packaged against."""
        try:
            return "{}.{}".format(int(slicer.app.majorVersion),
                                  int(slicer.app.minorVersion))
        except Exception:
            pass
        try:
            parts = str(slicer.app.applicationVersion).split(".")
            return "{}.{}".format(int(parts[0]), int(parts[1]))
        except Exception:
            return ""

    def _checkForUpdateQuietly(self):
        """The startup check. Silent about everything except a real update.

        Every failure here -- offline, proxied, rate-limited, GitHub down -- is
        treated as "no update". None of them is the annotator's problem, and a
        dialogue box about one is worse than not knowing.
        """
        cached = updater.readCache(slicer.util.settingsValue(_SETTING_UPDATE, ""))
        if updater.cacheIsFresh(cached, UPDATE_CHECK_HOURS * 3600):
            return
        try:
            release = updater.checkForUpdate(__version__, self._updateSlicerVersion())
        except UpdateError:
            return
        except Exception:
            return
        self._recordCheck(release)
        if release is not None:
            self._showUpdate(release)

    def onCheckForUpdates(self):
        """The manual check. Ignores the cache and always says what it found."""
        with _busy():
            try:
                release = updater.checkForUpdate(
                    __version__, self._updateSlicerVersion())
            except UpdateError as exc:
                slicer.util.errorDisplay(str(exc))
                return
        self._recordCheck(release)
        if release is None:
            slicer.util.infoDisplay(
                "SegQueue {} is the newest published version.".format(__version__))
            return
        self._showUpdate(release)

    def _recordCheck(self, release):
        tag = str((release or {}).get("tag_name") or "")
        qt.QSettings().setValue(_SETTING_UPDATE, json.dumps({
            "checkedAt": time.time(), "tag": tag}))

    def _showUpdate(self, release):
        self._pendingUpdate = release
        ok, reason = updater.canInstall(_MODULE_DIR)
        self.updateLabel.setText(
            "<b>SegQueue {} is available.</b> You are running {}.{}".format(
                rel.describe(release), __version__,
                "" if ok else "<br><span style='color:#b26500'>{}</span>".format(reason)))
        self.updateButton.setEnabled(ok)
        self.updateNotesButton.setEnabled(bool(release.get("html_url")))
        self.updateBanner.setVisible(True)

    def onOpenReleaseNotes(self):
        url = str((self._pendingUpdate or {}).get("html_url") or "")
        if url:
            qt.QDesktopServices.openUrl(qt.QUrl(url))

    def onUpdateNow(self):
        """Download, install, restart. One press, and reversible until the last.

        The order matters. The draft is saved before anything is touched, so the
        worst case -- a failed swap on a machine that then has to be reinstalled
        by hand -- still leaves the annotator's work on disk and their case
        assigned to them.
        """
        release = self._pendingUpdate
        if not release:
            return
        ok, reason = updater.canInstall(_MODULE_DIR)
        if not ok:
            slicer.util.errorDisplay(reason)
            return

        asset = rel.asset_for(release, self._updateSlicerVersion())
        if asset is None:
            slicer.util.errorDisplay(
                "That release has no archive for Slicer {}.".format(
                    self._updateSlicerVersion()))
            return

        openCase = self.logic.assignment is not None if self.logic else False
        if not slicer.util.confirmYesNoDisplay(
                "Install SegQueue {} and restart Slicer?\n\n{}".format(
                    rel.describe(release),
                    "Your draft is saved first, and the case you are on is still "
                    "yours when Slicer comes back."
                    if openCase else
                    "Slicer will restart when the update is installed.")):
            return

        if self.logic is not None:
            self.logic.autosave()

        self.updateProgress.setVisible(True)
        self.updateProgress.setValue(0)
        self.updateButton.setEnabled(False)

        progress = _progressInto(self.updateProgress)

        staging = tempfile.mkdtemp(prefix="segqueue14-download-")
        try:
            with _busy():
                archive = os.path.join(staging, str(asset.get("name") or "SegQueue-update.zip"))
                updater.downloadAsset(asset, archive, progress=progress)
                backup = updater.installArchive(
                    archive, _MODULE_DIR, self._updateSlicerVersion())
        except UpdateError as exc:
            slicer.util.errorDisplay(str(exc))
            return
        except Exception:
            slicer.util.errorDisplay(
                "The update failed:\n\n" + traceback.format_exc()
                + "\n\nNothing has been lost -- your draft is saved and the "
                  "previous version is still installed.")
            return
        finally:
            self.updateProgress.setVisible(False)
            self.updateButton.setEnabled(True)
            shutil.rmtree(staging, ignore_errors=True)

        # The check cache is cleared rather than refreshed: the version this
        # answer was computed for is about to stop being the running version.
        qt.QSettings().remove(_SETTING_UPDATE)
        self.updateBanner.setVisible(False)

        if slicer.util.confirmOkCancelDisplay(
                "SegQueue {} is installed.\n\nSlicer needs to restart to load "
                "it. The previous version was backed up to:\n{}".format(
                    rel.describe(release), backup)):
            self._restartSlicer()

    def _restartSlicer(self):
        for restart in (getattr(slicer.util, "restart", None),
                        getattr(slicer.app, "restart", None)):
            if restart is None:
                continue
            try:
                restart()
                return
            except Exception:
                continue
        slicer.util.infoDisplay(
            "Please close and reopen Slicer to finish the update.")

    # --------------------------------------------------------------- branding

    def enter(self):
        """The module became visible: put our name above the panel, and see
        whether a newer release is out."""
        if self.logic is None:
            return
        self._applyPanelBranding()
        # Deferred so the panel is on screen first: an annotator must never wait
        # on GitHub to see the Get next case button.
        qt.QTimer.singleShot(UPDATE_CHECK_DELAY_MS, self._checkForUpdateQuietly)

    def _logoLabel(self):
        """Slicer's logo label above the module panel, or None."""
        try:
            main = slicer.util.mainWindow()
        except Exception:
            return None
        if main is None:
            return None
        label = main.findChild(qt.QLabel, _LOGO_LABEL_NAME)
        if label is not None:
            return label
        # A renamed or customised build still puts the same widget in the same
        # place, so reach it by role rather than by name.
        dock = main.findChild(qt.QDockWidget, _PANEL_DOCK_NAME)
        widget = dock.titleBarWidget() if dock is not None else None
        return widget if hasattr(widget, "setPixmap") else None

    def _applyPanelBranding(self):
        """Swap the Slicer logo for the Bradensbay wordmark.

        The wordmark only -- no mark. The mark is already the module's icon in
        the selector immediately below, and stacking the two reads as two
        separate pieces of branding rather than one.
        """
        label = self._logoLabel()
        if label is None:
            return
        if self._slicerLogo is None:
            try:
                # Copied, not referenced: the label owns the pixmap it is
                # showing, and it is about to be showing a different one.
                self._slicerLogo = qt.QPixmap(label.pixmap)
            except Exception:
                self._slicerLogo = qt.QPixmap()
        wordmark = self._wordmarkPixmap()
        if wordmark is None:
            return
        label.setPixmap(wordmark)
        label.setToolTip("SegQueue14 {} -- Bradensbay".format(__version__))

    def _restorePanelBranding(self):
        """Give Slicer its logo back, on the way out of the module."""
        label = self._logoLabel()
        if label is None or self._slicerLogo is None:
            return
        try:
            if self._slicerLogo.isNull():
                label.clear()
            else:
                label.setPixmap(self._slicerLogo)
            label.setToolTip("")
        except Exception:
            pass

    def _wordmarkPixmap(self):
        """The wordmark for the current theme, scaled to the logo it replaces.

        Matching the original's pixel height and device pixel ratio is what
        keeps the title bar from changing size as the annotator moves between
        modules. Two assets rather than one recoloured: on a dark background the
        wordmark is white, not a lightened navy.
        """
        dark = False
        try:
            dark = slicer.app.palette().color(qt.QPalette.Window).lightness() < 128
        except Exception:
            pass
        path = os.path.join(_RESOURCES, "Icons",
                            "wordmark-dark.png" if dark else "wordmark-light.png")
        if not os.path.isfile(path):
            return None
        pixmap = qt.QPixmap(path)
        if pixmap.isNull():
            return None

        height, ratio = 0, 1.0
        original = self._slicerLogo
        if original is not None and not original.isNull():
            height = int(original.height())
            try:
                ratio = float(original.devicePixelRatio()) or 1.0
            except Exception:
                ratio = 1.0
        if height <= 0:
            # No logo to measure -- a customised build, or Qt handed back
            # nothing. 24 device pixels is the height Slicer's own logo uses.
            height, ratio = 24, 1.0

        pixmap = pixmap.scaledToHeight(height, qt.Qt.SmoothTransformation)
        try:
            pixmap.setDevicePixelRatio(ratio)
        except Exception:
            pass
        return pixmap

    def _buildLoginSection(self):
        box = ctk.ctkCollapsibleButton()
        box.text = "Server"
        self.layout.addWidget(box)
        form = qt.QFormLayout(box)
        self.loginBox = box

        self.serverEdit = qt.QLineEdit(initialServerUrl(slicer.util.settingsValue))
        self.serverEdit.setToolTip(
            "Base URL of the server (the same one as SegQueue). /api/v1 is added "
            "automatically; SegQueue14 uses its own /segqueue14 routes on it.")
        form.addRow("Server:", self.serverEdit)

        # Deliberately empty, and never pre-filled from settings: see
        # _SETTING_LEGACY_USER. Whoever is sitting here types who they are.
        self.userEdit = qt.QLineEdit()
        self.userEdit.setPlaceholderText("Your username")
        self.userEdit.setToolTip(
            "Not saved. Type it each session, so submissions are always "
            "attributed to whoever is actually at this machine.")
        self.userEdit.returnPressed.connect(self.onLogin)
        form.addRow("Username:", self.userEdit)

        self.passwordEdit = qt.QLineEdit()
        self.passwordEdit.setEchoMode(qt.QLineEdit.Password)
        self.passwordEdit.returnPressed.connect(self.onLogin)
        # Never persisted: on a shared machine, a remembered password means
        # every submission is attributed to whoever logged in last. The opt-in
        # saved login (D62) saves an API key instead, never this.
        self.passwordEdit.setToolTip(
            "Never saved. You log in once per Slicer session, unless you chose to "
            "stay logged in on this computer.")
        form.addRow("Password:", self.passwordEdit)

        self.loginButton = _primary(qt.QPushButton("Log in"))
        self.loginButton.clicked.connect(self.onLogin)
        # "and purge" was in the label to warn, and warned nobody: it is one
        # click behind a confirmation that spells out exactly what is deleted.
        self.logoutButton = qt.QPushButton("Log out")
        self.logoutButton.setToolTip(
            "Logs out and deletes every locally cached case.")
        self.logoutButton.clicked.connect(self.onLogout)
        row = qt.QHBoxLayout()
        row.addWidget(self.loginButton, 1)
        row.addWidget(self.logoutButton)
        form.addRow(row)

        statusRow = qt.QHBoxLayout()
        # Deliberately not word-wrapped. A wrapping label in a row with a
        # button gets the row's height from its unwrapped size hint, so the
        # second line was drawn below the row and clipped. It is kept short
        # instead, with the long form in the tooltip.
        self.statusLabel = qt.QLabel("Not logged in.")
        statusRow.addWidget(self.statusLabel, 1)
        # As in the live module: beside the status line, because "am I on the
        # current version?" is asked when there is no update banner.
        self.checkUpdateButton = _link(qt.QPushButton("Check for updates"))
        self.checkUpdateButton.setToolTip(
            "Asks GitHub whether a newer SegQueue14 has been published. Runs "
            "automatically when you open the module, at most a few times a day.")
        self.checkUpdateButton.clicked.connect(self.onCheckForUpdates)
        statusRow.addWidget(self.checkUpdateButton)
        form.addRow(statusRow)

        # D62: both opt-in, and both undone here.
        self.openAtStartupCheck = qt.QCheckBox(savedlogin.OPEN_AT_STARTUP)
        self.openAtStartupCheck.setToolTip(
            "Makes SegQueue the module Slicer shows when it starts. Untick to put "
            "back the module Slicer opened before.")
        self.openAtStartupCheck.setChecked(savedlogin.openAtStartupOn(self._settings()))
        self.openAtStartupCheck.toggled.connect(self.onOpenAtStartupToggled)
        form.addRow(self.openAtStartupCheck)

        self.forgetButton = _link(qt.QPushButton(savedlogin.FORGET_ME))
        self.forgetButton.setToolTip(
            "You are logged in automatically on this computer. This deletes the "
            "saved login (on the server too), logs out, and deletes every locally "
            "cached case.")
        self.forgetButton.clicked.connect(self.onForgetMe)
        form.addRow(self.forgetButton)

    def _buildCaseSection(self):
        box = ctk.ctkCollapsibleButton()
        box.text = "Case"
        self.layout.addWidget(box)
        layout = qt.QVBoxLayout(box)
        self.caseBox = box

        layout.setSpacing(8)

        self.nextButton = _primary(qt.QPushButton("Get next case"))
        self.nextButton.setToolTip(
            "Ask the server for your next assignment and download it.")
        self.nextButton.clicked.connect(self.onNextCase)
        layout.addWidget(self.nextButton)

        # Which case, and how long it has taken, on one line. They were two
        # rows with the notes box between them, which put the clock nowhere
        # near the case it was timing.
        headerRow = qt.QHBoxLayout()
        self.caseLabel = qt.QLabel("No case open.")
        self.caseLabel.setWordWrap(True)
        headerRow.addWidget(self.caseLabel, 1)

        self.timerLabel = _muted(qt.QLabel("--"))
        self.timerLabel.setToolTip("Time spent on the case that is open.")
        headerRow.addWidget(self.timerLabel)
        layout.addLayout(headerRow)

        # Only shown for rework, and now a tinted line rather than the framed
        # group box it used to be: the comment is a sentence, and a titled box
        # around one sentence took more of the panel than the sentence did.
        self.reworkLabel = _tint(qt.QLabel(), "warn")
        self.reworkLabel.setWordWrap(True)
        self.reworkLabel.setVisible(False)
        layout.addWidget(self.reworkLabel)

        self.notesBox = qt.QGroupBox("Case notes")
        notesLayout = qt.QVBoxLayout(self.notesBox)
        notesLayout.setContentsMargins(8, 6, 8, 6)
        notesLayout.setSpacing(6)

        # The opened submission's note from its annotator, for the reviewer. A
        # label of its own, not a block in the thread: the thread is re-rendered
        # on every refresh, and this is set once, on opening the submission. Plain
        # text, always: the note is the annotator's free text, never markup.
        self.annotatorNoteLabel = qt.QLabel()
        self.annotatorNoteLabel.setTextFormat(qt.Qt.PlainText)
        self.annotatorNoteLabel.setWordWrap(True)
        self.annotatorNoteLabel.setTextInteractionFlags(qt.Qt.TextSelectableByMouse)
        self.annotatorNoteLabel.setToolTip(
            "What the annotator wrote when they submitted this read.")
        self.annotatorNoteLabel.setVisible(False)
        notesLayout.addWidget(self.annotatorNoteLabel)

        self.notesBrowser = qt.QTextBrowser()
        self.notesBrowser.setMaximumHeight(150)
        self.notesBrowser.setOpenExternalLinks(True)
        # No frame: it is already inside the group box's frame, and two
        # nested borders is what made this corner of the panel look busiest.
        self.notesBrowser.setFrameShape(qt.QFrame.NoFrame)
        notesLayout.addWidget(self.notesBrowser)

        noteRow = qt.QHBoxLayout()
        self.noteInput = qt.QLineEdit()
        self.noteInput.setPlaceholderText(
            "Something the next person should know about this case")
        self.noteInput.setToolTip(
            "Everyone who works on this case sees this, with your name on it. "
            "Notes cannot be edited or deleted once posted. Your unposted text "
            "is saved with the case, so closing Slicer does not lose it, and "
            "goes to the reviewer with the case when you submit.")
        self.noteInput.setMaxLength(protocol.NOTE_MAX_CHARS)
        self.noteInput.returnPressed.connect(self.onPostNote)
        noteRow.addWidget(self.noteInput, 1)

        self.postNoteButton = qt.QPushButton("Post")
        self.postNoteButton.setToolTip(
            "Adds this to the thread now, for whoever opens the case next.")
        self.postNoteButton.clicked.connect(self.onPostNote)
        noteRow.addWidget(self.postNoteButton)
        notesLayout.addLayout(noteRow)

        layout.addWidget(self.notesBox)
        self._renderNotes([])

        self._buildMySubmissions(layout)

        self.progressBar = qt.QProgressBar()
        self.progressBar.setVisible(False)
        layout.addWidget(self.progressBar)

    def _buildMySubmissions(self, layout):
        """"My submissions" (protocol 20): one folded line at the foot of the Case
        section, and nothing more until it is opened. Opened, it lists the reads
        this annotator submitted that are not approved yet, newest first, each with
        a single Revise. Hidden when logged out and when the server is too old for
        it, so nobody is shown a list that can only fail.
        """
        box = ctk.ctkCollapsibleGroupBox()
        box.title = "My submissions"
        box.collapsed = True
        box.setVisible(False)
        box.setToolTip(
            "Your submitted cases that have not been approved yet. Revise takes one "
            "back and opens it from what you submitted.")
        self.mySubmissionsBox = box
        inner = qt.QVBoxLayout(box)
        inner.setContentsMargins(6, 4, 6, 4)
        inner.setSpacing(4)

        self.mySubmissionsTable = qt.QTableWidget()
        self.mySubmissionsTable.setColumnCount(3)
        self.mySubmissionsTable.setHorizontalHeaderLabels(
            ["Case", "Submitted (ET)", ""])
        _tidyTable(self.mySubmissionsTable, [120, 124, 64], 90)
        self.mySubmissionsTable.setSelectionMode(qt.QAbstractItemView.NoSelection)
        inner.addWidget(self.mySubmissionsTable)

        footer = qt.QHBoxLayout()
        self.mySubmissionsStatus = _muted(qt.QLabel(""))
        footer.addWidget(self.mySubmissionsStatus, 1)
        self.mySubmissionsMoreButton = _link(qt.QPushButton("Show more"))
        self.mySubmissionsMoreButton.setToolTip("Load the next, older submissions.")
        self.mySubmissionsMoreButton.clicked.connect(self.onMoreMySubmissions)
        self.mySubmissionsMoreButton.setVisible(False)
        footer.addWidget(self.mySubmissionsMoreButton)
        self.refreshMySubmissionsButton = _link(qt.QPushButton("Refresh"))
        self.refreshMySubmissionsButton.setToolTip("Reload the list.")
        self.refreshMySubmissionsButton.clicked.connect(self.onRefreshMySubmissions)
        footer.addWidget(self.refreshMySubmissionsButton)
        inner.addLayout(footer)

        # Fetched when opened, not at login: folded, it costs nothing.
        box.toggled.connect(self.onMySubmissionsToggled)
        self._mySubmissions = []
        self._mySubmissionsTotal = 0
        layout.addWidget(box)

    def _updateMySubmissionsVisible(self):
        """Shown only to a logged-in user on a server with protocol 20."""
        shown = self.logic is not None and self.logic.supportsRecall()
        self.mySubmissionsBox.setVisible(shown)
        if not shown:
            self._mySubmissions, self._mySubmissionsTotal = [], 0
            self._fillMySubmissions()
        elif not self.mySubmissionsBox.collapsed:
            self.onRefreshMySubmissions()

    def onMySubmissionsToggled(self, expanded):
        if expanded:
            self.onRefreshMySubmissions()

    def onRefreshMySubmissions(self):
        self._loadMySubmissions(append=False)

    def onMoreMySubmissions(self):
        self._loadMySubmissions(append=True)

    def _loadMySubmissions(self, append=False):
        if self.logic is None or not self.logic.supportsRecall():
            return
        offset = len(self._mySubmissions) if append else 0
        try:
            with _busy():
                rows, total = self.logic.mySubmissions(offset=offset)
        except SegQueueError as exc:
            self.mySubmissionsStatus.setText("Could not load the list.")
            self.mySubmissionsStatus.setToolTip(str(exc))
            return
        self._mySubmissions = (self._mySubmissions if append else []) + list(rows)
        self._mySubmissionsTotal = total
        self._fillMySubmissions()

    def _fillMySubmissions(self):
        table = self.mySubmissionsTable
        shown = _mySubmissionRows(self._mySubmissions)
        _emptyTable(table)
        table.setRowCount(len(shown))
        for row, (entry, cells) in enumerate(zip(self._mySubmissions, shown)):
            name, when, enabled, tip = cells
            for column, text in enumerate((name, when)):
                item = qt.QTableWidgetItem(text)
                item.setToolTip(tip)
                if not enabled:
                    item.setForeground(qt.QBrush(qt.QColor(_themeColours()["muted"])))
                table.setItem(row, column, item)
            button = _link(qt.QPushButton("Revise"))
            button.setEnabled(enabled)
            button.setToolTip(tip)
            button.clicked.connect(
                lambda _checked=False, a=entry.assignment_id: self.onRevise(a))
            table.setCellWidget(row, 2, button)
        if not shown:
            self.mySubmissionsStatus.setText("Nothing waiting for review.")
        else:
            self.mySubmissionsStatus.setText(
                "{} of {}".format(len(shown), self._mySubmissionsTotal)
                if self._mySubmissionsTotal > len(shown) else "")
        self.mySubmissionsStatus.setToolTip("")
        self.mySubmissionsMoreButton.setVisible(
            self._mySubmissionsTotal > len(shown))

    def onRevise(self, assignmentId):
        """Take the read back and open it from what was submitted. A refusal (a
        reviewer has it now, it was approved, another case is open) is the
        server's own sentence, and the list is reloaded to show why."""
        if self.logic.assignment is not None:
            slicer.util.errorDisplay(
                protocol.RECALL_MESSAGES[protocol.ERR_RECALL_HOLDING])
            return
        try:
            with _busy():
                assignment = self.logic.recall(assignmentId)
        except SegQueueError as exc:
            slicer.util.errorDisplay(str(exc))
            self.onRefreshMySubmissions()
            return
        self._openAssignment(assignment, recalled=True)
        self.onRefreshMySubmissions()

    def _buildEditorSection(self):
        box = ctk.ctkCollapsibleButton()
        box.text = "Segment Editor"
        self.layout.addWidget(box)
        layout = qt.QVBoxLayout(box)
        self.editorBox = box

        # Slicer's own editor widget, embedded rather than reimplemented. Every
        # effect, keyboard shortcut and undo behaviour an annotator learns here
        # is the one they would learn in the Segment Editor module, which is also
        # what every tutorial and every YouTube video shows.
        self._buildExtendedRow(layout)
        self._buildCopyParentRow(layout)

        # D51: before the editor is built, so Inverse cut is among its effects.
        registerInverseCutEffect()
        self.editorWidget = slicer.qMRMLSegmentEditorWidget()
        self.editorWidget.setMRMLScene(slicer.mrmlScene)
        self.editorWidget.setSegmentationNodeSelectorVisible(False)
        try:
            self.editorWidget.setSourceVolumeNodeSelectorVisible(False)
        except AttributeError:  # pragma: no cover - Slicer < 5.2 naming
            self.editorWidget.setMasterVolumeNodeSelectorVisible(False)
        # 0.25.4 (D39, D44, D52): every Segment Editor node the scene makes from now
        # on -- this one, Slicer's own Segment Editor module's, one made again
        # after a scene clear -- starts at "Allow overlap", not Slicer's
        # "Overwrite all", so a material painted inside an artery keeps both.
        overlap.allow_overlap_by_default(slicer.mrmlScene, slicer.vtkMRMLSegmentEditorNode)
        self.editorNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentEditorNode")
        overlap.allow_overlap(self.editorNode, slicer.vtkMRMLSegmentEditorNode)
        self.editorWidget.setMRMLSegmentEditorNode(self.editorNode)
        self._watchSelection(self.editorNode)
        layout.addWidget(self.editorWidget)

    def _buildCopyParentRow(self, layout):
        """*Copy from <parent>* (#406): shown while a branch class is selected for
        editing, in the annotator's panel and the reviewer's alike (both edit
        through this one editor). For SN, PDA and PLB a picker offers RCA or LCx,
        RCA first (D47 Q1). Hidden for the four vessels and the materials.

        Its space is kept while it is hidden (#426). It sits above the Segment
        Editor, and it is shown or hidden by a click in the editor's segment list.
        When it took its space only while shown, the list moved by its height
        under a mouse button still held, and the smallest movement before the
        release selected (and seeded, D52) the branch that had slid under the
        cursor instead of the one clicked."""
        self._copyParentFor = None
        self.copyParentRow = qt.QWidget()
        row = qt.QHBoxLayout(self.copyParentRow)
        row.setContentsMargins(0, 0, 0, 0)
        self.copyParentButton = qt.QPushButton(copyparent.button_text("LAD"))
        self.copyParentButton.connect("clicked()", self.onCopyFromParent)
        self.copyParentCombo = qt.QComboBox()
        self.copyParentCombo.setToolTip(
            "This branch can come off the RCA or the LCx: pick the one to copy from.")
        self.copyParentCombo.connect("currentIndexChanged(int)", self._showCopyParentText)
        row.addWidget(self.copyParentButton)
        row.addWidget(self.copyParentCombo)
        row.addStretch(1)
        _keepSpaceWhenHidden(self.copyParentRow)
        _keepSpaceWhenHidden(self.copyParentCombo)
        self.copyParentRow.setVisible(False)
        layout.addWidget(self.copyParentRow)

    def _copyParentTarget(self):
        """``(branch, parent)`` the button would copy, or ``(None, None)``."""
        branch = getattr(self, "_copyParentFor", None)
        if not branch or not self.copyParentCombo.count:
            return None, None
        return branch, self.copyParentCombo.currentText

    def _showCopyParentText(self, index=None):
        branch, parent = self._copyParentTarget()
        if branch:
            self.copyParentButton.setText(copyparent.button_text(parent))
            self.copyParentButton.setToolTip(copyparent.button_tooltip(branch, parent))

    def _updateCopyParent(self):
        """Show the button for the branch selected for editing, hide it otherwise.
        The picker goes back to the default parent only when the selection changes."""
        if getattr(self, "copyParentRow", None) is None:
            return
        logic = getattr(self, "logic", None)
        node, segmentId = selection.selected_segment(getattr(self, "editorNode", None))
        name = None
        if logic is not None and node is not None and node is logic.segmentationNode:
            segment = node.GetSegmentation().GetSegment(segmentId)
            name = segment.GetName() if segment is not None else None
        parents = copyparent.parents_for(name) if name else ()
        branch = name if parents else None
        if branch != self._copyParentFor:
            self._copyParentFor = branch
            self.copyParentCombo.blockSignals(True)
            self.copyParentCombo.clear()
            for parent in parents:
                self.copyParentCombo.addItem(parent)
            self.copyParentCombo.setCurrentIndex(0)
            self.copyParentCombo.blockSignals(False)
            self._showCopyParentText()
        self.copyParentCombo.setVisible(len(parents) > 1)
        self.copyParentRow.setVisible(bool(parents))

    def onCopyFromParent(self):
        """A press of *Copy from <parent>* (#406). An empty branch, an untouched
        seed copy (D51 d) or one already exactly the parent is replaced with no
        question; a branch with the annotator's own edits asks once: Replace, Add
        or Cancel. One undo step in the Segment Editor."""
        branch, parent = self._copyParentTarget()
        logic = self.logic
        if not branch or not parent or logic is None or logic.segmentationNode is None:
            return
        mode = copyparent.REPLACE
        if copyparent.asks(logic.branchState(branch, parent)):
            mode = self._askCopyMode(branch, parent)
            if mode is None:
                return
        # One undo step: the editor keeps the segmentation as it is now.
        self.editorWidget.saveStateForUndo()
        with _busy():
            logic.copyParentInto(branch, parent, mode)

    def _askCopyMode(self, branch, parent):
        """Replace, Add or Cancel, for a branch with edits: ``copyparent.REPLACE``,
        ``ADD`` or None."""
        box = qt.QMessageBox(slicer.util.mainWindow())
        box.setWindowTitle(copyparent.button_text(parent))
        box.setIcon(qt.QMessageBox.Question)
        box.setText(copyparent.question(branch, parent))
        replaceText, addText = copyparent.choice_labels(branch, parent)
        box.addButton(replaceText, qt.QMessageBox.AcceptRole)
        box.addButton(addText, qt.QMessageBox.AcceptRole)
        cancel = box.addButton(qt.QMessageBox.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec_()
        clicked = box.clickedButton()
        text = clicked.text if clicked is not None else ""
        return {replaceText: copyparent.REPLACE, addText: copyparent.ADD}.get(text)

    def _buildExtendedRow(self, layout):
        """The "Extended classes" toggle (D44), and per-group show/hide once on.

        Off by default and remembered per login: an annotator who does not use the
        extended classes keeps the familiar four. Under the toggle, the per-group
        show/hide (each class's hint in its group's tooltip) and one "complete"
        tick-box per branch group (D47 Q3); above it, the extended-mode note on a
        flagged case (D47 Q6). No paragraph of instructions (0.24.0): the panel
        stays short, and how to use the classes is in the annotator guide.
        """
        self.extendedModeLabel = qt.QLabel(labels.EXTENDED_MODE_NOTE)
        self.extendedModeLabel.setWordWrap(True)
        _tint(self.extendedModeLabel, "warn")
        self.extendedModeLabel.setVisible(False)
        layout.addWidget(self.extendedModeLabel)

        self.extendedCheck = qt.QCheckBox("Extended classes")
        self.extendedCheck.setToolTip(
            "Adds 17 optional classes: stent, calcified and non-calcified plaque, "
            "D1-D3, S1-S3, OM1-OM2, SN, conus, RMA, PDA, PLB and the ramus. The "
            "stent and plaque classes start empty. On a case with a vessel seed "
            "a branch becomes a copy of the seed the first time you select it, "
            "like the four; otherwise it stays empty. A branch left as an "
            "untouched seed copy is submitted empty. Turning this off only "
            "hides the classes: nothing is deleted, and turning it on shows them "
            "as they were. Your read is sent with all 21 classes if any of them "
            "has your work in it, a Complete box is ticked or the case asks for "
            "them, whether this is on or off.")
        self.extendedCheck.toggled.connect(self.onToggleExtended)
        layout.addWidget(self.extendedCheck)

        self.extendedBox = qt.QWidget()
        boxLayout = qt.QVBoxLayout(self.extendedBox)
        boxLayout.setContentsMargins(0, 0, 0, 0)
        boxLayout.setSpacing(4)
        row = qt.QHBoxLayout()
        row.addWidget(_muted(qt.QLabel("Show:")))
        self.groupChecks = {}
        hints = {d["name"]: d["hint"] for d in labels.segment_dicts()
                 + labels.extra_segment_dicts()}
        for group in labels.GROUPS:
            check = qt.QCheckBox(group)
            check.setChecked(True)
            check.setToolTip("\n".join(
                "{}: {}".format(name, hints.get(name, ""))
                for name in labels.DISPLAY_ORDER if labels.GROUP_OF.get(name) == group))
            check.toggled.connect(
                lambda on, group=group: self.logic.setGroupVisible(group, on))
            row.addWidget(check)
            self.groupChecks[group] = check
        row.addStretch(1)
        boxLayout.addLayout(row)

        self.extendedBox.setVisible(False)
        layout.addWidget(self.extendedBox)

    def _loadExtendedSetting(self, login):
        """Set the toggle from this login's saved choice (off if never set)."""
        self._login = login
        on = settingIsOn(qt.QSettings().value(extendedSettingKey(login), False))
        self.extendedCheck.blockSignals(True)
        self.extendedCheck.setChecked(on)
        self.extendedCheck.blockSignals(False)
        self.logic.extendedClasses = on
        self._updateExtendedBox()

    def _updateExtendedBox(self, resetShowTicks=True):
        """Show the group rows while the extended classes are on (D53: off hides
        them, and their rows); the extended-mode note on a flagged case (D47 Q6).
        The "Show" ticks are reset only for a
        newly opened read, never by the toggle, so they keep matching the classes
        they hid."""
        flagged = bool(self.logic.caseExtendedMode)
        self.extendedModeLabel.setVisible(flagged)
        self.extendedCheck.blockSignals(True)
        self.extendedCheck.setChecked(bool(self.logic.extendedOn()))
        self.extendedCheck.blockSignals(False)
        self.extendedBox.setVisible(bool(self.logic.extendedOn()))
        for check in self.groupChecks.values() if resetShowTicks else ():
            check.blockSignals(True)
            check.setChecked(True)
            check.blockSignals(False)

    def onToggleExtended(self, on):
        """Show or hide the extended classes, for this login and the open scene.

        D53: off only hides them -- the classes, their rows in the Segment
        Editor's list and the group rows here. It never removes, empties, refills
        or re-seeds a segment, and raises nothing. On adds whichever are missing
        (empty, D52) and shows the rest exactly as they were. What is submitted is
        decided at export by the work in them (``exportSubmission``), not here.

        On a case flagged for extended mode (D47 Q6) turning them off is still
        allowed: it is a request, not a rule (D38).
        """
        qt.QSettings().setValue(extendedSettingKey(getattr(self, "_login", "")), bool(on))
        self.logic.extendedClasses = bool(on)
        if not on:
            self.logic.caseExtendedMode = False
            self.logic.extendedWorkOpened = False
        if self.logic.segmentationNode is not None and (
                self.logic.assignment is not None or self._claimedSubmission):
            if on:
                # Added empty, always (D52): quick. On the annotator's own seeded
                # case a branch gets its copy of the seed on its first selection
                # (_onClassSelected); materials and a reviewer's never (D51 b).
                # An existing class is never touched (addExtendedClasses skips it).
                self.logic.addExtendedClasses()
                self.logic.setExtendedShown(True)
            else:
                self._deselectExtended()
                self.logic.setExtendedShown(False)
            self._applyExtendedRows()
        self._updateExtendedBox(resetShowTicks=False)

    def _deselectExtended(self):
        """Before the extended classes are hidden: an extended class selected for
        editing is deselected, so no stroke lands in a class that is not shown."""
        node = getattr(self, "editorNode", None)
        if node is None:
            return
        try:
            selected = node.GetSelectedSegmentID()
        except Exception:
            return
        if selected and selected in self.logic.extendedSegmentIds():
            node.SetSelectedSegmentID("")

    def _applyExtendedRows(self):
        """Hide the extended classes' rows in the Segment Editor's segment lists
        while the classes are off (D53), and show them while on. Rows only: the
        segments and their voxels stay in the scene."""
        editor = getattr(self, "editorWidget", None)
        if editor is None:
            return
        hidden = ([] if self.logic.extendedOn() or self.logic.segmentationNode is None
                  else self.logic.extendedSegmentIds())
        try:
            tables = slicer.util.findChildren(editor, className="qMRMLSegmentsTableView")
        except Exception:
            return
        for table in tables:
            try:
                if table.segmentationNode() is None:
                    continue        # not bound to a case: nothing to filter
                table.setHideSegments(hidden)
            except Exception:  # pragma: no cover - a Slicer without the filter
                pass

    def _applyExtendedView(self):
        """For a read just opened (own case, draft, reviewer): with the extended
        classes off, hide them and their rows (D53); with them on, show the rows.
        Never changes a voxel."""
        if not self.logic.extendedOn():
            self._deselectExtended()
            self.logic.setExtendedShown(False)
        self._applyExtendedRows()

    def _buildSubmitSection(self):
        box = ctk.ctkCollapsibleButton()
        box.text = "Submit"
        self.layout.addWidget(box)
        layout = qt.QVBoxLayout(box)

        layout.setSpacing(8)

        # There is no note box here any more. There were two -- one in "Case
        # notes" for the thread and one here for the reviewer -- so writing a
        # sentence meant first deciding which of them it belonged in, and it
        # was written in whichever happened to be nearer. One box now, in
        # "Case notes", and whatever is still typed in it when the case is
        # submitted travels with the submission too.
        self.submitButton = _primary(qt.QPushButton("Submit case"))
        self.submitButton.setToolTip(
            "Uploads the segmentation and deletes the local copy. Anything "
            "typed in 'Case notes' goes with it, for the reviewer.")
        self.submitButton.clicked.connect(self.onSubmit)
        layout.addWidget(self.submitButton)

        row = qt.QHBoxLayout()
        self.saveButton = qt.QPushButton("Save draft")
        self.saveButton.setToolTip(
            "Drafts also save automatically every {} minutes.".format(
                AUTOSAVE_SECONDS // 60))
        self.saveButton.clicked.connect(self.onSaveDraft)
        row.addWidget(self.saveButton)

        # Its label and tooltip follow the open case: see _updateReleaseButton.
        releaseText, releaseTip, _ = _releaseWording(None)
        self.releaseButton = qt.QPushButton(releaseText)
        self.releaseButton.setToolTip(releaseTip)
        self.releaseButton.clicked.connect(self.onRelease)
        row.addWidget(self.releaseButton)
        layout.addLayout(row)

        # Named for what it says now. It was "problemsLabel" and carried the
        # validation findings; those are gone, and all it reports is whether
        # the draft went to disk.
        self.saveStatusLabel = _muted(qt.QLabel())
        self.saveStatusLabel.setWordWrap(True)
        layout.addWidget(self.saveStatusLabel)

    def _buildReviewSection(self):
        """The submission viewer: every case, what happened to it, and what to do.

        It replaced a review *queue*, which showed only the sampled fraction
        awaiting a verdict and could not answer the question reviewers actually
        arrive with -- where is case s0042, and who has it. So this lists every
        case in the project, assigned or not, submitted or not, finished or not.

        Two tables rather than one. The top one is cases; selecting a case fills
        the bottom one with every submission ever made against it, because
        submissions are append-only and "what did they send the first time?" is
        a question worth being able to answer months later.
        """
        box = ctk.ctkCollapsibleButton()
        box.text = "Submissions"
        box.collapsed = True
        # Hidden until the server confirms the role, so an annotator never sees
        # a section that would only ever tell them they are not allowed.
        box.setVisible(False)
        self.layout.addWidget(box)
        self.reviewBox = box
        layout = qt.QVBoxLayout(box)
        layout.setSpacing(8)

        # The filter first and wide, the refresh after it: choosing what to
        # look at is the thing done on arrival, and reloading is the thing
        # done when in doubt.
        controls = qt.QHBoxLayout()
        self.reviewFilter = qt.QComboBox()
        # The order is the lifecycle, so the list reads as a progression rather
        # than as an alphabetised set of jargon. Looked up by index, so the
        # groups of states never pass through Qt's item data.
        for label, _states in REVIEW_FILTERS:
            self.reviewFilter.addItem(label)
        self.reviewFilter.setToolTip(
            "Narrow the list to the reads in one stage. "
            "'Unassigned' is the cases nobody has been given yet.")
        self.reviewFilter.currentIndexChanged.connect(
            lambda _index: self.onRefreshReview())
        controls.addWidget(self.reviewFilter, 1)

        self.refreshReviewButton = qt.QPushButton("Refresh")
        self.refreshReviewButton.setToolTip("Reload the case list.")
        self.refreshReviewButton.clicked.connect(self.onRefreshReview)
        controls.addWidget(self.refreshReviewButton)
        layout.addLayout(controls)

        # Search and "Defect only" (protocol 21): one quiet line under the filter.
        # Both narrow the loaded list at once (every case is loaded, every page),
        # and neither changes the order: newest submission first.
        search = qt.QHBoxLayout()
        self.reviewSearch = qt.QLineEdit()
        self.reviewSearch.setPlaceholderText("Search cases by name")
        self.reviewSearch.setClearButtonEnabled(True)
        self.reviewSearch.setToolTip(
            "Show only the cases whose name contains this (any case).")
        self.reviewSearch.textChanged.connect(lambda _text: self._applyReviewSearch())
        search.addWidget(self.reviewSearch, 1)
        self.defectOnlyCheck = qt.QCheckBox("Defect only")
        self.defectOnlyCheck.setToolTip(
            "Show only the cases marked defect: never given to an annotator until "
            "they are unmarked.")
        self.defectOnlyCheck.toggled.connect(lambda _on: self._applyReviewSearch())
        # Hidden until a server that has defect cases (protocol 21) is logged in to.
        self.defectOnlyCheck.setVisible(False)
        search.addWidget(self.defectOnlyCheck)
        layout.addLayout(search)

        self.reviewTable = qt.QTableWidget()
        # Five columns rather than the original seven, because the dock is
        # narrow and the case name is the one thing every row is looked up
        # by -- it gets whatever width it needs and the rest give way.
        #
        # "Attempt" was a column of its own and read "1" on almost every
        # row; it is a suffix on the state now, and only when it is not the
        # first attempt, which is the only time anybody looks for it.
        # "Flags" held whole sentences -- "mean Dice 0.62 against the
        # reference" -- in forty pixels, so it was never once readable. It
        # is a mark against the state and the sentence in the row's tooltip.
        self.reviewTable.setColumnCount(5)
        self.reviewTable.setHorizontalHeaderLabels(
            ["Case", "Annotator", "State", "Submitted (ET)", "#"])
        # "#" rather than "Subs": the column holds a single digit, and the word
        # was forty pixels wide to label it -- forty the case name wanted.
        header = self.reviewTable.horizontalHeaderItem(4)
        if header is not None:
            header.setToolTip("How many submissions have been made on this case.")
        _tidyTable(self.reviewTable, [104, 70, 110, 124, 26], 190)
        self.reviewTable.itemSelectionChanged.connect(self.onReviewRowChanged)
        layout.addWidget(self.reviewTable)

        # Under the list: how many cases it shows, and the defect mark for the
        # selected one (protocol 21) -- a link, as it is a rare, deliberate act.
        footer = qt.QHBoxLayout()
        self.reviewCountLabel = _muted(qt.QLabel(""))
        footer.addWidget(self.reviewCountLabel, 1)
        self.defectButton = _link(qt.QPushButton("Mark defect\u2026"))
        self.defectButton.setToolTip(
            "Marks the selected case defect: it keeps all its data but is never "
            "given to an annotator until it is unmarked. Whoever holds it keeps it.")
        self.defectButton.clicked.connect(self.onToggleDefect)
        self.defectButton.setVisible(False)
        footer.addWidget(self.defectButton)
        layout.addLayout(footer)

        self.historyTable = qt.QTableWidget()
        self.historyTable.setColumnCount(5)
        self.historyTable.setHorizontalHeaderLabels(
            ["When (ET)", "Author", "Role", "Attempt", "Dice"])
        _tidyTable(self.historyTable, [124, 72, 62, 48, 50], 110)
        layout.addWidget(self.historyTable)

        openRow = qt.QHBoxLayout()
        self.openReviewButton = _primary(qt.QPushButton("Open submission"))
        self.openReviewButton.setToolTip(
            "Loads the volume and that segmentation into the scene. Picks the "
            "highlighted row in the history table, or the case's latest "
            "submission if none is highlighted.")
        self.openReviewButton.clicked.connect(self.onOpenReview)
        openRow.addWidget(self.openReviewButton, 1)

        layout.addLayout(openRow)

        self.referenceButton = qt.QPushButton("Show ImageCAS-X reference")
        self.referenceButton.setToolTip(
            "Loads the case's ImageCAS-X segmentation beside what is open, as "
            "outlines in its own segmentation, to see what the automatic score "
            "was measured against.")
        self.referenceButton.clicked.connect(self.onShowReference)
        layout.addWidget(self.referenceButton)

        self._buildCompareSection(layout)

        self.reviewStatusLabel = qt.QLabel()
        self.reviewStatusLabel.setWordWrap(True)
        layout.addWidget(self.reviewStatusLabel)

        # -- deciding
        #
        # Three verdict buttons and the assignment controls used to run down
        # the panel as one column of equally-weighted rows, which gave no clue
        # that the first three act on the submission that is open and the last
        # acts on the row that is selected. They are two groups, so they are
        # drawn as two, each under what it operates on.
        layout.addWidget(_separator())
        layout.addWidget(_caption(
            "What to do with the submission that is open."))

        row = qt.QHBoxLayout()
        self.approveButton = qt.QPushButton("Approve")
        self.approveButton.setToolTip(
            "Accept this submission as it stands. Approval is the only state "
            "the training export selects.")
        self.approveButton.clicked.connect(lambda: self.onVerdict("approve"))
        row.addWidget(self.approveButton)

        self.reviseButton = qt.QPushButton("Save changes && approve")
        self.reviseButton.setToolTip(
            "Upload what is now in the scene as your own corrected version and "
            "approve it. The annotator's submission is kept exactly as they "
            "sent it; yours is stored beside it, credited to you.")
        self.reviseButton.clicked.connect(self.onReviseSubmission)
        row.addWidget(self.reviseButton)

        self.poolButton = qt.QPushButton("Return to pool")
        self.poolButton.setToolTip(
            "Give the case back to the pool for another annotator. The "
            "submission stays on record.")
        self.poolButton.clicked.connect(self.onReturnToPool)
        row.addWidget(self.poolButton)
        layout.addLayout(row)

        # -- handing work out
        layout.addWidget(_separator())
        layout.addWidget(_caption(
            "Give the selected case to someone. The count beside each name is "
            "what they are already holding."))
        assignRow = qt.QHBoxLayout()
        self.annotatorCombo = qt.QComboBox()
        self.annotatorCombo.setToolTip(
            "Annotators, with how many cases each has open. Refreshed with the "
            "case list.")
        assignRow.addWidget(self.annotatorCombo, 1)

        self.assignButton = qt.QPushButton("Assign case")
        self.assignButton.setToolTip(
            "Hands the selected case to the chosen annotator straight away, "
            "without waiting for them to ask for one. Refused if the case is "
            "retired, already out, or has been theirs before.")
        self.assignButton.clicked.connect(self.onAssignCase)
        assignRow.addWidget(self.assignButton)
        layout.addLayout(assignRow)

    # -------------------------------------------- logins and live sessions (D63)

    def _buildActivitySection(self):
        """"Logins and live sessions" (D63, protocol 22), for reviewers.

        One row per annotator: online now, last login, last active, time active
        and online, cases opened, submissions and the case open now. Selecting one
        lists every case they opened -- with "Open draft (not submitted)" where a
        draft is on the server -- and their sessions. Fetched when the section is
        opened and on Refresh only: folded, it never polls.
        """
        box = ctk.ctkCollapsibleButton()
        box.text = "Logins and live sessions"
        box.collapsed = True
        box.setVisible(False)
        self.layout.addWidget(box)
        self.activityBox = box
        layout = qt.QVBoxLayout(box)
        layout.setSpacing(6)

        top = qt.QHBoxLayout()
        self.activityStatus = _muted(qt.QLabel(""))
        top.addWidget(self.activityStatus, 1)
        self.refreshActivityButton = qt.QPushButton("Refresh")
        self.refreshActivityButton.setToolTip(
            "Reload. The list is fetched when this section is opened and when you "
            "press Refresh, never in the background.")
        self.refreshActivityButton.clicked.connect(self.onRefreshActivity)
        top.addWidget(self.refreshActivityButton)
        layout.addLayout(top)

        self.activityTable = qt.QTableWidget()
        headers = [h for h, _, _ in activitylog.ANNOTATOR_COLUMNS]
        self.activityTable.setColumnCount(len(headers))
        self.activityTable.setHorizontalHeaderLabels(headers)
        _tidyTable(self.activityTable, [18, 90, 128, 128, 80, 80, 80, 60, 60, 120], 140)
        self.activityTable.setSelectionBehavior(qt.QAbstractItemView.SelectRows)
        self.activityTable.setSelectionMode(qt.QAbstractItemView.SingleSelection)
        self.activityTable.setToolTip(
            "Click a column header to sort by it; click it again to reverse. Times "
            "are US Eastern; the week starts Monday 00:00.")
        self.activityTable.horizontalHeader().sectionClicked.connect(
            self.onActivitySort)
        self.activityTable.itemSelectionChanged.connect(self.onActivitySelected)
        layout.addWidget(self.activityTable)

        layout.addWidget(_caption("Every case the selected annotator opened."))
        self.activityCasesTable = qt.QTableWidget()
        self.activityCasesTable.setColumnCount(len(activitylog.CASE_COLUMNS))
        self.activityCasesTable.setHorizontalHeaderLabels(list(activitylog.CASE_COLUMNS))
        _tidyTable(self.activityCasesTable, [120, 128, 128, 44, 64, 80, 150], 110)
        self.activityCasesTable.setSelectionMode(qt.QAbstractItemView.NoSelection)
        layout.addWidget(self.activityCasesTable)

        layout.addWidget(_caption("Their sessions, newest first."))
        self.activitySessionsTable = qt.QTableWidget()
        self.activitySessionsTable.setColumnCount(len(activitylog.SESSION_COLUMNS))
        self.activitySessionsTable.setHorizontalHeaderLabels(
            list(activitylog.SESSION_COLUMNS))
        _tidyTable(self.activitySessionsTable, [128, 128, 70, 70], 90)
        self.activitySessionsTable.setSelectionMode(qt.QAbstractItemView.NoSelection)
        layout.addWidget(self.activitySessionsTable)

        self.draftLabel = qt.QLabel("")
        self.draftLabel.setWordWrap(True)
        self.draftLabel.setVisible(False)
        layout.addWidget(self.draftLabel)

        box.toggled.connect(self.onActivityToggled)

    def _updateActivityVisible(self, reviewer=None):
        """Shown only to a reviewer on a protocol-22 server (D63)."""
        if reviewer is None:
            reviewer = not self.reviewBox.isHidden()
        shown = bool(reviewer and self.logic is not None and self.logic.supportsActivity())
        self.activityBox.setVisible(shown)
        if not shown:
            self._activityRows, self._activityCases = [], []
            self.activityTable.setRowCount(0)
            self.activityCasesTable.setRowCount(0)
            self.activitySessionsTable.setRowCount(0)
            self.activityStatus.setText("")
        elif not self.activityBox.collapsed:
            self.onRefreshActivity()

    def onActivityToggled(self, expanded):
        if expanded:
            self.onRefreshActivity()

    def onRefreshActivity(self):
        if self.logic is None or not self.logic.supportsActivity():
            return
        selected = self._selectedActivityLogin()
        with _busy():
            try:
                self._activityRows = self.logic.client.activityAnnotators()
            except SegQueueError as exc:
                self.activityStatus.setText("Could not load: {}".format(exc))
                return
        online = sum(1 for r in self._activityRows if r.online_now)
        self.activityStatus.setText("{} annotators, {} online now".format(
            len(self._activityRows), online))
        self._fillActivityTable(selected)

    def onActivitySort(self, column):
        current, descending = self._activitySort
        self._activitySort = (column, not descending if column == current else False)
        self._fillActivityTable(self._selectedActivityLogin())

    def _fillActivityTable(self, selectLogin=""):
        column, descending = self._activitySort
        rows = activitylog.sort_annotators(self._activityRows, column, descending)
        self._activityRows = rows
        table = self.activityTable
        table.blockSignals(True)
        table.clearSelection()
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, text in enumerate(activitylog.annotator_cells(row)):
                item = qt.QTableWidgetItem(text)
                if c == 0:
                    item.setToolTip("Online now" if row.online_now else "Not online")
                    if row.online_now:
                        item.setForeground(qt.QBrush(qt.QColor("#2e7d32")))
                table.setItem(r, c, item)
        table.blockSignals(False)
        index = next((i for i, row in enumerate(rows) if row.login == selectLogin), -1)
        if index >= 0:
            table.selectRow(index)
        else:
            self.onActivitySelected()

    def _selectedActivityLogin(self):
        rows = self.activityTable.selectionModel().selectedRows()
        if not rows:
            return ""
        index = rows[0].row()
        return self._activityRows[index].login if 0 <= index < len(self._activityRows) else ""

    def onActivitySelected(self):
        login = self._selectedActivityLogin()
        self._activityCases = []
        sessions = []
        if login and self.logic is not None and self.logic.supportsActivity():
            try:
                detail = self.logic.client.activityAnnotator(login)
                self._activityCases, _ = detail["cases"]
                sessions, _ = detail["sessions"]
            except SegQueueError as exc:
                self.activityStatus.setText("Could not load {}: {}".format(login, exc))
        self._fillActivityCases()
        table = self.activitySessionsTable
        table.setRowCount(len(sessions))
        for r, session in enumerate(sessions):
            for c, text in enumerate(activitylog.session_cells(session)):
                table.setItem(r, c, qt.QTableWidgetItem(text))

    def _fillActivityCases(self):
        table = self.activityCasesTable
        last = len(activitylog.CASE_COLUMNS) - 1
        _emptyTable(table)
        table.setRowCount(len(self._activityCases))
        for r, case in enumerate(self._activityCases):
            for c, text in enumerate(activitylog.case_cells(case)):
                table.setItem(r, c, qt.QTableWidgetItem(text))
            if activitylog.draft_openable(case):
                button = _link(qt.QPushButton("Open draft (not submitted)"))
                button.setToolTip(
                    "Loads the annotator's latest saved draft and the CT, read-only. "
                    "Nothing is submitted, scored or written back.")
                button.clicked.connect(
                    lambda _checked=False, index=r: self.onOpenDraft(index))
                table.setCellWidget(r, last, button)
            else:
                table.setItem(r, last, qt.QTableWidgetItem(""))

    def onOpenDraft(self, index):
        """Load an annotator's latest draft and its CT, read-only (D63): no
        submit, no score, and the Segment Editor stays disabled."""
        if not 0 <= index < len(self._activityCases):
            return
        case = self._activityCases[index]
        if self.logic.assignment is not None:
            slicer.util.errorDisplay(
                "You have a case of your own open. Submit it or give it back "
                "before opening a draft -- opening it clears the scene.")
            return
        with _busy():
            try:
                volumePath, draftPath, info = self.logic.fetchDraft(case)
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return
            self._endReview()
            if not self._loadReviewScene(volumePath, draftPath, {}, what="draft"):
                return
        self._viewingDraft = info
        label = activitylog.draft_label(info.saved_at)
        self.draftLabel.setText("<b>{}</b>: {} by {}".format(
            _escape(label), _escape(info.case_name or case.case_name),
            _escape(info.login)))
        self.draftLabel.setVisible(True)
        self.reviewStatusLabel.setText("<b>{}</b>".format(_escape(label)))
        self._updateReviewEnabled()
        self._updateEnabled()

    # ------------------------------------------------- compare reads (#335)

    def _buildCompareSection(self, layout):
        """Several annotators' reads of one case on top of one another, read-only.

        Under the case it compares, beside "Open submission": it is another way
        of looking at the selected case's history, and like the reference it never
        becomes what is reviewed -- nothing here claims, decides or uploads.
        """
        layout.addWidget(_separator())
        layout.addWidget(_caption(
            "Two or more annotators' reads of the selected case, together in the "
            "same scene and read-only."))
        row = qt.QHBoxLayout()
        self.compareButton = qt.QPushButton("Compare reads")
        self.compareButton.setToolTip(
            "Loads every annotator read of the selected case onto its CT, each in "
            "its own colour, and an agreement map of two of them. Nothing is "
            "claimed, changed or uploaded.")
        self.compareButton.clicked.connect(self.onCompareReads)
        row.addWidget(self.compareButton, 1)
        self.includeReopenedCheck = qt.QCheckBox("Include reopened")
        self.includeReopenedCheck.setToolTip(
            "Also offer reads reopened for their annotator's own revision (#315) "
            "and earlier attempts a resubmission replaced. Left out by default, "
            "as the pair score leaves them out.")
        self.includeReopenedCheck.toggled.connect(
            lambda _on: self._updateReviewEnabled())
        row.addWidget(self.includeReopenedCheck)
        layout.addLayout(row)

        frame = qt.QFrame()
        frame.setVisible(False)
        self.compareFrame = frame
        form = qt.QFormLayout(frame)

        self.compareModeCombo = qt.QComboBox()
        for label, _mode in COMPARE_MODES:
            self.compareModeCombo.addItem(label)
        self.compareModeCombo.setToolTip(
            "Side by side: each read in its own colour, outlined in the slices. "
            "Agreement map: the voxels in both reads, in the first only and in "
            "the second only, per class.")
        self.compareModeCombo.currentIndexChanged.connect(self.onCompareModeChanged)
        form.addRow("Show:", self.compareModeCombo)

        readsBox = qt.QWidget()
        self.compareReadsLayout = qt.QGridLayout(readsBox)
        self.compareReadsLayout.setContentsMargins(0, 0, 0, 0)
        form.addRow("Reads:", readsBox)

        pair = qt.QHBoxLayout()
        self.compareACombo = qt.QComboBox()
        self.compareBCombo = qt.QComboBox()
        for combo in (self.compareACombo, self.compareBCombo):
            combo.setToolTip("The two reads the agreement map compares.")
            combo.currentIndexChanged.connect(self.onComparePairChanged)
        pair.addWidget(self.compareACombo, 1)
        pair.addWidget(qt.QLabel("vs"))
        pair.addWidget(self.compareBCombo, 1)
        form.addRow("Agreement:", pair)

        self.compareClassCombo = qt.QComboBox()
        self.compareClassCombo.setToolTip("One class of the agreement map, or all.")
        self.compareClassCombo.currentIndexChanged.connect(self.onCompareClassChanged)
        form.addRow("Class:", self.compareClassCombo)

        self.compareSummary = qt.QLabel()
        self.compareSummary.setWordWrap(True)
        self.compareSummary.setTextInteractionFlags(qt.Qt.TextSelectableByMouse)
        form.addRow(self.compareSummary)

        buttons = qt.QHBoxLayout()
        self.compareReviseButton = qt.QPushButton("Open first read for revision")
        self.compareReviseButton.setToolTip(
            "Closes the comparison and opens the first read of the pair as "
            "\"Open submission\" does, to correct it in the Segment Editor.")
        self.compareReviseButton.clicked.connect(self.onCompareOpenForRevision)
        buttons.addWidget(self.compareReviseButton, 1)
        self.compareCloseButton = qt.QPushButton("Close comparison")
        self.compareCloseButton.clicked.connect(self.onCloseComparison)
        buttons.addWidget(self.compareCloseButton)
        form.addRow(buttons)
        layout.addWidget(frame)

    def _comparableReads(self):
        if compare is None:
            return []
        return compare.comparable_reads(self._historyRows,
                                        bool(self.includeReopenedCheck.checked))

    def onCompareReads(self):
        """Download the selected case's annotator reads and load them together."""
        case, _assignment = self._selectedReviewRow()
        if case is None:
            slicer.util.errorDisplay("Select a case first.")
            return
        if self.logic.assignment is not None:
            slicer.util.errorDisplay(
                "You have a case of your own open. Submit it or give it back "
                "first -- comparing reads clears the scene.")
            return
        reads = self._comparableReads()
        if len(reads) < 2:
            slicer.util.errorDisplay(
                "This case has fewer than two annotator reads to compare.")
            return

        directory = os.path.join(self.logic.reviewDir(), "compare")
        shutil.rmtree(directory, ignore_errors=True)
        os.makedirs(directory, exist_ok=True)
        with _busy():
            volumePath = os.path.join(
                directory, _safeName(reads[0].get("volumeName"), "volume.nrrd"))
            try:
                self.logic.client.downloadReviewFile(
                    reads[0]["submissionId"], "volume", volumePath)
                for read in reads:
                    read["label"] = compare.read_label(read)
                    read["path"] = os.path.join(directory, "{}_{}".format(
                        read["key"], _safeName(read.get("submissionName"),
                                               "submission.seg.nrrd")))
                    self.logic.client.downloadReviewFile(
                        read["submissionId"], "download", read["path"])
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return
            volumePath = self.logic.correctSuffix(volumePath)
            try:
                self.logic.loadComparison(volumePath, reads)
            except Exception:
                slicer.util.errorDisplay(
                    "The reads downloaded but could not be compared:\n\n"
                    + traceback.format_exc())
                return
            slicer.app.layoutManager().setLayout(
                slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
            self.logic.centre3d()

        # Read-only: nothing is open for review, so nothing can be revised or
        # approved from this scene by accident.
        self._endReview()
        self._fillComparePanel(reads)
        self.reviewStatusLabel.setText(
            "Comparing {} reads of <b>{}</b>, read-only.".format(
                len(reads), _escape(case.get("caseName", ""))))
        self._updateEnabled()
        self._updateReviewEnabled()

    def _fillComparePanel(self, reads):
        """The per-read rows, the pair pickers and the class list for ``reads``."""
        self._compareSyncing = True
        try:
            self._compareReads = list(reads)
            for widget in self._compareReadWidgets:
                widget.setParent(None)
            self._compareReadWidgets = []
            for row, read in enumerate(reads):
                key = read["key"]
                check = qt.QCheckBox(read["label"])
                check.checked = True
                colour = compare.read_colour(key)
                check.setStyleSheet("QCheckBox {{ color: rgb({},{},{}); }}".format(
                    *(int(255 * c) for c in colour)))
                check.toggled.connect(
                    lambda on, key=key: self.logic.setReadVisible(key, on))
                slider = qt.QSlider(qt.Qt.Horizontal)
                slider.setRange(0, 100)
                slider.setValue(100)
                slider.setToolTip("Opacity of read {}.".format(key))
                slider.valueChanged.connect(
                    lambda value, key=key: self.logic.setReadOpacity(key, value / 100.0))
                self.compareReadsLayout.addWidget(check, row, 0)
                self.compareReadsLayout.addWidget(slider, row, 1)
                self._compareReadWidgets += [check, slider]
            for combo in (self.compareACombo, self.compareBCombo):
                combo.clear()
                for read in reads:
                    combo.addItem(read["label"])
            self.compareACombo.setCurrentIndex(0)
            self.compareBCombo.setCurrentIndex(1)
            self.compareModeCombo.setCurrentIndex(0)
        finally:
            self._compareSyncing = False
        self._fillCompareClasses()
        self.compareFrame.setVisible(True)

    def _fillCompareClasses(self):
        state = self.logic.comparison if self.logic is not None else None
        result = (state or {}).get("result")
        self._compareSyncing = True
        try:
            self.compareClassCombo.clear()
            if result is not None:
                self.compareClassCombo.addItem(compare.ALL_CLASSES)
                for name in result["names"]:
                    self.compareClassCombo.addItem(name)
                index = self.compareClassCombo.findText(state["selected"])
                self.compareClassCombo.setCurrentIndex(max(0, index))
        finally:
            self._compareSyncing = False
        self._updateCompareSummary()

    def _updateCompareSummary(self):
        state = self.logic.comparison if self.logic is not None else None
        if not state or not state.get("result"):
            self.compareSummary.setText("")
            return
        keyA, keyB = state["pair"]
        result = state["result"]
        head = ("<b>{} vs {}</b> -- {}".format(
            keyA, keyB, "class by class (both reads extended)"
            if result["mode"] == compare.MODE_CLASSES
            else "the four vessels, extended classes collapsed into them"))
        lines = compare.summary_lines(result, state["selected"])
        self.compareSummary.setText(head + "<br>" + "<br>".join(_escape(line) for line in lines))
        self.compareReviseButton.setText("Open {} for revision".format(keyA))

    def onCompareModeChanged(self, index=None):
        if self._compareSyncing or self.logic is None:
            return
        index = self.compareModeCombo.currentIndex
        mode = COMPARE_MODES[index][1] if 0 <= index < len(COMPARE_MODES) else "side"
        self.logic.setCompareMode(mode)

    def onComparePairChanged(self, index=None):
        if self._compareSyncing or self.logic is None or self.logic.comparison is None:
            return
        a, b = self.compareACombo.currentIndex, self.compareBCombo.currentIndex
        if not (0 <= a < len(self._compareReads) and 0 <= b < len(self._compareReads)):
            return
        if a == b:
            self.compareSummary.setText("Pick two different reads.")
            return
        with _busy():
            self.logic.setAgreementPair(self._compareReads[a]["key"],
                                        self._compareReads[b]["key"])
        self._fillCompareClasses()

    def onCompareClassChanged(self, index=None):
        if self._compareSyncing or self.logic is None:
            return
        self.logic.setAgreementClass(self.compareClassCombo.currentText)
        self._updateCompareSummary()

    def onCompareOpenForRevision(self):
        """The first read of the pair, opened through the ordinary review flow."""
        state = self.logic.comparison if self.logic is not None else None
        if not state or not state.get("pair"):
            return
        submissionId = state["reads"][state["pair"][0]]["read"].get("submissionId")
        row = next((i for i, entry in enumerate(self._historyRows)
                    if entry.get("submissionId") == submissionId), -1)
        if row < 0:
            slicer.util.errorDisplay("That read is no longer in the case's history.")
            return
        self.onCloseComparison()
        self.historyTable.setCurrentCell(row, 0)
        self.onOpenReview()

    def onCloseComparison(self):
        if self.logic is not None:
            self.logic.closeComparison()
        self._compareReads = []
        for widget in self._compareReadWidgets:
            widget.setParent(None)
        self._compareReadWidgets = []
        self.compareFrame.setVisible(False)
        self._updateReviewEnabled()

    # ------------------------------------------------------ submission viewer

    def onRefreshReview(self):
        """Reload the case list. Cheap enough to be the answer to most doubts."""
        if self.logic is None or self.logic.client is None:
            return
        index = self.reviewFilter.currentIndex
        states = REVIEW_FILTERS[index][1] if 0 <= index < len(REVIEW_FILTERS) else None
        with _busy():
            try:
                self._reviewCases, self._reviewRows = _reviewListing(
                    self.logic.client, states)
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return

        self.reviewTable.setRowCount(len(self._reviewRows))
        for index, (case, assignment) in enumerate(self._reviewRows):
            assignment = assignment or {}
            attempt = assignment.get("attempt")
            state = assignment.get("state", "") or "unassigned"
            try:
                if int(attempt) > 1:
                    state = "{} #{}".format(state, int(attempt))
            except (TypeError, ValueError):
                pass
            flagged = assignment.get("flagged") or []
            if flagged:
                state = "\u26a0 " + state
            defect = bool(case.get("defect"))
            if defect:
                state = "Defect \u00b7 " + state
            cells = [
                case.get("caseName", ""),
                assignment.get("annotator", "") or "--",
                state,
                # When it was submitted, in US Eastern time (#280): the list is
                # sorted by it, newest first, so it is shown in full.
                _easternTime(assignment.get("submittedAt")),
                str(assignment.get("submissionCount", 0)),
            ]
            # One tooltip for the whole row: the flags are sentences, and a
            # reviewer who sees the mark wants them wherever they point.
            tip = "\n".join(([_defectTooltip(case)] if defect else []) + list(flagged))
            for column, text in enumerate(cells):
                item = qt.QTableWidgetItem(text)
                if column == 3:
                    item.setToolTip(
                        "Submitted {} (US Eastern time)".format(
                            _easternTime(assignment.get("submittedAt")))
                        + ("\n" + tip if tip else ""))
                elif tip:
                    item.setToolTip(tip)
                if defect and column == 2:
                    # The badge: the state cell in white on red, bold.
                    item.setBackground(qt.QBrush(qt.QColor(DEFECT_BADGE_BACKGROUND)))
                    item.setForeground(qt.QBrush(qt.QColor(DEFECT_BADGE_TEXT)))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.reviewTable.setItem(index, column, item)
        # No resizeColumnsToContents: it measures every row of every column,
        # and this table is the whole project. Only the case name is sized to
        # its contents, because it is what every row is looked up by and the
        # names differ between projects -- `s0042` in one, `imagecas_0001` in
        # this one, and a width that suits the first clips the second.
        _fitColumn(self.reviewTable, 0,
                   [case.get("caseName", "") for case in self._reviewCases],
                   floor=70, ceiling=150)
        self._refreshAnnotators()
        self._clearHistory()
        self._applyReviewSearch()
        self._updateReviewEnabled()

    def _applyReviewSearch(self):
        """Hide the rows the search box and "Defect only" leave out.

        Rows are hidden, never removed, so a table row is still the same index into
        ``_reviewRows``. A selected row that is hidden is deselected, so nothing acts
        on a case the reviewer can no longer see.
        """
        query = self.reviewSearch.text
        defectOnly = bool(self.defectOnlyCheck.checked
                          and not self.defectOnlyCheck.isHidden())
        shownCases, allCases = set(), set()
        for index, (case, _assignment) in enumerate(self._reviewRows):
            shown = _reviewRowShown(case, query, defectOnly)
            self.reviewTable.setRowHidden(index, not shown)
            allCases.add(case.get("caseId"))
            if shown:
                shownCases.add(case.get("caseId"))
        row = self.reviewTable.currentRow()
        if 0 <= row < len(self._reviewRows) and self.reviewTable.isRowHidden(row):
            self.reviewTable.clearSelection()
            self.reviewTable.setCurrentCell(-1, -1)
            self._clearHistory()
        if not allCases:
            self.reviewCountLabel.setText("")
        elif query.strip() or defectOnly:
            self.reviewCountLabel.setText(
                "{} of {} cases".format(len(shownCases), len(allCases)) if shownCases
                else "No case matches.")
        else:
            self.reviewCountLabel.setText("{} cases".format(len(allCases)))
        self._updateReviewEnabled()

    def _updateDefectControls(self):
        """The defect controls (protocol 21): shown only against a server that has
        defect cases; the button reads Mark or Unmark for the selected case."""
        supported = self.logic is not None and self.logic.supportsDefect()
        self.defectOnlyCheck.setVisible(supported)
        self.defectButton.setVisible(supported)
        if not supported:
            self.defectOnlyCheck.setChecked(False)
            return
        case, _assignment = self._selectedReviewRow()
        if case is not None and case.get("defect"):
            self.defectButton.setText("Unmark defect")
            self.defectButton.setToolTip(
                "Makes the selected case servable again under the normal rules.")
        else:
            self.defectButton.setText("Mark defect\u2026")
            self.defectButton.setToolTip(
                "The benchmark case can't be marked defect."
                if case is not None and case.get("benchmark") else
                "Marks the selected case defect: it keeps all its data but is never "
                "given to an annotator until it is unmarked. Whoever holds it keeps it.")
        self.defectButton.setEnabled(case is not None and not case.get("benchmark"))

    def _defectDialog(self, case):
        """The "Mark defect" confirmation, with how many hold the case and an
        optional one-line reason. Built apart from ``_askDefectReason`` so the
        self-test can read it without a modal loop."""
        dialog = qt.QInputDialog(self.parent)
        dialog.setWindowTitle("Mark case defect")
        dialog.setInputMode(qt.QInputDialog.TextInput)
        dialog.setLabelText(_defectPrompt(case.get("caseName", "this case"),
                                          _defectHolders(case)))
        dialog.setTextValue("")
        dialog.setOkButtonText("Mark defect")
        return dialog

    def _askDefectReason(self, case):
        """``(confirmed, reason)`` from the "Mark defect" dialog."""
        dialog = self._defectDialog(case)
        confirmed = dialog.exec_() == qt.QDialog.Accepted
        return confirmed, (dialog.textValue() if confirmed else "")

    def onToggleDefect(self):
        """Mark the selected case defect, or unmark it, after asking."""
        case, _assignment = self._selectedReviewRow()
        if case is None or self.logic is None or not self.logic.supportsDefect():
            return
        name = case.get("caseName", "this case")
        if case.get("defect"):
            if not slicer.util.confirmYesNoDisplay(
                    "Unmark '{}' as defect?\n\nIt can be given to annotators again "
                    "under the normal rules.".format(name)):
                return
            call, done = (lambda: self.logic.client.unmarkDefect(case["caseId"]),
                          "{} is no longer marked defect.")
        else:
            confirmed, reason = self._askDefectReason(case)
            if not confirmed:
                return
            call, done = (lambda: self.logic.client.markDefect(case["caseId"], reason),
                          "Marked {} defect: it is not given to anyone new.")
        with _busy():
            try:
                call()
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return
        caseId = case["caseId"]
        self.onRefreshReview()
        self._selectCase(caseId)
        self.reviewStatusLabel.setText(_escape(done.format(name)))

    def _selectCase(self, caseId):
        """Select the first visible row of ``caseId`` (after a refresh)."""
        for index, (case, _assignment) in enumerate(self._reviewRows):
            if case.get("caseId") == caseId and not self.reviewTable.isRowHidden(index):
                self.reviewTable.setCurrentCell(index, 0)
                return

    def onReviewRowChanged(self):
        """Fill the history table for whichever case is selected."""
        case, _assignment = self._selectedReviewRow()
        if case is None:
            self._clearHistory()
            self._updateReviewEnabled()
            return
        with _busy():
            try:
                self._historyRows = self.logic.client.caseSubmissions(case["caseId"])
            except SegQueueError as exc:
                self._historyRows = []
                self.reviewStatusLabel.setText(_escape(str(exc)))

        self.historyTable.setRowCount(len(self._historyRows))
        for index, entry in enumerate(self._historyRows):
            score = (entry.get("autoScore") or {}).get("mean_dice")
            cells = [
                _easternTime(entry.get("created")),
                (entry.get("annotator") or {}).get("login", ""),
                entry.get("authorRole", "annotator"),
                str(entry.get("attempt", 1)),
                "--" if score is None else "{:.3f}".format(score),
            ]
            perClass = (entry.get("autoScore") or {}).get("per_class_dice") or {}
            tip = "\n".join("{}: {}".format(name, "--" if dice is None else
                                             "{:.2f}".format(dice))
                            for name, dice in perClass.items())
            if entry.get("prelabelVersion"):
                tip = "prelabel {}\n{}".format(entry["prelabelVersion"], tip)
            for column, text in enumerate(cells):
                item = qt.QTableWidgetItem(text)
                if tip:
                    item.setToolTip(tip)
                self.historyTable.setItem(index, column, item)
        self._updateReviewEnabled()

    def _clearHistory(self):
        self._historyRows = []
        self.historyTable.setRowCount(0)

    def _selectedReviewRow(self):
        row = self.reviewTable.currentRow()
        if row < 0 or row >= len(self._reviewRows):
            return None, None
        return self._reviewRows[row]

    def _selectedSubmission(self):
        """The submission to act on: the highlighted history row, else the latest.

        Defaulting to the latest is what makes the common path one click. Being
        able to pick an older row is what makes the history worth showing at all
        -- comparing an attempt against what replaced it is most of why a
        reviewer opens this.
        """
        row = self.historyTable.currentRow()
        if 0 <= row < len(self._historyRows):
            return self._historyRows[row]
        _case, assignment = self._selectedReviewRow()
        if assignment and assignment.get("submissionId"):
            return next((e for e in self._historyRows
                         if e.get("submissionId") == assignment["submissionId"]),
                        None) or {"submissionId": assignment["submissionId"]}
        return None

    def _updateReviewEnabled(self):
        submission = self._selectedSubmission()
        _case, assignment = self._selectedReviewRow()
        state = (assignment or {}).get("state", "")
        hasSubmission = bool(submission and submission.get("submissionId"))
        decided = state in REVIEW_DECIDED_STATES

        self.openReviewButton.setEnabled(hasSubmission)
        self.assignButton.setEnabled(
            _case is not None and self.annotatorCombo.count > 0)
        self.referenceButton.setEnabled(
            _case is not None and self.logic is not None
            and self.logic.volumeNode is not None)
        # Comparing needs two annotator reads and a free scene (#335).
        self.compareButton.setEnabled(
            _case is not None and self.logic is not None
            and self.logic.assignment is None and len(self._comparableReads()) >= 2)
        if self.logic is None or self.logic.comparison is None:
            self.compareFrame.setVisible(False)
        self.approveButton.setEnabled(hasSubmission and not decided)
        self.poolButton.setEnabled(hasSubmission and not decided)
        # Revising uploads whatever is in the scene, so it needs an opened
        # submission as well as an undecided one -- otherwise the obvious
        # accident is approving the previous case's segmentation onto this one.
        self.reviseButton.setEnabled(
            bool(self._claimedSubmission) and hasSubmission and not decided)
        self._updateDefectControls()

    def _reviewPaths(self, entry):
        """``(volumePath, segPath)`` named after what the files actually are.

        The whole bug this method exists for: Slicer chooses its reader from the
        extension, and these volumes are ``.nii.gz``. Written as ``volume.nrrd``
        they download, verify and then fail to open with a message that never
        mentions the name -- which is precisely what "the review does not load"
        was. The server sends the real names; where it is too old to, the bytes
        get sniffed after the download (``SegQueue14Logic.correctSuffix``).
        """
        directory = self.logic.reviewDir()
        return (os.path.join(directory, _safeName(entry.get("volumeName"),
                                                  "volume.nrrd")),
                os.path.join(directory, _safeName(entry.get("submissionName"),
                                                  "submission.seg.nrrd")))

    def _loadReviewScene(self, volumePath, segPath, entry, what="submission"):
        """Clear the scene and load a read over its CT, as "Open submission" does:
        the project names, the read's ticks and extended classes, the four-up
        layout and the 3D view. Shared by "Open submission" and "Open draft (not
        submitted)" (D63). Returns False when Slicer could not open the files."""
        self.logic.closeComparison()
        slicer.mrmlScene.Clear(False)
        try:
            volumeNode = slicer.util.loadVolume(volumePath)
            segmentationNode = slicer.util.loadSegmentation(segPath)
        except Exception:
            slicer.util.errorDisplay(
                "The {} downloaded but Slicer could not open it:\n\n".format(what)
                + traceback.format_exc())
            return False
        slicer.util.setSliceViewerLayers(background=volumeNode, fit=True)
        self.logic.volumeNode = volumeNode
        self.logic.segmentationNode = segmentationNode
        # D53: the CT as the read's reference geometry, as an own case has it, so
        # every per-class read (``_segmentHasContent``) works on a reviewer's
        # panel too; without one Slicer refuses them.
        segmentationNode.SetReferenceImageGeometryParameterFromVolumeNode(volumeNode)
        # A class stack (0.17.0 on, D39) loads as the four named classes,
        # each whole, overlaps visible. An older labelmap submission comes
        # back as Segment_1, Segment_2 ... in colours Slicer chose; its label
        # values are the protocol's, which is enough to put the names back.
        self.logic.applyProjectNames()
        # D47: the read's ticks (kept on revise, not shown: D54), and the case's
        # extended-mode flag, from the server's row; the file's header if the
        # server is too old to send them.
        self.logic.setCompleteGroups(self._reviewCompleteGroups(entry, segPath))
        self.logic.caseExtendedMode = bool(entry.get("extendedMode"))
        self.logic.caseFlaggedExtended = self.logic.caseExtendedMode
        # D44: an extended read loads with all its classes, whatever the toggle
        # says; with the toggle on (or a flagged case), a four-class read gets
        # the 17, empty -- never from the seed, in a reviewer's panel (D51 b).
        # D53: a read with work in its extended classes shows them, toggle or
        # not (it was always opened whole, D44); nothing is ever removed.
        self.logic.extendedView.reset()
        self.logic.extendedWorkOpened = False
        self.logic.showExtendedIfWorked()
        if self.logic.extendedOn():
            self.logic.addExtendedClasses()
        self.logic.applyViewPreset()
        self._bindEditor(segmentationNode, volumeNode)
        slicer.app.layoutManager().setLayout(
            slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
        # Built and shown before centring, not after: the camera is fitted to
        # the bounds of the actors in the renderer, so centring an empty 3D
        # view frames nothing and the submission opens off screen.
        self.logic.showSubmissionIn3d()
        self.logic.centre3d()
        return True

    def onOpenReview(self):
        """Load a submission into the scene, whichever one is selected."""
        entry = self._selectedSubmission()
        if not entry or not entry.get("submissionId"):
            slicer.util.errorDisplay("Select a submission first.")
            return
        if self.logic.assignment is not None:
            slicer.util.errorDisplay(
                "You have a case of your own open. Submit it or give it back "
                "before reviewing -- opening a submission clears the scene.")
            return
        submissionId = entry["submissionId"]

        with _busy():
            volumePath, segPath = self._reviewPaths(entry)
            try:
                self.logic.client.downloadReviewFile(
                    submissionId, "volume", volumePath)
                self.logic.client.downloadReviewFile(
                    submissionId, "download", segPath)
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return

            # Last line of defence on the name, for a server too old to send it.
            volumePath = self.logic.correctSuffix(volumePath)

            if not self._loadReviewScene(volumePath, segPath, entry):
                return

        self._claimedSubmission = submissionId
        self._reviewCaseId = str(entry.get("caseId") or "")
        self._showAnnotatorNote(entry.get("annotatorNote"))
        # The case's whole thread, read-only: annotators who press Post leave
        # their comments there, not in ``annotatorNote``. Quiet: a thread that
        # cannot be fetched never stops the review.
        self.onRefreshNotes()
        self._reviewStart = time.time()
        self._updateExtendedBox()
        self._applyExtendedView()
        self.reviewStatusLabel.setText(
            "Reviewing <b>{}</b> by {}{}. Edit it in the Segment Editor if you "
            "want to correct it.".format(
                _escape(entry.get("caseName", "")),
                _escape((entry.get("annotator") or {}).get("login", "")),
                " (extended classes)" if entry.get("extended") else ""))
        self.editorBox.collapsed = False
        self._updateReviewEnabled()
        # The Segment Editor is enabled by whether there is something to edit,
        # which during a review is the submission rather than an assignment.
        self._updateEnabled()

    def _refreshAnnotators(self):
        """Fill the picker with who can be given a case, and what they hold.

        The holding count is the whole reason this is a list rather than a text
        box: handing out a thousand cases without it means handing most of them
        to whoever is top of the alphabet.
        """
        current = self.annotatorCombo.currentText
        try:
            self._annotators = self.logic.client.annotators()
        except SegQueueError:
            # Not fatal: the rest of the viewer works, and this only costs the
            # ability to hand work out until the next refresh.
            self._annotators = []

        self.annotatorCombo.clear()
        for person in self._annotators:
            if person.get("disabled"):
                continue
            label = "{}  ({} open)".format(person.get("login", "?"),
                                           person.get("openCases", 0))
            quota = person.get("quota")
            if quota is not None:
                label += ", quota {}".format(quota)
            self.annotatorCombo.addItem(label, person.get("userId"))
        index = self.annotatorCombo.findText(current)
        if index >= 0:
            self.annotatorCombo.setCurrentIndex(index)

    def onAssignCase(self):
        """Hand the selected case to the chosen annotator."""
        case, _assignment = self._selectedReviewRow()
        if case is None:
            slicer.util.errorDisplay("Select a case first.")
            return
        userId = self.annotatorCombo.itemData(self.annotatorCombo.currentIndex)
        who = self.annotatorCombo.currentText.split("  (")[0]
        if not userId:
            slicer.util.errorDisplay(
                "There is nobody to assign to. Check the annotator group has "
                "members.")
            return
        if not slicer.util.confirmYesNoDisplay(
                "Give {} to {}?".format(case.get("caseName", "this case"), who)):
            return

        with _busy():
            try:
                self.logic.client.assignCase(case["caseId"], userId)
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return
        self.reviewStatusLabel.setText(
            "Assigned <b>{}</b> to {}.".format(
                _escape(case.get("caseName", "")), _escape(who)))
        self.onRefreshReview()

    def _reviewCompleteGroups(self, entry, segPath):
        """The branch groups a read under review was ticked complete with (D47 Q3)."""
        if entry.get("completeGroups") is not None:
            return entry.get("completeGroups")
        try:
            return labelfile.complete_groups(labelfile.read_header(segPath)) or []
        except Exception:
            return []

    def onShowReference(self):
        """Load the ImageCAS-X reference for the open case, for comparison.

        Reviewer-only on the server. Loaded into its own segmentation node, with
        a prefix on every name, so it can never be mistaken for -- or exported
        as -- the read being reviewed.
        """
        case, _assignment = self._selectedReviewRow()
        if case is None or self.logic.volumeNode is None:
            slicer.util.errorDisplay("Open a case or a submission first.")
            return
        directory = self.logic.reviewDir()
        path = os.path.join(directory, "case_reference.nii.gz")
        with _busy():
            try:
                got = self.logic.client.downloadCaseAsset(
                    case["caseId"], protocol.ASSET_REFERENCE, path)
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return
            if not got:
                slicer.util.infoDisplay("This case has no ImageCAS-X reference.")
                return
            node = slicer.mrmlScene.AddNewNodeByClass(
                "vtkMRMLSegmentationNode", "ImageCAS-X reference (not submitted)")
            node.CreateDefaultDisplayNodes()
            node.SetReferenceImageGeometryParameterFromVolumeNode(self.logic.volumeNode)
            self.logic.importLabelsIntoProject(path, segmentationNode=node, icx14=True)
            segmentation = node.GetSegmentation()
            for i in range(segmentation.GetNumberOfSegments()):
                segment = segmentation.GetSegment(segmentation.GetNthSegmentID(i))
                segment.SetName(protocol.REFERENCE_SEGMENT_PREFIX + segment.GetName())
            display = node.GetDisplayNode()
            if display is not None:
                display.SetVisibility2DFill(False)
        self.reviewStatusLabel.setText(
            "ImageCAS-X reference loaded as its own segmentation (outlines only).")

    def _prelabelText(self, assignment):
        """A short status after the deadline: a resumed draft, or the prelabel.

        Status only (0.25.8): the instructions that used to follow (how a seeded
        case's classes start, "draw from scratch") are gone from the header.
        """
        if self.logic is not None and self.logic.resumedDraft:
            return "  |  your draft"
        if not assignment.has_prelabel:
            return ""
        filled = self.logic.prelabelClasses if self.logic else 0
        return "  |  prelabel {} ({} classes)".format(
            _escape(assignment.prelabel_version or "?"), filled)

    def onReviseSubmission(self):
        """Upload what is in the scene as the reviewer's own version, and approve."""
        if not self._claimedSubmission:
            slicer.util.errorDisplay("Open a submission first.")
            return
        if self.logic.segmentationNode is None:
            slicer.util.errorDisplay("There is no segmentation in the scene.")
            return
        if not slicer.util.confirmYesNoDisplay(
                "Save what is in the scene as your own corrected version and "
                "approve this case?\n\nThe annotator's submission is kept "
                "exactly as they sent it."):
            return

        seconds = (time.time() - self._reviewStart) if self._reviewStart else None
        with _busy():
            try:
                self.logic.reviseSubmission(
                    self._claimedSubmission, seconds=seconds)
            except (SegQueueError, RuntimeError) as exc:
                slicer.util.errorDisplay(str(exc))
                return
            except Exception:
                slicer.util.errorDisplay(
                    "Could not save the revision:\n\n" + traceback.format_exc())
                return

        self._endReview()
        self.reviewStatusLabel.setText(
            "Saved your version and approved the case.")
        self.onRefreshReview()
        self._updateEnabled()

    def onReturnToPool(self):
        """Give the case back so a different annotator can be handed it."""
        entry = self._selectedSubmission()
        if not entry or not entry.get("submissionId"):
            slicer.util.errorDisplay("Select a submission first.")
            return
        case = _escape(entry.get("caseName", "this case"))
        if not slicer.util.confirmYesNoDisplay(
                "Send {} back to the pool?\n\nThe annotator loses the case and "
                "somebody else will be handed it. Their submission stays on "
                "record.".format(entry.get("caseName", "this case"))):
            return

        with _busy():
            try:
                self.logic.client.returnToPool(entry["submissionId"])
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return

        if self._claimedSubmission == entry["submissionId"]:
            self._endReview()
        self.reviewStatusLabel.setText("Sent {} back to the pool.".format(case))
        self.onRefreshReview()
        self._updateEnabled()

    def onVerdict(self, verdict):
        """Approve the selected submission. Approve is the only verdict."""
        entry = self._selectedSubmission()
        if not entry or not entry.get("submissionId"):
            slicer.util.errorDisplay("Select a submission first.")
            return
        seconds = (time.time() - self._reviewStart) if self._reviewStart else None
        with _busy():
            try:
                self.logic.client.submitVerdict(
                    entry["submissionId"], verdict, secondsSpent=seconds)
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return

        if self._claimedSubmission == entry["submissionId"]:
            self._endReview()
        self._reviewStart = None
        self.reviewStatusLabel.setText("Approved {}.".format(
            _escape(entry.get("caseName", "the case"))))
        self.onRefreshReview()
        self._updateEnabled()

    def _startTimers(self):
        self.autosaveTimer = qt.QTimer()
        self.autosaveTimer.setInterval(AUTOSAVE_SECONDS * 1000)
        self.autosaveTimer.timeout.connect(self.onAutosave)
        self.autosaveTimer.start()

        self.heartbeatTimer = qt.QTimer()
        self.heartbeatTimer.setInterval(HEARTBEAT_SECONDS * 1000)
        self.heartbeatTimer.timeout.connect(self.onHeartbeat)
        self.heartbeatTimer.start()

        self.clockTimer = qt.QTimer()
        self.clockTimer.setInterval(1000)
        self.clockTimer.timeout.connect(self._updateClock)
        self.clockTimer.start()

        self.notesTimer = qt.QTimer()
        self.notesTimer.setInterval(NOTES_REFRESH_SECONDS * 1000)
        self.notesTimer.timeout.connect(self.onNotesTimer)
        self.notesTimer.start()

        self.drainTimer = qt.QTimer()
        self.drainTimer.setInterval(BACKGROUND_DRAIN_MS)
        self.drainTimer.timeout.connect(self.onDrainBackground)
        self.drainTimer.start()

    def cleanup(self):
        """Slicer is closing or the module is being reloaded.

        The last autosave here is the one that saves an annotator who quits
        Slicer without submitting, which is a routine end to a session.
        """
        for timer in (self.autosaveTimer, self.heartbeatTimer, self.clockTimer,
                      self.notesTimer, self.drainTimer):
            if timer is not None:
                timer.stop()
        self._restorePanelBranding()
        self._saveNoteDraft()
        if self.logic is not None:
            self.logic.autosave()
        self._unwatchActivity()
        self._watchSelection(None)
        if self.editorWidget is not None:
            self.editorWidget.setMRMLScene(None)
        if self.editorNode is not None:
            slicer.mrmlScene.RemoveNode(self.editorNode)
            self.editorNode = None

    def exit(self):
        # Leaving the module for another one should not lose work either, and
        # should not leave our name over somebody else's panel.
        self._restorePanelBranding()
        self._saveNoteDraft()
        if self.logic is not None:
            self.logic.autosave()

    # ------------------------------------------------------------------ auth

    def onLogin(self):
        server = self.serverEdit.text.strip()
        username = self.userEdit.text.strip()
        if not server or not username:
            slicer.util.errorDisplay("Enter the server address and your username.")
            return
        with _busy():
            try:
                user = self.logic.connect(server, username, self.passwordEdit.text)
            except SegQueueError as exc:
                self.statusLabel.setText("Login failed.")
                slicer.util.errorDisplay(str(exc))
                return
            finally:
                self.passwordEdit.setText("")

        qt.QSettings().setValue(_SETTING_SERVER, server)
        self._loggedIn(user.get("login", username), saved=False)
        self._offerStayLoggedIn(server)
        self._offerResume()

    def _loggedIn(self, login, saved):
        """The panel after a login, by password or with a saved login (D62)."""
        project = self.logic.project
        self._loadExtendedSetting(login)
        quota = ("" if project.quota_remaining is None
                 else "  ·  {} left in quota".format(project.quota_remaining))
        # The name is always the first thing on the line, saved login or not:
        # on a remembered login it is how the annotator sees who they are.
        self.statusLabel.setText(login + quota)
        self.statusLabel.setToolTip(
            "Logged in as {}{}{}".format(
                login,
                " (saved login on this computer)" if saved else "",
                "" if project.quota_remaining is None
                else ". {} case(s) left in your quota.".format(
                    project.quota_remaining)))
        self.loginBox.collapsed = True

        reviewer = self.logic.isReviewer()
        self.reviewBox.setVisible(reviewer)
        self._updateDefectControls()
        self._updateMySubmissionsVisible()
        self._updateActivityVisible(reviewer)
        # D63: the login is recorded on a protocol-22 server, off the UI thread.
        call = self.logic.sessionStartCall()
        if call is not None:
            self.background.run("session", call)
        self._updateEnabled()

    # ------------------------------------------------- open at startup (D62)

    def _settings(self):
        """Where D62's choices live: Slicer's settings, per OS user. The
        self-test replaces this with a scratch file."""
        return qt.QSettings()

    def _stayLoggedInBox(self):
        """The D62 offer, built but not shown: ``(dialog, yes, no, dontShow)``.

        A plain ``QDialog`` with our own checkbox, not ``QMessageBox.setCheckBox``:
        on macOS, Qt 6 draws a ``QMessageBox`` as a native alert and keeps the
        checkbox's state there, so "Don't show this again" must not depend on Qt
        copying it back. Here the box is a Qt widget on every platform, read
        directly; Yes accepts, No, Escape and closing the window reject."""
        # Always parented (the panel when there is no main window): Qt then owns
        # it, and deleteLater is safe. Parentless, PythonQt owns it too, and the
        # deleteLater below crashed Slicer at exit.
        dialog = qt.QDialog(slicer.util.mainWindow() or self.parent)
        dialog.setWindowTitle("SegQueue")
        dialog.setModal(True)
        layout = qt.QVBoxLayout(dialog)
        text = qt.QLabel(savedlogin.OFFER_TEXT)
        text.setWordWrap(True)
        layout.addWidget(text)
        dontShow = qt.QCheckBox(savedlogin.DONT_SHOW_AGAIN)
        layout.addWidget(dontShow)
        row = qt.QHBoxLayout()
        row.addStretch(1)
        no = qt.QPushButton("No")
        yes = qt.QPushButton("Yes")
        no.setDefault(True)
        # Through a lambda: PythonQt passes clicked's ``checked`` and then does not
        # call the no-argument slot, which left the dialog open (0.25.16 self-test).
        no.clicked.connect(lambda: dialog.reject())
        yes.clicked.connect(lambda: dialog.accept())
        row.addWidget(no)
        row.addWidget(yes)
        layout.addLayout(row)
        return dialog, yes, no, dontShow

    def _askStayLoggedIn(self):
        """Show the offer. Returns ``(yes, dontShowAgain)``."""
        dialog, yes, _, dontShow = self._stayLoggedInBox()
        clicked = []
        yes.clicked.connect(lambda: clicked.append(True))
        dialog.exec_()
        answer = (bool(clicked), bool(dontShow.checked))
        dialog.deleteLater()
        return answer

    def _offerStayLoggedIn(self, server):
        """After a password login: offer D62 unless it was answered for good."""
        settings = self._settings()
        if not savedlogin.offerPending(settings):
            return
        yes, dontShowAgain = self._askStayLoggedIn()
        client = self.logic.client

        def saveNow():
            savedlogin.saveLogin(settings, client, server, socket.gethostname())

        with _busy():
            error = savedlogin.answerOffer(settings, yes, dontShowAgain, saveNow)
        if error:
            slicer.util.errorDisplay(error)
        self._syncSavedLoginControls()

    def _autoLogin(self):
        """Log in with the saved login, or show the login form saying why not."""
        if self.logic is None or self.logic.loggedIn:
            return
        settings = self._settings()
        saved = savedlogin.savedLogin(settings)
        if saved is None:
            return
        self.serverEdit.setText(saved["serverUrl"])
        self.statusLabel.setText("Logging in as {}...".format(saved["login"] or "?"))
        with _busy():
            outcome, user, message = savedlogin.autoLogin(
                settings, self.logic.connectWithApiKey)
        if outcome == savedlogin.AUTO_OK:
            self._loggedIn((user or {}).get("login", saved["login"]), saved=True)
            self._offerResume()
            return
        # The form, with the reason. Nothing was lost: no case was opened.
        if self.logic.client is not None:
            self.logic.client.logout()
        self.userEdit.setText(saved["login"])
        self.statusLabel.setText({
            savedlogin.AUTO_EXPIRED: savedlogin.EXPIRED_MESSAGE,
            savedlogin.AUTO_UNREACHABLE: "Could not reach the server.",
        }.get(outcome, "Saved login failed, please log in."))
        self.statusLabel.setToolTip(message)
        self.loginBox.collapsed = False
        self._updateEnabled()
        if outcome == savedlogin.AUTO_FAILED:
            # The server's own words: an out-of-date module is told to update.
            slicer.util.errorDisplay(message)

    def onOpenAtStartupToggled(self, on):
        savedlogin.setOpenAtStartup(self._settings(), bool(on))

    def onForgetMe(self):
        if not slicer.util.confirmYesNoDisplay(
                "Log out, forget your login on this computer, and delete all "
                "locally cached cases?\n\nAny unsubmitted work will be lost, and "
                "open cases stay assigned to you on the server until they expire. "
                "Next time, you log in with your password."):
            return
        with _busy():
            savedlogin.forget(
                self._settings(), self.logic.client,
                lambda url: SegQueueClient(url, extensionVersion=__version__))
            self._logOut()

    def _syncSavedLoginControls(self):
        settings = self._settings()
        self.forgetButton.setVisible(savedlogin.hasSavedLogin(settings))
        on = savedlogin.openAtStartupOn(settings)
        if bool(self.openAtStartupCheck.checked) != on:
            self.openAtStartupCheck.blockSignals(True)
            self.openAtStartupCheck.checked = on
            self.openAtStartupCheck.blockSignals(False)

    def onLogout(self):
        if not slicer.util.confirmYesNoDisplay(
                "Log out and delete all locally cached cases?\n\nAny unsubmitted "
                "work will be lost, and open cases stay assigned to you on the "
                "server until they expire."):
            return
        with _busy():
            self._logOut()

    def _logOut(self):
        self.logic.disconnect()
        self.statusLabel.setText("Not logged in.")
        self.statusLabel.setToolTip("")
        self.caseLabel.setText("No case open.")
        self._endReview()
        self._clearNotes()
        self.reworkLabel.setVisible(False)
        self.reviewBox.setVisible(False)
        self._updateDefectControls()
        self._updateMySubmissionsVisible()
        self._updateActivityVisible(False)
        self._bindEditor(None, None)
        self._loadExtendedSetting("")
        self._updateEnabled()

    # ------------------------------------------------------------------ case

    def _offerResume(self):
        """After login, pick up whatever the annotator already owes.

        Silently resuming would be wrong -- they may have logged in on a
        different machine -- but making them hunt for it would be worse, so the
        cases they still owe are named and offered.
        """
        try:
            outstanding = self.logic.outstanding()
        except SegQueueError as exc:
            slicer.util.errorDisplay(str(exc))
            return
        if not outstanding:
            return
        first = outstanding[0]
        extra = ""
        if first.state == st.REJECTED:
            extra = "\n\nIt was sent back for changes."
        if slicer.util.confirmYesNoDisplay(
                "You still have {} case(s) assigned. Open '{}' now?{}".format(
                    len(outstanding), first.case_name, extra)):
            self._openAssignment(first)

    def onNextCase(self):
        if self.logic.assignment is not None:
            slicer.util.errorDisplay(
                "Finish or give back the case you already have before asking for "
                "another one.")
            return
        with _busy():
            try:
                # An open assignment the server already knows about always wins
                # over a new one: leaving rework unfinished while collecting
                # fresh cases is exactly what the concurrency limit exists to
                # prevent, and the server would refuse anyway.
                outstanding = self.logic.outstanding()
                fresh = not outstanding
                assignment = outstanding[0] if outstanding else self.logic.requestNext()
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return
        if assignment is None:
            slicer.util.infoDisplay(
                "There are no cases available for you right now.\n\nThis usually "
                "means the pool is finished, or every remaining case has already "
                "been shown to you. Check with the study coordinator.")
            return
        self._openAssignment(assignment, fresh=fresh)

    def _openAssignment(self, assignment, fresh=False, recalled=False):
        """Open one of my cases. ``fresh``: just served by /next; ``recalled``:
        just taken back from "My submissions" -- both only say how it was opened,
        for the reviewers' record (D63)."""
        self.progressBar.setVisible(True)
        self.progressBar.setValue(0)

        progress = _progressInto(self.progressBar)

        with _busy():
            try:
                self.logic.openCase(assignment, progress=progress)
            except (SegQueueError, CacheError) as exc:
                slicer.util.errorDisplay(str(exc))
                return
            except Exception:
                slicer.util.errorDisplay(
                    "Could not open this case:\n\n" + traceback.format_exc())
                return
            finally:
                self.progressBar.setVisible(False)

        self.caseLabel.setText(
            "<b>{}</b>  |  attempt {}{}{}".format(
                assignment.case_name, assignment.attempt,
                _deadlineText(assignment.deadline),
                self._prelabelText(assignment)))
        self.reworkLabel.setVisible(bool(assignment.reviewer_comment))
        self.reworkLabel.setText(
            "Reviewer asked for changes: {}".format(
                assignment.reviewer_comment or ""))
        self.noteInput.setText(self.logic.noteDraft())
        self.onRefreshNotes()
        self._bindEditor(self.logic.segmentationNode, self.logic.volumeNode)
        # Taking a case ends any review: the scene is this case now.
        self._endReview()
        self._reviewStart = None

        slicer.app.layoutManager().setLayout(
            slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
        # The classes go into the 3D view as the case opens: a wrong name is
        # obvious in the tree's shape long before it is in a slice.
        self.logic.showPrelabelIn3d(True)
        self.logic.centre3d()
        self._updateExtendedBox()
        self._applyExtendedView()

        # D63: which case was opened, and how, on a protocol-22 server.
        call = self.logic.caseOpenedCall(
            activitylog.open_kind(assignment, fresh=fresh, recalled=recalled))
        if call is not None:
            self.background.run("opened", call)

        self.caseBox.collapsed = False
        # Left open on purpose: it is now the whole interface. Every effect, the
        # masking options and the per-segment eyes all live in there.
        self.editorBox.collapsed = False
        self._updateEnabled()

    def _ensureEditorNode(self):
        """Make sure the editor still has a parameter node that is in the scene.

        ``mrmlScene.Clear`` removes it. It is an ordinary node, not a singleton,
        so clearing the scene to load a submission for review took it with it --
        and the widget was left holding a node the scene no longer had. From
        there every binding is refused ("need to set segment editor and
        segmentation nodes first"), silently, and the segment table stays empty
        however many segments the segmentation actually has. That is precisely
        what a submission opened for review looked like.

        Checked here rather than after the one ``Clear`` that caused it, so that
        any future scene reset is covered by construction instead of by somebody
        remembering.
        """
        if self.editorWidget is None:
            return None
        node = self.editorNode
        # Both conditions: a removed node has its scene reference cleared, and
        # the id lookup catches the case where it was replaced. Checking the id
        # alone would be fooled by a *different* editor node that happened to be
        # given the same id -- which is not exotic, because clearing the scene
        # resets the counter that generates them.
        if (node is not None and node.GetScene() is not None
                and slicer.mrmlScene.GetNodeByID(node.GetID()) is not None):
            return node
        self.editorWidget.setMRMLScene(slicer.mrmlScene)
        overlap.allow_overlap_by_default(slicer.mrmlScene, slicer.vtkMRMLSegmentEditorNode)
        self.editorNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentEditorNode")
        overlap.allow_overlap(self.editorNode, slicer.vtkMRMLSegmentEditorNode)
        self.editorWidget.setMRMLSegmentEditorNode(self.editorNode)
        self._watchSelection(self.editorNode)
        return self.editorNode

    def _watchSelection(self, node):
        """Show the class selected for editing whenever the selection changes (D52),
        after giving a branch selected for the first time its seed copy.

        Observes ``node`` (the panel's editor node; None stops watching). Classes
        start hidden (D26, D51), and Slicer's editor asks "the selected segment is
        hidden, make it visible?" at the first stroke and drops that stroke; a
        class selected here is shown first, so it never asks. Other classes keep
        their visibility.
        """
        # getattr: Slicer may run setup() from the base __init__, before ours.
        if getattr(self, "_selectionObservation", None) is not None:
            old, tag = self._selectionObservation
            try:
                old.RemoveObserver(tag)
            except Exception:
                pass
            self._selectionObservation = None
        self._showSelected = selection.ShowSelected(self._onClassSelected)
        if node is None:
            return
        tag = node.AddObserver(vtk.vtkCommand.ModifiedEvent, self._onEditorNodeModified)
        self._selectionObservation = (node, tag)

    def _onEditorNodeModified(self, caller=None, event=None):
        self._showSelected.update(self.editorNode)
        self._updateCopyParent()

    def _onClassSelected(self, segmentationNode, segmentId):
        """A class was just selected for editing, before it is shown (D52): a
        branch selected for the first time in the annotator's own read gets its
        copy of the seed now (``seedOnFirstSelection``)."""
        logic = getattr(self, "logic", None)
        if logic is not None and segmentationNode is logic.segmentationNode:
            logic.seedOnFirstSelection(segmentId)

    def _bindEditor(self, segmentationNode, volumeNode):
        if self.editorWidget is None:
            return
        # Order matters: the widget refuses a segmentation while its parameter
        # node is missing, and says so only in the application log.
        self._ensureEditorNode()
        self.editorWidget.setSegmentationNode(segmentationNode)
        try:
            self.editorWidget.setSourceVolumeNode(volumeNode)
        except AttributeError:  # pragma: no cover - Slicer < 5.2 naming
            self.editorWidget.setMasterVolumeNode(volumeNode)

        self._watchSegmentActivity(segmentationNode)
        if segmentationNode is not None:
            # "Modify other segments: Allow overlap" (D39, D44): painting one class
            # never erases another. Slicer's default is "Overwrite all", which took
            # the LAD's voxels wherever plaque was painted inside it. Set here, once
            # per case or submission opened -- own case, resumed draft, reopened or
            # recalled read, a reviewer's submission, after a scene clear -- on this
            # panel's node and on Slicer's own Segment Editor module's node, which
            # edits the same case (before 0.25.4 that one was left at "Overwrite all").
            # Not enforced afterwards: an annotator who picks another mode in the
            # Masking panel keeps it until the next case opens.
            overlap.allow_overlap_everywhere(
                slicer.mrmlScene, slicer.vtkMRMLSegmentEditorNode, [self.editorNode])
            # D52: the class the editor selected on binding is shown, so the first
            # stroke on it lands; the other classes stay as the case opened them
            # (hidden on a seeded case, D26/D51).
            self._showSelected.update(self.editorNode, force=True)
        self._updateCopyParent()

    # ------------------------------------------------------ active time (D63)

    def _watchActivity(self):
        """Feed the active-time counter from every slice and 3D view: a button
        press, a wheel step or a key in a view marks the current minute
        (``SegQueue14Logic.markActive``). Mouse moves are not watched: hovering is
        not working, and they are the one event frequent enough to cost anything.
        Idempotent; a layout change adds the views it created."""
        layoutManager = slicer.app.layoutManager()
        if layoutManager is None:
            return
        interactors = []
        for name in layoutManager.sliceViewNames():
            widget = layoutManager.sliceWidget(name)
            if widget is not None:
                interactors.append(widget.sliceView().interactor())
        for index in range(layoutManager.threeDViewCount):
            interactors.append(layoutManager.threeDWidget(index).threeDView().interactor())
        for interactor in interactors:
            if interactor is None or any(o is interactor
                                         for o, _ in self._activityObservations):
                continue
            for event in ACTIVITY_VIEW_EVENTS:
                tag = interactor.AddObserver(event, self._onActivity)
                self._activityObservations.append((interactor, tag))

    def _watchSegmentActivity(self, segmentationNode):
        """An edit to the segmentation being worked on marks the minute too: the
        end of every paint, scissors or effect stroke (D63)."""
        if self._segmentActivityObservation is not None:
            old, tag = self._segmentActivityObservation
            try:
                old.RemoveObserver(tag)
            except Exception:
                pass
            self._segmentActivityObservation = None
        if segmentationNode is None:
            return
        segmentation = segmentationNode.GetSegmentation()
        tag = segmentation.AddObserver(slicer.vtkSegmentation.SegmentModified,
                                       self._onActivity)
        self._segmentActivityObservation = (segmentation, tag)

    def _unwatchActivity(self):
        for observed, tag in self._activityObservations:
            try:
                observed.RemoveObserver(tag)
            except Exception:
                pass
        self._activityObservations = []
        self._watchSegmentActivity(None)

    def _onActivity(self, caller=None, event=None):
        logic = self.logic
        if logic is not None:
            logic.markActive()

    def _onLayoutChanged(self, layout=None):
        self._watchActivity()

    # -------------------------------------------------------------- actions

    def onSaveDraft(self):
        self._saveNoteDraft()
        if self.logic.autosave():
            self.saveStatusLabel.setText("Draft saved.")
            self._uploadDraft()
        else:
            self.saveStatusLabel.setText("Nothing to save yet.")

    def onAutosave(self):
        self.logic.autosave()
        self._saveNoteDraft()
        self._uploadDraft()

    def _uploadDraft(self):
        """D63: the latest changed draft goes to the server on a worker thread, at
        most every five minutes per case. A failure is silent and tried again at a
        later autosave; nothing waits for it and nothing is shown."""
        if self.background.busy("draft"):
            return
        pending = self.logic.draftUploadCall()
        if pending is None:
            return
        assignmentId, call = pending
        uploads = self.logic.draftUploads
        self.background.run(
            "draft", call,
            lambda result, error: uploads.finished(assignmentId, error is None))

    def onHeartbeat(self):
        """On a worker thread (#417): a slow server no longer freezes Slicer. The
        answer is not needed, so nothing waits for it. Skipped while the last one
        is still running, so its active seconds are not taken and lost (D63)."""
        if self.background.busy("heartbeat"):
            return
        call = self.logic.heartbeatCall()
        if call is not None:
            self.background.run("heartbeat", call)

    def onDrainBackground(self):
        self.background.drain()

    def _updateClock(self):
        if self.logic is None or self.logic.assignment is None:
            self.timerLabel.setText("--")
            return
        seconds = int(self.logic.elapsedSeconds())
        self.timerLabel.setText("{:d}:{:02d}:{:02d}".format(
            seconds // 3600, (seconds % 3600) // 60, seconds % 60))

    def onSubmit(self):
        if self.logic.assignment is None:
            slicer.util.errorDisplay("There is no case open.")
            return
        question = ("Submit '{}'?\n\nThe local copy is deleted once the server has "
                    "it.".format(self.logic.assignment.case_name))
        # #406: a branch still an exact copy of its parent is sent empty; say so
        # first, so it can be trimmed instead.
        warning = copyparent.submit_warning(self.logic.parentCopies())
        if warning:
            question = warning + "\n\n" + question
        if not slicer.util.confirmYesNoDisplay(question):
            return

        self.progressBar.setVisible(True)

        progress = _progressInto(self.progressBar)

        with _busy():
            try:
                self.logic.submit(note=self.noteInput.text.strip(),
                                  progress=progress)
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return
            except Exception:
                slicer.util.errorDisplay(
                    "The submission failed:\n\n" + traceback.format_exc()
                    + "\n\nYour work is still saved locally; try again.")
                return
            finally:
                self.progressBar.setVisible(False)

        self._clearNotes()
        self.saveStatusLabel.setText("")
        blanked = self.logic.seedCopiesBlanked
        copies = self.logic.parentCopiesBlanked
        self.caseLabel.setText(
            "Submitted.{}{} Press 'Get next case' when you are ready.".format(
                " {} branch class{} still an untouched copy of the seed went as "
                "empty.".format(len(blanked), "" if len(blanked) == 1 else "es")
                if blanked else "",
                " {} went as empty: still an exact copy of {}.".format(
                    ", ".join(b for b, _ in copies),
                    ", ".join(sorted({p for _, p in copies})))
                if copies else ""))
        self.reworkLabel.setVisible(False)
        self._bindEditor(None, None)
        self._updateEnabled()
        self._updateMySubmissionsVisible()

    def onRelease(self):
        if self.logic.assignment is None:
            return
        # A case taken back from "My submissions" is not the pool's to have: the
        # server puts the submitted read back as it was.
        recalled = bool(getattr(self.logic.assignment, "recalled", False))
        question = _releaseWording(self.logic.assignment)[2]
        if not slicer.util.confirmYesNoDisplay(
                question.format(self.logic.assignment.case_name)):
            return
        with _busy():
            try:
                self.logic.release(reason="released by annotator")
            except SegQueueError as exc:
                slicer.util.errorDisplay(str(exc))
                return
        self.caseLabel.setText(
            "Revision withdrawn; your submission is back for review."
            if recalled else "No case open.")
        self._clearNotes()
        self.reworkLabel.setVisible(False)
        self._bindEditor(None, None)
        self._updateEnabled()
        self._updateMySubmissionsVisible()

    # --------------------------------------------------------------- review

    # ---------------------------------------------------------------- state

    def _updateEnabled(self):
        loggedIn = self.logic is not None and self.logic.loggedIn
        hasCase = loggedIn and self.logic.assignment is not None
        # A reviewer holds no assignment, so gating the Segment Editor on one
        # left them with the submission loaded and the segment list greyed out --
        # which looked like the segments had not loaded at all.
        reviewing = loggedIn and bool(self._claimedSubmission)

        self.loginButton.setEnabled(not loggedIn)
        self.logoutButton.setEnabled(loggedIn)
        self._syncSavedLoginControls()
        self.serverEdit.setEnabled(not loggedIn)
        self.userEdit.setEnabled(not loggedIn)
        self.passwordEdit.setEnabled(not loggedIn)

        self.nextButton.setEnabled(loggedIn and not hasCase)
        for button in (self.saveButton, self.submitButton, self.releaseButton):
            button.setEnabled(hasCase)
        self._updateReleaseButton()
        self.editorBox.setEnabled(hasCase or reviewing)
        # Enabled while reviewing too, so the annotator's note is readable; the
        # thread's own compose row still needs a case of one's own.
        self.notesBox.setEnabled(hasCase or reviewing)
        self.noteInput.setEnabled(hasCase)
        self.postNoteButton.setEnabled(hasCase)
        self.annotatorNoteLabel.setVisible(reviewing and bool(self._reviewNote))

    def _updateReleaseButton(self):
        """"Discard changes and close" while the open case is one recalled with
        Revise and not yet resubmitted; "Give this case back" otherwise. Called
        from ``_updateEnabled``, which every open, submit, release and logout ends
        with."""
        assignment = self.logic.assignment if self.logic is not None else None
        text, tip, _ = _releaseWording(assignment)
        self.releaseButton.setText(text)
        self.releaseButton.setToolTip(tip)


def _progressInto(bar):
    """A ``progress(done, total)`` callback that drives ``bar`` and keeps the UI live."""
    def progress(done, total):
        bar.setMaximum(max(1, total))
        bar.setValue(done)
        slicer.app.processEvents()
    return progress


def _deadlineText(deadline):
    if not deadline:
        return ""
    days = (deadline - time.time()) / 86400.0
    if days < 0:
        return "  |  <span style='color:#b00'>overdue</span>"
    return "  |  due in {:.0f} day(s)".format(max(1.0, days))


def _safeName(name, default):
    """A server-supplied filename, reduced to something safe to write.

    Used verbatim rather than rebuilt from a sniffed extension, because the whole
    extension is what matters: ``suffix_for`` maps ``s0042.seg.nrrd`` to
    ``.nrrd``, which loses the ``.seg`` that tells Slicer the file is a
    segmentation rather than a labelmap volume. Taking the basename is what keeps
    a server-supplied string from writing outside the review directory.
    """
    name = os.path.basename((name or "").strip().replace("\\", "/"))
    if not name or name in (".", "..") or name.startswith("."):
        return default
    return name


# Slicer ships a light and a dark theme and the workstations use both, so no
# colour below is a literal. Each is picked from the running palette, which is
# the only thing that knows which theme is on. The panel used to hardcode a
# light-theme grey for its captions and a brown for its warning, and on "Dark
# Slicer" -- what most of the workstations are set to -- both came out very
# nearly the same colour as the background they were drawn on.

_THEMES = {
    "dark": {
        "muted": "#9aa3ad",
        "accent": "#4c9be8",
        "accentHover": "#63aaf0",
        "accentText": "#10171f",
        "warn": "#e8a24c",
        "ok": "#5fb878",
        "line": "#4a515b",
    },
    "light": {
        "muted": "#5a5f66",
        "accent": "#1a6fb5",
        "accentHover": "#2280cd",
        "accentText": "#ffffff",
        "warn": "#8a3b00",
        "ok": "#1d7a3a",
        "line": "#d4d8dd",
    },
    # Used only if the palette cannot be read. Deliberately not a copy of
    # either of the others: these are the colours that are legible on both,
    # which matters more here than being the best choice for one.
    "unknown": {
        "muted": "#808a94",
        "accent": "#2f8fd8",
        "accentHover": "#46a0e4",
        "accentText": "#ffffff",
        "warn": "#c07000",
        "ok": "#2f9152",
        "line": "#808a94",
    },
}


def _themeColours():
    """The palette for the theme Slicer is currently drawing in."""
    try:
        window = qt.QApplication.palette().color(qt.QPalette.Window)
        return _THEMES["dark" if window.lightness() < 128 else "light"]
    except Exception:  # pragma: no cover - no application, or an older Qt
        return _THEMES["unknown"]


def _muted(label):
    """Secondary text: present, and clearly not the thing to read first."""
    label.setStyleSheet("QLabel { color: %s; }" % _themeColours()["muted"])
    return label


def _tint(label, kind):
    """``"warn"`` or ``"ok"`` -- a label that carries its own weight."""
    label.setStyleSheet("QLabel { color: %s; }" % _themeColours()[kind])
    return label


def _caption(text):
    label = qt.QLabel(text)
    label.setWordWrap(True)
    return _muted(label)


def _primary(button):
    """The one action a section exists for.

    Every button in the panel used to be the same button, so "Get next case"
    and "Check for updates" had equal weight and a section read as a wall of
    controls with no way in. Exactly one button per section gets this.
    """
    colours = _themeColours()
    button.setStyleSheet(
        "QPushButton {"
        " background-color: %(accent)s; color: %(accentText)s; border: none;"
        " border-radius: 4px; padding: 7px 14px; font-weight: bold; }"
        "QPushButton:hover { background-color: %(accentHover)s; }"
        "QPushButton:disabled {"
        " background-color: transparent; color: %(muted)s;"
        " border: 1px solid %(line)s; font-weight: normal; }" % colours)
    return button


def _link(button):
    """A rarely-wanted action: reads as text, behaves as a button."""
    button.setFlat(True)
    button.setStyleSheet(
        "QPushButton { border: none; padding: 2px 6px; color: %s; }"
        "QPushButton:hover { text-decoration: underline; }"
        % _themeColours()["accent"])
    return button


def _separator():
    """A hairline rule.

    A one-pixel box with a background rather than an ``HLine``: a styled
    ``HLine`` takes its colour from the frame palette and ignores the
    stylesheet, which on the dark theme drew it in the background colour --
    a rule that was there in the layout and invisible on screen.
    """
    line = qt.QFrame()
    line.setFrameShape(qt.QFrame.NoFrame)
    line.setFixedHeight(1)
    line.setStyleSheet(
        "QFrame { background-color: %s; }" % _themeColours()["line"])
    return line


def _fitColumn(table, column, texts, floor, ceiling):
    """Widen one column to the longest string it will actually hold.

    The alternative, ``resizeColumnsToContents``, lays out every row of
    every column; this measures one string. The longest of a thousand case
    names is found by comparing strings, which costs nothing, and only that
    one is handed to the font.

    Fixed widths were wrong here for a reason worth keeping: they were
    chosen against the names in a test fixture, and the real project's are
    `imagecas_0001` -- half as wide again, and clipped on every row.
    """
    longest = ""
    for text in texts:
        if len(text) > len(longest):
            longest = text
    try:
        metrics = qt.QFontMetrics(table.font)
        try:
            width = metrics.horizontalAdvance(longest)
        except AttributeError:  # pragma: no cover - Qt < 5.11
            width = metrics.width(longest)
        table.setColumnWidth(column, min(ceiling, max(floor, width + 14)))
    except Exception:  # pragma: no cover - no font metrics available
        table.setColumnWidth(column, floor)


def _emptyTable(table):
    """Empty ``table``, its cell widgets included (#506).

    ``setRowCount(0)`` alone is meant to drop the buttons set with
    ``setCellWidget``, but one was seen still drawn over an emptied "My
    submissions" table after a logout. So each one is taken out, hidden and
    deleted by hand first, and the viewport is repainted.
    """
    for row in range(table.rowCount):
        for column in range(table.columnCount):
            widget = table.cellWidget(row, column)
            if widget is not None:
                table.removeCellWidget(row, column)
                widget.hide()
                widget.deleteLater()
    table.clearContents()
    table.setRowCount(0)
    table.viewport().update()


def _tidyTable(table, widths, minimumHeight):
    """The look both tables in the panel share.

    Row numbers off, because they number the rows on screen rather than the
    cases, so on a filtered list they say something untrue. Column widths set
    by hand rather than by ``ResizeToContents``, which measures every row --
    affordable for the ten rows in the history table and not for the thousand
    in the case list.

    Every column gets a width, the last one included -- any the caller leaves
    out get a narrow default rather than Qt's 100px. ``stretchLastSection``
    grows the last column into space left over but never shrinks it, so one
    unsized column pushes the whole table past the edge of the dock and puts a
    horizontal scrollbar under a list that would otherwise fit.
    """
    table.setSelectionBehavior(qt.QAbstractItemView.SelectRows)
    table.setSelectionMode(qt.QAbstractItemView.SingleSelection)
    table.setEditTriggers(qt.QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setWordWrap(False)
    table.setMinimumHeight(minimumHeight)
    try:
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(22)
        header = table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setHighlightSections(False)
        for column in range(table.columnCount):
            table.setColumnWidth(
                column, widths[column] if column < len(widths) else 44)
    except AttributeError:  # pragma: no cover - a Qt without these accessors
        pass
    return table


def _escape(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


class _busy:
    """Wait cursor for the duration of a block, restored even on an exception."""

    def __enter__(self):
        qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
        return self

    def __exit__(self, *exc):
        qt.QApplication.restoreOverrideCursor()
        return False


class SegQueue14Test(ScriptedLoadableModuleWidget):
    """Placeholder so Slicer's self-test machinery has something to find.

    The real tests live in ``tests/test_segqueue14_*.py`` and run under plain
    pytest, because the parts worth testing -- the state machine, the sampling
    policy, the wire protocol, the cache -- were deliberately written to need
    neither Slicer nor a server.
    """

    def runTest(self):
        slicer.util.infoDisplay(
            "SegQueue14's tests run under pytest in the repository:\n"
            "    pytest tests/test_segqueue14_*.py\n"
            "Nothing to run inside Slicer.")
