"""Fetch the CT of ImageCAS 0011, the one case the user guides show, from the dataset's
official public release on Kaggle, without a login and without downloading the archive.

    python tools/docs/fetch_guide_ct.py OUTDIR      # writes OUTDIR/11.img.nii.gz

``https://www.kaggle.com/api/v1/datasets/download/xiaoweixumedicalai/imagecas`` answers
anonymously with a redirect to a signed, expiring URL for ``archive.zip`` (about 89 GB),
and that server answers range requests. The archive doesn't hold the NIfTI files loosely.
It holds a split zip for each block of 200 cases: ``1-200.z01`` to ``1-200.z04`` plus the
last part, ``1-200.change2zip``, each stored deflated in the outer zip. Case 0011 sits
early in ``1-200.z01``, in name order. So the script:

1. reads the outer zip's central directory by range request (``remotezip``), like
   ``fetch_icx.py`` does for ImageCAS-X on Zenodo;
2. streams the outer member ``1-200.z01`` (asking again for a fresh signed URL),
   inflating it as it arrives;
3. walks the inner zip's local file headers in that stream, skipping every member until
   ``1-200/11.img.nii.gz``, inflates that one, checks its CRC, and stops.

That reads about 1.1 GB of the archive. It keeps only the CT. The label comes from
ImageCAS-X (``11.coronary.nii.gz``), not from this release. Never commit the CT to the
repository or put it in an artifact. Needs requests and remotezip.
"""

import argparse
import os
import struct
import sys
import zlib
from pathlib import Path

KAGGLE = "https://www.kaggle.com/api/v1/datasets/download/xiaoweixumedicalai/imagecas"
SEGMENTS = [f"1-200.z0{k}" for k in range(1, 5)]
MEMBER = "1-200/11.img.nii.gz"
LOCAL = b"PK\x03\x04"
SPANNED = b"PK\x07\x08"


def signed_url():
    """A fresh signed URL for archive.zip (they expire, so ask each time)."""
    import requests

    r = requests.get(KAGGLE, allow_redirects=False, timeout=60)
    if r.status_code != 302 or "location" not in r.headers:
        raise SystemExit(f"Kaggle answered {r.status_code}, not a redirect to archive.zip")
    return r.headers["location"]


def segment_stream(infos):
    """The inflated bytes of the outer members ``SEGMENTS``, one after the other."""
    import requests

    for name in SEGMENTS:
        info = infos[name]
        if info.compress_type != 8:
            raise SystemExit(f"outer member {name} isn't deflated ({info.compress_type})")
        url = signed_url()
        head = requests.get(url, timeout=60, headers={
            "Range": f"bytes={info.header_offset}-{info.header_offset + 29}"}).content
        if head[:4] != LOCAL:
            raise SystemExit(f"no local header for {name}")
        n, m = struct.unpack("<HH", head[26:30])
        start = info.header_offset + 30 + n + m
        inflate = zlib.decompressobj(-15)
        rng = f"bytes={start}-{start + info.compress_size - 1}"
        with requests.get(url, headers={"Range": rng}, stream=True, timeout=120) as r:
            r.raise_for_status()
            for chunk in r.iter_content(1 << 20):
                out = inflate.decompress(chunk)
                if out:
                    yield out
        tail = inflate.flush()
        if tail:
            yield tail


class Reader:
    """Exact-length reads from a stream of byte chunks."""

    def __init__(self, chunks):
        self.chunks, self.buf = chunks, bytearray()

    def read(self, k):
        while len(self.buf) < k:
            chunk = next(self.chunks, None)
            if chunk is None:
                raise SystemExit("the archive ended before the case was found")
            self.buf += chunk
        out = bytes(self.buf[:k])
        del self.buf[:k]
        return out


def parse_local_header(header, name, extra):
    """``(flags, method, crc, compressed size)`` of an inner local file header, zip64 aware."""
    _, flags, method, _, _, crc, csize, usize, _, _ = struct.unpack("<HHHHHIIIHH", header)
    if csize == 0xFFFFFFFF:
        i = 0
        while i + 4 <= len(extra):
            tag, size = struct.unpack("<HH", extra[i:i + 4])
            if tag == 1:
                body = extra[i + 4:i + 4 + size]
                j = 8 if usize == 0xFFFFFFFF else 0
                csize = struct.unpack("<Q", body[j:j + 8])[0]
            i += 4 + size
    if flags & 8:
        raise SystemExit(f"{name}: sizes after the data (data descriptor) are not handled")
    return flags, method, crc, csize


def extract(reader, out_path):
    """Skip inner members until ``MEMBER``, write it to ``out_path``, check its CRC."""
    sig = reader.read(4)
    if sig == SPANNED:
        sig = reader.read(4)
    while sig == LOCAL:
        header = reader.read(26)
        n, m = struct.unpack("<HH", header[22:26])
        name = reader.read(n).decode("utf-8", "replace")
        _, method, crc, csize = parse_local_header(header, name, reader.read(m))
        if name != MEMBER:
            left = csize
            while left:
                left -= len(reader.read(min(left, 1 << 22)))
            sig = reader.read(4)
            continue
        inflate = zlib.decompressobj(-15) if method == 8 else None
        if method not in (0, 8):
            raise SystemExit(f"{name}: compression method {method} not handled")
        part = Path(str(out_path) + ".part")
        check, left = 0, csize
        with open(part, "wb") as f:
            while left:
                block = reader.read(min(left, 1 << 22))
                left -= len(block)
                data = inflate.decompress(block) if inflate else block
                check = zlib.crc32(data, check)
                f.write(data)
            if inflate:
                data = inflate.flush()
                check = zlib.crc32(data, check)
                f.write(data)
        if check != crc:
            part.unlink()
            raise SystemExit(f"{name}: CRC mismatch")
        os.replace(part, out_path)
        return out_path
    raise SystemExit(f"{MEMBER} not found in {SEGMENTS}")


def main(argv=None):
    from remotezip import RemoteZip

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", type=Path)
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    out_path = args.out / Path(MEMBER).name
    if out_path.exists():
        print(f"{out_path} is already there")
        return 0
    with RemoteZip(signed_url()) as z:
        infos = {i.filename: i for i in z.infolist()}
    missing = [s for s in SEGMENTS if s not in infos]
    if missing:
        raise SystemExit(f"archive.zip has no {missing}")
    extract(Reader(segment_stream(infos)), out_path)
    print(f"wrote {out_path} ({out_path.stat().st_size} bytes, CRC checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
