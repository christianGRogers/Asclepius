"""Support code for the Inference Engine Slicer module (#446). Free of Slicer, Qt
and VTK at import time, so plain pytest can test it.

Named ``InferenceEngineLib`` because Slicer puts every scripted module's folder on
one ``sys.path``: a generic name would shadow, or be shadowed by, another module's.

* ``client``: Girder login and the inference routes (``InferenceClient``);
* ``savedlogin``: "Stay logged in on this computer" (D62);
* ``httpconsent``: the per-server confirmation for a plain http server (D76);
* ``manifest``: ``model.json`` and the model list;
* ``modelcache``: the local cache (resumable download, sha256 checks);
* ``decoders``, ``device``, ``runner``, ``predict_worker``: decoding, CPU/GPU, and
  the separate nnU-Net process;
* ``updater``: the module's own update check and install;
* ``standalone``, ``setupsteps``: the module's own Python on Slicer 5.8, and Set up's
  steps and time left (D74, D75).

Only ``client``, ``manifest`` and ``modelcache`` are imported here; the widget
imports the others itself.

``modelcache`` also uses the shared ``inference_bundle`` package (the pickle scan of
#444 PM decision 2), found the two ways SegQueue14 finds ``segqueue``:

    checkout   <repo>/slicer/InferenceEngine/InferenceEngineLib  with  <repo>/src
    packaged   .../qt-scripted-modules/InferenceEngineLib  with  .../inference_bundle
               beside it, vendored by ``slicer/build-extension-inference.py``
"""

import os as _os
import sys as _sys

_SRC = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.dirname(
    _os.path.dirname(_os.path.abspath(__file__))))), "src")
if _os.path.isdir(_os.path.join(_SRC, "inference_bundle")) and _SRC not in _sys.path:
    _sys.path.append(_SRC)

from .client import DEFAULT_SERVER_URL, InferenceClient, InferenceError
from .manifest import Manifest, ManifestError, ModelEntry
from .modelcache import CacheError, CachedModel, ModelCache, defaultRoot

__all__ = [
    "DEFAULT_SERVER_URL",
    "CacheError",
    "CachedModel",
    "InferenceClient",
    "InferenceError",
    "Manifest",
    "ManifestError",
    "ModelCache",
    "ModelEntry",
    "defaultRoot",
]
