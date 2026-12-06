"""#417 (0.25.13): *Inverse cut* on the class's own box gives the same voxels as on
the whole CT -- ``inversecut.cut_cropped`` against ``inside_region`` +
``inverse_cut`` on full arrays, the 0.25.0-0.25.12 path, on the same inputs.

Covered: an outline in a slice view (an affine display matrix, including an
oblique one), one in the 3D view (a perspective projection), an empty class
filled from the seed, the fail-safe (an outline that holds none of the voxels),
a voxel exactly on the outline's edge, and many random cases. Inside Slicer,
``tests/slicer_selftest14.py`` compares the effect's two paths on real segments
(``cutInBox`` and ``cutOnCtGrid``) in a slice view, a lightbox pane and the 3D view.
"""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

LIB = Path(__file__).resolve().parents[1] / "slicer" / "SegQueue14" / "SegQueue14Lib"


def _module():
    spec = importlib.util.spec_from_file_location("inversecut_417", LIB / "inversecut.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ic = _module()
SHAPE = (24, 40, 48)  # k, j, i


def _slice_view(turn_degrees=0.0, scale=3.0, shift=(5.0, -7.0)):
    """Voxel index -> a slice view's XY: affine, dropping k (an axial view)."""
    t = np.radians(turn_degrees)
    m = np.eye(4)
    m[0, :3] = scale * np.array([np.cos(t), -np.sin(t), 0.0])
    m[1, :3] = scale * np.array([np.sin(t), np.cos(t), 0.0])
    m[2, :3] = [0.0, 0.0, 1.0]
    m[0, 3], m[1, 3] = shift
    return m


def _three_d_view():
    """Voxel index -> display, through a perspective camera looking down k."""
    view = np.eye(4)
    view[:3, 3] = [-SHAPE[2] / 2.0, -SHAPE[1] / 2.0, -SHAPE[0] - 60.0]
    f, near, far = 2.0, 1.0, 500.0
    projection = np.array([[f, 0, 0, 0], [0, f, 0, 0],
                           [0, 0, (far + near) / (near - far), 2 * far * near / (near - far)],
                           [0, 0, -1, 0]])
    viewport = np.array([[300.0, 0, 0, 300.0], [0, 300.0, 0, 300.0], [0, 0, 1, 0],
                         [0, 0, 0, 1]])
    return viewport @ projection @ view


def _full(segment, seed, matrix, polygon):
    """0.25.0-0.25.12: full-CT arrays."""
    source = segment if segment.any() else seed
    if source is None or not source.any():
        return None, None
    inside = ic.inside_region(source, matrix, polygon)
    return ic.inverse_cut(segment, inside, seed)


def _boxed(segment, seed, matrix, polygon):
    """0.25.13: each mask cropped to its own box, the result pasted back."""
    seg_crop, seg_off = ic.crop(segment)
    seed_crop, seed_off = ic.crop(seed) if seed is not None else (None, None)
    result, offset, used = ic.cut_cropped(seg_crop, seg_off, seed_crop, seed_off,
                                          matrix, polygon)
    if result is None:
        return None, used
    full = np.zeros(SHAPE, np.uint8)
    k0, j0, i0 = offset
    nk, nj, ni = result.shape
    full[k0:k0 + nk, j0:j0 + nj, i0:i0 + ni] = result
    return full, used


def _same(segment, seed, matrix, polygon):
    want, want_used = _full(segment, seed, matrix, polygon)
    got, got_used = _boxed(segment, seed, matrix, polygon)
    assert got_used == want_used
    if want is None:
        assert got is None
    else:
        assert got.dtype == want.dtype and np.array_equal(got, want)
    return got, got_used


def _tube(lo, hi, k=(4, 20)):
    mask = np.zeros(SHAPE, np.uint8)
    mask[k[0]:k[1], lo[0]:hi[0], lo[1]:hi[1]] = 1
    return mask


def _square(matrix, i0, j0, i1, j1, k=12):
    """A lasso round voxels i0..i1, j0..j1 (half a voxel out), in the view."""
    corners = [(i0 - 0.5, j0 - 0.5), (i1 + 0.5, j0 - 0.5), (i1 + 0.5, j1 + 0.5),
               (i0 - 0.5, j1 + 0.5)]
    return ic.project(np.array([[i, j, k] for i, j in corners]), matrix)


@pytest.mark.parametrize("matrix", [_slice_view(), _slice_view(20.0, 2.5, (40.0, 3.0))],
                         ids=["axial", "oblique"])
def test_a_slice_view_outline_keeps_the_same_voxels(matrix):
    segment = _tube((10, 8), (30, 40))
    got, used = _same(segment, None, matrix, _square(matrix, 15, 12, 25, 30))
    assert used == "segment" and 0 < int(got.sum()) < int(segment.sum())


def test_a_3d_view_outline_keeps_the_same_voxels():
    matrix = _three_d_view()
    segment = _tube((10, 8), (30, 40))
    got, used = _same(segment, None, matrix, _square(matrix, 15, 12, 25, 30, k=0))
    assert used == "segment" and 0 < int(got.sum()) < int(segment.sum())


@pytest.mark.parametrize("matrix", [_slice_view(), _three_d_view()], ids=["slice", "3d"])
def test_an_empty_class_takes_the_same_seed_voxels(matrix):
    seed = _tube((5, 5), (35, 12)) | _tube((20, 30), (25, 45))
    got, used = _same(np.zeros(SHAPE, np.uint8), seed, matrix,
                      _square(matrix, 4, 20, 14, 36, k=0))
    assert used == "seed" and 0 < int(got.sum()) < int(seed.sum())


@pytest.mark.parametrize("matrix", [_slice_view(), _three_d_view()], ids=["slice", "3d"])
def test_the_fail_safe_is_the_same_nothing_changes(matrix):
    segment = _tube((10, 8), (20, 18))
    far = _square(matrix, 36, 30, 44, 38, k=0)
    assert _same(segment, None, matrix, far) == (None, "outside")
    seed = _tube((10, 8), (20, 18))
    assert _same(np.zeros(SHAPE, np.uint8), seed, matrix, far) == (None, "outside")


def test_nothing_to_cut_is_the_same():
    empty = np.zeros(SHAPE, np.uint8)
    matrix = _slice_view()
    poly = _square(matrix, 1, 1, 10, 10)
    assert _same(empty, None, matrix, poly) == (None, None)
    assert _same(empty, empty.copy(), matrix, poly) == (None, None)


def test_a_segment_with_voxels_ignores_the_seed_as_before():
    segment = _tube((10, 8), (30, 40))
    seed = _tube((0, 0), (40, 48))
    matrix = _slice_view()
    _, used = _same(segment, seed, matrix, _square(matrix, 15, 12, 25, 30))
    assert used == "segment"


def test_a_voxel_exactly_on_the_outlines_edge_falls_the_same_way():
    """The outline through voxel centres: each voxel is projected at its CT index,
    so the even-odd test sees the same floats, cropped or not."""
    matrix = _slice_view(0.0, 1.0, (0.0, 0.0))
    segment = _tube((10, 8), (30, 40))
    edge = [(12.0, 9.0), (28.0, 9.0), (28.0, 33.0), (12.0, 33.0)]  # through centres
    _same(segment, None, matrix, edge)


def test_many_random_cases_are_the_same():
    rng = np.random.RandomState(417)
    views = [_slice_view(), _slice_view(33.0, 1.7, (-12.0, 18.0)), _three_d_view()]
    for _ in range(60):
        segment = np.zeros(SHAPE, np.uint8)
        if rng.rand() < 0.7:
            k0, j0, i0 = rng.randint(0, 12), rng.randint(0, 20), rng.randint(0, 24)
            segment[k0:k0 + rng.randint(1, 12), j0:j0 + rng.randint(1, 20),
                    i0:i0 + rng.randint(1, 24)] = rng.rand() < 2
            segment &= (rng.rand(*SHAPE) < 0.6).astype(np.uint8)
        seed = (rng.rand(*SHAPE) < 0.05).astype(np.uint8) if rng.rand() < 0.8 else None
        matrix = views[rng.randint(len(views))]
        centre = ic.project(np.array([[rng.uniform(0, 48), rng.uniform(0, 40), 12.0]]),
                            matrix)[0]
        radius = rng.uniform(5, 120)
        angles = np.sort(rng.uniform(0, 2 * np.pi, rng.randint(3, 12)))
        polygon = centre + radius * np.stack([np.cos(angles), np.sin(angles)], axis=1)
        _same(segment, seed, matrix, polygon)


def test_crop_and_bounding_box():
    mask = np.zeros(SHAPE, np.uint8)
    assert ic.bounding_box(mask) is None and ic.crop(mask) == (None, None)
    mask[3, 5:7, 9] = 1
    assert ic.bounding_box(mask) == ((3, 5, 9), (1, 2, 1))
    cropped, offset = ic.crop(mask, (100, 200, 300))
    assert offset == (103, 205, 309) and cropped.shape == (1, 2, 1) and cropped.all()
