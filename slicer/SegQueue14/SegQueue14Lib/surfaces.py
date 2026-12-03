"""Keeping the 3D view's surfaces through a direct voxel write (0.25.2).

``slicer.util.updateSegmentBinaryLabelmapFromArray`` re-imports a segment from a
label volume. Slicer 5.8 then drops the closed-surface representation of *every*
segment in the segmentation, so whatever the 3D view showed disappears until it is
rebuilt (the module's Show in 3D). The Segment Editor's own effects modify the
labelmap in place and keep it; code outside an effect that writes voxels directly
wraps the write in ``keeping_closed_surface``.

Free of Slicer, Qt and VTK -- the segmentation node is only called -- so pytest
checks it with a stand-in. Python 3.9-clean, as Slicer 5.8 bundles 3.9.
"""

from contextlib import contextmanager

#: ``vtkSegmentationConverter.GetSegmentationClosedSurfaceRepresentationName()``.
CLOSED_SURFACE = "Closed surface"


def has_closed_surface(segmentation_node):
    """Whether the segmentation shows its segments as surfaces (in the 3D view)."""
    if segmentation_node is None:
        return False
    segmentation = segmentation_node.GetSegmentation()
    if segmentation is None or not segmentation.GetNumberOfSegments():
        return False
    return bool(segmentation.ContainsRepresentation(CLOSED_SURFACE))


@contextmanager
def keeping_closed_surface(segmentation_node):
    """Around direct voxel writes: if the segmentation had closed surfaces before,
    it has them after, rebuilt from the new voxels. Yields whether it had them.

    Rebuilt even when the writes raise, so a half-done write never leaves the 3D
    view blank. A segmentation that showed no surfaces is left without them:
    building surfaces nobody asked for costs time on a full-size CT.
    """
    had = has_closed_surface(segmentation_node)
    try:
        yield had
    finally:
        if had:
            segmentation_node.CreateClosedSurfaceRepresentation()


def show_in_3d(segmentation_node, segment_id, like=None, default_opacity=0.85):
    """Show ``segment_id`` in the 3D view now, with no Show in 3D press (#411).

    For a segment just written outside the Segment Editor (Copy from <parent>):
    the segmentation gets closed surfaces if it had none (only then are they
    built, as a press of Show in 3D would), the segment is made visible, in 3D
    too, and its 3D opacity is that of ``like`` (the parent) when that is
    non-zero, else ``default_opacity``. Every other segment's visibility and
    opacity is left as it is. Returns the 3D opacity set, or None for no
    segment or no display node.
    """
    if segmentation_node is None or not segment_id:
        return None
    display = segmentation_node.GetDisplayNode()
    if display is None:
        return None
    if not has_closed_surface(segmentation_node):
        segmentation_node.CreateClosedSurfaceRepresentation()
    display.SetSegmentVisibility(segment_id, True)
    display.SetSegmentVisibility3D(segment_id, True)
    opacity = display.GetSegmentOpacity3D(like) if like else 0.0
    if not opacity or opacity <= 0.0:
        opacity = default_opacity
    display.SetSegmentOpacity3D(segment_id, opacity)
    return opacity
