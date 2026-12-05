"""Whether the segmentation changed since the last draft save (#417).

The draft is autosaved every two minutes, on the UI thread, and before 0.25.12 it
was written every time, changed or not. With the extended classes on, a write took
7 s (5.8.1, 21 classes, 12 of them filled): Slicer pads every labelmap layer of a
``.seg.nrrd`` to the CT and gzips it. An annotator scrolling through a case, or
reading the notes, had the panel freeze every two minutes for nothing.

``fingerprint`` describes the state a draft save writes, from the segmentation's
own modification stamps -- no voxel is read, so it costs nothing however large the
case. A save is skipped when the fingerprint equals the one recorded at the last
successful save to the same file.

What the fingerprint is made of, and why it cannot miss a change:

* each segment, in order: its id and its ``GetMTime``. A segment's name, colour,
  label value and tags are set through VTK setters, which call ``Modified``; adding,
  removing or reordering segments changes the list.
* each labelmap layer (the voxels): the object's address and its ``GetMTime``. Every
  write to a layer -- Paint, Erase, Inverse cut, the seed copies, undo, redo -- either
  modifies it (the segmentation is told through that same ``ModifiedEvent``, which
  is how the views learn of it) or puts another object in its place.
* the segmentation's own ``GetMTime``: its conversion parameters and source
  representation, which the file stores too.

VTK's modification time is one global counter, incremented by every ``Modified``
anywhere, so two different states never share a stamp. A false "changed" only
costs one save; a false "unchanged" would lose work, and is what the stamps rule
out. Display settings (visibility, opacity) are not in the file and are not in the
fingerprint.

Free of Slicer, Qt and VTK -- the segmentation is passed in -- so pytest checks it
with stand-ins. Python 3.9-clean, as Slicer 5.8 bundles 3.9.
"""


def _address(obj):
    """A VTK object's C++ address as the Python wrapper gives it (``__this__``),
    else its Python identity."""
    return getattr(obj, "__this__", None) or id(obj)


def fingerprint(segmentation):
    """A tuple that changes whenever what a draft save writes could have changed.

    ``segmentation`` is a ``vtkSegmentation`` (``node.GetSegmentation()``). Returns
    None when it cannot be read, which never equals a recorded fingerprint: the
    draft is then saved, as it always was.
    """
    if segmentation is None:
        return None
    try:
        segments = []
        for index in range(segmentation.GetNumberOfSegments()):
            segment_id = segmentation.GetNthSegmentID(index)
            segment = segmentation.GetSegment(segment_id)
            segments.append((segment_id, segment.GetMTime() if segment is not None else None))
        layers = []
        for index in range(segmentation.GetNumberOfLayers()):
            data = segmentation.GetLayerDataObject(index)
            layers.append((_address(data), data.GetMTime()) if data is not None else None)
        return (segmentation.GetMTime(), tuple(segments), tuple(layers))
    except Exception:
        return None


class DraftState:
    """The fingerprint of the last draft save, per file.

    ``unchanged(segmentation, path)`` before a save: True only when the file is
    still there and the segmentation is as it was when that file was written.
    ``saved(segmentation, path)`` after a successful save; ``forget()`` when the
    case goes away or a save fails.
    """

    def __init__(self):
        self.path = None
        self.stamp = None

    def forget(self):
        self.path = None
        self.stamp = None

    def unchanged(self, segmentation, path, exists=None):
        """Whether a save of ``segmentation`` to ``path`` would write nothing new.

        ``exists(path)`` (default ``os.path.isfile``) is asked too: a draft deleted
        since it was written is written again.
        """
        if self.stamp is None or path != self.path:
            return False
        if exists is None:
            import os

            exists = os.path.isfile
        if not exists(path):
            return False
        current = fingerprint(segmentation)
        return current is not None and current == self.stamp

    def saved(self, segmentation, path):
        """Record the state just written to ``path``."""
        self.path = path
        self.stamp = fingerprint(segmentation)
