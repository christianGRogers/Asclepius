"""The Inference Engine model bundle (D66, #444): the manifest schema and the bundle check.

Stdlib only and Python 3.9-clean, like ``segqueue``: the Girder plugin
(``server/girder_inference``) checks a bundle with it at registration, the model release
pipeline can check one before upload, and the Slicer module can check one before running
it, so all three agree on one schema.
"""

from .manifest import (
    BUNDLE_MODEL_JSON,
    EXECUTABLE_SUFFIXES,
    KNOWN_DECODERS,
    MANIFEST_KEYS,
    PROTOCOL_VERSION,
    check_bundle,
    parse_semver,
    validate_manifest,
)

__all__ = [
    "BUNDLE_MODEL_JSON",
    "EXECUTABLE_SUFFIXES",
    "KNOWN_DECODERS",
    "MANIFEST_KEYS",
    "PROTOCOL_VERSION",
    "check_bundle",
    "parse_semver",
    "validate_manifest",
]
