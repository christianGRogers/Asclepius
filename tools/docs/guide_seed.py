"""The vessel seed for the user guides' screenshots: one public ImageCAS case and its
ImageCAS-X annotation.

    python tools/docs/guide_seed.py 11.img.nii.gz 11.coronary.nii.gz OUTDIR

The CT is **ImageCAS 0011** (``c0010``), a case of the public ImageCAS dataset (Zeng et al.,
2023), ``1-200/11.img.nii.gz`` of the official public release on Kaggle, fetched by
``tools/docs/fetch_guide_ct.py``. The outlines are its **ImageCAS-X** annotation (Zenodo
10.5281/zenodo.21887809, CC BY 4.0), ``segmentations/11.coronary.nii.gz`` of that record
(ImageCAS-X numbers from 1, so ``cNNNN`` is ``NNNN + 1``). ``c0010`` is a training case that
passes the release guard (``modelrelease.guard.refuse_trained_on_sealed``). The script
refuses any other case: the guides show this one and no other (never the annotator benchmark
``c0000``, nor a sealed case). Neither volume goes into the repository; only the screenshots
do.

The ImageCAS-X 14 classes go to SegQueue's four by ``segqueue14.labels.icx14_to_four``
(D25): LM; LAD with its diagonals; LCx with its marginals, the ramus and a left PDA/PLA;
RCA with a right PDA/PLA. D1 and OM1 keep their own extended values in ``classes`` for the
extended-classes picture. Writes:

* ``OUTDIR/ct.nii.gz``: the CT (what the test server hands out);
* ``OUTDIR/seed.nii.gz``: the binary seed (0/1): every annotated coronary voxel;
* ``OUTDIR/classes.nii.gz``: the same voxels by vessel, in SegQueue's label values
  (1 LM, 2 LAD, 3 LCx, 4 RCA, 8 D1, 14 OM1), which the screenshot script uses to stand in
  for an annotator's trimmed classes;
* ``OUTDIR/heart.nii.gz``: the CT cropped to a box around the coronary tree, the input of
  the Inference Engine screenshots (a small input keeps a CPU run short);
* ``OUTDIR/heart-classes.nii.gz``: the four classes on the same crop, the training label
  of the demo model (``tools/docs/guide_model.py``).

Both heart files are stored right-handed (``right_handed``): the same voxels in the same
places, with the slice order reversed if the CT's axes are left-handed, as ImageCAS's are.
Slicer writes a volume right-handed when the Inference Engine hands it to nnU-Net, and
nnU-Net doesn't reorient. The demo model, trained without flips, must see the scan in the
voxel order it will get.

Needs numpy, scipy and nibabel.
"""

import argparse
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

#: The one case the guides show (D78), and its ImageCAS-X file name.
CASE = "c0010"
ICX_FILE = "11.coronary.nii.gz"
#: ImageCAS-X values kept apart in ``classes`` -> SegQueue's extended label values.
EXTENDED = {4: 8, 6: 14}            # D1, OM1
#: Names the CT may have: the Kaggle release's member, or ImageCAS__0011.nii.gz.
CT_NAMES = ("11.img.nii.gz", "ImageCAS__0011.nii.gz")
#: Margin around the coronary tree for the heart crop, in mm.
CROP_MARGIN_MM = 12.0


def classes_from_icx(icx, spacing):
    """``(classes, four)``: SegQueue label values with D1/OM1 apart, and the plain four."""
    from segqueue14 import labels

    icx = np.asarray(icx).astype(np.int64)
    four = labels.icx14_to_four(icx, spacing).astype(np.uint8)
    classes = four.copy()
    for value, extended in EXTENDED.items():
        classes[icx == value] = extended
    return classes, four


def crop_box(mask, spacing, margin_mm=CROP_MARGIN_MM):
    """Slices of a box around ``mask`` with ``margin_mm`` on every side, inside the volume."""
    idx = np.argwhere(mask)
    lo, hi = idx.min(0), idx.max(0) + 1
    pad = np.ceil(margin_mm / np.asarray(spacing, float)).astype(int)
    lo = np.maximum(lo - pad, 0)
    hi = np.minimum(hi + pad, mask.shape)
    return tuple(slice(int(a), int(b)) for a, b in zip(lo, hi))


def cropped_affine(affine, box):
    out = affine.copy()
    out[:3, 3] = affine[:3, :3] @ np.array([s.start for s in box], float) + affine[:3, 3]
    return out


def right_handed(array, affine):
    """``(array, affine)`` with the last axis reversed if ``affine`` is left-handed."""
    if np.linalg.det(affine[:3, :3]) > 0:
        return array, affine
    out = affine.copy()
    out[:3, 3] = affine[:3, 3] + affine[:3, 2] * (array.shape[2] - 1)
    out[:3, 2] = -affine[:3, 2]
    return np.ascontiguousarray(array[:, :, ::-1]), out


def main(argv=None):
    import nibabel as nib

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ct", type=Path, help="ImageCAS 0011's CT (11.img.nii.gz)")
    ap.add_argument("icx", type=Path, help="ImageCAS-X segmentations/11.coronary.nii.gz")
    ap.add_argument("out", type=Path)
    args = ap.parse_args(argv)
    if args.icx.name != ICX_FILE or args.ct.name not in CT_NAMES:
        raise SystemExit(f"the guides use ImageCAS 0011 ({CASE}) and {ICX_FILE} only")
    ct, li = nib.load(str(args.ct)), nib.load(str(args.icx))
    if ct.shape[:3] != li.shape[:3] or not np.allclose(ct.affine, li.affine, atol=1e-2):
        raise SystemExit(f"CT {ct.shape} and ImageCAS-X label {li.shape} grids differ")
    icx = np.asarray(li.dataobj)
    if icx.min() < 0 or icx.max() > 14:
        raise SystemExit(f"ImageCAS-X label values {np.unique(icx).tolist()} outside 0..14")
    spacing = li.header.get_zooms()[:3]
    classes, four = classes_from_icx(icx, spacing)
    args.out.mkdir(parents=True, exist_ok=True)
    image = np.asarray(ct.dataobj).astype(np.int16)

    def save(array, name, affine=ct.affine):
        out = nib.Nifti1Image(array, affine)
        out.set_qform(affine, 1)
        out.set_sform(affine, 1)
        nib.save(out, str(args.out / f"{name}.nii.gz"))

    save(image, "ct")
    save((four > 0).astype(np.uint8), "seed")
    save(classes, "classes")
    box = crop_box(four > 0, spacing)
    heart, affine = right_handed(image[box], cropped_affine(ct.affine, box))
    save(heart, "heart", affine)
    save(right_handed(four[box], cropped_affine(ct.affine, box))[0], "heart-classes", affine)
    counts = {int(v): int(n) for v, n in zip(*np.unique(classes, return_counts=True)) if v}
    print("seed voxels", int((four > 0).sum()), "by class", counts,
          "heart crop", [s.stop - s.start for s in box])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
