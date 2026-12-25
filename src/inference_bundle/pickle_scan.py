"""Check a checkpoint's pickle without loading it (D66, #444 PM decision 2).

``torch.save`` writes a zip whose ``<archive>/data.pkl`` is a pickle. Unpickling can call
any importable function, so a ``checkpoint_final.pth`` could run code when it is loaded.
``scan_pickle`` walks the opcodes with ``pickletools.genops`` (which executes nothing)
and refuses every global (``GLOBAL``, ``STACK_GLOBAL``, ``INST``) outside
``PICKLE_ALLOWED_GLOBALS``. ``OBJ``, ``REDUCE``, ``NEWOBJ`` and ``BUILD`` can only call
or build something one of those ops pushed, so checking the globals covers them. The
copyreg extension opcodes (``EXT1/2/4``) name a global by number and are refused.

The allowlist is what nnU-Net 2.8.1's own ``nnUNetTrainer.save_checkpoint`` writes
(network weights, SGD state, the logger's numpy values, ``init_args`` with a
``torch.device``), derived from a real checkpoint on #444 and re-checked in CI by
``tests/test_inference_bundle_nnunet.py``. Nothing else is accepted.
"""

import io
import pickletools
import zipfile

#: Every global a checkpoint's ``data.pkl`` may name, as ``"module name"``.
PICKLE_ALLOWED_GLOBALS = frozenset(
    [
        "collections OrderedDict",
        "torch._utils _rebuild_tensor_v2",
        "torch device",
        "numpy dtype",
        # numpy >= 2 and numpy < 2 spell the scalar reconstructor's module differently.
        "numpy._core.multiarray scalar",
        "numpy.core.multiarray scalar",
        # Protocol-2 bytes (inside the numpy scalars) are pickled as _codecs.encode(s, 'latin1').
        "_codecs encode",
    ]
    + ["torch " + kind + "Storage" for kind in (
        "Float", "Double", "Half", "BFloat16", "Long", "Int", "Short", "Char", "Byte",
        "Bool")]
)

#: A ``data.pkl`` larger than this is refused unread (nnU-Net's are well under 1 MiB:
#: the tensors live in separate zip entries).
MAX_PICKLE_BYTES = 64 * 1024 * 1024

_STRING_OPS = frozenset(["STRING", "BINSTRING", "SHORT_BINSTRING", "UNICODE", "BINUNICODE",
                         "SHORT_BINUNICODE", "BINUNICODE8"])
_PUT_OPS = frozenset(["PUT", "BINPUT", "LONG_BINPUT"])
_GET_OPS = frozenset(["GET", "BINGET", "LONG_BINGET"])
_EXT_OPS = frozenset(["EXT1", "EXT2", "EXT4"])


def scan_pickle(data, where="data.pkl"):
    """Every global in pickle ``data`` outside the allowlist, as errors; [] if none.

    Loads and calls nothing. A ``STACK_GLOBAL`` whose module and name are not both
    strings it can see statically is refused (fail closed).
    """
    errors = []
    refused = set()
    # Strings a STACK_GLOBAL may take as module and name: the values the last ops
    # pushed (None for anything that is not a string), and the memo, for BINGET.
    recent = []
    memo = {}
    try:
        for op, arg, _pos in pickletools.genops(data):
            name = op.name
            if name in _STRING_OPS:
                value = arg.decode("latin-1") if isinstance(arg, bytes) else arg
                recent.append(value)
            elif name in _PUT_OPS:
                memo[arg] = recent[-1] if recent else None
                continue
            elif name == "MEMOIZE":
                memo[len(memo)] = recent[-1] if recent else None
                continue
            elif name in _GET_OPS:
                recent.append(memo.get(arg))
            elif name in ("GLOBAL", "INST"):
                ref = arg  # genops gives "module name"
                if ref not in PICKLE_ALLOWED_GLOBALS and ref not in refused:
                    refused.add(ref)
                    errors.append(f"{where} refers to {ref!r}, which a checkpoint may not "
                                  "(only torch tensors, numpy scalars and plain values)")
                recent.append(None)
            elif name == "STACK_GLOBAL":
                module, attr = (recent[-2], recent[-1]) if len(recent) >= 2 else (None, None)
                if not (isinstance(module, str) and isinstance(attr, str)):
                    errors.append(f"{where} has a STACK_GLOBAL whose name cannot be read "
                                  "without running it")
                else:
                    ref = module + " " + attr
                    if ref not in PICKLE_ALLOWED_GLOBALS and ref not in refused:
                        refused.add(ref)
                        errors.append(f"{where} refers to {ref!r}, which a checkpoint may "
                                      "not (only torch tensors, numpy scalars and plain "
                                      "values)")
                recent.append(None)
            elif name in _EXT_OPS:
                errors.append(f"{where} uses the {name} opcode (a registered global), which "
                              "a checkpoint may not")
                recent.append(None)
            else:
                recent.append(None)
            if len(recent) > 64:
                del recent[:-8]
    except Exception as exc:  # genops raises ValueError and others on a damaged pickle
        errors.append(f"{where} is not a readable pickle: {exc}")
    return errors


def scan_checkpoint(source):
    """Check one torch checkpoint (a ``.pth`` zip) without loading it.

    ``source`` is a path, bytes, or a seekable binary file object. Returns plain-English
    errors; an empty list means the pickle names nothing outside the allowlist.
    """
    if isinstance(source, (bytes, bytearray)):
        source = io.BytesIO(source)
    try:
        zf = zipfile.ZipFile(source)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        return [f"not a torch zip checkpoint ({exc}); a legacy or other format is refused"]
    except Exception as exc:  # a damaged nested zip can raise more than BadZipFile
        return [f"not a readable torch zip checkpoint: {exc}"]
    with zf:
        pickles = [i for i in zf.infolist()
                   if i.filename.endswith("/data.pkl") and i.filename.count("/") == 1]
        if len(pickles) != 1:
            return ["not a torch zip checkpoint: it needs exactly one <archive>/data.pkl, "
                    f"found {len(pickles)}"]
        info = pickles[0]
        if info.file_size > MAX_PICKLE_BYTES:
            return [f"{info.filename} is larger than {MAX_PICKLE_BYTES // (1024 * 1024)} MiB"]
        try:
            data = zf.read(info)
        except Exception as exc:
            return [f"{info.filename} cannot be read: {exc}"]
    return scan_pickle(data, where=info.filename)
