"""The Inference Engine model bundle (D66, #444): the manifest schema and the bundle check.

Stdlib only and Python 3.9-clean, like ``segqueue``: the Girder plugin
(``server/girder_inference``) checks a bundle with it at registration, the model release
pipeline can check one before upload, and the Slicer module can check one before running
it, so all three agree on one schema. ``scan_checkpoint`` checks a checkpoint's pickle
against an allowlist without loading it, and ``check_bundle`` runs it on every fold.
``label_mismatch`` checks ``labels`` against the model's own ``dataset.json`` (D68).
"""

from .labels import label_mismatch
from .manifest import (
    BUNDLE_MODEL_JSON,
    EXECUTABLE_SUFFIXES,
    KNOWN_DECODERS,
    MANIFEST_KEYS,
    OPTIONAL_KEYS,
    PROTOCOL_VERSION,
    check_bundle,
    decode_param_problems,
    parse_semver,
    validate_manifest,
)
from .pickle_scan import PICKLE_ALLOWED_GLOBALS, scan_checkpoint, scan_pickle

__all__ = [
    "BUNDLE_MODEL_JSON",
    "EXECUTABLE_SUFFIXES",
    "KNOWN_DECODERS",
    "MANIFEST_KEYS",
    "OPTIONAL_KEYS",
    "PICKLE_ALLOWED_GLOBALS",
    "PROTOCOL_VERSION",
    "check_bundle",
    "decode_param_problems",
    "label_mismatch",
    "parse_semver",
    "scan_checkpoint",
    "scan_pickle",
    "validate_manifest",
]
