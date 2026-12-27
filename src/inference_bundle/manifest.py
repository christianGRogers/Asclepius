"""``model.json`` and the bundle zip, as the D66 contract (#444) defines them.

A bundle holds no executable code:

    model.json
    MODEL_CARD.md
    nnunet_results/<dataset>/<trainer>__<plans>__<configuration>/
        plans.json, dataset.json, dataset_fingerprint.json
        fold_<N>/<checkpoint>            (one per fold; fold_all for ["all"])

``validate_manifest`` checks a parsed ``model.json``; ``check_bundle`` checks a whole zip:
the manifest, ``files`` equal to exactly the contract's set (#444 PM decision 1), every
listed sha256, nothing unlisted, no path that leaves the zip, no file that could run, and
each checkpoint's pickle against an allowlist (``pickle_scan``, decision 2), and
``labels`` against the bundle's own ``dataset.json`` (``labels``, D68). Both return
a list of plain-English errors; empty means valid.
"""

import datetime
import hashlib
import json
import math
import re
import stat
import zipfile
import zlib

from .labels import label_mismatch
from .pickle_scan import scan_checkpoint

#: Reported by ``GET inference/project``.
PROTOCOL_VERSION = 1

BUNDLE_MODEL_JSON = "model.json"
MODEL_CARD_PATH = "MODEL_CARD.md"
RESULTS_ROOT = "nnunet_results"
FRAMEWORK = "nnunetv2"

#: Decoders built into the Slicer module. A manifest naming any other is refused.
#: ``fg_threshold`` is Janus 1-L's (D69, module 0.2.0). ``janus1f_hierarchical`` joins
#: when the module has it (#446).
KNOWN_DECODERS = ("argmax", "fg_threshold")

#: Keys ``model.json`` may leave out. ``decode_params`` holds the decoder's parameters
#: (D69): absent or ``{}`` for ``argmax``, ``{"t": <0..1>}`` for ``fg_threshold``.
OPTIONAL_KEYS = ("decode_params", "network_trainer")

#: ``network_trainer`` (#494): the stock nnU-Net trainer class whose
#: ``build_network_architecture`` the module uses when the checkpoint's own trainer (a
#: custom one, such as ``nnUNetTrainer_janus1l``) is not in the module's nnunetv2. Written
#: only by ``model-release package`` after it checked, on Trillium, that both classes build
#: the same ``state_dict`` keys and shapes. A closed set: the stock class only.
NETWORK_TRAINERS = ("nnUNetTrainer",)
#: The first module version that reads ``network_trainer``. Older modules ignore the key and
#: fail to load the model, so a manifest with it must ask for this version or newer, and older
#: modules then say "needs a newer Inference Engine".
NETWORK_TRAINER_MIN_MODULE = "0.5.0"

#: Every key ``model.json`` may have. All but ``OPTIONAL_KEYS`` are required; any other
#: key is refused.
MANIFEST_KEYS = (
    # identity
    "name", "version", "title", "description", "released_at",
    # model
    "framework", "nnunet_version", "dataset", "trainer", "plans", "configuration",
    "folds", "checkpoint", "network_trainer",
    # labels
    "labels", "colors",
    # inputs
    "inputs",
    # decode
    "decode", "decode_params",
    # compatibility and notes
    "min_module_version", "min_vram_gb", "license", "model_card",
    # integrity
    "files",
)
INPUT_KEYS = ("modality", "spacing_note")

#: A file with one of these suffixes is never accepted in a bundle.
EXECUTABLE_SUFFIXES = (
    ".py", ".pyc", ".pyo", ".pyw", ".pyz", ".sh", ".bash", ".zsh", ".bat", ".cmd",
    ".ps1", ".exe", ".com", ".msi", ".dll", ".so", ".dylib", ".js", ".mjs", ".vbs",
    ".ipynb", ".jar", ".app", ".command", ".scr",
)

#: ``model.json`` larger than this is refused before parsing.
MAX_MANIFEST_BYTES = 1024 * 1024

#: A bundle whose entries add up to more than this, uncompressed, is refused before any
#: is read (the module's unpack cap, #451).
MAX_BUNDLE_UNCOMPRESSED = 64 * 1024 ** 3

#: Names Windows reserves in any directory, with or without an extension.
WINDOWS_RESERVED = frozenset(
    ["con", "prn", "aux", "nul"] + [f"com{i}" for i in range(1, 10)]
    + [f"lpt{i}" for i in range(1, 10)])

NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
SEMVER_RE = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z][0-9A-Za-z.-]*))?")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
#: dataset, trainer, plans, configuration and checkpoint end up in paths.
PATH_PART_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]*")
LABEL_KEY_RE = re.compile(r"[1-9][0-9]*")
#: The released_at forms accepted identically on Python 3.9 and 3.11+.
DATE_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"(?:T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?)?")


def parse_semver(text):
    """``(major, minor, patch, prerelease)`` or None. A prerelease sorts before its
    release, so compare with ``semver_key``."""
    if not isinstance(text, str):
        return None
    m = SEMVER_RE.fullmatch(text)
    if m is None:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4) or ""


def semver_key(text):
    """A sort key: releases after their prereleases. Unparseable sorts first."""
    v = parse_semver(text)
    if v is None:
        return (-1, -1, -1, 0, ())
    # Semver: numeric identifiers compare as numbers and sort before alphanumeric ones.
    pre = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in v[3].split(".")) \
        if v[3] else ()
    return (v[0], v[1], v[2], 0 if v[3] else 1, pre)


def parse_released_at(text):
    """An ISO 8601 date or date-time (``Z`` accepted) as an aware UTC datetime, or None."""
    if not isinstance(text, str) or not DATE_RE.fullmatch(text):
        return None
    s = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        if len(s) == 10:
            d = datetime.date.fromisoformat(s)
            return datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc)
        dt = datetime.datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def path_problem(path):
    """Why ``path`` may not be in a bundle, or None."""
    if not isinstance(path, str) or not path:
        return "an empty path"
    if "\\" in path or path.startswith("/"):
        return f"{path!r} is not a relative path inside the bundle"
    if ":" in path:
        # A drive letter, or a Windows alternate data stream (name:stream) anywhere.
        return f"{path!r} has a ':', which no bundle path may have"
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return f"{path!r} has an empty, '.' or '..' part"
    if any(p != p.rstrip(" .") for p in parts):
        return f"{path!r} has a part ending in a space or '.'"
    if any(p.split(".")[0].lower() in WINDOWS_RESERVED for p in parts):
        return f"{path!r} has a part Windows reserves (CON, NUL, COM1...)"
    if path.lower().endswith(EXECUTABLE_SUFFIXES):
        return f"{path!r} is an executable or script file; a bundle holds no code"
    return None


def _nonempty_str(value):
    return isinstance(value, str) and value.strip() != ""


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def run_dir(manifest):
    """``nnunet_results/<dataset>/<trainer>__<plans>__<configuration>``."""
    return "{}/{}/{}__{}__{}".format(RESULTS_ROOT, manifest["dataset"], manifest["trainer"],
                                     manifest["plans"], manifest["configuration"])


def required_files(manifest):
    """The files the contract says every bundle has, from a valid manifest."""
    base = run_dir(manifest)
    out = [MODEL_CARD_PATH] + [base + "/" + n for n in
                               ("plans.json", "dataset.json", "dataset_fingerprint.json")]
    return out + checkpoint_files(manifest)


def checkpoint_files(manifest):
    """The ``fold_N/<checkpoint>`` paths of a valid manifest."""
    base = run_dir(manifest)
    return ["{}/fold_{}/{}".format(base, fold, manifest["checkpoint"])
            for fold in manifest["folds"]]


def decode_param_problems(decode, params):
    """What is wrong with ``decode_params`` for the decoder ``decode``; [] if nothing.

    The same rule as the module's ``decoders.<Decoder>.paramProblems``: ``argmax`` takes
    none (absent or ``{}``); ``fg_threshold`` takes exactly ``{"t": t}`` with 0 < t < 1.
    """
    if decode == "fg_threshold":
        if not isinstance(params, dict):
            return ['decode "fg_threshold" needs decode_params {"t": <threshold>}']
        problems = []
        extra = sorted(str(k) for k in params if k != "t")
        if extra:
            problems.append("decode_params has keys fg_threshold does not take: "
                            + ", ".join(repr(k) for k in extra))
        t = params.get("t")
        if isinstance(t, bool) or not isinstance(t, (int, float)) \
                or not math.isfinite(t) or not 0 < t < 1:
            problems.append("decode_params.t must be a number between 0 and 1")
        return problems
    if params is None or params == {}:
        return []
    if not isinstance(params, dict):
        return ["decode_params must be an object"]
    return [f"decode {decode!r} takes no decode_params"]


def network_trainer_problems(manifest):
    """What is wrong with ``manifest``'s ``network_trainer`` (#494); [] if absent or fine."""
    if "network_trainer" not in manifest:
        return []
    value = manifest["network_trainer"]
    if value not in NETWORK_TRAINERS:
        return ["network_trainer must be one of {} (a stock nnU-Net trainer), not {!r}".format(
            ", ".join(NETWORK_TRAINERS), value)]
    errors = []
    if manifest.get("trainer") == value:
        errors.append("network_trainer is only for a custom trainer; trainer is already "
                      f"{value!r}")
    minimum = semver_key(manifest.get("min_module_version"))
    if minimum is not None and minimum < semver_key(NETWORK_TRAINER_MIN_MODULE):
        errors.append(f"network_trainer needs min_module_version {NETWORK_TRAINER_MIN_MODULE} "
                      "or newer (older modules cannot load the model)")
    return errors


def validate_manifest(manifest):
    """Every way ``manifest`` (a parsed ``model.json``) breaks the contract; [] if none."""
    if not isinstance(manifest, dict):
        return ["model.json is not a JSON object"]
    errors = []
    missing = [k for k in MANIFEST_KEYS if k not in manifest and k not in OPTIONAL_KEYS]
    if missing:
        errors.append("model.json is missing: " + ", ".join(missing))
    unknown = sorted(k for k in manifest if k not in MANIFEST_KEYS)
    if unknown:
        errors.append("model.json has keys the contract does not define: "
                      + ", ".join(repr(k) for k in unknown))

    def has(key):
        return key in manifest

    if has("name") and not (isinstance(manifest["name"], str)
                            and NAME_RE.fullmatch(manifest["name"])):
        errors.append("name must be lowercase letters, digits, '-' or '_' (e.g. janus0)")
    for key in ("version", "min_module_version"):
        if has(key) and parse_semver(manifest[key]) is None:
            errors.append(f"{key} must be a semantic version, MAJOR.MINOR.PATCH")
    for key in ("title", "description", "nnunet_version", "license", "model_card"):
        if has(key) and not _nonempty_str(manifest[key]):
            errors.append(f"{key} must be a non-empty string")
    if has("released_at") and parse_released_at(manifest["released_at"]) is None:
        errors.append("released_at must be an ISO 8601 date or date-time")
    if has("framework") and manifest["framework"] != FRAMEWORK:
        errors.append(f"framework must be {FRAMEWORK!r}")
    for key in ("dataset", "trainer", "plans", "configuration", "checkpoint"):
        if has(key) and not (isinstance(manifest[key], str)
                             and PATH_PART_RE.fullmatch(manifest[key])):
            errors.append(f"{key} must be a single path part (letters, digits, _ . + -)")
    if has("checkpoint") and isinstance(manifest["checkpoint"], str) \
            and manifest["checkpoint"].lower().endswith(EXECUTABLE_SUFFIXES):
        errors.append("checkpoint names an executable file")

    if has("folds"):
        folds = manifest["folds"]
        if folds == ["all"]:
            pass
        elif (not isinstance(folds, list) or not folds
              or not all(_is_int(f) and f >= 0 for f in folds)
              or len(set(folds)) != len(folds)):
            errors.append('folds must be a non-empty list of distinct fold numbers, or ["all"]')

    if has("labels"):
        labels = manifest["labels"]
        if not isinstance(labels, dict) or not labels:
            errors.append("labels must be a non-empty object of label value to name")
        else:
            for k, v in labels.items():
                if not (isinstance(k, str) and LABEL_KEY_RE.fullmatch(k)):
                    errors.append(f"label value {k!r} must be a positive integer string")
                if not _nonempty_str(v):
                    errors.append(f"label {k!r} needs a name")
    if has("colors"):
        colors = manifest["colors"]
        if not isinstance(colors, dict):
            errors.append("colors must be an object of label value to [r, g, b]")
        else:
            labels = manifest.get("labels")
            if isinstance(labels, dict) and set(colors) != set(labels):
                errors.append("colors must have exactly the keys of labels")
            for k, rgb in colors.items():
                if not (isinstance(rgb, list) and len(rgb) == 3
                        and all(_is_int(c) and 0 <= c <= 255 for c in rgb)):
                    errors.append(f"color {k!r} must be [r, g, b] with each 0 to 255")

    if has("inputs"):
        inputs = manifest["inputs"]
        if not isinstance(inputs, dict):
            errors.append("inputs must be an object")
        else:
            extra = sorted(k for k in inputs if k not in INPUT_KEYS)
            if extra:
                errors.append("inputs has keys the contract does not define: "
                              + ", ".join(repr(k) for k in extra))
            if inputs.get("modality") != "CT":
                errors.append("inputs.modality must be 'CT'")
            if not isinstance(inputs.get("spacing_note"), str):
                errors.append("inputs.spacing_note must be a string")

    if has("decode") and manifest["decode"] not in KNOWN_DECODERS:
        errors.append("decode {!r} is not a decoder built into the module ({})".format(
            manifest["decode"], ", ".join(KNOWN_DECODERS)))
    elif has("decode"):
        errors.extend(decode_param_problems(manifest["decode"],
                                            manifest.get("decode_params")))
    errors.extend(network_trainer_problems(manifest))
    if has("min_vram_gb"):
        v = manifest["min_vram_gb"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) \
                or v < 0:
            errors.append("min_vram_gb must be a number, 0 or more")

    if has("files"):
        files = manifest["files"]
        if not isinstance(files, dict) or not files:
            errors.append("files must be a non-empty object of path to sha256")
        else:
            for path, digest in files.items():
                problem = path_problem(path)
                if problem:
                    errors.append("files: " + problem)
                elif path == BUNDLE_MODEL_JSON:
                    errors.append("files must not list model.json itself")
                if not (isinstance(digest, str) and SHA256_RE.fullmatch(digest)):
                    errors.append(f"files: {path!r} needs a lowercase hex sha256")
            fields_ok = all(isinstance(manifest.get(k), str)
                            and PATH_PART_RE.fullmatch(manifest[k])
                            for k in ("dataset", "trainer", "plans", "configuration",
                                      "checkpoint"))
            folds = manifest.get("folds")
            folds_ok = folds == ["all"] or (isinstance(folds, list) and bool(folds)
                                            and all(_is_int(f) for f in folds))
            if fields_ok and folds_ok:
                required = required_files(manifest)
                for path in required:
                    if path not in files:
                        errors.append(f"files does not list {path}, which every bundle has")
                for path in sorted(set(files) - set(required)):
                    if path != BUNDLE_MODEL_JSON:
                        errors.append(f"files lists {path}, which is not one of the "
                                      "contract's files; a bundle holds exactly those")
    return errors


def sha256_stream(handle, chunk=1024 * 1024):
    digest = hashlib.sha256()
    for block in iter(lambda: handle.read(chunk), b""):
        digest.update(block)
    return digest.hexdigest()


#: What reading a damaged, encrypted or oddly compressed zip entry can raise.
ENTRY_ERRORS = (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError,
                EOFError, OSError)


def check_bundle(source):
    """Check a bundle zip (a path, a binary file object or a ``zipfile.ZipFile``).

    Returns ``(manifest, errors)``; ``manifest`` is None when ``model.json`` could not be
    read. Reads every listed file once to check its sha256; extracts nothing.
    """
    if isinstance(source, zipfile.ZipFile):
        return _check_zip(source)
    try:
        zf = zipfile.ZipFile(source)
    except (zipfile.BadZipFile, OSError) as exc:
        return None, [f"not a readable zip: {exc}"]
    with zf:
        return _check_zip(zf)


def _check_zip(zf):
    errors = []
    entries = {}
    folded = {}
    total = 0
    for info in zf.infolist():
        total += max(info.file_size, 0)
        name = info.filename
        if name.endswith("/"):
            if path_problem(name.rstrip("/")):
                errors.append("entry " + path_problem(name.rstrip("/")))
            continue
        problem = path_problem(name)
        if problem:
            errors.append("entry " + problem)
            continue
        if stat.S_ISLNK(info.external_attr >> 16):
            errors.append(f"entry {name!r} is a symbolic link")
            continue
        if name in entries:
            errors.append(f"entry {name!r} appears twice")
            continue
        if name.lower() in folded:
            # One overwrites the other on a case-insensitive disk after it was hashed.
            errors.append(f"entries {folded[name.lower()]!r} and {name!r} differ only in case")
            continue
        folded[name.lower()] = name
        entries[name] = info
    if total > MAX_BUNDLE_UNCOMPRESSED:
        gib = MAX_BUNDLE_UNCOMPRESSED // 1024 ** 3
        return None, errors + [f"the bundle unpacks to more than {gib} GiB"]
    if BUNDLE_MODEL_JSON not in entries:
        return None, errors + ["the bundle has no model.json at its top level"]
    if entries[BUNDLE_MODEL_JSON].file_size > MAX_MANIFEST_BYTES:
        return None, errors + ["model.json is larger than 1 MiB"]
    try:
        raw = zf.read(entries[BUNDLE_MODEL_JSON])
    except ENTRY_ERRORS as exc:
        return None, errors + [f"model.json cannot be read from the zip: {exc}"]
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        return None, errors + [f"model.json is not valid JSON: {exc}"]
    problems = validate_manifest(manifest)
    errors.extend(problems)
    if problems or errors:
        return manifest, errors
    listed = manifest["files"]
    unverified = set()
    for name in sorted(set(entries) - set(listed) - {BUNDLE_MODEL_JSON}):
        errors.append(f"{name} is in the zip but not listed in files")
    for path in sorted(listed):
        if path not in entries:
            errors.append(f"{path} is listed in files but not in the zip")
            continue
        try:
            with zf.open(entries[path]) as handle:
                got = sha256_stream(handle)
        except ENTRY_ERRORS as exc:
            errors.append(f"{path} cannot be read from the zip: {exc}")
            unverified.add(path)
            continue
        if got != listed[path]:
            errors.append(f"{path}: sha256 is {got}, model.json says {listed[path]}")
            unverified.add(path)
    # The manifest's labels against what nnU-Net trained (D68 part 2).
    dataset_path = run_dir(manifest) + "/dataset.json"
    if dataset_path in entries and dataset_path not in unverified:
        try:
            dataset = json.loads(zf.read(entries[dataset_path]).decode("utf-8"))
        except ENTRY_ERRORS as exc:
            errors.append(f"{dataset_path} cannot be read from the zip: {exc}")
        except (ValueError, UnicodeDecodeError) as exc:
            errors.append(f"{dataset_path} is not valid JSON: {exc}")
        else:
            errors.extend(f"labels differ from {dataset_path}: {p}"
                          for p in label_mismatch(manifest["labels"], dataset))
    # Each checkpoint's pickle, without loading it. Only checkpoints whose bytes matched
    # their sha256 are scanned; a mismatch is already an error.
    for path in checkpoint_files(manifest):
        if path not in entries or path in unverified:
            continue
        try:
            with zf.open(entries[path]) as handle:
                problems = scan_checkpoint(handle)
        except ENTRY_ERRORS as exc:
            problems = [f"cannot be read from the zip: {exc}"]
        errors.extend(f"{path}: {p}" for p in problems)
    return manifest, errors
