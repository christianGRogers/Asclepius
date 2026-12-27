"""``model-release package <name>``: an nnU-Net results folder -> the #444 bundle zip.

Reads ``models/<name>.toml``, checks the training ledger with :mod:`modelrelease.guard`, and
writes, in ``--out``:

* ``<name>-<version>.zip``: ``model.json``, ``MODEL_CARD.md`` and
  ``nnunet_results/<dataset>/<trainer>__<plans>__<configuration>/`` (``plans.json``,
  ``dataset.json``, ``dataset_fingerprint.json``, ``fold_N/checkpoint_final.pth``). No code.
* ``<name>-<version>.zip.sha256`` (``sha256sum`` format), ``<name>-<version>.model.json`` (a
  copy of model.json) and ``<name>-<version>.package.json`` (what was checked, the source paths,
  the guard's pins).

Refuses: a toml that breaks the contract or has no license; a missing fold, checkpoint or trainer
file; a checkpoint the shared pickle scan refuses; a training
ledger that is missing, names a refused case (D71: a JA6 case only with the JA6 exception, for
janus0 and models fine-tuned from it; the cases it let through go in the package log), or is
not this model's (its dataset folder, and its case count against ``dataset.json``'s
``numTraining``: with ``[ledger] predict_only``, the ledger plus that pinned list, disjoint from
it, #480); TOML ``labels`` that differ from the
model's own ``dataset.json`` (D68, the same match the server and the module check); a
``[model] network_trainer`` whose stock class builds another network than the trainer's (#494,
:func:`check_network_trainer`; needs torch and nnU-Net); a version that already exists
(its git tag, or a bundle already in ``--out``). Each file is read once, hashed as it is
written. The zip is written to a ``.partial`` file and renamed only once it
verifies.
"""

from __future__ import annotations

import datetime
import json
import os
import subprocess
import zipfile
from hashlib import sha256
from pathlib import Path
from string import Template
from typing import Any, Dict, Optional

from . import guard as release_guard
from . import spec
from .spec import SpecError

BUF = 8 << 20
TEMPLATE = Path(__file__).with_name("MODEL_CARD.md.tmpl")
#: Already-compressed tensors gain nothing from deflate; text does.
STORED_SUFFIXES = (".pth",)


class PackageError(SpecError):
    """A refusal; nothing was written in --out."""


def now_utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def model_card(conf: Dict[str, Any], released_at: str) -> str:
    m, card = conf["model"], conf.get("card", {})
    labels = "\n".join(f"- {k}: {conf['labels'][k]}" for k in sorted(conf["labels"], key=int))
    text = Template(TEMPLATE.read_text(encoding="utf-8")).substitute(
        title=conf["title"], name=conf["name"], version=conf["version"],
        released_at=released_at, description=conf["description"],
        intended_use=card.get("intended_use", "Research use."),
        labels=labels, nnunet_version=m["nnunet_version"], configuration=m["configuration"],
        dataset=m["dataset"], trainer=m["trainer"], plans=m["plans"],
        folds=", ".join(str(f) for f in m["folds"]), checkpoint=m["checkpoint"],
        decode=spec.decode_text(conf["decode"], conf.get("decode_params")),
        modality=conf["inputs"]["modality"],
        spacing_note=conf["inputs"]["spacing_note"],
        min_module_version=conf["min_module_version"], min_vram_gb=conf["min_vram_gb"],
        training_data=card.get("training_data", "See the training ledger."),
        evaluation=card.get("evaluation", "Not stated."),
        limitations=card.get("limitations", "Not stated."), license=conf["license"])
    if "\u2014" in text or "\u2013" in text:
        raise PackageError("MODEL_CARD.md would contain an em or en dash; the project's rule is "
                           "none in anything shown (check models/<name>.toml)")
    return text


def git_tag_exists(repo: Path, tag: str, log=print) -> bool:
    """True when the tag exists locally, or on origin when origin answers (best effort; janus
    refuses a duplicate release anyway). Says so in the log when origin could not be checked."""
    try:
        local = subprocess.run(["git", "-C", str(repo), "tag", "-l", tag], capture_output=True,
                               text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        local = None
    if local is not None and local.returncode == 0 and local.stdout.strip():
        return True
    try:
        remote = subprocess.run(["git", "-C", str(repo), "ls-remote", "--tags", "origin",
                                 f"refs/tags/{tag}"], capture_output=True, text=True, timeout=60,
                                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"unable to check origin for tag {tag} ({type(e).__name__}); checked the local "
            "tags only. janus still refuses a duplicate release")
        return False
    if remote.returncode != 0:
        log(f"unable to check origin for tag {tag} (git ls-remote exit {remote.returncode}); "
            "checked the local tags only. janus still refuses a duplicate release")
        return False
    return bool(remote.stdout.strip())


def source_files(conf: Dict[str, Any], results: Path) -> Dict[str, Path]:
    """zip path -> source file, for every trainer file and fold checkpoint. Refuses a gap."""
    m = conf["model"]
    td = spec.trainer_dir(m)
    src = results / m["dataset"] / f"{m['trainer']}__{m['plans']}__{m['configuration']}"
    if not src.is_dir():
        raise PackageError(f"no trainer folder {src}")
    out: Dict[str, Path] = {}
    missing = []
    for f in spec.TRAINER_FILES:
        p = src / f
        if p.is_file():
            out[f"{td}/{f}"] = p
        else:
            missing.append(str(p))
    for n in m["folds"]:
        p = src / f"fold_{n}" / m["checkpoint"]
        if p.is_file() and p.stat().st_size > 0:
            out[f"{td}/fold_{n}/{m['checkpoint']}"] = p
        else:
            missing.append(f"{p} (fold {n})")
    if missing:
        raise PackageError("refusing to package: missing " + "; ".join(missing))
    for p in out.values():
        if p.is_symlink() and not p.resolve().is_file():
            raise PackageError(f"{p} is a broken link")
    return out


def scan_checkpoints(sources: Dict[str, Path], log=print) -> None:
    """D66 decision 2 (#444): every ``fold_N/checkpoint_final.pth`` passes the shared pickle
    allowlist scan (``inference_bundle.scan_checkpoint``) before it goes in a bundle."""
    for arc in sorted(sources):
        if not arc.endswith("/" + spec.CHECKPOINT):
            continue
        errors = [str(e) for e in spec.scan_checkpoint(str(sources[arc])) or []]
        if errors:
            raise PackageError(f"{sources[arc]}: the pickle scan refuses it (it could run code "
                               "when loaded): " + "; ".join(errors))
        log(f"pickle scan: {arc} passed")


#: ``[ledger] predict_only = "locked100"`` (#480): the D45 split file and the sha256 of its
#: sorted locked-100 ids (F0-r2 line 2, as ``trillium/janus1f/lib/janus1f/pins.py``).
SPLIT_RELPATH = Path("configs") / "janus1" / "split-2026-11.json"
LOCKED100_SHA256 = "bbd9c687818956e2d5664b06fd8c8bd02ddb031e9b9d08036d59cc0e1a4d5895"


def ids_sha256(ids) -> str:
    """The split pins' form: sha256 of the sorted ids joined by newlines (F0-r2)."""
    return sha256("\n".join(sorted(ids)).encode()).hexdigest()


def predict_only_list(conf: Dict[str, Any], repo: Path) -> Optional[Dict[str, Any]]:
    """The pinned list ``[ledger] predict_only`` names, checked against its pins, or None when
    the TOML names none (Janus 0). Today only ``locked100``: the D45 split's locked 100
    (``janus1f.split.load()``'s), the file pinned by its sha256 and the ids by theirs."""
    which = (conf.get("ledger") or {}).get("predict_only")
    if which is None:
        return None
    if which not in spec.PREDICT_ONLY_LISTS:  # load_toml refuses it first; kept for direct calls
        raise PackageError(f"[ledger] predict_only = {which!r} is not one of "
                           f"{', '.join(spec.PREDICT_ONLY_LISTS)}")
    from segtrain.nnunet_ext.janus1f_rules import SPLIT_SHA256

    path = Path(repo) / SPLIT_RELPATH
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise PackageError(f"[ledger] predict_only = {which!r}: cannot read {path} ({e})") from None
    if sha256(raw).hexdigest() != SPLIT_SHA256:
        raise PackageError(f"{path} is not the pinned D45 split (sha256 {SPLIT_SHA256[:8]}...)")
    try:
        ids = sorted(json.loads(raw.decode("utf-8"))[which])
    except (ValueError, KeyError, TypeError) as e:
        raise PackageError(f"{path}: no list {which!r} ({e})") from None
    digest = ids_sha256(ids)
    if len(ids) != 100 or len(set(ids)) != 100 or digest != LOCKED100_SHA256:
        raise PackageError(f"{path}: {which} is not the pinned 100 (ids sha256 "
                           f"{LOCKED100_SHA256[:8]}...)")
    return {"list": which, "count": len(ids), "ids_sha256": digest, "split": str(SPLIT_RELPATH),
            "split_sha256": SPLIT_SHA256, "ids": ids}


def check_ledger_is_this_models(conf: Dict[str, Any], ledger: Path, names, sources,
                                predict_only: Optional[Dict[str, Any]] = None) -> None:
    """The training ledger belongs to the model being packaged: its folder is ``[model]
    dataset`` and it names exactly ``numTraining`` cases (the trainer folder's dataset.json).
    So a guard pass on some other model's ledger cannot let a sealed case through.

    With ``predict_only`` (:func:`predict_only_list`, #480) the dataset also holds that list for
    prediction only: the ledger names none of it, and ``numTraining`` is the ledger's count plus
    the list's."""
    dataset = conf["model"]["dataset"]
    if ledger.parent.name != dataset:
        raise PackageError(f"training ledger {ledger} is not in a {dataset} folder; it must be "
                           f"the splits_final.json of [model] dataset = {dataset!r}")
    ds_json = sources[f"{spec.trainer_dir(conf['model'])}/dataset.json"]
    try:
        n = json.loads(ds_json.read_text(encoding="utf-8")).get("numTraining")
    except (OSError, ValueError, AttributeError) as e:
        raise PackageError(f"{ds_json}: cannot read numTraining ({e})") from None
    if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
        raise PackageError(f"{ds_json}: no numTraining; the ledger cannot be checked against it")
    if predict_only is None:
        if len(names) != n:
            raise PackageError(f"training ledger {ledger} names {len(names)} cases, but {ds_json} "
                               f"says numTraining = {n}: it is not this model's ledger")
        return
    which, held = predict_only["list"], set(predict_only["ids"])
    hit = sorted(set(names) & held)
    if hit:
        raise PackageError(f"refusing to package: training ledger {ledger} names {len(hit)} "
                           f"{which} case(s), which are prediction only: {', '.join(hit[:5])}"
                           + (", ..." if len(hit) > 5 else ""))
    if len(names) + len(held) != n:
        raise PackageError(f"training ledger {ledger} names {len(names)} cases and {which} holds "
                           f"{len(held)} ({len(names) + len(held)} in all), but {ds_json} says "
                           f"numTraining = {n}: it is not this model's ledger")


def check_labels_match(conf: Dict[str, Any], sources) -> None:
    """D68 part 2 (#461): the TOML's ``labels`` are exactly what nnU-Net trained, as the
    trainer folder's ``dataset.json`` says (``inference_bundle.label_mismatch``, the check the
    server runs at register and the module runs on its cache)."""
    ds_json = sources[f"{spec.trainer_dir(conf['model'])}/dataset.json"]
    try:
        dataset = json.loads(ds_json.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PackageError(f"{ds_json}: cannot read it ({e})") from None
    problems = spec.label_mismatch(conf["labels"], dataset)
    if problems:
        raise PackageError(f"refusing to package: the [labels] of models/{conf['name']}.toml "
                           f"differ from {ds_json}, which is what nnU-Net trained: "
                           + "; ".join(problems))


def network_shapes(trainer_class, plans: Dict[str, Any], dataset: Dict[str, Any],
                   configuration: str) -> Dict[str, Any]:
    """The network ``trainer_class.build_network_architecture`` builds for these plans, as
    nnU-Net 2.8.1's predictor builds it (``initialize_from_trained_model_folder``: no deep
    supervision; the old signature too): its class and ``state_dict`` keys and shapes."""
    import inspect

    from nnunetv2.utilities.label_handling.label_handling import determine_num_input_channels
    from nnunetv2.utilities.plans_handling.plans_handler import PlansManager

    pm = PlansManager(plans)
    cm = pm.get_configuration(configuration)
    n_in = determine_num_input_channels(pm, cm, dataset)
    n_out = pm.get_label_manager(dataset).num_segmentation_heads
    build = trainer_class.build_network_architecture
    if "plans_manager" in inspect.signature(build).parameters:
        net = build(pm, cm, n_in, n_out, enable_deep_supervision=False)
    else:
        net = build(cm.network_arch_class_name, cm.network_arch_init_kwargs,
                    cm.network_arch_init_kwargs_req_import, n_in, n_out,
                    enable_deep_supervision=False)
    cls = type(net)
    return {"class": f"{cls.__module__}.{cls.__qualname__}",
            "state_dict": {k: list(v.shape) for k, v in net.state_dict().items()}}


#: Where this checkout's trainers live (``segtrain.plans.ext_trainer_dir``): the folder
#: ``nnUNet_extTrainer`` names by default, as segtrain sets it for training (Janus 1-L, 1-F).
#: Janus 0's ``nnUNetTrainerICX4`` sits in the icx4 venv's nnunetv2 (./icx4 copied it there).
EXT_TRAINER_RELPATH = Path("src") / "segtrain" / "nnunet_ext"


def _find_trainer(name: str):
    """nnU-Net's own trainer lookup: its package, then ``$nnUNet_extTrainer`` (os.pathsep
    separated; default this checkout's :data:`EXT_TRAINER_RELPATH`), as training found it."""
    from nnunetv2.utilities.find_objects import recursive_find_trainer_class_by_name

    unset = "nnUNet_extTrainer" not in os.environ
    if unset:
        os.environ["nnUNet_extTrainer"] = str(spec.repo_root() / EXT_TRAINER_RELPATH)
    try:
        return recursive_find_trainer_class_by_name(name)
    except (RuntimeError, AssertionError) as e:
        raise PackageError(f"[model] network_trainer: cannot find trainer {name!r} ({e}). Set "
                           "nnUNet_extTrainer to the folder(s) that hold it (as for training)"
                           ) from None
    finally:
        if unset:
            os.environ.pop("nnUNet_extTrainer", None)


def check_network_trainer(conf: Dict[str, Any], sources, log=print,
                          find_trainer=None) -> Optional[Dict[str, Any]]:
    """#494: ``[model] network_trainer`` goes in model.json only once checked here. The module
    has stock nnunetv2 only, so for a model trained with a custom trainer it builds the network
    with the stock class instead; that is right only when both classes build the same network
    for this model's plans: same class, same ``state_dict`` keys and shapes. Refuses otherwise,
    and when torch or nnU-Net is missing (package then runs in the training venv on Trillium).
    Returns what was checked (for the package log), or None when the TOML names none."""
    m = conf["model"]
    stock = m.get("network_trainer")
    if stock is None:
        return None
    td = spec.trainer_dir(m)
    try:
        plans = json.loads(sources[f"{td}/plans.json"].read_text(encoding="utf-8"))
        dataset = json.loads(sources[f"{td}/dataset.json"].read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PackageError(f"[model] network_trainer: cannot read the plans ({e})") from None
    try:
        import nnunetv2  # noqa: F401
        import torch  # noqa: F401
    except ImportError as e:
        raise PackageError("[model] network_trainer: checking it needs torch and nnU-Net "
                           f"({e}); run package in the training venv (on Trillium)") from None
    find = find_trainer or _find_trainer
    custom_cls, stock_cls = find(m["trainer"]), find(stock)
    from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer

    if stock_cls is not nnUNetTrainer:
        raise PackageError(f"[model] network_trainer: {stock!r} did not resolve to nnU-Net's "
                           "own nnUNetTrainer (an nnUNet_extTrainer folder shadows it?)")
    try:
        custom = network_shapes(custom_cls, plans, dataset, m["configuration"])
        ref = network_shapes(stock_cls, plans, dataset, m["configuration"])
    except Exception as e:  # noqa: BLE001 (any failure to build is a refusal)
        raise PackageError(f"[model] network_trainer: building the networks failed "
                           f"({type(e).__name__}: {e})") from None
    problems = []
    if custom["class"] != ref["class"]:
        problems.append(f"network class {custom['class']} vs {ref['class']}")
    a, b = custom["state_dict"], ref["state_dict"]
    if list(a) != list(b):
        only_a, only_b = sorted(set(a) - set(b)), sorted(set(b) - set(a))
        problems.append(f"state_dict keys differ (only {m['trainer']}: {only_a[:3]}; only "
                        f"{stock}: {only_b[:3]}{'' if only_a or only_b else '; order'})")
    else:
        shapes = [k for k in a if a[k] != b[k]]
        if shapes:
            problems.append("shapes differ: " + "; ".join(f"{k} {a[k]} vs {b[k]}"
                                                          for k in shapes[:3]))
    if problems:
        raise PackageError(f"refusing to package: [model] network_trainer = {stock!r}, but "
                           f"{m['trainer']} builds a different network for "
                           f"{m['configuration']}: " + "; ".join(problems))
    digest = sha256(json.dumps(a).encode()).hexdigest()
    log(f"network_trainer: {m['trainer']} and {stock} build the same network for "
        f"{m['configuration']} ({ref['class']}, {len(a)} tensors, sha256 {digest[:12]})")
    return {"trainer": m["trainer"], "network_trainer": stock,
            "configuration": m["configuration"], "network_class": ref["class"],
            "tensors": len(a), "state_dict_sha256": digest}


def _write_member(zf: zipfile.ZipFile, arcname: str, src: Path) -> str:
    h = sha256()
    comp = zipfile.ZIP_STORED if arcname.endswith(STORED_SUFFIXES) else zipfile.ZIP_DEFLATED
    info = zipfile.ZipInfo(arcname, date_time=(2020, 1, 1, 0, 0, 0))
    info.compress_type = comp
    info.external_attr = 0o644 << 16
    with open(src, "rb") as f, zf.open(info, "w", force_zip64=True) as w:
        for block in iter(lambda: f.read(BUF), b""):
            h.update(block)
            w.write(block)
    return h.hexdigest()


def _write_bytes(zf: zipfile.ZipFile, arcname: str, data: bytes) -> str:
    info = zipfile.ZipInfo(arcname, date_time=(2020, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)
    return sha256(data).hexdigest()


def verify_bundle(path) -> Dict[str, Any]:
    """Re-read a bundle: model.json valid, every member listed and matching its sha256, nothing
    else in the zip. Returns the manifest. Raises :class:`SpecError`."""
    path = Path(path)
    try:
        zf = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        raise SpecError(f"{path}: not a zip ({e})") from None
    with zf:
        names = zf.namelist()
        if len(names) != len(set(names)):
            raise SpecError(f"{path}: a zip entry repeats")
        if spec.MANIFEST_NAME not in names:
            raise SpecError(f"{path}: no {spec.MANIFEST_NAME} at the zip root")
        try:
            man = json.loads(zf.read(spec.MANIFEST_NAME).decode("utf-8"))
        except ValueError as e:
            raise SpecError(f"{path}: {spec.MANIFEST_NAME}: {e}") from None
        spec.validate_manifest(man)
        if path.name not in (spec.bundle_name(man["name"], man["version"]),
                             spec.bundle_name(man["name"], man["version"]) + ".partial"):
            raise SpecError(f"{path.name} is not {spec.bundle_name(man['name'], man['version'])}")
        bad = spec.zip_name_problems(names)
        if bad:
            raise SpecError(f"{path}: zip entries refused (D66 decision 3): " + "; ".join(bad))
        listed = set(man["files"])
        present = set(names) - {spec.MANIFEST_NAME}
        if present != listed:
            raise SpecError(f"{path}: zip entries and model.json files differ: unlisted "
                            f"{sorted(present - listed)}, missing {sorted(listed - present)}")
        for name in sorted(listed):
            h = sha256()
            with zf.open(name) as r:
                for block in iter(lambda r=r: r.read(BUF), b""):
                    h.update(block)
            if h.hexdigest() != man["files"][name]:
                raise SpecError(f"{path}: {name} does not match its sha256 in model.json")
        errors = spec.shared_check(zf)
        if errors:
            raise SpecError(f"{path}: the server's validator (inference_bundle) refuses it: "
                            + "; ".join(errors))
    return man


def package(name: str, results: Optional[Path] = None, out: Optional[Path] = None,
            splits: Optional[Path] = None, repo: Optional[Path] = None,
            released_at: Optional[str] = None, check_tags: bool = True,
            toml: Optional[Path] = None, log=print) -> Dict[str, Any]:
    """Package model ``name``; returns ``{"bundle", "sha256", "size_bytes", "manifest"}``.

    ``repo`` is the checkout whose ``models/`` and pinned lists are read (default: this one);
    ``toml`` overrides ``models/<name>.toml`` (tests)."""
    repo = spec.repo_root(repo)
    conf = spec.load_toml(toml or spec.find_toml(repo, name))
    if conf["name"] != name:
        raise PackageError(f"{toml} is model {conf['name']!r}, not {name!r}")
    version = conf["version"]
    if not conf["license"].strip():
        raise PackageError(f"models/{name}.toml has no license; set it (the lead's call) first")
    released_at = released_at or now_utc()
    if not spec.ISO_RE.fullmatch(released_at):
        raise PackageError(f"released_at {released_at!r} is not YYYY-MM-DDTHH:MM:SSZ")
    card = model_card(conf, released_at)

    out = Path(out or os.environ.get("MODEL_RELEASE_OUT") or "model-release-out")
    bundle = out / spec.bundle_name(name, version)
    if bundle.exists():
        raise PackageError(f"{bundle} already exists: version {version} was packaged already. "
                           f"Bump the version in models/{name}.toml for a new release")
    tag = spec.tag_name(name, version)
    if check_tags and git_tag_exists(repo, tag, log=log):
        raise PackageError(f"{tag} already exists: {name} {version} is released. Bump the "
                           f"version in models/{name}.toml")

    if results is None:
        env = os.environ.get("nnUNet_results")
        if not env:
            raise PackageError("give --results or set $nnUNet_results")
        results = Path(env)
    sources = source_files(conf, Path(results))

    ledger = Path(splits) if splits else release_guard.ledger_path(conf["ledger"]["splits"])
    names = release_guard.read_ledger(ledger)
    exception = release_guard.ja6_exception(conf, root=repo)
    checked = release_guard.refuse_trained_on_sealed(names, root=repo, ja6_exception=exception,
                                                     model=name)
    held = predict_only_list(conf, repo)
    check_ledger_is_this_models(conf, ledger, names, sources, predict_only=held)
    check_labels_match(conf, sources)
    network = check_network_trainer(conf, sources, log=log)
    if exception:
        log(f"release guard: JA6 exception {exception} (D71) let through "
            f"{checked['ja6_exception']['count']} JA6 case(s); listed in the package log")
        log(f"release guard: {checked['identifiers']} training identifiers in {ledger}, none "
            "refused besides those")
    else:
        log(f"release guard: {checked['identifiers']} training identifiers in {ledger}, none "
            "refused")
    if held:
        log(f"ledger: {len(names)} training cases + {held['count']} {held['list']} cases held "
            f"for prediction only (ids sha256 {held['ids_sha256']}) = numTraining")
    scan_checkpoints(sources, log=log)

    out.mkdir(parents=True, exist_ok=True)
    partial = bundle.with_name(bundle.name + ".partial")
    try:
        files: Dict[str, str] = {}
        with zipfile.ZipFile(partial, "w", allowZip64=True) as zf:
            files[spec.MODEL_CARD_NAME] = _write_bytes(zf, spec.MODEL_CARD_NAME,
                                                       card.encode("utf-8"))
            for arc in sorted(sources):
                log(f"adding {arc} ({sources[arc].stat().st_size} bytes)")
                files[arc] = _write_member(zf, arc, sources[arc])
            manifest = spec.manifest_from_toml(conf, files, released_at)
            text = spec.dumps_manifest(manifest)
            _write_bytes(zf, spec.MANIFEST_NAME, text.encode("utf-8"))
        verify_bundle(partial)
        digest = spec.sha256_file(partial)
        os.replace(partial, bundle)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    size = bundle.stat().st_size
    (out / (bundle.name + ".sha256")).write_text(f"{digest}  {bundle.name}\n", encoding="utf-8")
    (out / spec.manifest_copy_name(name, version)).write_text(text, encoding="utf-8")
    record = {"bundle": bundle.name, "sha256": digest, "size_bytes": size, "tag": tag,
              "ledger": str(ledger), "results": str(results),
              "sources": {k: str(v) for k, v in sources.items()}, "guard": checked,
              "ja6_exception": checked["ja6_exception"],
              "predict_only": ({k: v for k, v in held.items() if k != "ids"} if held
                               else None),
              "network_trainer": network, "packaged_at": now_utc()}
    (out / f"{name}-{version}.package.json").write_text(json.dumps(record, indent=2) + "\n",
                                                        encoding="utf-8")
    log(f"wrote {bundle} ({size} bytes, sha256 {digest})")
    return {"bundle": bundle, "sha256": digest, "size_bytes": size, "manifest": manifest}


def add_parser(subparsers):
    p = subparsers.add_parser("package", help="write the bundle zip for models/<name>.toml")
    p.add_argument("name", help="the model, as models/<name>.toml names it")
    p.add_argument("--results", type=Path,
                   help="the nnunet_results folder (default $nnUNet_results)")
    p.add_argument("--splits", type=Path,
                   help="the training ledger, splits_final.json (default: [ledger] splits)")
    p.add_argument("--out", type=Path, help="where to write (default $MODEL_RELEASE_OUT, else "
                                            "./model-release-out)")
    p.add_argument("--repo", type=Path, help=argparse_suppress())
    p.add_argument("--released-at", help=argparse_suppress())
    p.set_defaults(func=run_cli)
    return p


def argparse_suppress():
    import argparse

    return argparse.SUPPRESS


def run_cli(args) -> int:
    import sys

    try:
        package(args.name, results=args.results, out=args.out, splits=args.splits,
                repo=args.repo, released_at=args.released_at)
    except SpecError as e:
        print(f"model-release package: {e}", file=sys.stderr)
        return 2
    return 0


__all__ = ["package", "verify_bundle", "PackageError", "add_parser", "run_cli"]
