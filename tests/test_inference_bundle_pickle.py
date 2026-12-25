"""The checkpoint pickle scan (#444 PM decision 2): ``inference_bundle.pickle_scan``.

``scan_pickle`` walks a pickle's opcodes without running it and refuses any global
outside the allowlist; ``scan_checkpoint`` finds a torch zip's ``data.pkl``;
``check_bundle`` scans every fold's checkpoint. The real nnU-Net 2.8.1 checkpoint is
checked in ``tests/test_inference_bundle_nnunet.py`` (the job with torch and nnU-Net).
"""

import collections
import hashlib
import io
import os
import pickle
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import inference_synth as synth  # noqa: E402

from inference_bundle import (  # noqa: E402
    PICKLE_ALLOWED_GLOBALS,
    check_bundle,
    scan_checkpoint,
    scan_pickle,
)
from inference_bundle import pickle_scan as ps  # noqa: E402

RUN = "nnunet_results/Dataset900_Test/nnUNetTrainer__nnUNetPlans__3d_fullres"
CHECKPOINT = RUN + "/fold_0/checkpoint_final.pth"


class Evil:
    def __reduce__(self):
        return (os.system, ("echo pwned",))


class Builtin:
    def __reduce__(self):
        return (eval, ("1+1",))


def zip_with(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def bundle_with_checkpoint(ckpt):
    m = synth.manifest()
    files = synth.contents(m)
    files[CHECKPOINT] = ckpt
    m["files"] = {p: hashlib.sha256(b).hexdigest() for p, b in files.items()}
    buf = io.BytesIO()
    import json

    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("model.json", json.dumps(m))
        for p, b in files.items():
            zf.writestr(p, b)
    return buf.getvalue()


# ---------------------------------------------------------------- scan_pickle


@pytest.mark.parametrize("protocol", range(2, pickle.HIGHEST_PROTOCOL + 1))
def test_plain_values_and_ordered_dicts_pass(protocol):
    obj = {"a": [1, 2.5, None, True, "x", b"bytes", (1, 2)],
           "w": collections.OrderedDict([("k", 1)])}
    assert scan_pickle(pickle.dumps(obj, protocol=protocol)) == []


@pytest.mark.parametrize("protocol", range(0, pickle.HIGHEST_PROTOCOL + 1))
@pytest.mark.parametrize("payload, ref", [
    (Evil(), "system"),
    (Builtin(), " eval"),  # builtins, or __builtin__ before protocol 3
    (collections.Counter("ab"), "collections Counter"),
    ({1, 2}, None),  # a set is a plain value from protocol 4; earlier, a builtin global
])
def test_anything_outside_the_allowlist_is_refused(protocol, payload, ref):
    errors = scan_pickle(pickle.dumps(payload, protocol=protocol))
    if ref is None:
        assert errors == [] if protocol >= 4 else any(" set'" in e for e in errors)
    else:
        assert errors and any(ref in e for e in errors), errors


def test_inst_is_checked():
    # Protocol 0 old-style instance: INST "module name".
    data = b"(S'echo'\nios\nsystem\n."
    assert any("'os system'" in e for e in scan_pickle(data))


def test_a_stack_global_it_cannot_read_is_refused():
    # STACK_GLOBAL whose module comes from something other than a string: fail closed.
    data = b"\x80\x04K\x01\x8c\x06system\x93."
    assert any("cannot be read" in e for e in scan_pickle(data))


def test_a_stack_global_through_the_memo_is_resolved():
    # module and name pushed, memoized, then fetched again before STACK_GLOBAL.
    data = (b"\x80\x04\x8c\x02os\x94\x8c\x06system\x94h\x00h\x01\x93.")
    errors = scan_pickle(data)
    assert any("'os system'" in e for e in errors), errors


@pytest.mark.parametrize("op", [b"\x82\x01", b"\x83\x01\x00", b"\x84\x01\x00\x00\x00"])
def test_extension_opcodes_are_refused(op):
    assert any("registered global" in e for e in scan_pickle(b"\x80\x02" + op + b"."))


@pytest.mark.parametrize("data", [b"", b"\x80\x04", b"not a pickle", b"\xff\xff"])
def test_a_damaged_pickle_is_an_error_not_a_crash(data):
    assert scan_pickle(data)


def test_each_refused_global_is_reported_once():
    data = pickle.dumps([Evil(), Evil(), Evil()], protocol=2)
    assert len(scan_pickle(data)) == 1


def test_the_allowlist_is_what_nnunet_checkpoints_need_and_no_more():
    assert "collections OrderedDict" in PICKLE_ALLOWED_GLOBALS
    assert "torch._utils _rebuild_tensor_v2" in PICKLE_ALLOWED_GLOBALS
    assert not any(g.startswith(("builtins ", "os ", "subprocess ", "posix ", "nt "))
                   for g in PICKLE_ALLOWED_GLOBALS)
    assert all(" " in g for g in PICKLE_ALLOWED_GLOBALS)


# ------------------------------------------------------------- scan_checkpoint


def test_the_synth_checkpoint_passes_from_bytes_file_and_path(tmp_path):
    data = synth.checkpoint()
    assert scan_checkpoint(data) == []
    assert scan_checkpoint(io.BytesIO(data)) == []
    p = tmp_path / "checkpoint_final.pth"
    p.write_bytes(data)
    assert scan_checkpoint(str(p)) == []


def test_a_checkpoint_that_runs_code_is_refused():
    errors = scan_checkpoint(synth.checkpoint(payload={"w": Evil()}))
    assert errors and "archive/data.pkl" in errors[0] and "system" in errors[0]


@pytest.mark.parametrize("data", [b"not a zip", pickle.dumps({"legacy": 1})])
def test_a_checkpoint_that_is_not_a_torch_zip_is_refused(data):
    assert "not a torch zip" in scan_checkpoint(data)[0]


@pytest.mark.parametrize("files", [
    {"archive/version": b"3"},
    {"archive/data.pkl": pickle.dumps(1), "other/data.pkl": pickle.dumps(1)},
    {"data.pkl": pickle.dumps(1)},
    {"a/b/data.pkl": pickle.dumps(1)},
])
def test_a_checkpoint_needs_exactly_one_archive_data_pkl(files):
    assert "exactly one" in scan_checkpoint(zip_with(files))[0]


def test_an_oversize_data_pkl_is_refused_unread(monkeypatch):
    monkeypatch.setattr(ps, "MAX_PICKLE_BYTES", 4)
    assert "larger than" in scan_checkpoint(synth.checkpoint())[0]


# --------------------------------------------------------------- check_bundle


def test_check_bundle_scans_every_checkpoint():
    m, errors = check_bundle(io.BytesIO(synth.bundle()))
    assert errors == []
    m, errors = check_bundle(io.BytesIO(bundle_with_checkpoint(
        synth.checkpoint(payload=Evil()))))
    assert len(errors) == 1 and errors[0].startswith(CHECKPOINT + ": ")
    assert "system" in errors[0]


def test_check_bundle_refuses_a_checkpoint_that_is_not_a_zip():
    _, errors = check_bundle(io.BytesIO(bundle_with_checkpoint(b"raw weights")))
    assert errors == [CHECKPOINT + ": not a torch zip checkpoint (File is not a zip file); "
                      "a legacy or other format is refused"]


def test_a_checkpoint_with_a_wrong_sha256_is_not_scanned_twice():
    _, errors = check_bundle(io.BytesIO(synth.bundle(tamper=CHECKPOINT)))
    assert len(errors) == 1 and "sha256" in errors[0]
