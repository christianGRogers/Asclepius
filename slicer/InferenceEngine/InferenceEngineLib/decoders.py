"""Decoders: turn raw nnU-Net output into the label map the module loads.

A model's manifest names its decoder in ``decode``. The module only runs
decoders that are built in and registered here; a manifest naming any other
decoder is refused (``manifest.checkUsable`` is given ``names()``), because a
decoder is code and model bundles never carry code.

Built in:

- ``argmax``: nnU-Net already writes the argmax label map, so this passes the
  label map through. Given only class probabilities (``C x ...``), it takes
  the argmax over axis 0.
- ``fg_threshold`` (D69, Janus 1-L): a voxel is foreground where the summed
  non-background probability is at least ``t`` (the manifest's
  ``decode_params = {"t": ...}``), and its class is the argmax among the
  non-background classes. At ``t == 0.5`` it is nnU-Net's argmax. This is
  ``experiments/Crucible/j1l_r1/threshold_export.py``'s ``threshold``, rule for
  rule, the export 1-L was scored with (#302, look C).

A decoder also says how the worker must run the model so that its
probabilities are the ones the decoder was designed for:

- ``foldEnsemble``: ``"nnunet"`` (nnU-Net's predictor with every fold, which
  averages the folds' logits) or ``"softmax_mean"`` (each fold run on its own,
  then the softmax outputs averaged as ``nnUNetv2_ensemble`` does).
- ``mirroring``: False turns test-time mirroring off (``--disable_tta``).
- ``float32Probabilities``: the worker writes probabilities as float32, not
  float16, so a threshold sees the values the export of record saw.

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


    #: How the worker combines folds: "nnunet" (nnU-Net's own logit mean) or
    #: "softmax_mean" (one run per fold, the mean of their softmax outputs).
    foldEnsemble = "nnunet"
    #: Test-time mirroring. False passes --no-mirroring to the worker.
    mirroring = True
    #: Probabilities written as float32 instead of float16.
    float32Probabilities = False

    def paramProblems(self, params) -> List[str]:
        """What is wrong with the manifest's ``decode_params`` for this decoder ([] if
        nothing). The base decoder takes no parameters."""
        if params in (None, {}):
            return []
        if not isinstance(params, dict):
            return ["decode_params must be an object"]
        return ["decoder '%s' takes no parameters, got %s"
                % (self.name, ", ".join(sorted(map(str, params))))]

    def checkParams(self, params) -> None:
        """Raise ValueError, in plain text, if ``params`` do not suit this decoder."""
        problems = self.paramProblems(params)
        if problems:
            raise ValueError("The model's decoder settings are not valid: %s."
                             % "; ".join(problems))


def _params(manifest):
    """The manifest's ``decode_params`` (a Manifest, or a plain dict for tests)."""
    if manifest is None:
        return {}
    if isinstance(manifest, dict):
        return manifest.get("decode_params") or {}
    return getattr(manifest, "decode_params", None) or {}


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


class FgThresholdDecoder(Decoder):
    """Foreground where sum(p[1:]) >= t, class = argmax of p[1:] (+1); D69, Janus 1-L.

    Bit for bit ``threshold_export.threshold(prob, t)`` (#302's export of record):
    the probabilities are taken as float32, the foreground at ``t == 0.5`` is
    ``argmax(p) > 0``, otherwise ``p[1:].sum(0) >= t``, and the result is uint8.
    """

    name = "fg_threshold"
    needsProbabilities = True
    passthrough = False
    foldEnsemble = "softmax_mean"
    mirroring = False
    float32Probabilities = True

    def paramProblems(self, params) -> List[str]:
        if not isinstance(params, dict):
            return ["decoder 'fg_threshold' needs decode_params = {\"t\": <threshold>}"]
        problems = []
        extra = sorted(str(k) for k in params if k != "t")
        if extra:
            problems.append("unknown decode_params %s" % ", ".join(extra))
        t = params.get("t")
        if (isinstance(t, bool) or not isinstance(t, (int, float)) or t != t
                or not 0.0 < float(t) < 1.0):
            problems.append("decode_params.t must be a number between 0 and 1, not %r" % (t,))
        return problems

    @staticmethod
    def threshold(prob, t):
        """``threshold_export.threshold``: prob is (C, ...) with class 0 background."""
        import numpy as np

        vessel = prob[1:].argmax(0).astype(np.uint8) + 1
        fg = prob.argmax(0) > 0 if t == 0.5 else prob[1:].sum(0) >= t
        return np.where(fg, vessel, 0).astype(np.uint8)

    def decode(self, labelArray, probabilities, manifest):
        import numpy as np

        params = _params(manifest)
        self.checkParams(params)
        if probabilities is None:
            raise ValueError("fg_threshold decoder needs class probabilities")
        probs = np.asarray(probabilities).astype(np.float32)
        if probs.ndim < 2 or probs.shape[0] < 2:
            raise ValueError(
                "fg_threshold decoder expects probabilities shaped (classes, ...) with a "
                "background and at least one foreground class, got %r" % (probs.shape,))
        if probs.shape[0] - 1 > 255:
            raise ValueError("fg_threshold decoder supports at most 255 foreground classes")
        return self.threshold(probs, float(params["t"]))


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


def paramProblems(name: str, params) -> List[str]:
    """What is wrong with ``params`` (``decode_params``) for the decoder ``name``; [] if
    nothing or if ``name`` is not registered (``manifest.checkUsable`` refuses that)."""
    decoder = _REGISTRY.get(name)
    return decoder.paramProblems(params) if decoder is not None else []


def names() -> List[str]:
    """Sorted names of the registered decoders (pass to manifest.checkUsable)."""
    return sorted(_REGISTRY)


register(ArgmaxDecoder())
register(FgThresholdDecoder())
