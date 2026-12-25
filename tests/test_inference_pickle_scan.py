"""The shared checkpoint pickle scan (``src/inference_bundle/pickle_scan.py``, #444 PM
decision 2), as the module uses it. The file is byte-identical to #450's, which has its
own tests; these add the real nnU-Net 2.8.1 pickle. Nothing here unpickles anything."""

import collections
import io
import os
import pickle
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from inference_bundle import pickle_scan as ps  # noqa: E402

#: The pickle of a real nnU-Net 2.8.1 checkpoint_final.pth (nnUNetTrainer, 1 epoch on a
#: tiny synthetic dataset, torch 2.16 CPU, numpy 2.5). Tensor data is not in it.
REAL = REPO / "tests" / "fixtures" / "inference_bundle" / "nnunet281_checkpoint_data.pickle"


class _Calls:
    def __init__(self, fn, *args):
        self.fn, self.args = fn, args

    def __reduce__(self):
        return (self.fn, self.args)


def _torchZip(pkl, top="archive"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr(top + "/data.pkl", pkl)
        zf.writestr(top + "/version", b"3\n")
    return io.BytesIO(out.getvalue())


def test_a_real_nnunet_checkpoint_pickle_is_clean():
    data = REAL.read_bytes()
    assert ps.scan_pickle(data) == []
    assert ps.scan_checkpoint(_torchZip(data, "checkpoint_final")) == []


def test_the_real_pickle_needs_every_globally_named_entry_it_uses():
    """The allowlist holds what the real checkpoint imports (plus documented siblings)."""
    import pickletools

    used = set()
    for op, arg, _ in pickletools.genops(REAL.read_bytes()):
        if op.name == "GLOBAL":
            used.add(arg)
    assert used == {"_codecs encode", "collections OrderedDict", "numpy dtype",
                    "numpy._core.multiarray scalar", "torch FloatStorage", "torch device",
                    "torch._utils _rebuild_tensor_v2"}
    assert used <= ps.PICKLE_ALLOWED_GLOBALS


@pytest.mark.parametrize("protocol", range(0, pickle.HIGHEST_PROTOCOL + 1))
def test_a_call_to_os_system_is_refused_at_every_protocol(protocol):
    data = pickle.dumps({"x": _Calls(os.system, "echo hi")}, protocol=protocol)
    problems = ps.scan_pickle(data)
    assert problems and "system" in problems[0]


@pytest.mark.parametrize("protocol", range(0, pickle.HIGHEST_PROTOCOL + 1))
def test_allowed_globals_pass_at_every_protocol(protocol):
    data = pickle.dumps(collections.OrderedDict([("a", 1.5), ("b", [1, 2])]),
                        protocol=protocol)
    assert ps.scan_pickle(data) == []


def test_builtins_eval_and_exec_are_refused():
    for fn in (eval, exec, getattr, __import__):
        assert ps.scan_pickle(pickle.dumps(_Calls(fn, "1"), protocol=2))


def test_a_stack_global_it_cannot_resolve_is_refused():
    # PROTO 4, a STACK_GLOBAL with only non-string values before it, then STOP.
    data = b"\x80\x04K\x01K\x02\x93."
    assert any("cannot be read" in p for p in ps.scan_pickle(data))


def test_a_stack_global_through_the_memo_is_resolved():
    # SHORT_BINUNICODE "os", MEMOIZE, SHORT_BINUNICODE "system", MEMOIZE, then the
    # names fetched back from the memo before STACK_GLOBAL.
    data = (b"\x80\x04\x8c\x02os\x94\x8c\x06system\x94"
            b"h\x00h\x01\x93.")
    assert any("'os system'" in p for p in ps.scan_pickle(data))


def test_the_extension_registry_is_refused():
    data = b"\x80\x02\x82\x01."  # EXT1 1
    assert any("EXT1" in p for p in ps.scan_pickle(data))


def test_unreadable_and_non_checkpoint_files_are_refused():
    assert ps.scan_pickle(b"\x80\x02K")  # no STOP
    assert ps.scan_checkpoint(io.BytesIO(b"PK not really")) != []
    assert ps.scan_checkpoint(io.BytesIO(pickle.dumps({"legacy": 1}))) != []
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as zf:
        zf.writestr("archive/version", b"3\n")
    assert "exactly one" in ps.scan_checkpoint(io.BytesIO(empty.getvalue()))[0]


def test_a_checkpoint_problem_names_its_pickle():
    bad = _torchZip(pickle.dumps(_Calls(os.system, "x"), protocol=2))
    assert ps.scan_checkpoint(bad)[0].startswith("archive/data.pkl ")


def test_it_is_stdlib_only():
    source = (REPO / "src" / "inference_bundle" / "pickle_scan.py").read_text()
    imports = {line.split()[1] for line in source.splitlines()
               if line.startswith(("import ", "from "))}
    assert imports <= {"io", "pickletools", "zipfile"}
