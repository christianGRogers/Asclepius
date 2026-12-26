"""``model-release tag <name> <version>``: the git tag and the GitHub release of a registered model.

The #444 (D66) contract: a model release is the tag ``model-<name>-v<version>`` and a GitHub
release that holds **only** ``model.json`` and the bundle's sha256. The weights stay on janus,
where ``model-release upload`` put them; nothing here reads, writes or attaches a weight file.

``model.json`` is rebuilt from janus's own record (``GET inference/models``), not from a local
file, so the release describes exactly what janus serves. The record is the manifest's keys (its
own ``released_at`` included) plus ``status``, ``size_bytes``, ``sha256``, ``file_id``,
``registered_at`` and ``notes`` (#445); those are dropped again.

A dry run by default: it writes the two assets, prints the notes and the commands it would run.
``--execute`` runs them, and only inside the *Model release* workflow (``GITHUB_ACTIONS=true``),
which runs on the lead's word (#444). Standard library only, Python 3.9.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from . import spec
from .upload import NoRedirect, UploadError, check_api_url

#: What janus adds to a manifest in its ``inference/models`` record. None of it is in model.json.
RECORD_KEYS = ("status", "size_bytes", "sha256", "file_id", "registered_at", "notes")
DEFAULT_API = "https://janus.bradensbay.com/api/v1"
KEY_ENV = "MODEL_RELEASE_GIRDER_KEY"
API_ENV = "MODEL_RELEASE_GIRDER_API"
NOTES_NAME = "release-notes.md"
#: No redirect is followed: urllib would carry the Girder-Token header along to its target.
_OPENER = urllib.request.build_opener(NoRedirect())
# The project writes no em or en dash; a description from janus that has one is written with '-'.
_DASHES = {0x2014: "-", 0x2013: "-"}


class TagError(RuntimeError):
    """The release cannot be tagged as asked."""


def _need(cond: bool, msg: str):
    if not cond:
        raise TagError(msg)


# ---- the assets --------------------------------------------------------------------------------

def manifest_from_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """model.json from a registered record: janus's own keys dropped, the manifest's kept."""
    _need(isinstance(record, dict), "the record is not a JSON object")
    man = {k: v for k, v in record.items() if k not in RECORD_KEYS}
    # The contract's order; a key janus sent that the contract does not have is kept at the end,
    # so validate_manifest names it instead of it vanishing.
    ordered = {k: man[k] for k in spec.MANIFEST_KEYS if k in man}
    ordered.update((k, v) for k, v in man.items() if k not in ordered)
    return spec.validate_manifest(ordered, where="model.json (from janus's record)")


def sha_line(record: Dict[str, Any]) -> str:
    sha = record.get("sha256")
    _need(isinstance(sha, str) and spec.SHA256_RE.fullmatch(sha) is not None,
          "the record's sha256 is not 64 lowercase hex digits")
    return f"{sha}  {spec.bundle_name(record['name'], record['version'])}\n"


def release_assets(record: Dict[str, Any], outdir: Path) -> Tuple[Path, Path]:
    """Write ``model.json`` and ``<name>-<version>.zip.sha256`` into ``outdir``. Nothing else."""
    man = manifest_from_record(record)
    line = sha_line(record)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    model_json = outdir / spec.MANIFEST_NAME
    sha_file = outdir / (spec.bundle_name(man["name"], man["version"]) + ".sha256")
    model_json.write_text(spec.dumps_manifest(man), encoding="utf-8")
    sha_file.write_text(line, encoding="utf-8")
    return model_json, sha_file


def find_registered(records: Sequence[Any], name: str, version: str,
                    allow_deprecated: bool = False) -> Dict[str, Any]:
    """The record of ``name`` ``version``; refuses one janus does not list as current."""
    _need(isinstance(records, list), "inference/models did not return a list")
    hits = [r for r in records
            if isinstance(r, dict) and r.get("name") == name and r.get("version") == version]
    if not hits:
        listed = sorted(r.get("version", "?") for r in records
                        if isinstance(r, dict) and r.get("name") == name)
        raise TagError(f"{name} {version} is not registered on janus"
                       + (f" (registered: {', '.join(listed)})" if listed else "")
                       + "; run `model-release upload` first (the lead's)")
    _need(len(hits) == 1, f"janus lists {name} {version} {len(hits)} times")
    rec = hits[0]
    status = rec.get("status")
    if status == "deprecated":
        _need(allow_deprecated,
              f"{name} {version} is deprecated on janus; tagging it would announce a model the "
              "module no longer offers. Pass --allow-deprecated if that is intended")
    elif status != "current":
        raise TagError(f"{name} {version} has status {status!r} on janus, not 'current'")
    return rec


# ---- janus -------------------------------------------------------------------------------------

def _json(req: urllib.request.Request, what: str, timeout: float = 60) -> Any:
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = e.read(4096).decode("utf-8", "replace")
        except OSError:
            body = ""
        hint = ""
        if "not_an_inference_user" in body:
            hint = ": not_an_inference_user; the key's user must be in inference-users"
        elif "not_an_inference_admin" in body:
            hint = ": not_an_inference_admin"
        elif e.code in (401, 403):
            hint = ("; the key must be a valid API key of an inference-users member"
                    if "api_key" in what else "; the key's user must be in inference-users")
        raise TagError(f"{what}: HTTP {e.code}{hint}") from None
    except (urllib.error.URLError, OSError) as e:
        raise TagError(f"{what}: {getattr(e, 'reason', e)}") from None
    except ValueError:
        raise TagError(f"{what}: the answer is not JSON") from None


def fetch_records(api_url: str, api_key: str) -> List[Dict[str, Any]]:
    """``GET inference/models`` as the key's user. The key goes in a POST body, never printed."""
    _need(bool(api_key), "no API key")
    try:  # https only (http to localhost for tests): the key must not travel in clear
        api = check_api_url(api_url)
    except UploadError as e:
        raise TagError(str(e)) from None
    body = urllib.parse.urlencode({"key": api_key}).encode("ascii")
    req = urllib.request.Request(f"{api}/api_key/token", data=body, method="POST",
                                 headers={"Accept": "application/json"})
    tok = _json(req, "POST api_key/token")
    try:
        token = tok["authToken"]["token"]
    except (KeyError, TypeError):
        raise TagError("POST api_key/token: no token in the answer") from None
    req = urllib.request.Request(f"{api}/inference/models", method="GET",
                                 headers={"Girder-Token": token, "Accept": "application/json"})
    records = _json(req, "GET inference/models")
    _need(isinstance(records, list), "GET inference/models: not a list")
    return records


# ---- the notes ---------------------------------------------------------------------------------

def _size(n: Any) -> str:
    if not isinstance(n, int) or isinstance(n, bool):
        return "unknown"
    return f"{n:,} bytes ({n / 1e6:.1f} MB)"


def release_notes(record: Dict[str, Any]) -> str:
    """Short markdown for the GitHub release."""
    name, version = record["name"], record["version"]
    labels = record.get("labels") or {}
    label_txt = ", ".join(f"{k} {labels[k]}" for k in sorted(labels, key=lambda k: int(k)))
    lines = [
        f"# {record.get('title', name)}",
        "",
        f"**{name}** version **{version}**",
        "",
        str(record.get("description", "")),
        "",
        f"- Labels: {label_txt}",
        f"- Decode: `{spec.decode_text(record.get('decode'), record.get('decode_params'))}`",
        f"- Minimum Inference Engine module version: {record.get('min_module_version')}",
        f"- Minimum GPU memory: {record.get('min_vram_gb')} GB",
        f"- License: {record.get('license')}",
        f"- Bundle: `{spec.bundle_name(name, version)}`, {_size(record.get('size_bytes'))}",
        f"- Bundle sha256: `{record.get('sha256')}`",
        "",
        "This release holds only `model.json` and the bundle's sha256, as janus registered them. "
        "The weights are on janus, never on GitHub.",
        "",
    ]
    return "\n".join(lines).translate(_DASHES)


# ---- the command -------------------------------------------------------------------------------

def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def _commands(tag: str, title: str, assets: Sequence[Path], notes: Path) -> List[List[str]]:
    return [
        ["git", "tag", "-a", tag, "-m", title, "HEAD"],
        ["git", "push", "origin", f"refs/tags/{tag}"],
        ["gh", "release", "create", tag, *[str(a) for a in assets], "--verify-tag",
         "--title", title, "--notes-file", str(notes)],
    ]


def _read_key(args) -> str:
    if args.api_key_file:
        try:
            key = Path(args.api_key_file).read_text(encoding="utf-8").strip()
        except OSError as e:
            raise TagError(f"--api-key-file: {e.strerror}") from None
    else:
        key = os.environ.get(KEY_ENV, "").strip()
    _need(bool(key), f"no API key: pass --api-key-file, or set {KEY_ENV} (the key of an "
                     "inference-users member)")
    return key


def run_cli(args) -> int:
    try:
        return _run(args)
    except (TagError, spec.SpecError) as e:
        print(f"model-release tag: {e}", file=sys.stderr)
        return 1


def _run(args) -> int:
    name, version = args.name, args.version
    _need(spec.NAME_RE.fullmatch(name) is not None, f"{name!r} is not a model name")
    _need(spec.SEMVER_RE.fullmatch(version) is not None, f"{version!r} is not a semver version")
    tag = spec.tag_name(name, version)
    if args.execute:
        if os.environ.get("GITHUB_ACTIONS") != "true":
            print("model-release tag: REFUSE: --execute runs only inside the Model release "
                  "workflow (GITHUB_ACTIONS=true), on the lead's word. Without it this is a "
                  "dry run.", file=sys.stderr)
            return 2
        _need(not args.records_json, "--execute reads janus's records, never --records-json")

    r = _git("tag", "-l", tag)
    _need(r.returncode == 0, f"git tag -l failed: {r.stderr.strip()}")
    _need(r.stdout.strip() == "", f"the tag {tag} already exists: {name} {version} is released")

    if args.records_json:
        try:
            records = json.loads(Path(args.records_json).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise TagError(f"--records-json: {e}") from None
    else:
        api = args.api_url or os.environ.get(API_ENV) or DEFAULT_API
        records = fetch_records(api, _read_key(args))
    rec = find_registered(records, name, version, allow_deprecated=args.allow_deprecated)

    out = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="model-release-tag-"))
    model_json, sha_file = release_assets(rec, out)
    notes_text = release_notes(rec)
    notes = out / NOTES_NAME
    notes.write_text(notes_text, encoding="utf-8")
    title = f"{rec.get('title', name)} ({name} v{version})".translate(_DASHES)
    cmds = _commands(tag, title, [model_json, sha_file], notes)

    print(f"Assets in {out}: {model_json.name}, {sha_file.name} (no weights).")
    print("--- release notes")
    print(notes_text)
    if not args.execute:
        print("--- DRY RUN: nothing tagged. The Model release workflow would run:")
        for c in cmds:
            print("  " + shlex.join(c))
        return 0
    for c in cmds:
        print("+ " + shlex.join(c), flush=True)
        if subprocess.run(c).returncode != 0:
            raise TagError(f"failed: {shlex.join(c)}")
    print(f"Released {tag}.")
    return 0


def add_parser(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "tag", help="tag a registered model and write its GitHub release (dry run by default)",
        description="Write model.json and the bundle's sha256 from janus's record, and print the "
                    "git tag and gh release commands. --execute runs them, inside the Model "
                    "release workflow only.")
    p.add_argument("name")
    p.add_argument("version")
    p.add_argument("--records-json", metavar="FILE",
                   help="read the inference/models records from FILE instead of janus (dry run)")
    p.add_argument("--api-url", help=f"janus API root (default ${API_ENV} or {DEFAULT_API})")
    p.add_argument("--api-key-file", metavar="FILE",
                   help=f"file holding an inference-users member's API key (default ${KEY_ENV})")
    p.add_argument("--out", metavar="DIR", help="where to write the assets (default a temp dir)")
    p.add_argument("--allow-deprecated", action="store_true",
                   help="tag a release janus lists as deprecated")
    p.add_argument("--execute", action="store_true",
                   help="create the tag and the release (the workflow only: needs GITHUB_ACTIONS)")
    p.set_defaults(func=run_cli)
    return p
