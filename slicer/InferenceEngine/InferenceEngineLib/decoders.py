"""Decoders: turn raw nnU-Net output into the label map the module loads.

A model's manifest names its decoder in ``decode``. The module only runs
decoders that are built in and registered here; a manifest naming any other
decoder is refused (``manifest.checkUsable`` is given ``names()``), because a
decoder is code and model bundles never carry code.

Built in:

- ``argmax``: nnU-Net already writes the argmax label map, so this passes the
  label map through. Given only class probabilities (``C x ...``), it takes
  the argmax over axis 0.

Reserved, NOT registered yet:

- ``janus1f_hierarchical``: the hierarchical coronary decoder of the janus1f
  models. It needs the class probabilities (``needsProbabilities = True``).
  Until it is implemented and registered here, manifests naming it are
  refused. ``RESERVED`` lists such names so the widget can say "this model
  needs a newer module" instead of "unknown decoder".

numpy is imported lazily inside ``decode`` so this module imports without it.
"""

from typing import Dict, List

# Names kept for decoders that are planned but not implemented. They are not
# in ``names()`` so manifests using them are refused.
RESERVED = ("janus1f_hierarchical",)


class Decoder:
    """Base decoder.

    ``decode(labelArray, probabilities, manifest)`` returns an integer numpy
    label array with the same spatial shape as the input. ``labelArray`` is
    nnU-Net's label map (or None); ``probabilities`` is the ``C x ...`` class
    probability array, given only when ``needsProbabilities`` is True (or when
    the worker wrote it anyway), else None.

    ``passthrough`` True means the decoded result is nnU-Net's label map
    unchanged whenever that label map exists, so callers can skip reading and
    rewriting the image.
    """

    name = ""
    needsProbabilities = False
    passthrough = False

    def decode(self, labelArray, probabilities, manifest):
        raise NotImplementedError


class ArgmaxDecoder(Decoder):
    name = "argmax"
    needsProbabilities = False
    passthrough = True

    def decode(self, labelArray, probabilities, manifest):
        import numpy as np

        if labelArray is not None:
            return np.asarray(labelArray).astype(np.uint16, copy=False)
        if probabilities is None:
            raise ValueError("argmax decoder needs a label map or class probabilities")
        probs = np.asarray(probabilities)
        if probs.ndim < 2:
            raise ValueError(
                "argmax decoder expects probabilities shaped (classes, ...), got %r"
                % (probs.shape,)
            )
        return np.argmax(probs, axis=0).astype(np.uint16)


_REGISTRY: Dict[str, Decoder] = {}


def register(decoder: Decoder) -> Decoder:
    """Register a decoder instance under ``decoder.name`` (replaces a same-named one)."""
    name = getattr(decoder, "name", "")
    if not name or not isinstance(name, str):
        raise ValueError("a decoder needs a non-empty string name")
    _REGISTRY[name] = decoder
    return decoder


def get(name: str) -> Decoder:
    """Return the decoder registered as ``name``; KeyError with plain text if unknown."""
    try:
        return _REGISTRY[name]
    except KeyError:
        if name in RESERVED:
            raise KeyError(
                "Decoder '%s' is not available in this version of the module. "
                "Update the Inference Engine module to use this model." % name
            ) from None
        raise KeyError(
            "Unknown decoder '%s'. This module knows: %s." % (name, ", ".join(names()))
        ) from None


def names() -> List[str]:
    """Sorted names of the registered decoders (pass to manifest.checkUsable)."""
    return sorted(_REGISTRY)


register(ArgmaxDecoder())
