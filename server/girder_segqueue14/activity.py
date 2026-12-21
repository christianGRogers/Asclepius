"""Annotator activity (D63, protocol 22): recording it, and summing it for reviewers.

Recording is called from the annotator routes (``rest/activity.py`` and the
existing assignment heartbeat) and is never allowed to break them: a failure is
logged and the route answers as it always has. Summing reads only the activity
collections (``models/activity.py``) plus counts every reviewer page already
shows (open assignments, submissions).

The rules -- session gap, online window, the Toronto week, the clamp on
``activeSeconds`` -- are ``segqueue14.activity``'s, shared with the module.
"""

import datetime
import logging

from segqueue import states as st
from segqueue14 import activity as act

from .models import Assignment14, Case14, Submission14
from .models.activity import (
    HEARTBEAT,
    LOGIN,
    OPEN,
    ActivityEvent14,
    Draft14,
    Session14,
)
from .models.submission import ANNOTATOR
from .utils import fullName

logger = logging.getLogger(__name__)


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _utc(dt):
    if dt is not None and dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


def _ts(dt):
    return None if dt is None else _utc(dt).timestamp()


# ------------------------------------------------------------------ recording


def recordLogin(user, version='', now=None):
    """A login (password or saved key, D62): a new session and a ``login`` event."""
    now = now or _now()
    session = Session14().start(user, version=version, at=now, login=True)
    ActivityEvent14().record(user, LOGIN, at=now, version=version or None,
                             sessionId=session['_id'])
    return session


def recordHeartbeat(user, activeSeconds=0, assignment=None, version='', now=None):
    """A heartbeat, with or without a case open: extend the session and append the
    event with the ``activeSeconds`` actually credited. Returns that number."""
    now = now or _now()
    session, credited = Session14().touch(user, activeSeconds, version=version, at=now)
    fields = {'activeSeconds': credited, 'sessionId': session['_id'],
              'version': version or None}
    if assignment is not None:
        fields.update(assignmentId=assignment['_id'], caseId=assignment['caseId'])
    ActivityEvent14().record(user, HEARTBEAT, at=now, **fields)
    return credited


def recordHeartbeatQuietly(user, activeSeconds=0, assignment=None, version=''):
    """``recordHeartbeat`` for the existing assignment heartbeat: never raises."""
    try:
        return recordHeartbeat(user, activeSeconds, assignment, version)
    except Exception:  # pragma: no cover - a failure here must not cost the lease
        logger.exception('could not record a heartbeat for %s', user.get('login'))
        return 0


def recordOpen(user, assignment, kind, version='', now=None):
    """The module opened a case: one ``open`` event, and the session extended."""
    now = now or _now()
    kind = act.clean_open_kind(kind)
    Session14().touch(user, 0, version=version, at=now)
    ActivityEvent14().record(user, OPEN, at=now, assignmentId=assignment['_id'],
                             caseId=assignment['caseId'], openKind=kind,
                             version=version or None)
    return kind


# -------------------------------------------------------------------- summing


def _sessionStats(userId, weekStart, now):
    stats = {'onlineTotal': 0.0, 'onlineWeek': 0.0, 'sessionsTotal': 0,
             'sessionsWeek': 0, 'lastSeen': None}
    for s in Session14().find({'userId': userId},
                              fields=['startedAt', 'lastSeen']):
        start, last = _utc(s['startedAt']), _utc(s['lastSeen'])
        stats['onlineTotal'] += max(0.0, (last - start).total_seconds())
        stats['onlineWeek'] += act.overlap_seconds(start, last, weekStart, now)
        stats['sessionsTotal'] += 1
        if last >= weekStart:
            stats['sessionsWeek'] += 1
        if stats['lastSeen'] is None or last > stats['lastSeen']:
            stats['lastSeen'] = last
    return stats


def _activeSums(userId, weekStart):
    rows = list(ActivityEvent14().collection.aggregate([
        {'$match': {'userId': userId, 'kind': HEARTBEAT}},
        {'$group': {
            '_id': None,
            'total': {'$sum': '$activeSeconds'},
            'week': {'$sum': {'$cond': [{'$gte': ['$at', weekStart]},
                                        '$activeSeconds', 0]}},
        }},
    ]))
    if not rows:
        return 0, 0
    return int(rows[0]['total'] or 0), int(rows[0]['week'] or 0)


def _latest(userId, query):
    doc = ActivityEvent14().collection.find_one(
        dict(query, userId=userId), sort=[('at', -1)])
    return doc


def _caseName(caseId):
    if not caseId:
        return ''
    case = Case14().load(caseId, force=True)
    return (case or {}).get('name', '') or ''


def annotatorSummary(user, now=None, weekStart=None):
    """One ``activity/annotators`` row (``segqueue14.activity.AnnotatorActivity``)."""
    now = now or _now()
    weekStart = weekStart or act.week_start(now)
    userId = user['_id']
    sessions = _sessionStats(userId, weekStart, now)
    activeTotal, activeWeek = _activeSums(userId, weekStart)
    login = _latest(userId, {'kind': LOGIN})
    active = _latest(userId, {'kind': HEARTBEAT, 'activeSeconds': {'$gt': 0}})

    lastSeen = sessions['lastSeen']
    window = datetime.timedelta(minutes=act.ONLINE_WINDOW_MINUTES)
    onlineNow = lastSeen is not None and now - lastSeen <= window
    currentCaseId = None
    if onlineNow:
        recent = _latest(userId, {'kind': {'$in': [HEARTBEAT, OPEN]},
                                  'at': {'$gte': now - window}})
        if recent is not None and recent.get('caseId'):
            held = Assignment14().collection.count_documents(
                {'_id': recent.get('assignmentId'), 'state': {'$in': sorted(st.OPEN_STATES)}},
                limit=1)
            if held:
                currentCaseId = recent['caseId']

    opened = ActivityEvent14().collection.distinct('caseId', {'userId': userId,
                                                              'kind': OPEN})
    openedWeek = ActivityEvent14().collection.distinct(
        'caseId', {'userId': userId, 'kind': OPEN, 'at': {'$gte': weekStart}})
    return act.AnnotatorActivity(
        login=user.get('login', ''), name=fullName(user),
        last_login=_ts((login or {}).get('at')),
        last_active=_ts((active or {}).get('at')),
        last_seen=_ts(lastSeen), online_now=onlineNow,
        current_case=_caseName(currentCaseId),
        current_case_id=str(currentCaseId) if currentCaseId else '',
        active_week=activeWeek, active_total=activeTotal,
        online_week=int(round(sessions['onlineWeek'])),
        online_total=int(round(sessions['onlineTotal'])),
        sessions_week=sessions['sessionsWeek'], sessions_total=sessions['sessionsTotal'],
        cases_opened_week=len(openedWeek), cases_opened_total=len(opened),
        submissions=Submission14().collection.count_documents(
            {'userId': userId, 'authorRole': ANNOTATOR}),
        open_assignments=Assignment14().countOpenForUser(userId),
    )


def sessionRows(userId, limit, offset, now=None):
    """``(rows, total)``: this user's sessions, newest first."""
    now = now or _now()
    gap = datetime.timedelta(minutes=act.SESSION_GAP_MINUTES)
    query = {'userId': userId}
    total = Session14().collection.count_documents(query)
    rows = []
    for s in Session14().find(query, sort=[('startedAt', -1)], limit=limit,
                              offset=offset):
        start, last = _utc(s['startedAt']), _utc(s['lastSeen'])
        rows.append(act.SessionRow(
            started_at=_ts(start), last_seen=_ts(last),
            # Over once the gap has passed with no contact; it ended at its last.
            ended_at=_ts(last) if now - last > gap else None,
            online=int(round(max(0.0, (last - start).total_seconds()))),
            active=int(s.get('activeSeconds') or 0), version=s.get('version', '') or ''))
    return rows, total


def openedCaseRows(userId, limit, offset):
    """``(rows, total)``: every case this user opened, most recently opened first."""
    events = ActivityEvent14().collection
    groups = list(events.aggregate([
        {'$match': {'userId': userId, 'kind': OPEN}},
        {'$group': {'_id': '$caseId', 'first': {'$min': '$at'}, 'last': {'$max': '$at'},
                    'times': {'$sum': 1}, 'kinds': {'$addToSet': '$openKind'}}},
        {'$sort': {'last': -1, '_id': 1}},
    ]))
    total = len(groups)
    page = groups[offset:offset + limit]
    caseIds = [g['_id'] for g in page]
    active = {r['_id']: int(r['total'] or 0) for r in events.aggregate([
        {'$match': {'userId': userId, 'kind': HEARTBEAT, 'caseId': {'$in': caseIds}}},
        {'$group': {'_id': '$caseId', 'total': {'$sum': '$activeSeconds'}}},
    ])}
    rows = []
    for g in page:
        latest = Assignment14().findOne({'userId': userId, 'caseId': g['_id']},
                                        sort=[('assignedAt', -1)])
        draft = None
        if latest is not None and latest['state'] in st.OPEN_STATES:
            draft = Draft14().forAssignment(latest['_id'])
        rows.append(act.OpenedCase(
            case_id=str(g['_id']), case_name=_caseName(g['_id']),
            assignment_id=str(latest['_id']) if latest else '',
            state=(latest or {}).get('state', ''),
            first_opened=_ts(g['first']), last_opened=_ts(g['last']),
            times_opened=int(g['times']), active=active.get(g['_id'], 0),
            kinds=sorted(k for k in g['kinds'] if k),
            has_draft=draft is not None,
            draft_saved_at=_ts((draft or {}).get('savedAt'))))
    return rows, total


def draftInfo(draft):
    from girder.models.user import User

    user = User().load(draft['userId'], force=True) or {}
    return act.DraftInfo(
        assignment_id=str(draft['assignmentId']), case_id=str(draft['caseId']),
        case_name=_caseName(draft['caseId']), login=user.get('login', ''),
        saved_at=_ts(draft.get('savedAt')), version=draft.get('version', '') or '',
        size_bytes=int(draft.get('sizeBytes') or 0), name=draft.get('name', '') or '',
        label_format=draft.get('labelFormat', '') or '')
