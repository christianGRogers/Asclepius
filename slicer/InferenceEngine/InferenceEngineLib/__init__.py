"""Support code for the Inference Engine Slicer module (#446). Free of Slicer, Qt
and VTK at import time, so plain pytest can test it.

Named ``InferenceEngineLib`` because Slicer puts every scripted module's folder on
one ``sys.path``: a generic name would shadow, or be shadowed by, another module's.

* ``client``: Girder login and the inference routes (``InferenceClient``);
* ``savedlogin``: "Stay logged in on this computer" (D62);
* ``manifest``: ``model.json`` and the model list;
* ``modelcache``: the local cache (resumable download, sha256 checks);
* ``decoders``, ``device``, ``runner``, ``predict_worker``: decoding, CPU/GPU, and
  the separate nnU-Net process;
* ``updater``: the module's own update check and install.

Only the first four are imported here; the widget imports the others itself.
"""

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
