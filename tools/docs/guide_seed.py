"""A synthetic vessel seed for the user guides' screenshots, on a public CT.

    python tools/docs/guide_seed.py CTA-cardio.nrrd OUTDIR

The CT is Slicer's ``CTACardio`` sample (public). Nothing here comes from a patient
of the project: the "seed" is not segmented from the image at all. It is six smooth
tubes drawn on an ellipsoid placed around the heart, shaped like a coronary tree
(LM, LAD, LCx, RCA, one diagonal and one marginal). Writes:

* ``OUTDIR/CTACardio.nii.gz``: the CT as NIfTI (what the server hands out);
* ``OUTDIR/seed.nii.gz``: the binary seed (0/1), on the CT grid;
* ``OUTDIR/CTACardio-heart.nii.gz``: the CT cropped to a box around the heart, the
  input of the Inference Engine screenshots (a small input keeps a CPU run short);
* ``OUTDIR/classes.nii.gz``: the same tubes labelled by vessel, in SegQueue's label
  values (1 LM, 2 LAD, 3 LCx, 4 RCA, 8 D1, 14 OM1), which the screenshot script uses
  to stand in for an annotator's trimmed classes.

Needs numpy, scipy and SimpleITK.
"""

import argparse
from pathlib import Path

import numpy as np

#: Heart-centred ellipsoid, in voxels of the CTACardio grid (x, y, z).
CENTRE = np.array([295.0, 262.0, 190.0])
RADII = np.array([58.0, 52.0, 42.0])
#: Each vessel: directions from the centre (x left, y posterior, z superior),
#: walked in order; its label value; its radius in voxels.
TREE = {
    "LM": ([(-0.05, -0.6, 0.8), (0.2, -0.6, 0.75)], 1, 3.0),
    "LAD": ([(0.2, -0.6, 0.75), (0.4, -0.9, 0.25), (0.6, -0.7, -0.4), (0.7, -0.3, -0.65)],
            2, 2.6),
    "LCx": ([(0.2, -0.6, 0.75), (0.6, -0.2, 0.75), (0.85, 0.35, 0.4), (0.5, 0.8, 0.15)],
            3, 2.6),
    "RCA": ([(-0.15, -0.6, 0.75), (-0.7, -0.5, 0.5), (-0.9, 0.1, 0.2), (-0.5, 0.7, -0.1),
             (0, 0.9, -0.3)], 4, 2.6),
    "D1": ([(0.4, -0.88, 0.3), (0.75, -0.55, 0.0), (0.85, -0.3, -0.3)], 8, 2.0),
    "OM1": ([(0.75, 0.05, 0.65), (0.95, 0.15, 0.1), (0.9, 0.3, -0.3)], 14, 2.0),
}


def centreline(directions, steps=120):
    dirs = [np.array(d, float) / np.linalg.norm(d) for d in directions]
    points = []
    for d0, d1 in zip(dirs, dirs[1:]):
        for t in np.linspace(0, 1, steps, endpoint=False):
            d = (1 - t) * d0 + t * d1
            points.append(CENTRE + (RADII + 3) * d / np.linalg.norm(d))
    return points


def tube(shape, points, radius, z_ratio):
    from scipy import ndimage

    line = np.zeros(shape, bool)
    for x, y, z in points:
        line[int(round(z)), int(round(y)), int(round(x))] = True
    r = int(np.ceil(radius))
    g = np.indices((2 * r + 1,) * 3) - r
    ball = (g[0] * z_ratio) ** 2 + g[1] ** 2 + g[2] ** 2 <= radius * radius
    return ndimage.binary_dilation(line, structure=ball)


def main(argv=None):
    import SimpleITK as sitk

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ct", type=Path)
    ap.add_argument("out", type=Path)
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    image = sitk.ReadImage(str(args.ct))
    spacing = image.GetSpacing()
    shape = sitk.GetArrayViewFromImage(image).shape
    classes = np.zeros(shape, np.uint8)
    for _name, (directions, value, radius) in TREE.items():
        mask = tube(shape, centreline(directions), radius, spacing[2] / spacing[0])
        classes[mask & (classes == 0)] = value
    for array, name in ((classes, "classes"), ((classes > 0).astype(np.uint8), "seed")):
        out = sitk.GetImageFromArray(array)
        out.CopyInformation(image)
        sitk.WriteImage(out, str(args.out / f"{name}.nii.gz"), True)
    sitk.WriteImage(sitk.Cast(image, sitk.sitkInt16), str(args.out / "CTACardio.nii.gz"), True)
    x, y, z = (int(v) for v in CENTRE)
    heart = image[x - 80:x + 80, y - 80:y + 80, z - 50:z + 50]
    sitk.WriteImage(sitk.Cast(heart, sitk.sitkInt16), str(args.out / "CTACardio-heart.nii.gz"),
                    True)
    print("seed voxels", int((classes > 0).sum()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
