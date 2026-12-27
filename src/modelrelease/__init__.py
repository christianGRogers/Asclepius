"""model-release: package a trained nnU-Net model as a #444 (D66) bundle, upload it to janus,
register it with ``POST inference/models`` and tag it. Issue #447.

Modules:

* :mod:`modelrelease.spec`     the contract: ``models/<name>.toml`` and the bundle's ``model.json``
* :mod:`modelrelease.guard`    refuses a model trained on sealed, quality-0 or twin cases
* :mod:`modelrelease.package`  writes the bundle zip, ``model.json`` and ``MODEL_CARD.md``
* :mod:`modelrelease.upload`   resumable chunked upload to ``Models/<name>/<version>/``, register
* :mod:`modelrelease.tag`      the ``model-<name>-v<version>`` tag and release notes (dry run)
* :mod:`modelrelease.deprecate` ``PUT inference/models/<name>/<version>`` deprecated (#495)
* :mod:`modelrelease.cli`      ``model-release package|upload|tag|deprecate``

Standard library only (Python 3.9+), so it runs on a Trillium login node with nothing installed;
``package`` imports ``segtrain`` and ``janusm`` from this checkout for the guards.
"""

__version__ = "0.1.0"
