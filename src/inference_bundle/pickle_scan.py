"""Scan a PyTorch checkpoint's pickle for the globals it would import, loading nothing
(D66, #444 PM decision 2). Stdlib only and Python 3.9-clean.

``checkpoint_final.pth`` is a zip whose ``<dir>/data.pkl`` is a pickle, and unpickling
can import and call anything a ``GLOBAL``, ``STACK_GLOBAL`` or ``INST`` names. This
module walks the opcodes with ``pickletools.genops``, which only parses them, and refuses
any global outside ``ALLOWED_GLOBALS``: the tensor rebuild function and storage types
torch writes, ``collections.OrderedDict``, ``torch.device``, and the numpy scalar and
dtype reconstructors.

The list comes from a real nnU-Net 2.8.1 ``checkpoint_final.pth`` (``nnUNetTrainer``,
torch 2.16, numpy 2.5), whose pickle names exactly::

    _codecs.encode                    numpy scalars' raw bytes (pickle protocol 2)
    collections.OrderedDict           the state dicts
    numpy.dtype                       numpy scalars in "logging" and "_best_ema"
    numpy._core.multiarray.scalar
    torch.FloatStorage                the weights
    torch.device                      init_args["device"]
    torch._utils._rebuild_tensor_v2

Added beside them: ``numpy.core.multiarray.scalar`` (the same function under numpy 1.x,
which an older training environment writes) and torch's other plain storage types (a
half-precision or integer tensor in an optimizer state). None of these runs code of the
checkpoint's choosing.

The package builder (``model-release package``), the server's registration and the Slicer
module all scan with this one list, so they accept exactly the same checkpoints.
"""

import pickletools
import zipfile

#: (module, name) pairs a checkpoint's pickle may import.
ALLOWED_GLOBALS = frozenset({
    ("_codecs", "encode"),
    ("collections", "OrderedDict"),
    ("numpy", "dtype"),
    ("numpy._core.multiarray", "scalar"),
    ("numpy.core.multiarray", "scalar"),
    ("torch", "device"),
    ("torch._utils", "_rebuild_tensor_v2"),
    ("torch", "BFloat16Storage"),
    ("torch", "BoolStorage"),
    ("torch", "ByteStorage"),
    ("torch", "CharStorage"),
    ("torch", "DoubleStorage"),
    ("torch", "FloatStorage"),
    ("torch", "HalfStorage"),
    ("torch", "IntStorage"),
    ("torch", "LongStorage"),
    ("torch", "ShortStorage"),
})

#: Opcodes that push a string a later STACK_GLOBAL may take as module or name.
_STRING_OPS = frozenset({"SHORT_BINUNICODE", "BINUNICODE", "BINUNICODE8", "UNICODE",
                         "STRING", "BINSTRING", "SHORT_BINSTRING"})
#: Opcodes that store the top of the stack in the memo without changing the stack.
_PUT_OPS = frozenset({"PUT", "BINPUT", "LONG_BINPUT"})
_GET_OPS = frozenset({"GET", "BINGET", "LONG_BINGET"})
#: The copyreg extension registry can stand for any global: always refused.
_EXT_OPS = frozenset({"EXT1", "EXT2", "EXT4"})

#: The most bytes of one ``data.pkl`` read for a scan (an nnU-Net one is well under 1 MB).
MAX_PICKLE_BYTES = 256 * 1024 * 1024


def _refused(module, name):
    return f"it imports {module}.{name}, which a model checkpoint never needs"


def scan_pickle(data):
    """Every reason the pickle ``data`` (bytes) may not be loaded; [] if none."""
    problems = []
    memo = {}
    recent = []  # the values of the last opcodes that pushed one: a str, or None
    try:
        for op, arg, _pos in pickletools.genops(data):
            name = op.name
            if name in ("GLOBAL", "INST"):
                module, _, attr = str(arg).partition(" ")
                if (module, attr) not in ALLOWED_GLOBALS:
                    problems.append(_refused(module, attr))
                recent.append(None)
            elif name == "STACK_GLOBAL":
                if len(recent) < 2 or not all(isinstance(v, str) for v in recent[-2:]):
                    problems.append("it imports a global whose name cannot be read "
                                    "without loading it")
                else:
                    module, attr = recent[-2], recent[-1]
                    if (module, attr) not in ALLOWED_GLOBALS:
                        problems.append(_refused(module, attr))
                recent.append(None)
            elif name in _EXT_OPS:
                problems.append("it imports a global through the copyreg extension "
                                f"registry ({name})")
                recent.append(None)
            elif name in _STRING_OPS:
                recent.append(arg if isinstance(arg, str) else None)
            elif name in _PUT_OPS:
                memo[arg] = recent[-1] if recent else None
            elif name == "MEMOIZE":
                memo[len(memo)] = recent[-1] if recent else None
            elif name in _GET_OPS:
                recent.append(memo.get(arg))
            elif name not in ("PROTO", "FRAME", "STOP"):
                recent.append(None)
            del recent[:-2]
    except Exception as exc:  # genops raises ValueError and friends on bad bytes
        problems.append(f"it is not a readable pickle ({exc})")
    return problems


def scan_checkpoint(source):
    """Every reason the PyTorch checkpoint ``source`` (a path or a binary file object)
    may not be loaded; [] if none. Each reason names the pickle it is about."""
    try:
        zf = zipfile.ZipFile(source)
    except (zipfile.BadZipFile, OSError) as exc:
        return [f"it is not a PyTorch zip checkpoint ({exc})"]
    problems = []
    with zf:
        pickles = [i for i in zf.infolist()
                   if i.filename == "data.pkl" or i.filename.endswith("/data.pkl")]
        if not pickles:
            return ["it holds no data.pkl, so it is not a PyTorch checkpoint"]
        for info in pickles:
            if info.file_size > MAX_PICKLE_BYTES:
                problems.append(f"{info.filename}: it is too large to scan")
                continue
            try:
                data = zf.read(info)
            except (zipfile.BadZipFile, OSError, RuntimeError, ValueError) as exc:
                problems.append(f"{info.filename}: it cannot be read ({exc})")
                continue
            problems.extend(f"{info.filename}: {p}" for p in scan_pickle(data))
    return problems
