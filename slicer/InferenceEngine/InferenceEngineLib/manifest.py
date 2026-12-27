"""Read and check a model bundle's ``model.json`` (#444, D66). Standard library only.

A bundle is a zip with ``model.json``, ``MODEL_CARD.md`` and an nnU-Net v2 results
folder, and no code. The server lists each released bundle as its manifest's
fields plus ``status``, ``released_at``, ``size_bytes``, ``sha256`` and ``file_id``
(``parseListEntry``). This module turns both into plain objects and refuses, in
plain language, anything the module could not use safely:

* a ``decode`` the module does not have built in (``checkUsable``);
* a ``min_module_version`` above the running module's version;
* a file path that could leave the cache folder (absolute, ``..``, backslashes);
* a shape it does not understand (labels, colours, folds, hashes).

Colours are accepted in all the shapes the workstreams proposed on #444: ``"#RRGGBB"``,
``[r, g, b]`` in 0..255, or ``[r, g, b]`` floats in 0..1. They are stored as floats
in 0..1, which is what Slicer's segments take.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

#: The inference protocol this module speaks (``GET inference/project``'s ``protocol``).
MODULE_PROTOCOL = 1

#: The only framework the first module runs.
FRAMEWORK_NNUNETV2 = "nnunetv2"

#: The model card's path in every bundle (#444).
MODEL_CARD_PATH = "MODEL_CARD.md"
#: nnU-Net's files beside the folds, all required (#444 PM decision 1).
NNUNET_JSON_FILES = ("plans.json", "dataset.json", "dataset_fingerprint.json")

#: The status values the server sends.
STATUS_CURRENT = "current"
STATUS_DEPRECATED = "deprecated"

#: The fields the server adds to a manifest in ``GET inference/models``.
LIST_FIELDS = ("status", "released_at", "size_bytes", "sha256", "file_id",
               "registered_at", "notes", "manifest_released_at")

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.+-]*)?$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_COMPONENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]*$")
_HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")

#: Colours for labels the manifest gives none for (Slicer's first label colours).
DEFAULT_COLORS = (
    (0.50, 0.68, 0.50), (0.94, 0.84, 0.57), (0.69, 0.48, 0.39), (0.43, 0.72, 0.82),
    (0.85, 0.40, 0.40), (0.86, 0.69, 0.55), (0.56, 0.47, 0.71), (0.29, 0.49, 0.69),
)


class ManifestError(ValueError):
    """A manifest or list entry the module refuses, with text a user can act on."""


def parseVersion(s: Any) -> Tuple[int, int, int]:
    """``"1.2.3"`` (or ``"v1.2.3"``, or with a ``-pre`` suffix) as ``(1, 2, 3)``."""
    match = _VERSION_RE.match(str(s or "").strip())
    if not match:
        raise ManifestError(
            "{!r} is not a version number of the form 1.2.3.".format(s))
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _require(d: Dict[str, Any], key: str) -> Any:
    if key not in d or d[key] is None or d[key] == "":
        raise ManifestError("The model description is missing {!r}.".format(key))
    return d[key]


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _component(value: Any, key: str) -> str:
    """A value used as one folder name: no slashes, no dots alone."""
    text = _text(value)
    if not _COMPONENT_RE.match(text) or text in (".", ".."):
        raise ManifestError(
            "The model's {} {!r} cannot be used as a folder name.".format(key, value))
    return text


def safeRelPath(path: Any) -> str:
    """A bundle path as POSIX, refused if it could point outside the bundle.

    ``:`` is refused anywhere (#444 PM decision 3): on Windows ``name:stream`` writes
    an alternate data stream, and ``C:`` a drive. So is a part ending in a space or a
    dot, which Windows silently drops, so two listed names could be one file.
    """
    text = str(path or "")
    if (not text or "\\" in text or text.startswith("/") or ":" in text
            or "\x00" in text):
        raise ManifestError("The bundle names an unsafe file path: {!r}.".format(path))
    parts = text.split("/")
    if any(p in ("", ".", "..") or p != p.rstrip(" .") for p in parts):
        raise ManifestError("The bundle names an unsafe file path: {!r}.".format(path))
    return text


def _labels(value: Any) -> Dict[int, str]:
    if not isinstance(value, dict) or not value:
        raise ManifestError("The model description has no labels.")
    labels = {}
    for key, name in value.items():
        try:
            number = int(str(key))
        except ValueError:
            raise ManifestError("Label {!r} is not a number.".format(key)) from None
        if number <= 0 or str(number) != str(key).strip():
            raise ManifestError("Label {!r} must be a positive whole number.".format(key))
        if not _text(name):
            raise ManifestError("Label {} has no name.".format(number))
        labels[number] = _text(name)
    return dict(sorted(labels.items()))


def parseColor(value: Any) -> Tuple[float, float, float]:
    """One colour as ``(r, g, b)`` floats in 0..1."""
    if isinstance(value, str):
        match = _HEX_COLOR_RE.match(value.strip())
        if not match:
            raise ManifestError("Colour {!r} is not #RRGGBB.".format(value))
        h = match.group(1)
        return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore
    if isinstance(value, (list, tuple)) and len(value) == 3:
        try:
            numbers = [float(v) for v in value]
        except (TypeError, ValueError):
            raise ManifestError("Colour {!r} is not three numbers.".format(value)) from None
        if any(isinstance(v, bool) for v in value):
            raise ManifestError("Colour {!r} is not three numbers.".format(value))
        allInts = all(isinstance(v, int) for v in value)
        if any(n < 0 for n in numbers) or any(n > 255 for n in numbers):
            raise ManifestError("Colour {!r} is out of range.".format(value))
        if allInts or any(n > 1.0 for n in numbers):
            numbers = [n / 255.0 for n in numbers]
        return numbers[0], numbers[1], numbers[2]
    raise ManifestError("Colour {!r} is not #RRGGBB or [r, g, b].".format(value))


def _colors(value: Any, labels: Dict[int, str]) -> Dict[int, Tuple[float, float, float]]:
    given = {}
    if value is not None:
        if not isinstance(value, dict):
            raise ManifestError("The model's colours must be keyed like its labels.")
        for key, color in value.items():
            try:
                number = int(str(key))
            except ValueError:
                raise ManifestError("Colour key {!r} is not a label.".format(key)) from None
            given[number] = parseColor(color)
    colors = {}
    for index, number in enumerate(labels):
        colors[number] = given.get(number, DEFAULT_COLORS[index % len(DEFAULT_COLORS)])
    return colors


def _folds(value: Any) -> Union[List[int], str]:
    if isinstance(value, str) and value.strip().lower() == "all":
        return "all"
    if isinstance(value, (list, tuple)) and len(value) == 1 and isinstance(value[0], str) \
            and value[0].strip().lower() == "all":
        return "all"
    if isinstance(value, (list, tuple)) and value:
        folds = []
        for fold in value:
            if isinstance(fold, bool) or not isinstance(fold, int) or fold < 0:
                raise ManifestError("Fold {!r} is not a fold number.".format(fold))
            folds.append(fold)
        return folds
    raise ManifestError("The model's folds must be a list of numbers or \"all\".")


def _files(value: Any) -> Dict[str, str]:
    if not isinstance(value, dict) or not value:
        raise ManifestError("The model description lists no files to check.")
    files = {}
    for path, digest in value.items():
        rel = safeRelPath(path)
        if rel == "model.json":
            continue
        text = _text(digest).lower()
        if not _SHA256_RE.match(text):
            raise ManifestError("The checksum for {} is not a sha256.".format(rel))
        files[rel] = text
    return files


def _float(value: Any, key: str, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ManifestError("The model's {} {!r} is not a number.".format(key, value)) from None
    if number < 0:
        raise ManifestError("The model's {} cannot be negative.".format(key))
    return number


@dataclass
class Manifest:
    """A parsed ``model.json``. ``raw`` is the dictionary it came from."""

    name: str
    version: str
    title: str
    description: str
    released_at: str
    framework: str
    nnunet_version: str
    dataset: str
    trainer: str
    plans: str
    configuration: str
    folds: Union[List[int], str]
    checkpoint: str
    labels: Dict[int, str]
    colors: Dict[int, Tuple[float, float, float]]
    modality: str
    spacing_note: str
    decode: str
    min_module_version: str
    min_vram_gb: float
    license: str
    model_card: str
    files: Dict[str, str]
    #: The decoder's parameters (``decode_params``, optional; D69), e.g. ``{"t": 0.35}``.
    decode_params: Dict[str, Any] = field(default_factory=dict)
    #: The stock nnU-Net trainer whose network the worker builds when the checkpoint's own
    #: trainer is not in the module's nnunetv2 (``network_trainer``, optional; #494).
    #: Empty when the manifest has none.
    network_trainer: str = ""
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def key(self) -> str:
        return "{}@{}".format(self.name, self.version)

    @property
    def modelFolderRelPath(self) -> str:
        """Where nnU-Net's results folder sits inside the bundle."""
        return "nnunet_results/{}/{}__{}__{}".format(
            self.dataset, self.trainer, self.plans, self.configuration)

    @property
    def foldNames(self) -> List[str]:
        """The fold folders the bundle must hold: ``fold_0``..., or ``fold_all``."""
        if self.folds == "all":
            return ["fold_all"]
        return ["fold_{}".format(f) for f in self.folds]

    @property
    def displayTitle(self) -> str:
        return self.title or self.name

    @property
    def checkpointRelPaths(self) -> List[str]:
        """Each fold's checkpoint, as a bundle path."""
        return ["{}/{}/{}".format(self.modelFolderRelPath, fold, self.checkpoint)
                for fold in self.foldNames]

    @property
    def requiredFiles(self) -> List[str]:
        """The exact ``files`` the contract allows (#444 PM decision 1): the model card,
        nnU-Net's three JSON files, and one checkpoint per listed fold."""
        base = self.modelFolderRelPath
        return ([MODEL_CARD_PATH]
                + ["{}/{}".format(base, n) for n in NNUNET_JSON_FILES]
                + self.checkpointRelPaths)


def parseManifest(d: Any) -> Manifest:
    """A ``Manifest`` from ``model.json``'s dictionary. Raises ``ManifestError``.

    Unknown keys are kept in ``raw`` and otherwise ignored, so a list entry (the
    manifest plus the server's own fields) parses too.
    """
    if not isinstance(d, dict):
        raise ManifestError("The model description is not a JSON object.")
    name = _text(_require(d, "name"))
    if not _NAME_RE.match(name):
        raise ManifestError("The model name {!r} is not valid.".format(name))
    version = _text(_require(d, "version"))
    parseVersion(version)
    framework = _text(d.get("framework") or FRAMEWORK_NNUNETV2)
    if framework != FRAMEWORK_NNUNETV2:
        raise ManifestError(
            "The model uses {!r}; this module runs nnU-Net v2 models only.".format(framework))
    labels = _labels(_require(d, "labels"))
    inputs = d.get("inputs") if isinstance(d.get("inputs"), dict) else {}
    minModule = _text(d.get("min_module_version")) or "0.0.0"
    parseVersion(minModule)
    checkpoint = _text(d.get("checkpoint")) or "checkpoint_final.pth"
    if "/" in checkpoint or "\\" in checkpoint or checkpoint in (".", ".."):
        raise ManifestError("The checkpoint {!r} must be a file name.".format(checkpoint))
    decodeParams = d.get("decode_params")
    if decodeParams is None:
        decodeParams = {}
    if not isinstance(decodeParams, dict):
        raise ManifestError("The model's decoder settings (decode_params) are not an object.")
    modelCard = _text(d.get("model_card")) or MODEL_CARD_PATH
    if modelCard != MODEL_CARD_PATH:
        raise ManifestError("The model card must be {}, not {!r}.".format(
            MODEL_CARD_PATH, modelCard))
    manifest = Manifest(
        name=name,
        version=version,
        title=_text(d.get("title")) or name,
        description=_text(d.get("description")),
        released_at=_text(d.get("released_at")),
        framework=framework,
        nnunet_version=_text(d.get("nnunet_version")),
        dataset=_component(_require(d, "dataset"), "dataset"),
        trainer=_component(_require(d, "trainer"), "trainer"),
        plans=_component(_require(d, "plans"), "plans"),
        configuration=_component(_require(d, "configuration"), "configuration"),
        folds=_folds(_require(d, "folds")),
        checkpoint=checkpoint,
        labels=labels,
        colors=_colors(d.get("colors"), labels),
        modality=_text(d.get("modality") or inputs.get("modality") or "CT"),
        spacing_note=_text(d.get("spacing_note") or inputs.get("spacing_note")),
        decode=_text(_require(d, "decode")),
        min_module_version=minModule,
        min_vram_gb=_float(d.get("min_vram_gb"), "min_vram_gb"),
        license=_text(d.get("license")),
        model_card=modelCard,
        files=_files(_require(d, "files")),
        decode_params=dict(decodeParams),
        network_trainer=(_component(d["network_trainer"], "network_trainer")
                         if d.get("network_trainer") else ""),
        raw=dict(d),
    )
    _checkExactFiles(manifest)
    return manifest


def _checkExactFiles(m: Manifest) -> None:
    """Refuse ``files`` that are not exactly ``requiredFiles`` (#444 PM decision 1)."""
    required = set(m.requiredFiles)
    listed = set(m.files)
    missing = sorted(required - listed)
    extra = sorted(listed - required)
    if missing:
        raise ManifestError("The model description does not list {}.".format(
            ", ".join(missing[:3])))
    if extra:
        raise ManifestError(
            "The model description lists {}, which a model bundle may not hold.".format(
                ", ".join(extra[:3])))


def checkUsable(m: Manifest, moduleVersion: str, knownDecoders: Iterable[str],
                paramProblems=None) -> None:
    """Refuse a model this module cannot run. Raises ``ManifestError``.

    ``paramProblems(decode, decode_params)``, when given (``decoders.paramProblems``),
    lists what is wrong with the manifest's decoder parameters; any problem refuses."""
    known = list(knownDecoders or [])
    if m.decode not in known:
        raise ManifestError(
            "{} needs a newer Inference Engine. Update the module, or pick another "
            "model.".format(m.displayTitle))
    if parseVersion(m.min_module_version) > parseVersion(moduleVersion):
        raise ManifestError(
            "{} {} needs Inference Engine {} or newer; this is {}. Update the module "
            "to use it.".format(m.displayTitle, m.version, m.min_module_version,
                                moduleVersion))
    if paramProblems is not None:
        problems = list(paramProblems(m.decode, m.decode_params) or [])
        if problems:
            raise ManifestError("{} {} has decoder settings this module cannot use: {}."
                                .format(m.displayTitle, m.version, "; ".join(problems)))


@dataclass
class ModelEntry:
    """One row of ``GET inference/models``."""

    manifest: Manifest
    status: str
    released_at: str
    size_bytes: int
    sha256: str
    file_id: str
    notes: str = ""
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def key(self) -> str:
        return self.manifest.key

    @property
    def name(self) -> str:
        return self.manifest.name

    @property
    def version(self) -> str:
        return self.manifest.version

    @property
    def deprecated(self) -> bool:
        return self.status == STATUS_DEPRECATED


def parseListEntry(d: Any) -> ModelEntry:
    """A ``ModelEntry`` from one row of the model list. Raises ``ManifestError``."""
    if not isinstance(d, dict):
        raise ManifestError("A model list entry is not a JSON object.")
    manifestDict = {k: v for k, v in d.items() if k not in LIST_FIELDS}
    # The manifest's own release time when the server keeps it, else the listing's.
    manifestDict["released_at"] = d.get("manifest_released_at") or d.get("released_at")
    manifest = parseManifest(manifestDict)
    status = _text(d.get("status")) or STATUS_CURRENT
    if status not in (STATUS_CURRENT, STATUS_DEPRECATED):
        status = STATUS_DEPRECATED
    sha = _text(d.get("sha256")).lower()
    if sha and not _SHA256_RE.match(sha):
        raise ManifestError("The bundle checksum for {} is not a sha256.".format(manifest.key))
    try:
        size = int(d.get("size_bytes") or 0)
    except (TypeError, ValueError):
        size = 0
    return ModelEntry(
        manifest=manifest,
        status=status,
        released_at=_text(d.get("released_at")),
        size_bytes=max(0, size),
        sha256=sha,
        file_id=_text(d.get("file_id")),
        notes=_text(d.get("notes")),
        raw=dict(d),
    )


def parseList(rows: Any) -> Tuple[List[ModelEntry], List[str]]:
    """Every usable row, and a short reason for each row that could not be read.

    One malformed release must not hide all the others."""
    entries, problems = [], []
    for row in rows or []:
        try:
            entries.append(parseListEntry(row))
        except ManifestError as exc:
            label = row.get("name", "?") if isinstance(row, dict) else "?"
            problems.append("{}: {}".format(label, exc))
    return entries, problems


def visibleEntries(entries: Sequence[ModelEntry], showOlder: bool = False) -> List[ModelEntry]:
    """Deprecated models only when "Show older models" is ticked; newest first."""
    shown = [e for e in entries if showOlder or not e.deprecated]
    return sorted(shown, key=lambda e: (e.released_at or "", parseVersion(e.version)),
                  reverse=True)


def formatSize(n: Optional[int]) -> str:
    """``1536`` -> ``"1.5 KB"``."""
    size = float(n or 0)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "bytes":
                return "{} bytes".format(int(size))
            return "{:.1f} {}".format(size, unit)
        size /= 1024.0
    return "{:.1f} GB".format(size)


def labelSummary(m: Manifest, limit: int = 6) -> str:
    """``"LM, LAD, LCx and 3 more"``."""
    names = list(m.labels.values())
    if len(names) <= limit:
        return ", ".join(names)
    return "{} and {} more".format(", ".join(names[:limit]), len(names) - limit)
