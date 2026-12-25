"""Roles, storage, refusals and settings for the Inference Engine plugin."""

import hashlib
import logging
from typing import NoReturn, Optional

from girder.constants import AccessType
from girder.exceptions import RestException, ValidationException
from girder.models.collection import Collection
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.group import Group
from girder.models.setting import Setting
from girder.models.user import User
from girder.utility import setting_utilities
from inference_bundle import PROTOCOL_VERSION, parse_semver

from .constants import (
    COLLECTION_NAME,
    ERR_NOT_ADMIN,
    ERR_NOT_USER,
    SETTING_MODULE_LATEST,
    SETTING_MODULE_MIN,
    USER_GROUP,
)

logger = logging.getLogger(__name__)

PROTOCOL_NAME = 'inference'


def errorBody(code: str, message: str, **detail) -> dict:
    body = {'protocol': PROTOCOL_NAME, 'protocolVersion': PROTOCOL_VERSION,
            'code': code, 'message': message}
    if detail:
        body['detail'] = detail
    return body


def refuse(code: str, message: str, status: int = 400, **detail) -> NoReturn:
    """A structured refusal: Girder's error body carries ``extra`` = {code, message}."""
    raise RestException(message, code=status, extra=errorBody(code, message, **detail))


# ----------------------------------------------------------------- settings


def _validateVersionSetting(doc):
    value = doc['value']
    if value in (None, ''):
        doc['value'] = ''
        return
    if parse_semver(value) is None:
        raise ValidationException(
            f"{doc['key']} must be a semantic version (MAJOR.MINOR.PATCH) or empty.",
            'value')


setting_utilities.validator(SETTING_MODULE_MIN)(_validateVersionSetting)
setting_utilities.validator(SETTING_MODULE_LATEST)(_validateVersionSetting)


@setting_utilities.default(SETTING_MODULE_MIN)
def _defaultModuleMin():
    return ''


@setting_utilities.default(SETTING_MODULE_LATEST)
def _defaultModuleLatest():
    return ''


def moduleVersions() -> dict:
    """``{min_version, latest_version}``; None for a setting nobody has set."""
    return {'min_version': Setting().get(SETTING_MODULE_MIN) or None,
            'latest_version': Setting().get(SETTING_MODULE_LATEST) or None}


# -------------------------------------------------------------------- roles


def isAdmin(user) -> bool:
    return bool(user and user.get('admin'))


# ------------------------------------------------- trust (#450 blocking item 1)
#
# Any logged-in Girder user may create a group or (by policy) a collection with a free
# name, and becomes its admin. So ``inference-users`` and ``Models`` are found by name
# but trusted only if a site admin created them and no one else can manage them.
# Otherwise they are ignored and an error is logged: only site admins are model users,
# and nothing is registered into or downloaded from an untrusted ``Models``.


def _isSiteAdminId(userId) -> bool:
    if userId is None:
        return False
    try:
        found = User().load(userId, force=True)
    except Exception:
        return False
    return bool(found and found.get('admin'))


def _accessProblem(doc, manageLevel: int) -> Optional[str]:
    """Why ``doc`` (a group or collection) is not admin-only at ``manageLevel``."""
    if not _isSiteAdminId(doc.get('creatorId')):
        return 'it was not created by a Girder site admin'
    access = doc.get('access') or {}
    for entry in access.get('users') or []:
        if entry.get('level', 0) >= manageLevel and not _isSiteAdminId(entry.get('id')):
            return f"user {entry.get('id')} is not a site admin but has access to it"
    for entry in access.get('groups') or []:
        if entry.get('level', 0) >= manageLevel:
            return f"group {entry.get('id')} has access to it"
    return None


def groupProblem(group) -> Optional[str]:
    """``inference-users`` is trusted when a site admin created it and no one but site
    admins may manage it (moderators, WRITE, can invite; admins, ADMIN, can promote)."""
    return _accessProblem(group, AccessType.WRITE)


def collectionProblem(collection) -> Optional[str]:
    """``Models`` is trusted when a site admin created it, it is private, and no
    non-admin user and no group has any access to it."""
    if collection.get('public'):
        return 'it is public'
    return _accessProblem(collection, AccessType.READ)


def _warnUntrusted(what: str, problem: str):
    logger.error('Inference Engine: refusing the existing %s: %s. Only site admins can '
                 'use the Inference Engine until a site admin fixes this (DEPLOY.md, '
                 '"Before the first install").', what, problem)


def trustedUserGroup():
    """``inference-users`` if it exists and is trusted, else None."""
    group = Group().findOne({'name': USER_GROUP})
    if group is None:
        return None
    problem = groupProblem(group)
    if problem:
        _warnUntrusted(f'group {USER_GROUP!r}', problem)
        return None
    return group


def isInferenceUser(user) -> bool:
    if not user:
        return False
    if user.get('admin'):
        return True
    group = trustedUserGroup()
    return group is not None and group['_id'] in (user.get('groups') or [])


def requireInferenceUser(user):
    if not isInferenceUser(user):
        refuse(ERR_NOT_USER,
               f'Your account is not an Inference Engine model user ({USER_GROUP}). Ask '
               'the project admin to add you.', status=403)
    return user


def requireAdmin(user):
    requireInferenceUser(user)
    if not isAdmin(user):
        refuse(ERR_NOT_ADMIN, 'Only a Girder admin may do this.', status=403)
    return user


def _anyAdmin():
    return User().findOne({'admin': True})


def ensureGroups(creator: Optional[dict] = None) -> list:
    """Create ``inference-users`` if missing. Needs an admin to own it; a brand-new
    Girder with no admin yet gets it on the first admin call instead. An existing group
    that is not trusted is never adopted (and its name is taken, so none is made)."""
    owner = creator or _anyAdmin()
    if owner is None:
        return []
    existing = Group().findOne({'name': USER_GROUP})
    if existing is not None:
        problem = groupProblem(existing)
        if problem:
            _warnUntrusted(f'group {USER_GROUP!r}', problem)
        return []
    Group().createGroup(USER_GROUP, creator=owner, public=False,
                        description='May list and download Inference Engine models (D66).')
    return [USER_GROUP]


def userGroup(creator: Optional[dict] = None):
    """The trusted ``inference-users`` (made if missing), or None if it is untrusted."""
    ensureGroups(creator)
    return trustedUserGroup()


# ------------------------------------------------------------------ storage


def rootCollection(creator: Optional[dict] = None) -> Optional[dict]:
    """The private ``Models`` collection. No group has any access to it: only site
    admins see it in Girder, and model users reach bundles only through the plugin.
    None if no admin exists yet, or if an existing ``Models`` is not trusted."""
    found = Collection().findOne({'name': COLLECTION_NAME})
    if found is not None:
        problem = collectionProblem(found)
        if problem:
            _warnUntrusted(f'collection {COLLECTION_NAME!r}', problem)
            return None
    else:
        owner = creator or _anyAdmin()
        if owner is None:
            return None
        found = Collection().createCollection(
            COLLECTION_NAME, creator=owner, public=False, reuseExisting=True,
            description='Released Inference Engine model bundles (D66), at '
                        '<name>/<version>/<bundle>.zip. Admin-only: model users download '
                        'through /inference.')
    return found


def releaseFolder(name: str, version: str, creator: dict) -> dict:
    """``Models/<name>/<version>``, made if missing. The caller has checked that
    ``Models`` is trusted."""
    root = rootCollection(creator)
    if root is None:
        raise RuntimeError(f'The {COLLECTION_NAME} collection is missing or not trusted.')
    model = Folder().createFolder(root, name, parentType='collection', public=False,
                                  creator=creator, reuseExisting=True)
    return Folder().createFolder(model, version, parentType='folder', public=False,
                                 creator=creator, reuseExisting=True)


def hashStoredFile(file: dict) -> str:
    digest = hashlib.sha256()
    for chunk in File().download(file, headers=False)():
        digest.update(chunk)
    return digest.hexdigest()

