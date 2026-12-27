"""The Inference Engine model registry (D66, #444), as a Girder 5 plugin beside SegQueue14.

It shares nothing writable with SegQueue14 or Janus-M:

=====================  ==========================  ==============================
                       SegQueue14                  this plugin
=====================  ==========================  ==============================
plugin name            ``segqueue14``              ``inference``
REST prefix            ``/segqueue14``             ``/inference``
Girder collection      ``SegQueue``                ``Models`` (admin-only)
Mongo collections      ``segqueue14_*``            ``inference_model``,
                                                   ``inference_download``
settings               ``segqueue14.*``            ``inference.*``
groups                 ``segqueue14-annotators``   ``inference-users``
wire protocol          SegQueue14 (22)             inference 1
=====================  ==========================  ==============================

Model users never get Girder access to ``Models``: they list and download through
``/inference``, which checks the group. Uninstalling the plugin leaves SegQueue14
exactly as it was. See DEPLOY.md.
"""

import logging
import os

from girder.plugin import GirderPlugin

logger = logging.getLogger(__name__)

__version__ = '0.2.0'

#: Set to keep the plugin installed but not mounted.
DISABLE_ENV = 'INFERENCE_DISABLE'
#: Set to re-raise a load failure instead of logging it.
STRICT_ENV = 'INFERENCE_STRICT'


class InferencePlugin(GirderPlugin):
    """Mounts ``/inference``. A failure to load is logged, never raised, so a broken
    install cannot stop Girder or SegQueue14."""

    DISPLAY_NAME = 'Inference Engine models'

    def load(self, info):
        if os.environ.get(DISABLE_ENV):
            logger.warning('The Inference Engine plugin is installed but disabled (%s is '
                           'set); /inference is not mounted.', DISABLE_ENV)
            return
        try:
            mount(info)
        except Exception:
            logger.exception('The Inference Engine plugin failed to load; /inference is not '
                             'mounted. The rest of Girder, including SegQueue14, is '
                             'unaffected.')
            if os.environ.get(STRICT_ENV):
                raise


def mount(info):
    try:
        import inference_bundle  # noqa: F401
    except ImportError as exc:
        raise ImportError(
            'girder-inference needs the `inference_bundle` package from the Asclepius '
            'repository (src/). Install the repository root first.') from exc

    from . import utils  # noqa: F401  (registers the inference.* settings)
    from .rest import InferenceResource

    info['apiRoot'].inference = InferenceResource()
    utils.ensureGroups()
    utils.rootCollection()
