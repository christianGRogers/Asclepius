"""Released models (``inference_model``) and their downloads (``inference_download``).

A **release** is one ``name@version``: its manifest as ``model.json`` had it, the
bundle's sha256 and size, the Girder file that holds it, ``released_at`` (the
manifest's), ``registered_at`` and ``registered_by``, ``status`` and ``notes``. It is
never deleted and its bundle and manifest are never changed: only ``status`` (current
to deprecated, once) and ``notes`` move. ``(name, version)`` is unique in Mongo, so two
registrations of one release cannot both land.

A **download** is one row per download request, resumed ones included:
``{user, model, version, at, offset, end}``. ``offset`` is the first byte served and
``end`` one past the last, so a whole download is ``offset == 0, end == size_bytes`` and a
resume can be folded into the download it continues when counting (#444 PM decision 4).
No IP. Nothing updates or deletes these.
"""

import datetime

from girder.models.model_base import Model
from inference_bundle.manifest import parse_released_at, semver_key
from pymongo.errors import DuplicateKeyError

from .constants import (
    DOWNLOAD_COLLECTION,
    MODEL_COLLECTION,
    STATUS_CURRENT,
    STATUS_DEPRECATED,
)


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.isoformat().replace('+00:00', 'Z')


class InferenceModel(Model):
    def initialize(self):
        self.name = MODEL_COLLECTION
        self.ensureIndices([
            ([('name', 1), ('version', 1)], {'unique': True}),
            'fileId',
            'released_at',
        ])

    def validate(self, doc):
        return doc

    def find_release(self, name, version):
        return self.findOne({'name': name, 'version': version})

    def register(self, manifest, file, sha256, user):
        """Insert one release. Raises ``DuplicateKeyError`` if ``name@version`` exists."""
        doc = {
            'name': manifest['name'],
            'version': manifest['version'],
            'manifest': manifest,
            'status': STATUS_CURRENT,
            'notes': '',
            'released_at': parse_released_at(manifest['released_at']),
            'registered_at': _now(),
            'registered_by': user['_id'],
            'size_bytes': int(file['size']),
            'sha256': sha256,
            'fileId': file['_id'],
        }
        self.collection.insert_one(doc)
        return doc

    def listed(self):
        """Every release, newest ``released_at`` first, then the newest version."""
        docs = list(self.find({}))
        docs.sort(key=lambda d: (d.get('released_at') or datetime.datetime.min,
                                 semver_key(d['version'])), reverse=True)
        return docs

    def deprecate(self, doc, notes=None):
        update = {'status': STATUS_DEPRECATED, 'deprecated_at': _now()}
        if notes is not None:
            update['notes'] = notes
        self.collection.update_one({'_id': doc['_id']}, {'$set': update})
        doc.update(update)
        return doc

    def set_notes(self, doc, notes):
        self.collection.update_one({'_id': doc['_id']}, {'$set': {'notes': notes}})
        doc['notes'] = notes
        return doc


def releaseInfo(doc):
    """What ``GET inference/models`` returns for one release: the manifest, plus."""
    out = dict(doc['manifest'])
    out.update({
        'status': doc['status'],
        'released_at': doc['manifest'].get('released_at') or _iso(doc.get('released_at')),
        'registered_at': _iso(doc.get('registered_at')),
        'size_bytes': doc['size_bytes'],
        'sha256': doc['sha256'],
        'file_id': str(doc['fileId']),
        'notes': doc.get('notes', ''),
    })
    return out


class InferenceDownload(Model):
    """Append-only: ``log`` inserts; nothing in this plugin updates or deletes."""

    def initialize(self):
        self.name = DOWNLOAD_COLLECTION
        self.ensureIndices(['user', ([('model', 1), ('version', 1)], {}), 'at'])

    def validate(self, doc):
        return doc

    def log(self, user, name, version, offset, end):
        # Exactly {user, model, version, at, offset, end} (#444, PM decision 4); no login
        # (the user id names the user) and no IP.
        doc = {'user': user['_id'], 'model': name, 'version': version, 'at': _now(),
               'offset': int(offset), 'end': int(end)}
        self.collection.insert_one(doc)
        return doc


__all__ = ['DuplicateKeyError', 'InferenceDownload', 'InferenceModel', 'releaseInfo']
