"""tools/docs/fetch_guide_ct.py without the network: a small inner split zip stands in
for the inflated ``1-200.z01`` stream of the Kaggle archive."""

import io
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "docs"))
import fetch_guide_ct  # noqa: E402


def inner_stream(members, spanned=True, chunk=7):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("1-200/", b"")
        for name, data in members.items():
            z.writestr(name, data)
    raw = (fetch_guide_ct.SPANNED if spanned else b"") + buf.getvalue()
    return iter([raw[i:i + chunk] for i in range(0, len(raw), chunk)])


@pytest.mark.parametrize("spanned", [True, False])
def test_extracts_only_case_0011(tmp_path, spanned):
    members = {"1-200/1.img.nii.gz": b"one" * 50, "1-200/111.img.nii.gz": b"x" * 9,
               "1-200/11.img.nii.gz": b"the ct" * 1000, "1-200/11.label.nii.gz": b"no"}
    out = fetch_guide_ct.extract(fetch_guide_ct.Reader(inner_stream(members, spanned)),
                                 tmp_path / "11.img.nii.gz")
    assert out.read_bytes() == b"the ct" * 1000
    assert sorted(p.name for p in tmp_path.iterdir()) == ["11.img.nii.gz"]


def test_a_missing_case_fails(tmp_path):
    with pytest.raises(SystemExit):
        fetch_guide_ct.extract(fetch_guide_ct.Reader(inner_stream({"1-200/12.img.nii.gz": b"a"})),
                               tmp_path / "11.img.nii.gz")
    assert not list(tmp_path.iterdir())


def test_a_bad_crc_leaves_nothing(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("1-200/11.img.nii.gz", b"abcdef")
    raw = bytearray(buf.getvalue())
    raw[raw.index(b"abcdef")] ^= 1
    with pytest.raises(SystemExit, match="CRC"):
        fetch_guide_ct.extract(fetch_guide_ct.Reader(iter([bytes(raw)])), tmp_path / "ct")
    assert not list(tmp_path.iterdir())
