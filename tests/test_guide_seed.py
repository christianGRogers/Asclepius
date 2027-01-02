"""The user guides' screenshot data (tools/docs): the ImageCAS-X seed and the demo model.

No network and no CT: small arrays stand in for ImageCAS 0011 and its annotation.
"""

import json
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools" / "docs"))
sys.path.insert(0, str(REPO / "src"))

import guide_seed  # noqa: E402


def test_classes_follow_the_four_class_collapse_with_d1_and_om1_apart():
    # ImageCAS-X values: 1 LM, 2 LAD, 3 LCx, 4 D1, 5 D2, 6 OM1, 8 IM, 9 RCA, 10 R-PDA.
    icx = np.array([[[0, 1, 2, 3, 4, 5, 6, 8, 9, 10]]])
    classes, four = guide_seed.classes_from_icx(icx, (1.0, 1.0, 1.0))
    assert four.tolist() == [[[0, 1, 2, 3, 2, 2, 3, 3, 4, 4]]]
    assert classes.tolist() == [[[0, 1, 2, 3, 8, 2, 14, 3, 4, 4]]]
    # What the screenshot script puts back together is the four-class collapse.
    assert (((classes == 2) | (classes == 8)) == (four == 2)).all()
    assert (((classes == 3) | (classes == 14)) == (four == 3)).all()


def test_crop_box_pads_in_mm_and_stays_inside():
    mask = np.zeros((40, 50, 60), bool)
    mask[10:20, 5:6, 50:55] = True
    box = guide_seed.crop_box(mask, (0.5, 1.0, 2.0), margin_mm=4.0)
    assert box == (slice(2, 28), slice(1, 10), slice(48, 57))
    small = np.zeros((4, 4, 4), bool)
    small[1, 1, 1] = True
    assert guide_seed.crop_box(small, (1, 1, 1), 10) == (slice(0, 4),) * 3


def test_cropped_affine_keeps_the_world_position():
    affine = np.array([[-0.33, 0, 0, 65.3], [0, 0.33, 0, 72.7], [0, 0, 0.5, 39.5],
                       [0, 0, 0, 1]])
    box = (slice(10, 20), slice(3, 9), slice(7, 8))
    out = guide_seed.cropped_affine(affine, box)
    np.testing.assert_allclose(out @ [0, 0, 0, 1], affine @ [10, 3, 7, 1])
    np.testing.assert_allclose(out[:3, :3], affine[:3, :3])


def test_only_the_decided_case(tmp_path):
    with pytest.raises(SystemExit, match="0011"):
        guide_seed.main([str(tmp_path / "ImageCAS__0001.nii.gz"),
                         str(tmp_path / "2.coronary.nii.gz"), str(tmp_path / "out")])
    with pytest.raises(SystemExit, match="0011"):
        guide_seed.main([str(tmp_path / "ImageCAS__0011.nii.gz"),
                         str(tmp_path / "1.coronary.nii.gz"), str(tmp_path / "out")])
    for wrong in ("111.img.nii.gz", "1.img.nii.gz", "ImageCAS__00110.nii.gz"):
        with pytest.raises(SystemExit, match="0011"):
            guide_seed.main([str(tmp_path / wrong), str(tmp_path / "11.coronary.nii.gz"),
                             str(tmp_path / "out")])


def test_the_case_passes_the_release_guard_and_is_not_the_benchmark():
    guard = pytest.importorskip("modelrelease.guard")
    assert guide_seed.CASE != "c0000"
    assert guide_seed.ICX_FILE == f"{int(guide_seed.CASE[1:]) + 1}.coronary.nii.gz"
    guard.refuse_trained_on_sealed([guide_seed.CASE])


def test_the_demo_model_plans_shrink_consistently(tmp_path):
    import guide_model

    path = tmp_path / "plans.json"
    arch = {"n_stages": 6, "features_per_stage": [32, 64, 128, 256, 320, 320],
            "kernel_sizes": [[3, 3, 3]] * 6, "strides": [[1, 1, 1]] + [[2, 2, 2]] * 5,
            "n_conv_per_stage": [2] * 6, "n_conv_per_stage_decoder": [2] * 5}
    path.write_text(json.dumps({"configurations": {guide_model.CONFIGURATION: {
        "patch_size": [128, 96, 128], "batch_size": 2,
        "architecture": {"arch_kwargs": arch}}}}))
    guide_model.small_plans(path)
    cfg = json.loads(path.read_text())["configurations"][guide_model.CONFIGURATION]
    a = cfg["architecture"]["arch_kwargs"]
    assert cfg["patch_size"] == guide_model.PATCH
    n = a["n_stages"]
    assert len(a["features_per_stage"]) == len(a["kernel_sizes"]) == len(a["strides"]) == n
    assert len(a["n_conv_per_stage_decoder"]) == n - 1
    # The patch divides by the network's total downsampling.
    total = np.prod(np.array(a["strides"]), axis=0)
    assert all(p % t == 0 for p, t in zip(cfg["patch_size"], total))
    assert guide_model.CASE == guide_seed.CASE


def test_the_demo_model_card_names_no_dataset():
    pytest.importorskip("requests")
    import guide_server

    assert "ImageCAS" not in guide_server.MODEL_TOML
    assert "Not a medical model" in guide_server.MODEL_TOML


def test_the_demo_model_check_scores_each_class():
    import guide_model

    truth = np.zeros((4, 4, 4), np.uint8)
    truth[0, :2] = 1
    truth[1] = 2
    pred = truth.copy()
    pred[1, :2] = 0
    scores = guide_model.dice_by_class(pred, truth)
    assert scores == {"LM": 1.0, "LAD": round(2 * 8 / (8 + 16), 3), "LCx": 0.0, "RCA": 0.0}
    assert min(scores.values()) < guide_model.MIN_DICE


def test_right_handed_keeps_every_voxel_in_place():
    affine = np.array([[-0.33, 0, 0, 38.6], [0, 0.33, 0, 110.3], [0, 0, 0.5, 44.45],
                       [0, 0, 0, 1]])
    array = np.arange(2 * 3 * 4).reshape(2, 3, 4)
    out, moved = guide_seed.right_handed(array, affine)
    assert np.linalg.det(moved[:3, :3]) > 0
    for ijk in np.ndindex(array.shape):
        i, j, k = ijk
        np.testing.assert_allclose(moved @ [i, j, array.shape[2] - 1 - k, 1],
                                   affine @ [i, j, k, 1])
        assert out[i, j, array.shape[2] - 1 - k] == array[ijk]
    same, kept = guide_seed.right_handed(out, moved)
    assert same is out and kept is moved
