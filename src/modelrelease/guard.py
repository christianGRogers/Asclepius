"""The release guard (#444 standing rule): never package a model trained on sealed or quality-0
labels, or on TotalSegmentator twins.

What a model trained on is read from its **training ledger**, the nnU-Net ``splits_final.json``
of its dataset (``[ledger] splits`` in ``models/<name>.toml``): every identifier in every fold's
``train`` and ``val``. A missing, empty or unreadable ledger is a refusal, never a pass.

Each identifier is checked against the repository's pinned lists, through the guards that already
hold them (no list is copied here):

* **A14 sealed 100**, ImageCAS-X test 80 and quality-0 20 (``trillium/icx4/sealed_test.json``,
  pinned in :mod:`janusm.guard`);
* **quality-0**: every quality-0 case the repository names (the sealed 20 and the 24 declared
  development cases among them). Quality-0 cases have no ImageCAS-X labels;
* **the coronary pool seal** (D27/D32/D33, :mod:`segtrain.pool_seal`), its A34 reserve and every
  Round 10 D35 draw;
* **the Janus-M seal and decision set** (JA6, :mod:`janusm.sealed_r1`);
* **TotalSegmentator**: a held-out pool patient's public copy, or any of its twins
  (``configs/janusm/ts-twins-r1.json``);
* PLOS-Peng2016 (never used) and the annotator benchmark (D43, never trained on);
* a name that maps to no case: an identity nobody can check is refused, as A14 does.

**The JA6 exception (D71).** A model's TOML may name ``[ledger] ja6_exception = "D67"`` (one of
:data:`JA6_EXCEPTION_DECISIONS`, the decisions that ruled Janus 0 and its fine-tunes releasable).
It is accepted only for ``janus0`` and for a model whose ``[ledger] fine_tuned_from`` is
``janus0`` (Janus 1-L, D69); any other model naming it is refused. It lets through the Janus-M
seal, extension and decision cases (JA6) and nothing else: a case also in the A14 sealed 100 or
quality-0 stays refused, as do D27, TotalSegmentator twins, PLOS and the benchmark. The cases it
let through are listed in the package log.

Not refused: the ImageCAS-X val 80 and the open test cases. They are evaluation splits, not sealed,
and a released model may have validated on them. Every refusal names the identifier and why.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from .spec import SpecError

#: Bumped when what the release guard refuses changes; written into the package log.
RELEASE_GUARD_VERSION = "2"
#: The models the JA6 exception may cover: Janus 0 itself, and models fine-tuned from it (D71).
JA6_EXCEPTION_MODEL = "janus0"
#: The decisions that ruled Janus 0 and its fine-tunes releasable (D67, D69) and set the
#: exception (D71). ``[ledger] ja6_exception`` must name one of them.
JA6_EXCEPTION_DECISIONS = ("D67", "D69", "D71")


class TrainedOnSealedError(SpecError):
    """The training ledger names a case a released model may not have trained on."""


def ledger_path(splits: str, env=None) -> Path:
    """``[ledger] splits``: absolute, or relative to ``$nnUNet_preprocessed``."""
    env = os.environ if env is None else env
    p = Path(os.path.expandvars(splits))
    if p.is_absolute():
        return p
    base = env.get("nnUNet_preprocessed")
    if not base:
        raise SpecError(f"[ledger] splits = {splits!r} is relative and $nnUNet_preprocessed is "
                        "not set; set it or give --splits")
    return Path(base) / p


def read_ledger(path) -> List[str]:
    """Every identifier in an nnU-Net ``splits_final.json`` (each fold's train and val)."""
    path = Path(path)
    if not path.is_file():
        raise TrainedOnSealedError(f"training ledger {path} not found; a model whose training "
                                   "cases cannot be checked is never packaged")
    try:
        folds = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise TrainedOnSealedError(f"training ledger {path}: {e}") from None
    if not isinstance(folds, list) or not folds or not all(
            isinstance(f, dict) and set(f) >= {"train", "val"} for f in folds):
        raise TrainedOnSealedError(f"training ledger {path}: not an nnU-Net splits_final.json "
                                   "(a list of {train, val})")
    names = []
    for f in folds:
        for key in ("train", "val"):
            if not isinstance(f[key], list) or not all(isinstance(n, str) for n in f[key]):
                raise TrainedOnSealedError(f"training ledger {path}: '{key}' is not a list of "
                                           "names")
            names.extend(f[key])
    if not names:
        raise TrainedOnSealedError(f"training ledger {path} names no case")
    return sorted(set(names))


class _JA6(str):
    """A refusal that is JA6 (and only JA6): what the D71 exception may let through."""


class ReleaseGuard:
    """The loaded lists. ``root`` is the repository checkout (default: this one)."""

    def __init__(self, root=None):
        from janusm import guard as jg

        self._jg = jg
        self.root = Path(root) if root else jg.default_root()
        self.g = jg.load_guard(self.root)
        a14 = json.loads(jg._read_pinned(self.root, jg.A14_RELPATH).decode("utf-8"))
        self.quality0 = frozenset(a14["sealed_quality0"]) | frozenset(
            a14["excluded_dev_cases_in_quality0"])
        if len(a14["sealed_quality0"]) != 20:
            raise SpecError(f"{jg.A14_RELPATH}: expected 20 sealed quality-0 cases")

    def reason(self, name: str, ja6_exception: bool = False) -> Optional[str]:
        """Why a model trained on ``name`` may not be released, or None. With
        ``ja6_exception`` (D71) a JA6 case is not refused; every other rule still holds."""
        why, ja6 = self._reason(name)
        return None if (ja6 and ja6_exception) else why

    def is_ja6(self, name: str) -> bool:
        """True when ``name``'s only refusal is JA6 (what the D71 exception lets through)."""
        return self._reason(name)[1]

    def _reason(self, name: str) -> Tuple[Optional[str], bool]:
        """``(why, is_ja6)``: is_ja6 is True only when JA6 is the refusal; the A14 and quality-0
        rules are checked first, so a case in both is refused as A14 or quality-0."""
        why = self._why(name)
        if isinstance(why, _JA6):
            return str(why), True
        return why, False

    def _why(self, name: str) -> Optional[str]:
        from segtrain.proxy import benchmark_name, canonical_case, pool_name

        jg, g = self._jg, self.g
        if benchmark_name(name):
            return f"{name}: annotator benchmark (D43); never trained on"
        case = canonical_case(name)
        if case is None and not pool_name(name):
            return f"{name}: maps to no case (cNNNN, imagecas_NNNN or <Source>__<case>)"
        if case is not None:
            if case in g.icx["a14_sealed"]:
                return f"{name}: ImageCAS-X {case} is in the A14 sealed 100"
            if case in self.quality0:
                return f"{name}: ImageCAS-X {case} is a quality-0 case (no ImageCAS-X labels)"
            for key in ("seal", "extension", "decision"):
                if case in g.janusm.get(key, ()):
                    return _JA6(f"{name}: ImageCAS-X {case} is in the Janus-M {key} set (JA6)")
            return None
        forms, ts, _ = g._identify(name)
        for f in forms:
            if f.split("__", 1)[0].startswith(jg.PLOS_PREFIX):
                return f"{name}: PLOS-Peng2016 (never used)"
            why = g.seal.reason(f)
            if why:
                return f"{name}: coronary pool seal ({why})"
            keys = jg._keys(f)
            if keys & g.reserve:
                return f"{name}: coronary seal reserve (A34), patient {jg._pk(f)}"
            if keys & g.d35:
                return f"{name}: a Round 10 D35 draw, patient {jg._pk(f)}"
        if ts and ts in g.ts_held_out:
            return f"{name}: TotalSegmentator {ts} is a held-out pool patient"
        if ts and ts in g.ts_twins:
            return (f"{name}: TotalSegmentator {ts} is a twin of held-out "
                    f"{', '.join(g.ts_twins[ts])}")
        return None

    def check(self, names: Iterable[str], ja6_exception: bool = False) -> Tuple[int, List[str]]:
        """``(count, reasons)`` for every name."""
        names = list(names)
        return len(names), [r for r in (self.reason(n, ja6_exception) for n in names) if r]

    def pins(self) -> dict:
        return dict(self.g.pins)


def ja6_exception(conf: dict, root=None) -> Optional[str]:
    """The D71 JA6 exception ``models/<name>.toml`` names, once accepted: its decision number,
    or None when the TOML names none. Raises :class:`TrainedOnSealedError` when the TOML names
    it and may not: a model that is not ``janus0`` and not fine-tuned from it, or a decision
    that is not one of :data:`JA6_EXCEPTION_DECISIONS`."""
    ledger = conf.get("ledger") or {}
    decision = ledger.get("ja6_exception")
    if decision is None:
        return None
    name = conf.get("name")
    parent = ledger.get("fine_tuned_from")
    if decision not in JA6_EXCEPTION_DECISIONS:
        raise TrainedOnSealedError(
            f"models/{name}.toml: [ledger] ja6_exception = {decision!r} is not a decision that "
            f"allows it ({', '.join(JA6_EXCEPTION_DECISIONS)}; D71)")
    if name == JA6_EXCEPTION_MODEL:
        return decision
    if parent != JA6_EXCEPTION_MODEL:
        raise TrainedOnSealedError(
            f"models/{name}.toml names a JA6 exception ({decision}), but D71 allows it only for "
            f"{JA6_EXCEPTION_MODEL} and models fine-tuned from it ([ledger] fine_tuned_from = "
            f"\"{JA6_EXCEPTION_MODEL}\")" + (f", not from {parent!r}" if parent else ""))
    from janusm import guard as jg

    base = Path(root) if root else jg.default_root()
    if not (base / "models" / f"{JA6_EXCEPTION_MODEL}.toml").is_file():
        raise TrainedOnSealedError(
            f"models/{name}.toml is fine-tuned from {JA6_EXCEPTION_MODEL}, but there is no "
            f"models/{JA6_EXCEPTION_MODEL}.toml in {base}")
    return decision


def refuse_trained_on_sealed(names: Iterable[str], root=None,
                             ja6_exception: Optional[str] = None,
                             model: Optional[str] = None) -> dict:
    """Raise :class:`TrainedOnSealedError` naming every refused identifier; else a summary for
    the package log (counts and the pinned lists' sha256s). ``ja6_exception`` is the decision
    :func:`ja6_exception` accepted for ``model``: the JA6 cases it let through are listed in the
    summary."""
    guard = ReleaseGuard(root)
    names = list(names)
    n, bad = guard.check(names, ja6_exception=bool(ja6_exception))
    if bad:
        shown = "\n  ".join(bad[:20]) + ("\n  ..." if len(bad) > 20 else "")
        raise TrainedOnSealedError(
            f"refusing to package: {len(bad)} of {n} training identifier(s) may not be in a "
            f"released model (release guard v{RELEASE_GUARD_VERSION}):\n  {shown}")
    out = {"release_guard_version": RELEASE_GUARD_VERSION, "identifiers": n,
           "janusm_guard_version": guard._jg.GUARD_VERSION, "pins": guard.pins(),
           "ja6_exception": None}
    if ja6_exception:
        let = sorted(x for x in names if guard.is_ja6(x))
        out["ja6_exception"] = {"decision": ja6_exception, "model": model,
                                "rule": "D71: JA6 cases only", "count": len(let),
                                "cases": let}
    return out
