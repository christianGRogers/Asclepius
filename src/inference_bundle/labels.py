"""A bundle's ``labels`` against its own nnU-Net ``dataset.json`` (D68 part 2, #461).

``model.json``'s ``labels`` come from ``models/<name>.toml``; ``dataset.json`` is what
nnU-Net trained. If the two ever disagree (two labels swapped, one left out), every
segment the module makes is wrongly named, or a structure silently disappears. So the
release pipeline (``model-release package``), the server (``check_bundle`` at register)
and the Slicer module (its cache check) all refuse a bundle where they differ, with this
one function.

The match: ``dataset.json``'s ``labels`` is ``{name: value}`` with ``background`` at 0.
Every non-zero value, as a string, maps to its name, and that must equal the manifest's
``labels`` exactly. nnU-Net's ``ignore`` label is never predicted, so it is left out.
Region-based labels (a list of values) are refused: the module has no decoder for them.
"""

#: The name nnU-Net gives its ignore label (``nnunetv2.utilities.label_handling``).
IGNORE_NAME = "ignore"


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def expected_labels(dataset_json):
    """``(labels, errors)``: ``{"1": "LM", ...}`` from a parsed ``dataset.json``.

    ``labels`` is None when ``dataset.json`` has no usable ``labels``."""
    if not isinstance(dataset_json, dict):
        return None, ["dataset.json is not a JSON object"]
    raw = dataset_json.get("labels")
    if not isinstance(raw, dict) or not raw:
        return None, ["dataset.json has no labels"]
    errors = []
    out = {}
    for name, value in raw.items():
        if name == IGNORE_NAME:
            continue
        if isinstance(value, (list, tuple)):
            errors.append(f"dataset.json label {name!r} is region-based ({value!r}); "
                          "the module has no decoder for region-based models")
            continue
        if not _is_int(value) or value < 0:
            errors.append(f"dataset.json label {name!r} has value {value!r}, which is not a "
                          "label number")
            continue
        if value == 0:
            continue
        key = str(value)
        if key in out:
            errors.append(f"dataset.json gives label value {value} two names, {out[key]!r} "
                          f"and {name!r}")
            continue
        out[key] = name
    return out, errors


def label_mismatch(manifest_labels, dataset_json):
    """Every way ``manifest_labels`` (``model.json``'s ``labels``, keys as strings or ints)
    differs from ``dataset_json`` (parsed); [] when they match."""
    expected, errors = expected_labels(dataset_json)
    if expected is None or errors:
        return errors
    if not isinstance(manifest_labels, dict):
        return ["model.json labels is not an object"]
    given = {str(k): v for k, v in manifest_labels.items()}
    for key in sorted(set(expected) | set(given), key=lambda k: (len(k), k)):
        if key not in given:
            errors.append(f"label {key} ({expected[key]!r}) is in dataset.json but not in "
                          "model.json labels")
        elif key not in expected:
            errors.append(f"label {key} ({given[key]!r}) is in model.json labels but not in "
                          "dataset.json")
        elif given[key] != expected[key]:
            errors.append(f"label {key} is {given[key]!r} in model.json but {expected[key]!r} "
                          "in dataset.json")
    return errors


__all__ = ["IGNORE_NAME", "expected_labels", "label_mismatch"]
