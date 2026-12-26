"""``/api/v1/inference``: the Inference Engine model registry (D66, #444).

Model users (``inference-users``, and Girder site admins): ``project``, ``models`` and
a release's ``download``. Site admins: register a bundle, deprecate a release or change
its notes, and add or remove model users.

Everyone else, logged in, gets 403 ``not_an_inference_user``; an anonymous request
gets Girder's 401. A model user calling an admin route gets 403
``not_an_inference_admin``.
"""

import logging

import cherrypy
from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource, setResponseHeader
from girder.models.file import File
from girder.models.group import Group
from girder.models.item import Item
from girder.models.user import User
from inference_bundle import PROTOCOL_VERSION, check_bundle

from . import __version__
from .constants import (
    ERR_BAD_REQUEST,
    ERR_DUPLICATE,
    ERR_IMMUTABLE,
    ERR_INVALID_BUNDLE,
    ERR_MISSING,
    ERR_NO_FILE,
    ERR_NO_MODEL,
    ERR_NO_USER,
    ERR_UNTRUSTED_GROUP,
    ERR_UNTRUSTED_STORAGE,
    STATUS_CURRENT,
    STATUS_DEPRECATED,
    USER_GROUP,
)
from .models import DuplicateKeyError, InferenceDownload, InferenceModel, releaseInfo
from .utils import (
    hashStoredFile,
    moduleVersions,
    refuse,
    releaseFolder,
    requireAdmin,
    requireInferenceUser,
    rootCollection,
    userGroup,
)

logger = logging.getLogger(__name__)

#: Notes longer than this are refused.
MAX_NOTES = 4000


def _requireTrustedStorage(creator=None):
    root = rootCollection(creator)
    if root is None:
        refuse(ERR_UNTRUSTED_STORAGE, 'The Models collection is missing, or was not made by '
               'a site admin or is shared with others, so the Inference Engine will not use '
               'it. A site admin must fix it (DEPLOY.md).', status=503)
    return root


def _release(name, version):
    doc = InferenceModel().find_release(name, version)
    if doc is None:
        refuse(ERR_NO_MODEL, f'No released model {name}@{version}.', status=404)
    return doc


class InferenceResource(Resource):
    def __init__(self):
        super().__init__()
        self.resourceName = 'inference'
        self.route('GET', ('project',), self.getProject)
        self.route('GET', ('models',), self.listModels)
        self.route('GET', ('models', ':name', ':version', 'download'), self.download)
        self.route('POST', ('models',), self.register)
        self.route('GET', ('files', ':id', 'sha256'), self.fileSha256)
        self.route('PUT', ('models', ':name', ':version'), self.update)
        self.route('POST', ('users',), self.setUser)

    # ------------------------------------------------------------ model users

    @access.user
    @autoDescribeRoute(
        Description('The Inference Engine protocol and the module versions.')
        .errorResponse('Not an Inference Engine model user.', 403)
    )
    def getProject(self):
        requireInferenceUser(self.getCurrentUser())
        return {'protocol': PROTOCOL_VERSION, 'server_version': __version__,
                'module': moduleVersions()}

    @access.user
    @autoDescribeRoute(
        Description('Every released model, newest first, current and deprecated.')
        .errorResponse('Not an Inference Engine model user.', 403)
    )
    def listModels(self):
        requireInferenceUser(self.getCurrentUser())
        return [releaseInfo(d) for d in InferenceModel().listed()]

    @access.user
    @autoDescribeRoute(
        Description('Download one release\'s bundle zip. Every request is logged.')
        .notes('Honours one `Range: bytes=N-` or `bytes=N-M` with a 206, so a client can '
               'resume. Every request is logged with the byte range served (`offset`, '
               '`end`), so a resume can be counted with the download it continues. No '
               'browser-cookie auth: send `Girder-Token`.')
        .param('name', 'The model name.', paramType='path')
        .param('version', 'The model version.', paramType='path')
        .errorResponse('Not an Inference Engine model user.', 403)
        .errorResponse('No such release.', 404)
    )
    def download(self, name, version):
        user = requireInferenceUser(self.getCurrentUser())
        doc = _release(name, version)
        file = File().load(doc['fileId'], force=True)
        if file is None:
            refuse(ERR_MISSING, f'The bundle for {name}@{version} is missing from storage.',
                   status=500)
        _requireTrustedStorage()
        size = int(file.get('size') or 0)
        offset, endByte = 0, None
        ranges = cherrypy.lib.httputil.get_ranges(cherrypy.request.headers.get('Range'), size)
        if ranges:
            offset, endByte = ranges[0]
        # Every request, from any byte (#450 blocking item 2): a client cannot skip the
        # log by asking for bytes=1-.
        InferenceDownload().log(user, name, version, offset,
                                size if endByte is None else endByte)
        stream = File().download(file, offset, endByte=endByte)
        setResponseHeader('X-Inference-Sha256', doc['sha256'])
        return stream

    # ----------------------------------------------------------------- admins

    @access.user
    @autoDescribeRoute(
        Description('Register an uploaded bundle as a release (Girder admins).')
        .notes('Opens the zip, checks model.json against the D66 contract and every '
               'listed sha256, refuses a duplicate name@version, then moves the bundle\'s '
               'item to Models/<name>/<version>/. A release is never edited or deleted.')
        .jsonParam('body', '{name, version, file_id}', paramType='body', requireObject=True)
        .errorResponse('Not a Girder admin.', 403)
        .errorResponse('The bundle breaks the contract.', 400)
        .errorResponse('That name@version is already released.', 409)
    )
    def register(self, body):
        admin = requireAdmin(self.getCurrentUser())
        name, version, fileId = (body.get('name'), body.get('version'), body.get('file_id'))
        if not all(isinstance(v, str) and v for v in (name, version, fileId)):
            refuse(ERR_BAD_REQUEST, 'Give name, version and file_id.', status=400)
        existing = InferenceModel().find_release(name, version)
        if existing is not None:
            refuse(ERR_DUPLICATE, f'{name}@{version} is already released; a release is '
                   'never replaced. Bump the version.', status=409,
                   existing=releaseInfo(existing))
        try:
            file = File().load(fileId, force=True)
        except Exception:
            file = None
        if file is None or not file.get('itemId'):
            refuse(ERR_NO_FILE, f'No uploaded file {fileId}.', status=404)
        if InferenceModel().findOne({'fileId': file['_id']}) is not None:
            refuse(ERR_DUPLICATE, 'That file is already the bundle of another release.',
                   status=409)
        _requireTrustedStorage(admin)

        with File().open(file) as handle:
            manifest, errors = check_bundle(handle)
        if not errors and (manifest.get('name') != name or manifest.get('version') != version):
            errors = [f"model.json is {manifest.get('name')}@{manifest.get('version')}, "
                      f'not {name}@{version}']
        if errors:
            refuse(ERR_INVALID_BUNDLE, 'The bundle breaks the D66 contract: '
                   + '; '.join(errors[:5]), status=400, errors=errors)

        sha256 = hashStoredFile(file)
        try:
            doc = InferenceModel().register(manifest, file, sha256, admin)
        except DuplicateKeyError:
            refuse(ERR_DUPLICATE, f'{name}@{version} is already released.', status=409,
                   existing=releaseInfo(InferenceModel().find_release(name, version)))
        try:
            item = Item().load(file['itemId'], force=True)
            Item().move(item, releaseFolder(name, version, admin))
        except Exception:
            InferenceModel().collection.delete_one({'_id': doc['_id']})
            logger.exception('Could not move the bundle of %s@%s into Models', name, version)
            raise
        logger.info('Inference Engine: %s registered %s@%s (sha256 %s)',
                    admin.get('login'), name, version, sha256)
        return releaseInfo(doc)

    @access.user
    @autoDescribeRoute(
        Description('The sha256 of a stored file, read from the assetstore (Girder admins).')
        .notes('For `model-release upload` (#482): before it reuses a file it uploaded '
               'earlier, it checks that the bytes janus holds are its bundle. Reads the '
               'whole file; nothing is stored or changed.')
        .param('id', 'The Girder file id.', paramType='path')
        .errorResponse('Not a Girder admin.', 403)
        .errorResponse('No such file.', 404)
    )
    def fileSha256(self, id):
        requireAdmin(self.getCurrentUser())
        try:
            file = File().load(id, force=True)
        except Exception:
            file = None
        if file is None:
            refuse(ERR_NO_FILE, f'No file {id}.', status=404)
        return {'file_id': str(file['_id']), 'size': int(file.get('size') or 0),
                'sha256': hashStoredFile(file)}

    @access.user
    @autoDescribeRoute(
        Description('Deprecate a release, or change its notes (Girder admins).')
        .notes('Only {"status": "deprecated"} and {"notes": "..."} are accepted. A '
               'deprecated release stays deprecated; nothing else about a release changes.')
        .param('name', 'The model name.', paramType='path')
        .param('version', 'The model version.', paramType='path')
        .jsonParam('body', '{status?, notes?}', paramType='body', requireObject=True)
        .errorResponse('Not a Girder admin.', 403)
        .errorResponse('No such release.', 404)
        .errorResponse('A release is never edited.', 409)
    )
    def update(self, name, version, body):
        requireAdmin(self.getCurrentUser())
        doc = _release(name, version)
        extra = sorted(set(body) - {'status', 'notes'})
        if extra:
            refuse(ERR_IMMUTABLE, 'Only status and notes may change; a release is never '
                   'edited. Not: ' + ', '.join(extra), status=409)
        status, notes = body.get('status'), body.get('notes')
        if status is None and notes is None:
            refuse(ERR_BAD_REQUEST, 'Give status and/or notes.', status=400)
        if notes is not None and (not isinstance(notes, str) or len(notes) > MAX_NOTES):
            refuse(ERR_BAD_REQUEST, f'notes must be text of at most {MAX_NOTES} characters.',
                   status=400)
        if status is not None:
            if status == STATUS_CURRENT and doc['status'] == STATUS_DEPRECATED:
                refuse(ERR_IMMUTABLE, 'A deprecated release stays deprecated.', status=409)
            if status not in (STATUS_CURRENT, STATUS_DEPRECATED):
                refuse(ERR_BAD_REQUEST, 'status must be "deprecated".', status=400)
        if status == STATUS_DEPRECATED and doc['status'] != STATUS_DEPRECATED:
            doc = InferenceModel().deprecate(doc, notes)
        elif notes is not None:
            doc = InferenceModel().set_notes(doc, notes)
        return releaseInfo(doc)

    @access.user
    @autoDescribeRoute(
        Description('Add a user to, or remove one from, inference-users (Girder admins).')
        .notes('Never creates an account: make the account in Girder first.')
        .jsonParam('body', '{login | userId, member: true|false}', paramType='body',
                   requireObject=True)
        .errorResponse('Not a Girder admin.', 403)
        .errorResponse('No such user.', 404)
    )
    def setUser(self, body):
        admin = requireAdmin(self.getCurrentUser())
        member = body.get('member', True)
        if not isinstance(member, bool):
            refuse(ERR_BAD_REQUEST, 'member must be true or false.', status=400)
        user = None
        if body.get('userId'):
            try:
                user = User().load(body['userId'], force=True)
            except Exception:
                user = None
        elif body.get('login'):
            user = User().findOne({'login': str(body['login']).lower()})
        else:
            refuse(ERR_BAD_REQUEST, 'Give login or userId.', status=400)
        if user is None:
            refuse(ERR_NO_USER, 'No such user.', status=404)
        group = userGroup(admin)
        if group is None:
            refuse(ERR_UNTRUSTED_GROUP, f'The {USER_GROUP} group exists but was not made by a '
                   'site admin, or a non-admin can manage it, so the Inference Engine will '
                   'not use it. A site admin must remove or rename it (DEPLOY.md).',
                   status=503)
        if member:
            Group().addUser(group, user)
        else:
            Group().removeUser(group, user)
        user = User().load(user['_id'], force=True)
        logger.info('Inference Engine: %s set %s member=%s', admin.get('login'),
                    user.get('login'), member)
        return {'login': user.get('login'), 'userId': str(user['_id']),
                'member': group['_id'] in (user.get('groups') or []),
                'group': USER_GROUP}
