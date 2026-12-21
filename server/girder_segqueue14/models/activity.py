"""Annotator activity (D63, protocol 22): what a reviewer's "Logins and live
sessions" section reads.

Three collections, none of which any existing route reads or writes:

* ``segqueue14_activity`` -- **append-only events**: a ``login``, a ``heartbeat``
  (with the ``activeSeconds`` it carried and the case it was for, if any) or an
  ``open`` (a case opened in the module, and how). Never edited, never deleted.
  Every sum the reviewer sees is a sum over these.
* ``segqueue14_session`` -- one document per session, kept up to date by the
  writes above so "last login" and "online now" are one indexed read. A session
  is derivable from the events (``segqueue14.activity``'s rule); this is a
  convenience, not a second source of truth.
* ``segqueue14_draft`` -- **the latest draft per assignment** and nothing older:
  overwritten on every upload, deleted when the assignment is submitted, released
  or expired (``Assignment14.transition`` and ``recall.undoRecall`` call
  ``discardDraft``). The file sits in ``SegQueue/drafts``, admin-only, like a
  submission's.

Never a password, a token or a key: logins, times, counts, case ids and the
module version.
"""

import datetime
import logging

from girder.exceptions import ValidationException
from girder.models.model_base import Model
from pymongo import DESCENDING, ReturnDocument
from segqueue14 import activity as act

logger = logging.getLogger(__name__)

LOGIN = 'login'
HEARTBEAT = 'heartbeat'
OPEN = 'open'
EVENT_KINDS = (LOGIN, HEARTBEAT, OPEN)


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _utc(dt):
    if dt is not None and dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


class ActivityEvent14(Model):
    """Append-only: ``record`` inserts, nothing updates or removes."""

    def initialize(self):
        self.name = 'segqueue14_activity'
        self.ensureIndices([
            ([('userId', 1), ('kind', 1), ('at', 1)], {}),
            ([('userId', 1), ('caseId', 1)], {}),
            'at',
        ])

    def validate(self, doc):
        if doc.get('kind') not in EVENT_KINDS:
            raise ValidationException(f"Unknown activity event {doc.get('kind')!r}.", 'kind')
        return doc

    def record(self, user, kind, at=None, **fields):
        doc = {'userId': user['_id'], 'login': user.get('login', ''), 'kind': kind,
               'at': at or _now()}
        doc.update({k: v for k, v in fields.items() if v is not None})
        return self.save(doc)


class Session14(Model):
    def initialize(self):
        self.name = 'segqueue14_session'
        self.ensureIndices([
            ([('userId', 1), ('lastSeen', -1)], {}),
            ([('userId', 1), ('startedAt', -1)], {}),
        ])

    def validate(self, doc):
        return doc

    def latest(self, userId):
        return self.findOne({'userId': userId}, sort=[('lastSeen', DESCENDING)])

    def start(self, user, version='', at=None, login=True):
        """A new session, at a login (or at contact after a gap)."""
        at = at or _now()
        return self.save({
            'userId': user['_id'], 'login': user.get('login', ''),
            'startedAt': at, 'lastSeen': at, 'activeSeconds': 0, 'heartbeats': 0,
            'version': version or '', 'viaLogin': bool(login),
        })

    def touch(self, user, activeSeconds=0, version='', at=None):
        """Extend the user's current session, or start one after a gap.

        Returns ``(session, credited)``: ``credited`` is ``activeSeconds`` as
        clamped (``activity.clamp_active_seconds``) against the time since the
        session's previous contact -- what the heartbeat event records too, so the
        session's total and the events' sum agree.
        """
        at = at or _now()
        gap = datetime.timedelta(minutes=act.SESSION_GAP_MINUTES)
        current = self.latest(user['_id'])
        if current is not None and at - _utc(current['lastSeen']) <= gap:
            elapsed = max(0.0, (at - _utc(current['lastSeen'])).total_seconds())
            credited = act.clamp_active_seconds(activeSeconds, elapsed)
            update = {'$max': {'lastSeen': at},
                      '$inc': {'activeSeconds': credited, 'heartbeats': 1}}
            if version and not current.get('version'):
                update['$set'] = {'version': version}
            session = self.collection.find_one_and_update(
                {'_id': current['_id']}, update, return_document=ReturnDocument.AFTER)
            if session is not None:
                return session, credited
        # A first contact after a gap: nothing to measure the interval against, so
        # no more than one heartbeat's worth.
        credited = act.clamp_active_seconds(activeSeconds, act.HEARTBEAT_SECONDS)
        session = self.start(user, version=version, at=at, login=False)
        session = self.collection.find_one_and_update(
            {'_id': session['_id']},
            {'$inc': {'activeSeconds': credited, 'heartbeats': 1}},
            return_document=ReturnDocument.AFTER)
        return session, credited


class Draft14(Model):
    """The latest draft of each assignment: one document, overwritten."""

    def initialize(self):
        self.name = 'segqueue14_draft'
        self.ensureIndices([
            (['assignmentId'], {'unique': True}),
            'userId',
        ])

    def validate(self, doc):
        return doc

    def forAssignment(self, assignmentId):
        return self.findOne({'assignmentId': assignmentId})

    def replace(self, assignment, file, version='', labelFormat='', at=None):
        """Point the assignment's draft at ``file``; return the previous document
        (whose file the caller removes), or None."""
        doc = {
            'assignmentId': assignment['_id'], 'caseId': assignment['caseId'],
            'userId': assignment['userId'], 'attempt': assignment.get('attempt', 1),
            'fileId': file['_id'], 'itemId': file.get('itemId'),
            'name': file.get('name', ''), 'sizeBytes': int(file.get('size') or 0),
            'savedAt': at or _now(), 'version': version or '',
            'labelFormat': labelFormat or '',
        }
        return self.collection.find_one_and_replace(
            {'assignmentId': assignment['_id']}, doc, upsert=True,
            return_document=ReturnDocument.BEFORE)


def removeDraftFile(doc):
    """Remove a draft document's stored item. Quiet: a draft is never worth a 500."""
    from girder.models.item import Item

    if not doc or not doc.get('itemId'):
        return
    try:
        item = Item().load(doc['itemId'], force=True)
        if item is not None:
            Item().remove(item)
    except Exception:  # pragma: no cover - storage trouble is logged, not raised
        logger.exception('could not remove draft item %s', doc.get('itemId'))


def discardDraft(assignmentId):
    """Delete an assignment's draft and its file: it was submitted (the submission
    supersedes it), released or expired. Safe to call when there is none."""
    try:
        doc = Draft14().collection.find_one_and_delete({'assignmentId': assignmentId})
    except Exception:  # pragma: no cover
        logger.exception('could not discard the draft of %s', assignmentId)
        return None
    removeDraftFile(doc)
    return doc
