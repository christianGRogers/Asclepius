"""Activity routes (D63, protocol 22) under ``/segqueue14``.

Annotator side -- called by a protocol-22 module, never by an older one:

* ``POST session``: after every login (password or saved key, D62). Records the
  login, the time and the module version; starts a session.
* ``POST session/heartbeat``: every 300 s while logged in with no case open, so
  time online counts. Carries ``activeSeconds``. (With a case open the module
  sends ``activeSeconds`` on the existing ``assignment/{id}/heartbeat`` instead,
  which records the same way and still answers exactly as before.)
* ``POST assignment/{id}/open``: the module opened one of the annotator's cases,
  and how (``segqueue14.activity.OPEN_KINDS``).
* ``POST assignment/{id}/draft``: the module's latest autosaved draft, uploaded
  into the incoming folder first. The server keeps only the latest per
  assignment (``SegQueue/drafts``, admin-only) and deletes it when the assignment
  is submitted, released or expired.

Reviewer side -- reviewer group or admin, anyone else 403. Read-only: no reviewer
route here writes to an annotator's draft or assignment.

* ``GET activity/annotators``, ``GET activity/annotator/{login}``,
  ``GET activity/draft/{assignmentId}`` and ``.../download``.
"""

from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource
from girder.constants import AccessType
from girder.models.file import File
from girder.models.group import Group
from girder.models.item import Item
from girder.models.user import User
from segqueue import states as st
from segqueue14 import activity as act
from segqueue14 import protocol

from .. import activity as rec
from ..constants import ANNOTATOR_GROUP
from ..models import Assignment14, Draft14
from ..models.activity import removeDraftFile
from ..utils import (
    checkClientProtocol,
    draftsFolder,
    loadOwnAssignment,
    refuse,
    requireAnnotator,
    requireAnnotatorOrReviewer,
    requireReviewer,
)


def clientVersionFrom(clientVersion=None):
    """The module version: the parameter, else the ``X-SegQueue14-Client`` header."""
    if clientVersion not in (None, ''):
        return str(clientVersion)[:40]
    try:
        import cherrypy

        return str(cherrypy.request.headers.get(protocol.CLIENT_VERSION_HEADER) or '')[:40]
    except Exception:  # pragma: no cover - outside a request
        return ''


def _page(limit, offset):
    limit = max(1, min(int(limit or act.ANNOTATOR_PAGE), act.ANNOTATOR_MAX_PAGE))
    return limit, max(0, int(offset or 0))


class ActivityResource14(Resource):
    """Registered onto the queue resource, like the review and admin routes."""

    def attachTo(self, parent):
        parent.route('POST', ('session',), self.startSession)
        parent.route('POST', ('session', 'heartbeat'), self.sessionHeartbeat)
        parent.route('POST', ('assignment', ':assignmentId', 'open'), self.caseOpened)
        parent.route('POST', ('assignment', ':assignmentId', 'draft'), self.saveDraft)
        parent.route('GET', ('activity', 'annotators'), self.activityAnnotators)
        parent.route('GET', ('activity', 'annotator', ':login'), self.annotatorDetail)
        parent.route('GET', ('activity', 'draft', ':assignmentId'), self.getDraft)
        parent.route('GET', ('activity', 'draft', ':assignmentId', 'download'),
                     self.downloadDraft)
        return self

    # ------------------------------------------------------- annotator side

    @access.user
    @autoDescribeRoute(
        Description('Record a login to the SegQueue14 module (D63).')
        .notes('Called by a protocol-22 module after every login, password or saved '
               'key. Records the login, the time and the module version; never a '
               'password, token or key.')
        .param('clientProtocol', 'SegQueue14 protocol version the client speaks.',
               dataType='integer', required=False)
        .param('clientVersion', 'The module version.', required=False)
    )
    def startSession(self, clientProtocol, clientVersion):
        checkClientProtocol(clientProtocol)
        user = requireAnnotatorOrReviewer(self.getCurrentUser())
        session = rec.recordLogin(user, version=clientVersionFrom(clientVersion))
        return {'ok': True, 'startedAt': session['startedAt'].timestamp(),
                'heartbeatSeconds': act.HEARTBEAT_SECONDS}

    @access.user
    @autoDescribeRoute(
        Description('Report that I am logged in, with or without a case open (D63).')
        .param('activeSeconds', 'Seconds since the previous heartbeat in a minute '
               'with an edit, effect use or view interaction.', dataType='integer',
               required=False, default=0)
        .param('assignmentId', 'The case open in the module, if any.', required=False)
        .param('clientVersion', 'The module version.', required=False)
    )
    def sessionHeartbeat(self, activeSeconds, assignmentId, clientVersion):
        user = requireAnnotatorOrReviewer(self.getCurrentUser())
        assignment = None
        if assignmentId:
            assignment = Assignment14().load(assignmentId, force=True)
            if assignment is not None and assignment['userId'] != user['_id']:
                assignment = None
        credited = rec.recordHeartbeat(user, activeSeconds, assignment,
                                       version=clientVersionFrom(clientVersion))
        return {'ok': True, 'credited': credited}

    @access.user
    @autoDescribeRoute(
        Description('Record that I opened one of my cases in the module (D63).')
        .param('assignmentId', 'The assignment opened.', paramType='path')
        .param('kind', 'new, resume, revise, recall or reopen.', required=False,
               default=act.OPEN_RESUME)
        .param('clientVersion', 'The module version.', required=False)
        .errorResponse('That case is assigned to someone else.', 403)
    )
    def caseOpened(self, assignmentId, kind, clientVersion):
        user = requireAnnotator(self.getCurrentUser())
        assignment = self._own(assignmentId, user)
        kind = rec.recordOpen(user, assignment, kind,
                              version=clientVersionFrom(clientVersion))
        return {'ok': True, 'kind': kind}

    @access.user
    @autoDescribeRoute(
        Description('Store my latest unsubmitted draft of a case (D63).')
        .notes('Upload the draft into the SegQueue14 incoming folder first, then '
               'call this with its file id. Only the latest draft per assignment is '
               'kept, in an admin-only folder; it is deleted when the assignment is '
               'submitted, released or expired. Reviewers can open it read-only.')
        .param('assignmentId', 'The assignment the draft belongs to.', paramType='path')
        .param('fileId', 'Girder file id of the uploaded draft.')
        .param('labelFormat', 'What the file is, as on submit.', required=False)
        .param('clientVersion', 'The module version.', required=False)
        .errorResponse('That case is assigned to someone else.', 403)
        .errorResponse('The assignment is not open any more.', 409)
    )
    def saveDraft(self, assignmentId, fileId, labelFormat, clientVersion):
        user = requireAnnotator(self.getCurrentUser())
        assignment = self._own(assignmentId, user)
        file = File().load(fileId, level=AccessType.WRITE, user=user)
        if file is None:
            refuse('no_such_file', 'That upload could not be found.', status=404)
        item = Item().load(file['itemId'], force=True)
        if assignment['state'] not in st.OPEN_STATES:
            # Submitted, released or expired since the autosave: nothing to keep.
            if item is not None:
                Item().remove(item)
            refuse(protocol.ERR_BAD_STATE,
                   f"This case is {assignment['state']}, so its draft is not kept.",
                   status=409, state=assignment['state'])
        if item is not None:
            Item().move(item, draftsFolder())
        previous = Draft14().replace(assignment, file,
                                     version=clientVersionFrom(clientVersion),
                                     labelFormat=str(labelFormat or '')[:40])
        if previous is not None and previous.get('itemId') != file.get('itemId'):
            removeDraftFile(previous)
        draft = Draft14().forAssignment(assignment['_id'])
        return {'ok': True, 'savedAt': draft['savedAt'].timestamp()}

    def _own(self, assignmentId, user):
        assignment = loadOwnAssignment(Assignment14(), assignmentId, user)
        if assignment['userId'] != user['_id']:
            # Even an admin: this is the annotator's own record.
            refuse('not_your_assignment', 'That case is assigned to someone else.',
                   status=403)
        return assignment

    # -------------------------------------------------------- reviewer side

    @access.user
    @autoDescribeRoute(
        Description('Every annotator\'s logins, time online and active, and cases '
                    'opened (D63). Reviewers and admins only.')
        .notes('"This week" starts Monday 00:00 America/Toronto. Online now means a '
               'heartbeat within 10 minutes.')
    )
    def activityAnnotators(self):
        requireReviewer(self.getCurrentUser())
        group = Group().findOne({'name': ANNOTATOR_GROUP})
        if group is None:
            return []
        now = rec._now()
        weekStart = act.week_start(now)
        rows = [rec.annotatorSummary(u, now=now, weekStart=weekStart).to_dict()
                for u in Group().listMembers(group)]
        return sorted(rows, key=lambda r: r['login'])

    @access.user
    @autoDescribeRoute(
        Description('One annotator\'s sessions and every case they opened (D63). '
                    'Reviewers and admins only.')
        .param('login', 'The annotator\'s login.', paramType='path')
        .param('limit', 'Rows per page of each list (at most 200).',
               dataType='integer', required=False, default=act.ANNOTATOR_PAGE)
        .param('offset', 'Rows to skip in each list.', dataType='integer',
               required=False, default=0)
        .errorResponse('No such annotator.', 404)
    )
    def annotatorDetail(self, login, limit, offset):
        requireReviewer(self.getCurrentUser())
        user = User().findOne({'login': str(login or '').lower()})
        if user is None:
            refuse('no_such_user', 'No such annotator.', status=404)
        limit, offset = _page(limit, offset)
        sessions, sessionTotal = rec.sessionRows(user['_id'], limit, offset)
        cases, caseTotal = rec.openedCaseRows(user['_id'], limit, offset)
        return {
            'login': user.get('login', ''),
            'summary': rec.annotatorSummary(user).to_dict(),
            'sessions': {'items': [s.to_dict() for s in sessions], 'total': sessionTotal},
            'cases': {'items': [c.to_dict() for c in cases], 'total': caseTotal},
            'limit': limit, 'offset': offset,
        }

    @access.user
    @autoDescribeRoute(
        Description('The latest unsubmitted draft of an assignment (D63). Reviewers '
                    'and admins only.')
        .param('assignmentId', 'The assignment.', paramType='path')
        .errorResponse('No draft is stored for that assignment.', 404)
    )
    def getDraft(self, assignmentId):
        requireReviewer(self.getCurrentUser())
        return rec.draftInfo(self._draft(assignmentId)).to_dict()

    @access.user
    @autoDescribeRoute(
        Description('Download the latest unsubmitted draft of an assignment (D63). '
                    'Reviewers and admins only.')
        .param('assignmentId', 'The assignment.', paramType='path')
        .errorResponse('No draft is stored for that assignment.', 404)
    )
    def downloadDraft(self, assignmentId):
        requireReviewer(self.getCurrentUser())
        draft = self._draft(assignmentId)
        file = File().load(draft['fileId'], force=True)
        if file is None:
            refuse('no_draft', 'The draft is missing from storage.', status=404)
        return File().download(file)

    def _draft(self, assignmentId):
        assignment = Assignment14().load(assignmentId, force=True)
        draft = Draft14().forAssignment(assignment['_id']) if assignment else None
        if draft is None:
            refuse('no_draft', 'No draft is stored for that case.', status=404)
        return draft
