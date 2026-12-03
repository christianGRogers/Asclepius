"""``SegQueue14Lib.surfaces`` (0.25.2): a direct voxel write keeps the 3D view.

Slicer 5.8's ``updateSegmentBinaryLabelmapFromArray`` drops the closed surface of
every segment; ``keeping_closed_surface`` rebuilds it when it was there. The
Slicer side is checked by ``tests/slicer_selftest14.py``; this is the logic.
"""

import importlib.util
import pathlib

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
PATH = REPO / "slicer" / "SegQueue14" / "SegQueue14Lib" / "surfaces.py"


def _surfaces():
    spec = importlib.util.spec_from_file_location("segqueue14_surfaces", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Segmentation:
    def __init__(self, segments=2, surfaces=False):
        self.segments, self.surfaces, self.asked = segments, surfaces, []

    def GetNumberOfSegments(self):
        return self.segments

    def ContainsRepresentation(self, name):
        self.asked.append(name)
        return self.surfaces


class _Display:
    def __init__(self, opacity=None):
        self.visible, self.visible3d = {}, {}
        self.opacity3d = dict(opacity or {})

    def SetSegmentVisibility(self, segment_id, visible):
        self.visible[segment_id] = visible

    def SetSegmentVisibility3D(self, segment_id, visible):
        self.visible3d[segment_id] = visible

    def GetSegmentOpacity3D(self, segment_id):
        return self.opacity3d.get(segment_id, 1.0)

    def SetSegmentOpacity3D(self, segment_id, opacity):
        self.opacity3d[segment_id] = opacity


class _Node:
    def __init__(self, segmentation, display=None):
        self.segmentation, self.built, self.display = segmentation, 0, display

    def GetSegmentation(self):
        return self.segmentation

    def GetDisplayNode(self):
        return self.display

    def CreateClosedSurfaceRepresentation(self):
        self.built += 1
        self.segmentation.surfaces = True

    def write(self):
        """What slicer.util's write does to the surfaces."""
        self.segmentation.surfaces = False


def test_the_representation_name_is_slicers():
    surfaces = _surfaces()
    assert surfaces.CLOSED_SURFACE == "Closed surface"
    segmentation = _Segmentation(surfaces=True)
    assert surfaces.has_closed_surface(_Node(segmentation))
    assert segmentation.asked == ["Closed surface"]


@pytest.mark.parametrize("node", [None, _Node(None), _Node(_Segmentation(segments=0))])
def test_nothing_has_no_surface(node):
    assert _surfaces().has_closed_surface(node) is False


def test_surfaces_shown_before_a_write_are_rebuilt_after_it():
    surfaces = _surfaces()
    node = _Node(_Segmentation(surfaces=True))
    with surfaces.keeping_closed_surface(node) as had:
        node.write()
        assert had and not surfaces.has_closed_surface(node)
    assert node.built == 1 and surfaces.has_closed_surface(node)


def test_no_surfaces_are_built_when_none_were_shown():
    surfaces = _surfaces()
    node = _Node(_Segmentation(surfaces=False))
    with surfaces.keeping_closed_surface(node) as had:
        node.write()
    assert had is False and node.built == 0


def test_a_failed_write_still_leaves_the_3d_view_showing():
    surfaces = _surfaces()
    node = _Node(_Segmentation(surfaces=True))
    with pytest.raises(RuntimeError):
        with surfaces.keeping_closed_surface(node):
            node.write()
            raise RuntimeError("write failed")
    assert node.built == 1 and surfaces.has_closed_surface(node)


def test_no_node_is_a_no_op():
    with _surfaces().keeping_closed_surface(None) as had:
        pass
    assert had is False


def test_411_show_in_3d_builds_surfaces_and_takes_the_parents_opacity():
    surfaces = _surfaces()
    display = _Display({"D1": 0.0, "LAD": 0.6, "RCA": 0.3})
    node = _Node(_Segmentation(surfaces=False), display)
    assert surfaces.show_in_3d(node, "D1", like="LAD", default_opacity=0.85) == 0.6
    assert node.built == 1 and surfaces.has_closed_surface(node)
    assert display.visible == {"D1": True} and display.visible3d == {"D1": True}
    assert display.opacity3d == {"D1": 0.6, "LAD": 0.6, "RCA": 0.3}


@pytest.mark.parametrize("like", [None, "LAD"])
def test_411_no_parent_opacity_falls_back_and_existing_surfaces_are_not_rebuilt(like):
    surfaces = _surfaces()
    display = _Display({"D1": 0.0, "LAD": 0.0})
    node = _Node(_Segmentation(surfaces=True), display)
    assert surfaces.show_in_3d(node, "D1", like=like, default_opacity=0.85) == 0.85
    assert node.built == 0 and display.opacity3d["LAD"] == 0.0


@pytest.mark.parametrize("node,segment", [(None, "D1"), (_Node(_Segmentation()), "D1"),
                                          (_Node(_Segmentation(), _Display()), "")])
def test_411_show_in_3d_without_a_node_display_or_segment_does_nothing(node, segment):
    assert _surfaces().show_in_3d(node, segment) is None
    if node is not None:
        assert node.built == 0


def test_it_is_python_3_9_clean_and_free_of_slicer():
    source = PATH.read_text(encoding="utf-8")
    for name in ("import slicer", "import vtk", "import qt", "match ", " | None"):
        assert name not in source
