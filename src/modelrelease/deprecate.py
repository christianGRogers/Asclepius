"""``model-release deprecate <name> <version>``: hide an old release in the Inference Engine (#495).

janus's ``PUT inference/models/<name>/<version>`` with ``{"status": "deprecated"}`` (admin only).
**It cannot be undone**: a deprecated release stays deprecated. The module then hides that version
unless "Show older models" is ticked.

As ``upload``, it reads a janus admin's API key from ``--api-key-file`` (or
``$MODEL_RELEASE_GIRDER_KEY``), never prints, logs or passes it on a command line, and talks https
only (http to localhost for tests). It refuses, before changing anything (exit 2):

* a name with no ``models/<name>.toml`` in this checkout, or one whose TOML names another model;
* a version janus has not registered;
* the newest version of the model that is not deprecated, so a model always keeps one shown.

A version already deprecated exits 0 with "already deprecated". It prints the status janus reports
before the change and the one it reads back after.

Standard library only, Python 3.9+.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import spec
from .upload import (
    DEFAULT_API_URL,
    ENV_KEY,
    EXIT_FAIL,
    EXIT_OK,
    EXIT_REFUSED,
    Girder,
    HTTPFailure,
    UploadError,
    check_api_url,
    read_api_key,
    refusal,
    require_admin,
)

DEPRECATED = "deprecated"
PROG = "model-release deprecate"


def _refuse(message: str) -> UploadError:
    return UploadError(message, EXIT_REFUSED)


def check_name(name: str, version: str, repo: Optional[Path] = None) -> None:
    """``name`` is a model of this checkout (``models/<name>.toml`` names it) and ``version`` is
    semver. Refuses (exit 2) otherwise."""
    if not spec.NAME_RE.fullmatch(name):
        raise _refuse(f"{name!r} is not a model name")
    if not spec.SEMVER_RE.fullmatch(version):
        raise _refuse(f"{version!r} is not a semver version (MAJOR.MINOR.PATCH[-pre])")
    try:
        conf = spec.load_toml(spec.find_toml(spec.repo_root(repo), name))
    except spec.SpecError as e:
        raise _refuse(f"{name} is not a model of this checkout: {e}") from None
    if conf.get("name") != name:  # load_toml already holds the file's stem to its name
        raise _refuse(f"models/{name}.toml names {conf.get('name')!r}, not {name!r}")


def releases(g: Girder, name: str) -> List[Dict[str, Any]]:
    """Every record janus lists for ``name`` (``GET inference/models``)."""
    data = g.call("GET", "inference/models")
    if isinstance(data, dict):  # tolerate {"models": [...]}, as upload does
        data = next((v for v in data.values() if isinstance(v, list)), [])
    if not isinstance(data, list):
        raise UploadError("GET inference/models: not a list")
    return [r for r in data if isinstance(r, dict) and r.get("name") == name]


def _one(records: List[Dict[str, Any]], name: str, version: str) -> Optional[Dict[str, Any]]:
    hits = [r for r in records if r.get("version") == version]
    if len(hits) > 1:
        raise UploadError(f"janus lists {name} {version} {len(hits)} times")
    return hits[0] if hits else None


def _newest_shown(records: List[Dict[str, Any]]) -> Optional[str]:
    """The newest version not deprecated, by semver. A version that is not semver is skipped."""
    shown = []
    for r in records:
        v = r.get("version")
        if r.get("status") == DEPRECATED or not isinstance(v, str):
            continue
        try:
            shown.append((spec.semver_key(v), v))
        except spec.SpecError:
            continue
    return max(shown)[1] if shown else None


def plan(records: List[Dict[str, Any]], name: str, version: str) -> Optional[Dict[str, Any]]:
    """The record to deprecate, or None if it is already deprecated. Refuses (exit 2) a version
    janus has not registered and the newest one still shown."""
    rec = _one(records, name, version)
    if rec is None:
        listed = sorted((str(r.get("version")) for r in records), key=str)
        raise _refuse(f"{name} {version} is not registered on janus"
                      + (f" (registered: {', '.join(listed)})" if listed else "")
                      + "; nothing was changed")
    if rec.get("status") == DEPRECATED:
        return None
    newest = _newest_shown(records)
    if newest == version:
        raise _refuse(f"{name} {version} is the newest version of {name} that is not deprecated; "
                      "deprecating it would leave the module showing no version of the model. "
                      "Release and register a newer version first; nothing was changed")
    return rec


def run(name: str, version: str, api_url: str, key: str, repo: Optional[Path] = None,
        out=None, err=None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    check_name(name, version, repo)
    api_url = check_api_url(api_url)
    g = Girder(api_url, key)
    g.login()
    require_admin(g)
    rec = plan(releases(g, name), name, version)
    if rec is None:
        print(f"{PROG}: {name} {version} is already deprecated; nothing to do", file=err)
        print(f"{name} {version}: status {DEPRECATED} (unchanged)", file=out)
        return EXIT_OK
    before = rec.get("status")
    print(f"{name} {version}: status before: {before}", file=out)
    try:
        g.json_call("PUT", f"inference/models/{name}/{version}", {"status": DEPRECATED})
    except HTTPFailure as e:
        r = refusal(e.body)
        if not (e.status == 409 and r["code"] == "release_immutable"):
            raise UploadError(f"deprecating refused (HTTP {e.status}): "
                              f"{r['code'] or 'no code'}: {r['message'] or e}") from None
        # Deprecated meanwhile by someone else: the read-back below says so.
    after_rec = _one(releases(g, name), name, version)
    after = after_rec.get("status") if after_rec else None
    print(f"{name} {version}: status after:  {after}", file=out)
    if after != DEPRECATED:
        raise UploadError(f"janus reports {name} {version} as {after!r} after the change, not "
                          f"{DEPRECATED!r}")
    print(json.dumps(after_rec, indent=2), file=out)
    return EXIT_OK


# ------------------------------------------------------------------------ CLI


def add_parser(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "deprecate", help="deprecate a registered model version on janus (cannot be undone)",
        description=__doc__.split("\n\n")[0])
    p.add_argument("name", help="the model name, as in models/<name>.toml")
    p.add_argument("version", help="the registered version to deprecate")
    p.add_argument("--api-url", default=DEFAULT_API_URL, help=f"default {DEFAULT_API_URL}")
    p.add_argument("--api-key-file", metavar="PATH",
                   help=f"a file holding a janus admin API key (or set ${ENV_KEY})")
    p.set_defaults(func=run_cli)
    return p


def run_cli(args) -> int:
    key = None
    try:
        key = read_api_key(args.api_key_file)
        return run(args.name, args.version, args.api_url, key)
    except UploadError as e:
        message = str(e)
        if key:
            message = message.replace(key, "<redacted>")
        print(f"{PROG}: {message}", file=sys.stderr)
        return e.exit_code
    except KeyboardInterrupt:
        print(f"{PROG}: interrupted; run the same command again to see the status",
              file=sys.stderr)
        return EXIT_FAIL
