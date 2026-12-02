"""Copy from <parent>: a branch class takes its parent's voxels on request (#406, 0.25.9).

An annotator who works the four vessels first and the branches after finds none of
that work in D1, D2 and the rest: under D51/D52 a branch becomes a copy of the
*seed* the first time it is selected, and later edits to its parent never reach it.
The lead's decision: a manual button. Seeding (D51/D52) is unchanged, and nothing
propagates by itself.

* **Which parent.** ``labels.PARENT``: D1 -> LAD, OM1 -> LCx, the ramus -> LCx.
  The contact branches SN, PDA and PLB (D47 Q1, ``labels.CONTACT_BRANCHES``) offer
  RCA or LCx, the fallback (RCA) first. The four vessels and the materials have
  no parent and no button.
* **What a press does.** A branch that is empty, still an untouched copy of the
  seed (D51 d), or already exactly the parent is replaced, with no question. One
  with the annotator's own edits asks: Replace, Add (a union, keeping the edits),
  or Cancel. The parent is never changed.
* **The submit safeguard.** A branch still voxel-identical to its parent would
  label the whole LAD as D1. It is treated as an untouched seed copy is: named in
  a warning at submit, and sent as an empty channel.

Free of Slicer, Qt and VTK, so pytest checks it directly. Python 3.9-clean, as
Slicer 5.8 bundles 3.9.
"""

try:  # The module's own copy in Slicer; the repository's under pytest.
    from segqueue14 import labels
except ImportError:  # pragma: no cover
    labels = None

#: What a press does to the branch.
REPLACE = "replace"
ADD = "add"

#: The branch's state before a press: decides whether to ask.
EMPTY = "empty"
SEED_COPY = "seed copy"
SAME = "same as the parent"
EDITED = "edited"


def parents_for(name):
    """The parents ``name`` can be copied from, the default first; () for none.

    A contact branch (SN, PDA, PLB) offers RCA and LCx, its fallback (RCA)
    first; any other branch its one parent; a vessel or a material nothing.
    """
    parent = labels.PARENT.get(name)
    if not parent:
        return ()
    if name in labels.CONTACT_BRANCHES:
        rest = [p for p in labels.CONTACT_PARENTS if p != labels.CONTACT_FALLBACK]
        return tuple([labels.CONTACT_FALLBACK] + rest)
    return (parent,)


def button_text(parent):
    return "Copy from {}".format(parent)


def button_tooltip(branch, parent):
    return ("Put a copy of {parent} into {branch}, then trim it with Inverse cut. "
            "{parent} itself is not changed. One undo takes it back.").format(
                parent=parent, branch=branch)


def asks(state):
    """Whether a press on a branch in ``state`` asks before writing: only when
    the branch holds the annotator's own edits."""
    return state == EDITED


def question(branch, parent):
    """The text of the one question a press may ask."""
    return ("{branch} already has your own edits.\n\n"
            "Replace {branch} with {parent}, or add {parent} to {branch} and keep "
            "your edits? {parent} is not changed.").format(branch=branch, parent=parent)


def choice_labels(branch, parent):
    """``(replace, add)`` button labels of that question; Cancel is the third."""
    return ("Replace {} with {}".format(branch, parent),
            "Add {} to {}".format(parent, branch))


def is_copy(mask, parent_mask):
    """Whether ``mask`` is voxel for voxel ``parent_mask``, and not empty.

    Exact, on one grid: an empty branch is not a copy of an empty parent, and
    a branch one voxel short of its parent is not a copy at all.
    """
    import numpy as np

    a = np.asarray(mask) != 0
    b = np.asarray(parent_mask) != 0
    return a.shape == b.shape and bool(a.any()) and bool(np.array_equal(a, b))


def submit_warning(copies):
    """The lines a submit confirmation shows for ``copies``, ``[(branch,
    parent), ...]`` still exact copies of their parent; "" for none."""
    return "\n".join(
        "{} is still an exact copy of {}; trim it with Inverse cut, or it is sent "
        "empty.".format(branch, parent) for branch, parent in copies)
