"""SegQueue14 assignments, adapted from ``girder_segqueue.models.assignment``.

The same lease, the same guarded transitions and the same review sampling,
under ``segqueue14_assignment``. One addition: ``prelabelVersion``, copied from
the case when the lease is taken and updated when the prelabel is actually
downloaded, so a submission can say which model prediction it corrected.

Original notes follow.

Assignments: one annotator's lease on one case, and its whole timeline.

Every state change goes through ``transition``, which asks
``segqueue.states.apply_event`` whether the move is legal before writing
anything. No endpoint sets ``state`` directly. That single chokepoint is what
makes the lifecycle auditable: the timestamps recorded here are the raw material
for every dashboard number, and they are only ever written by the transition
that earned them.
"""

import datetime

from girder.constants import AccessType
from girder.exceptions import ValidationException
from girder.models.model_base import AccessControlledModel
from pymongo import ReturnDocument
from segqueue import policy as pol
from segqueue import states as st
from segqueue14 import plan as sqplan


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


#: Annotator benchmark reads (D43) say nothing about the pool: they are left out of
#: the record the sampling policy reads and of the approved-case quota.
NOT_BENCHMARK = {'$ne': sqplan.KIND_BENCHMARK}

#: Which timestamp each event stamps. Recorded declaratively so that the list of
#: things the dashboard can measure is visible in one place rather than scattered
#: through endpoint handlers.
_TIMESTAMP_FOR_EVENT = {
    st.DOWNLOAD: 'downloadedAt',
    st.SUBMIT: 'submittedAt',
    st.CLAIM_REVIEW: 'reviewClaimedAt',
    st.APPROVE: 'decidedAt',
    st.REJECT: 'decidedAt',
    st.REWORK: 'reworkedAt',
    st.RELEASE: 'releasedAt',
    st.RETURN_TO_POOL: 'releasedAt',
    st.EXPIRE: 'releasedAt',
    st.REOPEN: 'reopenedAt',
}


def kindForCase(case):
    """Benchmark (D43), reference-scored, paired (two reads, no reference) or normal."""
    if case.get('benchmark'):
        return sqplan.KIND_BENCHMARK
    if case.get('referenceFileId'):
        return sqplan.KIND_REFERENCE
    if int(case.get('replicasWanted', 1)) >= 2:
        return sqplan.KIND_PAIRED
    return sqplan.KIND_NORMAL


def _utc(dt):
    """Mongo hands datetimes back naive; they are UTC."""
    if dt is not None and dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


def attemptStart(assignment):
    """When the current attempt began: the original claim (``assignedAt``), or the
    latest rework or reopen after it. Both start a new attempt with a new lease."""
    stamps = [_utc(assignment.get(k)) for k in ('assignedAt', 'reworkedAt', 'reopenedAt')]
    stamps = [s for s in stamps if s is not None]
    return max(stamps) if stamps else None


def reclaimReason(assignment, policy, now):
    """Why the sweep should take this open assignment back, or None.

    Only the lease (D59). The lease is the stored ``deadline``, which ``transition``
    renews on REWORK and REOPEN -- not ``assignedAt + lease_days``, which for a
    reopened or reworked read is the *first* attempt's lease (``policy.reclaim_reason``'s
    reading, kept for the 0.13 plugin; ``assignedAt`` stays the original claim for
    the reports). The reason keeps ``policy.reclaim_reason``'s wording, which the
    readers report recognises, with the deadline that lapsed.

    A quiet client is never a reason (D59). Until plugin 0.7.3 an assignment was
    also taken back after ``stale_heartbeat_hours`` (72 h) without a heartbeat, so
    an annotator who closed Slicer for three days lost the case, and with it the
    local draft. ``lastHeartbeat`` is still recorded, for the reports, and
    ``stale_heartbeat_hours`` in the stored policy is ignored whatever its value.

    Never a reason for the annotator benchmark (D43): /next serves it before any
    pool case, so the invited annotator holds it until they submit it.
    """
    if assignment.get('kind') == sqplan.KIND_BENCHMARK:
        return None
    now = _utc(now)
    start = attemptStart(assignment)
    deadline = _utc(assignment.get('deadline'))
    if deadline is None and start is not None:
        deadline = start + datetime.timedelta(days=policy.lease_days)
    if deadline is not None and now >= deadline:
        days = (deadline - start).total_seconds() / 86400.0 if start else policy.lease_days
        return (f"lease of {days:.3g} days expired "
                f"(deadline {deadline.strftime('%Y-%m-%d %H:%M')} UTC)")
    return None


class Assignment14(AccessControlledModel):
    def initialize(self):
        self.name = 'segqueue14_assignment'
        self.ensureIndices([
            # "What am I holding?" -- the client's most frequent query.
            ([('userId', 1), ('state', 1)], {}),
            # "Who has this case?" -- duplicate pairing and admin reassignment.
            ([('caseId', 1), ('state', 1)], {}),
            # The lease sweeper's scan.
            ([('state', 1), ('deadline', 1)], {}),
            'submittedAt',
        ])
        self.exposeFields(level=AccessType.READ, fields={
            '_id', 'caseId', 'userId', 'state', 'attempt', 'assignedAt',
            'downloadedAt', 'submittedAt', 'decidedAt', 'deadline',
            'lastHeartbeat', 'reviewerComment', 'submissionId', 'prelabelVersion',
            'reopenedAt',
        })
        # `kind` is exposed only to admins: an annotator who can see that their
        # case is a gold seed can look up the answer, and a duplicate that is
        # known to be a duplicate measures nothing.
        self.exposeFields(level=AccessType.SITE_ADMIN,
                          fields={'kind', 'reviewRoll', 'benchmarkAttempt'})

    def validate(self, doc):
        if doc.get('state') not in st.ALL_STATES:
            raise ValidationException(f"Unknown assignment state {doc.get('state')!r}.", 'state')
        doc['attempt'] = int(doc.get('attempt', 1))
        doc.setdefault('reviewerComment', '')
        return doc

    # ------------------------------------------------------------- creation

    def createAssignment(self, case, user, kind=None, policy=None, extra=None):
        """Record the lease. The case's slot must already have been claimed.

        Ordering matters and is not arbitrary: ``Case.claim`` consumes the slot
        first, and only if it succeeds is this document written. Doing it the
        other way round would leave an assignment pointing at a case somebody
        else got.
        """
        policy = policy or pol.SamplingPolicy()
        if kind is None:
            kind = kindForCase(case)
        now = _now()
        doc = {
            'caseId': case['_id'],
            'userId': user['_id'],
            'state': st.ASSIGNED,
            'attempt': 1,
            'kind': kind,
            'assignedAt': now,
            'downloadedAt': None,
            'submittedAt': None,
            'decidedAt': None,
            'releasedAt': None,
            'lastHeartbeat': None,
            'deadline': now + datetime.timedelta(days=policy.lease_days),
            'reviewerComment': '',
            'submissionId': None,
            # Provenance (D10): which model prediction this read starts from.
            'prelabelVersion': case.get('prelabelVersion') or '',
            'prelabelFileId': case.get('prelabelFileId'),
        }
        doc.update(extra or {})
        return self.save(doc)

    def recordPrelabelServed(self, assignment, case):
        """The annotator has just downloaded the case's current prelabel.

        Recorded at download rather than trusted from the claim, because a D15
        refresh can swap the prelabel of a case that was assigned but not yet
        opened -- and what the read corrected is what was downloaded.
        """
        return self.collection.find_one_and_update(
            {'_id': assignment['_id']},
            {'$set': {'prelabelVersion': case.get('prelabelVersion') or '',
                      'prelabelFileId': case.get('prelabelFileId')}},
            return_document=ReturnDocument.AFTER,
        )

    # ----------------------------------------------------------- transitions

    def transition(self, assignment, event, policy=None, **extra):
        """Apply ``event``, stamping the timestamp it earns.

        Raises ``segqueue.states.TransitionError`` if the move is illegal --
        which the REST layer turns into a 409 rather than a 500, because an
        illegal move is almost always a client that retried a request whose
        first attempt actually succeeded.
        """
        newState = st.apply_event(assignment['state'], event)
        now = _now()

        update = {'state': newState, 'updated': now}
        stamp = _TIMESTAMP_FOR_EVENT.get(event)
        if stamp:
            update[stamp] = now

        if event in (st.REWORK, st.REOPEN):
            # A new attempt gets a fresh lease; otherwise a case rejected on day
            # six of a seven-day lease would expire before it could be fixed.
            # REOPEN (#315) is the same for the annotator: her own read, back.
            policy = policy or pol.SamplingPolicy()
            update['attempt'] = st.next_attempt(assignment.get('attempt', 1))
            update['deadline'] = now + datetime.timedelta(days=policy.lease_days)
            update['downloadedAt'] = None
            update['submittedAt'] = None
            # And the heartbeat starts over with it. The old one belongs to the
            # previous attempt -- often days old by the time a read is reopened or
            # reworked -- and left in place it made the very next sweep take the
            # case back as abandoned (all nine reads reopened on Nov 12 went that
            # way). None rather than now: a fresh claim starts with None too, and
            # the client heartbeats only the case that is open in Slicer, so `now`
            # would reclaim every other reopened read of an annotator working
            # through them one at a time once three days passed. With None, the
            # fresh deadline covers an annotator who never comes back, and 72 hours
            # of silence after the first heartbeat on this attempt still counts.
            update['lastHeartbeat'] = None

        update.update(extra)

        # Guarded update: the state we transitioned *from* must still be the
        # state in the database. Two reviewers hitting Approve on the same
        # submission both compute a legal transition; only one may apply it.
        result = self.collection.find_one_and_update(
            {'_id': assignment['_id'], 'state': assignment['state']},
            {'$set': update},
            return_document=ReturnDocument.AFTER,
        )
        if result is None:
            raise st.TransitionError(assignment['state'], event)
        if assignment['state'] in st.OPEN_STATES and newState not in st.OPEN_STATES:
            # Submitted (the submission supersedes it), released or expired: the
            # latest draft a reviewer could open (D63) goes with the open lease.
            from .activity import discardDraft

            discardDraft(assignment['_id'])
        return result

    def heartbeat(self, assignment):
        """Record contact from a client that is still working.

        A bare timestamp write, not a transition: heartbeats are frequent and
        must never be able to move the state machine.
        """
        return self.collection.find_one_and_update(
            {'_id': assignment['_id']},
            {'$set': {'lastHeartbeat': _now()}},
            return_document=ReturnDocument.AFTER,
        )

    # -------------------------------------------------------------- queries

    def forUser(self, userId, states=None):
        query = {'userId': userId}
        if states:
            query['state'] = {'$in': list(states)}
        return self.find(query, sort=[('assignedAt', 1)])

    def reopenedForUser(self, userId):
        """This user's open assignments that were reopened for her own revision
        (#315), oldest first: served before anything new."""
        return list(self.find({
            'userId': userId, 'state': {'$in': sorted(st.OPEN_STATES)},
            'startFileId': {'$ne': None}}, sort=[('assignedAt', 1)]))

    def openForUser(self, userId):
        """Assignments that count against this user's concurrency limit."""
        return list(self.forUser(userId, sorted(st.OPEN_STATES)))

    def countOpenForUser(self, userId):
        return self.collection.count_documents({
            'userId': userId,
            'state': {'$in': sorted(st.OPEN_STATES)},
        })

    def activeForCase(self, caseId):
        return list(self.find({
            'caseId': caseId,
            'state': {'$in': sorted(st.ACTIVE_STATES)},
        }))

    def benchmarkHistory(self, caseId, userId=None):
        """Every benchmark lease on ``caseId`` (of ``userId``), oldest first."""
        query = {'caseId': caseId, 'kind': sqplan.KIND_BENCHMARK}
        if userId is not None:
            query['userId'] = userId
        return list(self.find(query, sort=[('assignedAt', 1)]))

    def approvedForCase(self, caseId):
        """Approved assignments, oldest first -- the duplicate partner lookup."""
        return list(self.find({'caseId': caseId, 'state': st.APPROVED},
                              sort=[('decidedAt', 1)]))

    def pendingReview(self, limit=50, offset=0):
        """The reviewer queue: submitted, unclaimed, oldest first.

        Oldest first on purpose. Newest-first would let a backlog's oldest
        submissions age indefinitely, and the annotator waiting on one of them
        is blocked from reworking it.
        """
        return list(self.find(
            {'state': st.SUBMITTED, 'needsReview': True},
            limit=limit, offset=offset, sort=[('submittedAt', 1)],
        ))

    def reclaimable(self, policy, now=None):
        """Open assignments whose lease has expired (D59: never for a quiet client).

        Never a benchmark assignment (D43). Judged by ``reclaimReason``, the same
        function the sweep records its reason with, so what is taken back and why
        can never disagree. Evaluated in Python over the (small) set of open
        assignments -- a few dozen at any moment.
        """
        now = now or _now()
        return [a for a in self.find({'state': {'$in': sorted(st.OPEN_STATES)},
                                      'kind': NOT_BENCHMARK})
                if reclaimReason(a, policy, now)]

    def recordFor(self, userId):
        """Build the ``AnnotatorRecord`` the sampling policy reads.

        One aggregation over this user's decided assignments. The streak
        counters need ordering, so they are folded in Python over a projection
        of decision times -- a few hundred documents per user per semester, and
        only on submit.
        """
        decided = list(self.find(
            {'userId': userId, 'state': {'$in': [st.APPROVED, st.REJECTED]},
             'kind': NOT_BENCHMARK},
            fields=['state', 'decidedAt'],
            sort=[('decidedAt', 1)],
        ))
        approved = sum(1 for a in decided if a['state'] == st.APPROVED)
        rejected = sum(1 for a in decided if a['state'] == st.REJECTED)

        cleanStreak = 0
        for assignment in reversed(decided):
            if assignment['state'] != st.APPROVED:
                break
            cleanStreak += 1

        # Submissions since the last rejection, counting ones still awaiting a
        # verdict -- probation is about work done since the mistake, not about
        # verdicts returned since then.
        lastRejection = None
        for assignment in reversed(decided):
            if assignment['state'] == st.REJECTED:
                lastRejection = assignment.get('decidedAt')
                break

        query = {'userId': userId, 'submittedAt': {'$ne': None}, 'kind': NOT_BENCHMARK}
        if lastRejection is not None:
            query['submittedAt'] = {'$gt': lastRejection}
        sinceRejection = self.collection.count_documents(query)

        return pol.AnnotatorRecord(
            approved=approved,
            rejected=rejected,
            clean_streak=cleanStreak,
            since_rejection=sinceRejection,
        )
