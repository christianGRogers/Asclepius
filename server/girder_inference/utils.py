"""Roles, storage, refusals and settings for the Inference Engine plugin."""

import hashlib
from typing import NoReturn, Optional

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


def isInferenceUser(user) -> bool:
    if not user:
        return False
    if user.get('admin'):
        return True
    group = Group().findOne({'name': USER_GROUP})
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
    Girder with no admin yet gets it on the first admin call instead."""
    owner = creator or _anyAdmin()
    if owner is None:
        return []
    if Group().findOne({'name': USER_GROUP}) is None:
        Group().createGroup(USER_GROUP, creator=owner, public=False,
                            description='May list and download Inference Engine models '
                                        '(D66).')
        return [USER_GROUP]
    return []


def userGroup(creator: Optional[dict] = None):
    ensureGroups(creator)
    return Group().findOne({'name': USER_GROUP})


# ------------------------------------------------------------------ storage


def rootCollection(creator: Optional[dict] = None) -> Optional[dict]:
    """The private ``Models`` collection. No group has any access to it: only site
    admins see it in Girder, and model users reach bundles only through the plugin."""
    found = Collection().findOne({'name': COLLECTION_NAME})
    if found is None:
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
    """``Models/<name>/<version>``, made if missing."""
    root = rootCollection(creator)
    model = Folder().createFolder(root, name, parentType='collection', public=False,
                                  creator=creator, reuseExisting=True)
    return Folder().createFolder(model, version, parentType='folder', public=False,
                                 creator=creator, reuseExisting=True)


def hashStoredFile(file: dict) -> str:
    digest = hashlib.sha256()
    for chunk in File().download(file, headers=False)():
        digest.update(chunk)
    return digest.hexdigest()

