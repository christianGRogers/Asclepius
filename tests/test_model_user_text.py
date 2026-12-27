"""D75 (#486): the text a model user sees never names ImageCAS or ImageCAS-X.

Every user-facing field of every ``models/*.toml`` (title, description, license, ``[card]``,
``[labels]``) is checked, and so are the model card and the release notes rendered from it.
TOML comments, internal fields (``[model]``, ``[ledger]``) and code may keep the internal names.
"""

from pathlib import Path

import pytest
import tomllib

from modelrelease import package as pk
from modelrelease import spec, tag

REPO = Path(__file__).resolve().parents[1]
TOMLS = sorted((REPO / "models").glob("*.toml"))
FORBIDDEN = "imagecas"


def _user_strings(conf):
    """``(where, text)`` for each user-facing string of a model TOML."""
    for key in ("title", "description", "license"):
        yield key, conf.get(key, "")
    for table in ("card", "labels"):
        for k, v in (conf.get(table) or {}).items():
            yield f"[{table}] {k}", v


def test_there_are_models():
    assert {p.name for p in TOMLS} >= {"janus0.toml", "janus1l.toml"}


@pytest.mark.parametrize("path", TOMLS, ids=lambda p: p.name)
def test_no_user_facing_field_names_imagecas(path):
    conf = tomllib.loads(path.read_text(encoding="utf-8"))
    bad = [where for where, text in _user_strings(conf) if FORBIDDEN in str(text).lower()]
    assert bad == [], f"{path.name}: {bad} name ImageCAS (D75)"


def test_the_check_catches_it():
    conf = {"title": "t", "description": "d", "license": "x",
            "card": {"training_data": "ImageCAS-X cases"}, "labels": {"1": "imageCAS"}}
    bad = [w for w, t in _user_strings(conf) if FORBIDDEN in t.lower()]
    assert bad == ["[card] training_data", "[labels] 1"]


@pytest.mark.parametrize("path", TOMLS, ids=lambda p: p.name)
def test_rendered_card_and_notes_do_not_name_imagecas(path):
    conf = spec.load_toml(path)
    card = pk.model_card(conf, "2026-12-27T00:00:00Z")
    assert FORBIDDEN not in card.lower()
    files = {p: "a" * 64 for p in spec.expected_files(conf["model"])}
    record = {**spec.manifest_from_toml(conf, files, "2026-12-27T00:00:00Z"),
              "size_bytes": 1, "sha256": "a" * 64}
    assert FORBIDDEN not in tag.release_notes(record).lower()
