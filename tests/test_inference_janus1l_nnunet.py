"""Janus 1-L's fold mean against nnU-Net 2.8.1's own ensembling code (D69, #464).

The worker's ``softmaxMean`` must give the bits ``nnUNetv2_ensemble`` gave 1-L on #302
(``nnunetv2.ensembling.ensemble.average_probabilities``, L-A32), and the module's decode of them
the labels ``threshold_export.py`` wrote. Runs in CI's nnU-Net job; synthetic arrays only.
"""

import sys
from pathlib import Path

import numpy as np
import pytest

ensemble = pytest.importorskip("nnunetv2.ensembling.ensemble")

REPO = Path(__file__).resolve().parents[1]
_MODULE = REPO / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))

from InferenceEngineLib import decoders  # noqa: E402
from InferenceEngineLib import predict_worker as pw  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_inference_janus1l import TE, fold_probabilities, near_threshold  # noqa: E402

T_C = 0.35


@pytest.mark.parametrize("seed", range(3))
def test_softmax_mean_is_nnunets_average_probabilities(seed, tmp_path):
    f0 = near_threshold(10 + seed)
    f1 = (0.97 * f0 + 0.03 * fold_probabilities(20 + seed, shape=f0.shape)).astype(np.float32)
    files = []
    for i, p in enumerate((f0, f1)):
        np.savez_compressed(tmp_path / f"f{i}.npz", probabilities=p)
        files.append(str(tmp_path / f"f{i}.npz"))
    want = ensemble.average_probabilities(files)
    got = pw.softmaxMean([f0.copy(), f1.copy()])
    assert got.dtype == want.dtype == np.float32 and got.tobytes() == want.tobytes()
    labels = decoders.get("fg_threshold").decode(None, got, {"decode_params": {"t": T_C}})
    np.testing.assert_array_equal(labels, TE.threshold(want, T_C))
