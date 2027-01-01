# User guides

Three guides for the people who use the modules, each kept here as Markdown (read it on
GitHub) and as a PDF built from it (hand it out):

| Guide | Source | PDF | Describes |
|---|---|---|---|
| SegQueue for annotators | [annotator.md](annotator.md) | [Asclepius-Annotator-Guide.pdf](Asclepius-Annotator-Guide.pdf) | SegQueue 0.26.1 |
| SegQueue for reviewers | [reviewer.md](reviewer.md) | [Asclepius-Reviewer-Guide.pdf](Asclepius-Reviewer-Guide.pdf) | SegQueue 0.26.1 |
| Inference Engine | [inference-engine.md](inference-engine.md) | [Asclepius-Inference-Engine-Guide.pdf](Asclepius-Inference-Engine-Guide.pdf) | Inference Engine 0.5.0 |

Screenshots are in [`docs/images/guides/<guide>/`](../images/guides), numbered in the
order the text refers to them.

## Writing rules

The readers are clinicians, not programmers: short sentences, plain words, no internal
decision numbers or issue numbers in the text. Describe what the module does now, read
from its code and README. When a module changes what a user sees, update its guide, its
"describes" line at the top, and rebuild the PDF in the same pull request.

`tests/test_user_guides.py` checks that every image a guide uses exists, that the PDFs
are there, and that no decision or issue number slipped into a guide.

## Rebuilding the PDFs

From a clean checkout, in any Python 3.10 or newer:

```sh
pip install -r tools/docs/requirements.txt
python tools/docs/build_guides.py          # rewrites the three PDFs here
python tools/docs/build_guides.py --check  # builds to a temporary folder only (CI)
```

`build_guides.py` converts each guide with Python-Markdown and prints it with WeasyPrint
(it needs Pango, which Linux desktops, the GitHub runners and the cloud sessions have;
on Debian or Ubuntu, `apt install libpango-1.0-0` if it is missing). Links between
guides become links between the PDFs. A missing image fails the build. CI runs the
`--check` build on every pull request that touches the guides.

## Retaking the screenshots

The screenshots come from a real **Slicer 5.8.1** under a virtual display, driving the
modules from this checkout against a **local test server**. Nothing in them comes from a
patient or from the project's servers:

- the CT is Slicer's public `CTACardio` sample;
- the "vessel seed" is six smooth tubes drawn on it by
  [`tools/docs/guide_seed.py`](../../tools/docs/guide_seed.py), not segmented from
  anything;
- the accounts (`admin1`, `annotator1`, `annotator2`, `reviewer1`) are made by the
  script with random passwords that are never shown or saved in the repository;
- the model is the tiny test model of `tests/inference_e2e_model.py` (trained on
  synthetic volumes), released as "Demo model (test only)".

The steps (Linux, in a cloud session or on a workstation; MongoDB on port 27017):

```sh
pip install -e ".[dev]" requests pymongo nibabel "./server[scoring]" \
    ./server/girder_segqueue14 ./server/girder_inference
pip install --index-url https://download.pytorch.org/whl/cpu torch && pip install nnunetv2==2.8.1
python tools/fetch_slicer.py --os linux --version 5.8.1 --out slicer.tar.gz && tar xzf slicer.tar.gz
# the CTACardio sample (Slicer's SampleData, SHA256 3b0d4eb1...) as CTA-cardio.nrrd, then:
python tools/docs/guide_seed.py CTA-cardio.nrrd data/
GIRDER_MONGO_URI=mongodb://localhost:27017/guides_shots \
    python tools/docs/guide_server.py --work server/ --ct data/CTACardio.nii.gz \
    --seed data/seed.nii.gz --model-cache toymodel/
# Draw tube: Slicer --no-main-window --python-script tests/slicer_install_extension.py
export GUIDE_SHOTS_OUT=shots GUIDE_SHOTS_WORK=server GUIDE_SHOTS_CLASSES=data/classes.nii.gz
xvfb-run -a -s "-screen 0 1600x1050x24" Slicer --no-splash \
    --additional-module-paths slicer/SegQueue14 --python-script tools/docs/shots_segqueue.py
```

For the Inference Engine, start [`tools/docs/tls_proxy.py`](../../tools/docs/tls_proxy.py)
(a local https front, so the panel shows the normal encrypted login), add its throwaway
certificate to the test Slicer's `share/Slicer-5.8/Slicer.crt`, and run
`tools/docs/shots_inference.py` with `GUIDE_SHOTS_URL=https://localhost:8443` and
`GUIDE_SHOTS_INPUT=data/CTACardio-heart.nii.gz`. Its **Set up** downloads Python 3.12,
CPU PyTorch and nnU-Net for real, and the demo model really runs. `shots_settings.py`
takes the Application Settings picture.

The scripts save every image under `$GUIDE_SHOTS_OUT/<guide>/`. Look at each one before
it goes into `docs/images/guides/` (no password, token, key or real user name may show),
rename it to its place in the text, and crop if needed.

The annotator guide's install pictures (figures 1 to 5: the Slicer download page, the
Extensions Manager, the release assets and the module list) are the earlier Slicer 5.8.1
captures from `docs/images/annotator/`.
