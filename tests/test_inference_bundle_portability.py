"""``src/inference_bundle`` keeps the shared-code rules of ``src/segqueue``.

The Girder plugin (3.11), the model release pipeline and the Inference Engine
Slicer module (Slicer 5.8, Python 3.9, nothing pip-installable) all import it,
so it has the same two rules: standard library only, and Python 3.9 syntax.
``tests/test_segqueue_portability.py`` explains why both are checked statically;
this file applies the same checks, with the same helpers, to this package.
"""

import ast
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_segqueue_portability import PY39, REPO, _ids, _modules, _toplevel_imports  # noqa: E402

PACKAGE = REPO / "src" / "inference_bundle"
OWN = {"inference_bundle"} | {path.stem for path in PACKAGE.glob("*.py")}
MODULES = _modules(PACKAGE)


def test_the_package_is_there():
    assert (PACKAGE / "__init__.py").is_file() and (PACKAGE / "manifest.py").is_file()


@pytest.mark.parametrize("path", MODULES, ids=_ids(MODULES))
def test_imports_only_the_standard_library(path):
    if not hasattr(sys, "stdlib_module_names"):  # pragma: no cover - 3.9 runner
        pytest.skip("sys.stdlib_module_names needs Python 3.10+")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    outside = sorted((name, lineno) for name, lineno in _toplevel_imports(tree)
                     if name not in sys.stdlib_module_names and name not in OWN)
    assert not outside, "{} imports outside the standard library: {}".format(
        path.relative_to(REPO), ", ".join("{} (line {})".format(n, ln) for n, ln in outside))


@pytest.mark.parametrize("path", MODULES, ids=_ids(MODULES))
def test_parses_as_python_39(path):
    source = path.read_text(encoding="utf-8")
    try:
        ast.parse(source, filename=str(path), feature_version=PY39)
    except SyntaxError as exc:
        pytest.fail("{} is not valid Python 3.9 (line {}): {}".format(
            path.relative_to(REPO), exc.lineno, exc.msg))


@pytest.mark.parametrize("path", MODULES, ids=_ids(MODULES))
def test_no_match_statement(path):
    """``feature_version`` should catch this; checked by node too, in case it does not."""
    match = getattr(ast, "Match", None)
    if match is None:  # pragma: no cover - 3.9 runner
        pytest.skip("ast.Match needs Python 3.10+")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    lines = [node.lineno for node in ast.walk(tree) if isinstance(node, match)]
    assert not lines, "{} uses match at line(s) {}".format(path.relative_to(REPO), lines)


@pytest.mark.parametrize("path", MODULES, ids=_ids(MODULES))
def test_no_pep604_unions_in_annotations(path):
    """``X | None`` parses on 3.9 and raises TypeError when evaluated at import."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    futures = {alias.name for node in tree.body
               if isinstance(node, ast.ImportFrom) and node.module == "__future__"
               for alias in node.names}
    if "annotations" in futures:
        pytest.skip("annotations are strings here, so PEP 604 is inert")
    annotations = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.AnnAssign, ast.arg)) and node.annotation:
            annotations.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns:
            annotations.append(node.returns)
    offenders = sorted({ann.lineno for ann in annotations for sub in ast.walk(ann)
                        if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr)})
    assert not offenders, "{} uses X | Y annotations at line(s) {}".format(
        path.relative_to(REPO), offenders)
