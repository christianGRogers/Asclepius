"""The #444 (D66) contract on the release side: ``models/<name>.toml`` and ``model.json``.

``models/<name>.toml`` holds everything about a release that is a decision (name, version, labels,
colours, decode, license, min versions); ``package`` adds what it reads from the results folder
(``files``, ``released_at``). :func:`validate_manifest` is the schema every ``model.json`` passes
before it is written, and again before it is uploaded.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

try:  # Python 3.11+
    import tomllib as _toml
except ImportError:  # pragma: no cover - Python 3.9/3.10
    import tomli as _toml  # type: ignore[no-redef]

# #450's shared module, the one the server runs at registration: one source for the pickle scan,
# the bundle's exact file set and the path rules (':' included), so release side and server
# refuse the same bundles.
from inference_bundle import check_bundle, scan_checkpoint  # noqa: F401 (package scans with it)
from inference_bundle.labels import label_mismatch  # noqa: F401 (package checks with it)
from inference_bundle.manifest import (  # noqa: F401 (NETWORK_TRAINERS: package checks with it)
    NETWORK_TRAINERS,
    decode_param_problems,
    network_trainer_problems,
    path_problem,
    required_files,
)

#: Decoders the Inference Engine module has built in (#446). A name not listed is refused here,
#: so a bundle the module would refuse is never packaged. ``fg_threshold`` is Janus 1-L's (D69;
#: module 0.2.0, which a manifest using it must name as ``min_module_version``).
#: ``janus1f_hierarchical`` joins once the module ships it.
KNOWN_DECODERS = ("argmax", "fg_threshold")
#: The first module version with each decoder: a manifest whose ``min_module_version`` is lower
#: would be offered to modules that cannot run it, which then say "unknown decoder" instead of
#: "needs a newer Inference Engine".
DECODER_MIN_MODULE = {"argmax": "0.1.0", "fg_threshold": "0.2.0"}
FRAMEWORK = "nnunetv2"
MANIFEST_NAME = "model.json"
MODEL_CARD_NAME = "MODEL_CARD.md"
#: The checkpoint file every fold must hold.
CHECKPOINT = "checkpoint_final.pth"
#: The files of the trainer folder the bundle carries, besides ``fold_N/<checkpoint>``.
TRAINER_FILES = ("plans.json", "dataset.json", "dataset_fingerprint.json")

NAME_RE = re.compile(r"[a-z][a-z0-9_-]{0,63}")
# semver 2.0.0, without build metadata (a '+' has no place in a git tag or a Girder folder name).
SEMVER_RE = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
                       r"(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
DATASET_RE = re.compile(r"Dataset\d{3}_[A-Za-z0-9_-]+")
IDENT_RE = re.compile(r"[A-Za-z0-9_.-]{1,128}")
ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
#: Path parts and suffixes that look executable. A bundle carries no code (#444).
EXECUTABLE_SUFFIXES = (".py", ".pyc", ".pyo", ".so", ".dll", ".dylib", ".exe", ".sh", ".bat",
                       ".cmd", ".ps1", ".js", ".ipynb", ".pkl", ".pickle", ".whl", ".egg",
                       ".jar")

#: Every key of model.json, in the order it is written. Nothing else is allowed.
MANIFEST_KEYS = (
    "name", "version", "title", "description", "released_at",
    "framework", "nnunet_version", "dataset", "trainer", "plans", "configuration", "folds",
    "checkpoint", "network_trainer",
    "labels", "colors", "inputs", "decode", "decode_params",
    "min_module_version", "min_vram_gb", "license", "model_card",
    "files",
)
#: Keys model.json may leave out: ``decode_params`` and ``network_trainer`` (#494) are written
#: only when the toml has them, so other models' model.json is unchanged.
OPTIONAL_KEYS = ("decode_params", "network_trainer")
TOML_KEYS = {"name", "version", "title", "description", "decode", "decode_params", "license",
             "min_module_version", "min_vram_gb", "model", "labels", "colors", "inputs",
             "ledger", "card"}
TOML_MODEL_KEYS = {"nnunet_version", "dataset", "trainer", "plans", "configuration", "folds",
                   "checkpoint", "network_trainer"}
TOML_LEDGER_KEYS = {"splits", "ja6_exception", "fine_tuned_from", "predict_only"}
#: ``[ledger] predict_only``: the pinned lists a dataset may hold for prediction only, in no fold
#: (#480: Dataset 718 holds the locked 100 of D45). A closed set; each names a list the
#: repository pins (``modelrelease.package.predict_only_list``), never a count.
PREDICT_ONLY_LISTS = ("locked100",)
#: ``[ledger] ja6_exception``: a decision number (D71: the decision that allowed it).
DECISION_RE = re.compile(r"D[1-9]\d*")
TOML_CARD_KEYS = {"intended_use", "training_data", "limitations", "evaluation"}


class SpecError(ValueError):
    """A models/<name>.toml or model.json breaks the contract."""


def decode_text(decode: str, params: Optional[Dict[str, Any]] = None) -> str:
    """The decoder as the model card and the release notes show it: ``argmax``, or
    ``fg_threshold (t = 0.35)``."""
    if not params:
        return decode
    return f"{decode} ({', '.join(f'{k} = {params[k]}' for k in sorted(params))})"


def tag_name(name: str, version: str) -> str:
    return f"model-{name}-v{version}"


def bundle_name(name: str, version: str) -> str:
    return f"{name}-{version}.zip"


def manifest_copy_name(name: str, version: str) -> str:
    """The copy of model.json ``package`` writes beside the bundle, named per model so that two
    models packaged into one ``--out`` keep their own."""
    return f"{name}-{version}.model.json"


def trainer_dir(m: Dict[str, Any]) -> str:
    """``nnunet_results/<dataset>/<trainer>__<plans>__<configuration>`` (POSIX, in the zip)."""
    return (f"nnunet_results/{m['dataset']}/"
            f"{m['trainer']}__{m['plans']}__{m['configuration']}")


def sha256_file(path, bufsize: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(bufsize), b""):
            h.update(block)
    return h.hexdigest()


def semver_key(v: str):
    """Sort key for a semver string: a pre-release sorts before its release."""
    m = SEMVER_RE.fullmatch(v)
    if not m:
        raise SpecError(f"{v!r} is not a semver version")
    pre = m.group(4)
    parts: List[Any] = []
    if pre:
        for p in pre[1:].split("."):
            parts.append((0, int(p), "") if p.isdigit() else (1, 0, p))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if pre else 1, parts)


def _need(cond: bool, msg: str):
    if not cond:
        raise SpecError(msg)


def _str(d: Dict[str, Any], key: str, where: str, pattern=None, empty_ok=False) -> str:
    v = d.get(key)
    _need(isinstance(v, str), f"{where}: '{key}' must be a string")
    _need(empty_ok or v.strip() != "", f"{where}: '{key}' is empty")
    if pattern is not None:
        _need(bool(pattern.fullmatch(v)), f"{where}: '{key}' = {v!r} is not valid")
    return v


def _labels_colors(labels, colors, where: str):
    _need(isinstance(labels, dict) and labels, f"{where}: 'labels' must be a non-empty table")
    for k, v in labels.items():
        _need(isinstance(k, str) and k.isdigit() and k != "0" and not k.startswith("0"),
              f"{where}: label key {k!r} must be a positive integer as a string ('1', '2', ...)")
        _need(isinstance(v, str) and IDENT_RE.fullmatch(v) is not None,
              f"{where}: label {k} name {v!r} is not valid")
    _need(len(set(labels.values())) == len(labels), f"{where}: label names repeat")
    _need(isinstance(colors, dict) and set(colors) == set(labels),
          f"{where}: 'colors' must have exactly the keys of 'labels'")
    for k, c in colors.items():
        _need(isinstance(c, list) and len(c) == 3
              and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 255
                      for x in c),
              f"{where}: colour {k} must be [r, g, b], integers 0..255 (#445's validator)")


def _folds(folds, where: str) -> List[Any]:
    _need(isinstance(folds, list) and folds, f"{where}: 'folds' must be a non-empty list")
    if folds == ["all"]:
        return folds
    _need(all(isinstance(f, int) and not isinstance(f, bool) and 0 <= f < 100 for f in folds),
          f"{where}: 'folds' must be fold numbers (0, 1, ...) or [\"all\"]")
    _need(len(set(folds)) == len(folds), f"{where}: 'folds' repeats a fold")
    return sorted(folds)


def _no_unknown(d: Dict[str, Any], allowed, where: str):
    extra = sorted(set(d) - set(allowed))
    _need(not extra, f"{where}: unknown key(s) {', '.join(extra)}")


def load_toml(path) -> Dict[str, Any]:
    """Read and check ``models/<name>.toml``. The file's stem must be its ``name``."""
    path = Path(path)
    where = str(path)
    try:
        conf = _toml.loads(path.read_text(encoding="utf-8"))
    except (OSError, _toml.TOMLDecodeError) as e:
        raise SpecError(f"{where}: {e}") from None
    _no_unknown(conf, TOML_KEYS, where)
    name = _str(conf, "name", where, NAME_RE)
    _need(path.stem == name, f"{where}: the file must be named {name}.toml")
    _str(conf, "version", where, SEMVER_RE)
    _str(conf, "title", where)
    _str(conf, "description", where)
    decode = _str(conf, "decode", where)
    _need(decode in KNOWN_DECODERS,
          f"{where}: decode {decode!r} is not a decoder the module has "
          f"({', '.join(KNOWN_DECODERS)})")
    params = conf.get("decode_params")
    _need(params is None or isinstance(params, dict),
          f"{where}: [decode_params] must be a table")
    problems = decode_param_problems(decode, params)
    _need(not problems, f"{where}: {'; '.join(problems)}")
    _str(conf, "license", where, empty_ok=True)
    _str(conf, "min_module_version", where, SEMVER_RE)
    _need(semver_key(conf["min_module_version"]) >= semver_key(DECODER_MIN_MODULE[decode]),
          f"{where}: decode {decode!r} needs min_module_version >= "
          f"{DECODER_MIN_MODULE[decode]} (older modules do not have it)")
    vram = conf.get("min_vram_gb")
    _need(isinstance(vram, (int, float)) and not isinstance(vram, bool) and vram >= 0,
          f"{where}: 'min_vram_gb' must be a number >= 0")
    m = conf.get("model")
    _need(isinstance(m, dict), f"{where}: missing [model]")
    _no_unknown(m, TOML_MODEL_KEYS, f"{where} [model]")
    _str(m, "nnunet_version", f"{where} [model]", SEMVER_RE)
    _str(m, "dataset", f"{where} [model]", DATASET_RE)
    for k in ("trainer", "plans", "configuration"):
        _str(m, k, f"{where} [model]", IDENT_RE)
    m["folds"] = _folds(m.get("folds"), f"{where} [model]")
    m.setdefault("checkpoint", CHECKPOINT)
    _need(m["checkpoint"] == CHECKPOINT,
          f"{where} [model]: 'checkpoint' must be {CHECKPOINT} (the contract's)")
    if "network_trainer" in m:
        # #494: package checks the networks match before it writes the field.
        problems = network_trainer_problems({"network_trainer": m["network_trainer"],
                                             "trainer": m["trainer"],
                                             "min_module_version": conf["min_module_version"]})
        _need(not problems, f"{where} [model]: {'; '.join(problems)}")
    _labels_colors(conf.get("labels"), conf.get("colors"), where)
    inputs = conf.get("inputs")
    _need(isinstance(inputs, dict) and inputs.get("modality") == "CT",
          f"{where}: [inputs] must set modality = \"CT\"")
    _no_unknown(inputs, {"modality", "spacing_note"}, f"{where} [inputs]")
    _str(inputs, "spacing_note", f"{where} [inputs]")
    ledger = conf.get("ledger")
    _need(isinstance(ledger, dict), f"{where}: missing [ledger] (the training ledger is required)")
    _no_unknown(ledger, TOML_LEDGER_KEYS, f"{where} [ledger]")
    _str(ledger, "splits", f"{where} [ledger]")
    # D71: whether the exception applies is the release guard's to decide (modelrelease.guard
    # .ja6_exception); here only the form is checked.
    if "ja6_exception" in ledger:
        _str(ledger, "ja6_exception", f"{where} [ledger]", DECISION_RE)
    if "fine_tuned_from" in ledger:
        _str(ledger, "fine_tuned_from", f"{where} [ledger]", NAME_RE)
    if "predict_only" in ledger:
        _need(ledger["predict_only"] in PREDICT_ONLY_LISTS,
              f"{where} [ledger]: 'predict_only' must be one of {', '.join(PREDICT_ONLY_LISTS)} "
              f"(a pinned list), not {ledger['predict_only']!r}")
    card = conf.get("card", {})
    _need(isinstance(card, dict), f"{where}: [card] must be a table")
    _no_unknown(card, TOML_CARD_KEYS, f"{where} [card]")
    for k, v in card.items():
        _need(isinstance(v, str), f"{where} [card]: '{k}' must be a string")
    return conf


def manifest_from_toml(conf: Dict[str, Any], files: Dict[str, str],
                       released_at: str) -> Dict[str, Any]:
    """model.json, in :data:`MANIFEST_KEYS` order, from a checked toml and the file hashes."""
    m = conf["model"]
    out = {
        "name": conf["name"], "version": conf["version"], "title": conf["title"],
        "description": conf["description"], "released_at": released_at,
        "framework": FRAMEWORK, "nnunet_version": m["nnunet_version"], "dataset": m["dataset"],
        "trainer": m["trainer"], "plans": m["plans"], "configuration": m["configuration"],
        "folds": list(m["folds"]), "checkpoint": m["checkpoint"],
        "network_trainer": m.get("network_trainer"),
        "labels": {k: conf["labels"][k] for k in sorted(conf["labels"], key=int)},
        "colors": {k: list(conf["colors"][k]) for k in sorted(conf["colors"], key=int)},
        "inputs": {"modality": "CT", "spacing_note": conf["inputs"]["spacing_note"]},
        "decode": conf["decode"],
        "decode_params": dict(conf["decode_params"]) if conf.get("decode_params") else None,
        "min_module_version": conf["min_module_version"],
        "min_vram_gb": conf["min_vram_gb"], "license": conf["license"],
        "model_card": MODEL_CARD_NAME,
        "files": {k: files[k] for k in sorted(files)},
    }
    for key in OPTIONAL_KEYS:
        if out[key] is None:
            del out[key]
    validate_manifest(out)
    return out


def expected_files(manifest: Dict[str, Any]) -> List[str]:
    """Every path the bundle must hold besides model.json, from the manifest's model fields."""
    return sorted(required_files(manifest))


def looks_executable(path: str) -> bool:
    low = path.lower()
    return low.endswith(EXECUTABLE_SUFFIXES) or "__pycache__" in low.split("/")


def validate_manifest(man: Any, where: str = MANIFEST_NAME) -> Dict[str, Any]:
    """Raise :class:`SpecError` unless ``man`` is a contract model.json. Returns it."""
    _need(isinstance(man, dict), f"{where}: not a JSON object")
    _no_unknown(man, MANIFEST_KEYS, where)
    missing = [k for k in MANIFEST_KEYS if k not in man and k not in OPTIONAL_KEYS]
    _need(not missing, f"{where}: missing key(s) {', '.join(missing)}")
    _str(man, "name", where, NAME_RE)
    _str(man, "version", where, SEMVER_RE)
    _str(man, "title", where)
    _str(man, "description", where)
    _str(man, "released_at", where, ISO_RE)
    _need(man["framework"] == FRAMEWORK, f"{where}: framework must be {FRAMEWORK!r}")
    _str(man, "nnunet_version", where, SEMVER_RE)
    _str(man, "dataset", where, DATASET_RE)
    for k in ("trainer", "plans", "configuration"):
        _str(man, k, where, IDENT_RE)
    _folds(man["folds"], where)
    _need(man["checkpoint"] == CHECKPOINT, f"{where}: checkpoint must be {CHECKPOINT}")
    problems = network_trainer_problems(man)
    _need(not problems, f"{where}: {'; '.join(problems)}")
    _labels_colors(man["labels"], man["colors"], where)
    inputs = man["inputs"]
    _need(isinstance(inputs, dict) and inputs.get("modality") == "CT"
          and set(inputs) == {"modality", "spacing_note"}
          and isinstance(inputs.get("spacing_note"), str),
          f"{where}: inputs must be {{modality: \"CT\", spacing_note}}")
    _need(man["decode"] in KNOWN_DECODERS, f"{where}: unknown decoder {man['decode']!r}")
    problems = decode_param_problems(man["decode"], man.get("decode_params"))
    _need(not problems, f"{where}: {'; '.join(problems)}")
    _str(man, "min_module_version", where, SEMVER_RE)
    _need(semver_key(man["min_module_version"]) >= semver_key(DECODER_MIN_MODULE[man["decode"]]),
          f"{where}: decode {man['decode']!r} needs min_module_version >= "
          f"{DECODER_MIN_MODULE[man['decode']]}")
    v = man["min_vram_gb"]
    _need(isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0,
          f"{where}: min_vram_gb must be a number >= 0")
    _str(man, "license", where)
    _need(man["model_card"] == MODEL_CARD_NAME, f"{where}: model_card must be {MODEL_CARD_NAME}")
    files = man["files"]
    _need(isinstance(files, dict) and files, f"{where}: files must be a non-empty object")
    for p, h in files.items():
        _need(isinstance(p, str) and p and not p.startswith("/") and "\\" not in p
              and ".." not in p.split("/") and p != MANIFEST_NAME,
              f"{where}: file path {p!r} is not a relative POSIX path inside the bundle")
        # D66 decision 3 (#444): the shared path rules, ':' (a drive letter, or a Windows
        # alternate data stream such as 'plans.json:hidden') among them.
        problem = path_problem(p)
        _need(problem is None, f"{where}: file path {problem}")
        _need(not looks_executable(p), f"{where}: {p} looks executable; a bundle holds no code")
        _need(isinstance(h, str) and SHA256_RE.fullmatch(h) is not None,
              f"{where}: sha256 of {p} is not 64 lowercase hex digits")
    want = expected_files(man)
    _need(sorted(files) == want,
          f"{where}: files must be exactly {want}, not {sorted(files)}")
    return man


def shared_check(zf) -> List[str]:
    """Errors from the shared validator, ``inference_bundle.check_bundle`` (#450), the one the
    server runs at registration."""
    _, errors = check_bundle(zf)
    return [str(e) for e in errors or []]


def zip_name_problems(names) -> List[str]:
    """Every zip entry name the shared path rules refuse (D66 decision 3: no ':'), as errors."""
    return [problem for problem in map(path_problem, names) if problem]


def dumps_manifest(man: Dict[str, Any]) -> str:
    """model.json as written: two-space indent, key order kept, ASCII, trailing newline."""
    return json.dumps(man, indent=2, ensure_ascii=True) + "\n"


def find_toml(repo: Path, name: str) -> Path:
    _need(bool(NAME_RE.fullmatch(name)), f"{name!r} is not a model name")
    p = Path(repo) / "models" / f"{name}.toml"
    _need(p.is_file(), f"no {p}: every model has a models/<name>.toml")
    return p


def repo_root(start: Optional[Path] = None) -> Path:
    """This checkout: the folder above ``src/``."""
    return Path(start) if start else Path(__file__).resolve().parents[2]
