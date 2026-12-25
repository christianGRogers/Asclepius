"""Inference Engine decoder registry: built-in argmax, refusal of unknown names."""

import sys
from pathlib import Path

import numpy as np
import pytest

_MODULE = Path(__file__).resolve().parents[1] / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))

from InferenceEngineLib import decoders  # noqa: E402


def test_argmax_registered_and_hierarchical_reserved_only():
    assert "argmax" in decoders.names()
    assert "janus1f_hierarchical" not in decoders.names()
    assert "janus1f_hierarchical" in decoders.RESERVED
    with pytest.raises(KeyError, match="not available in this version"):
        decoders.get("janus1f_hierarchical")
    with pytest.raises(KeyError, match="Unknown decoder 'nope'"):
        decoders.get("nope")


def test_argmax_passes_label_map_through():
    dec = decoders.get("argmax")
    assert dec.passthrough and not dec.needsProbabilities
    labels = np.array([[0, 1], [2, 3]], dtype=np.int64)
    out = dec.decode(labels, None, None)
    assert out.dtype.kind == "u"
    np.testing.assert_array_equal(out, labels)


def test_argmax_over_probabilities():
    dec = decoders.get("argmax")
    probs = np.zeros((3, 2, 2), dtype=np.float32)
    probs[0, 0, 0] = 1
    probs[1, 0, 1] = 1
    probs[2, 1, :] = 1
    probs[0, 1, :] = 0.5
    out = dec.decode(None, probs, None)
    np.testing.assert_array_equal(out, [[0, 1], [2, 2]])
    with pytest.raises(ValueError):
        dec.decode(None, None, None)


def test_register_custom_decoder():
    class Plus(decoders.Decoder):
        name = "test_plus_one"
        needsProbabilities = True

        def decode(self, labelArray, probabilities, manifest):
            return np.asarray(labelArray) + 1

    try:
        decoders.register(Plus())
        assert "test_plus_one" in decoders.names()
        assert decoders.get("test_plus_one").needsProbabilities
    finally:
        decoders._REGISTRY.pop("test_plus_one", None)
    with pytest.raises(ValueError):
        decoders.register(decoders.Decoder())


def test_no_em_dash_in_inference_engine_lib_files():
    lib = _MODULE / "InferenceEngineLib"
    for name in ("decoders.py", "device.py", "runner.py", "predict_worker.py"):
        text = (lib / name).read_text(encoding="utf-8")
        assert "\u2014" not in text, name
        assert "\u2013" not in text, name
