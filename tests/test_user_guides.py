"""The user guides (docs/guides): images, links, PDFs, and plain words.

Stdlib only, no network. The PDFs themselves are built by tools/docs/build_guides.py
(CI's *User guides* job runs its --check build); this checks what a reader of the
Markdown on GitHub would trip over.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
GUIDES = REPO / "docs" / "guides"
SOURCES = {
    "annotator.md": "Asclepius-Annotator-Guide.pdf",
    "reviewer.md": "Asclepius-Reviewer-Guide.pdf",
    "inference-engine.md": "Asclepius-Inference-Engine-Guide.pdf",
}
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
LINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)\)")


def _text(name):
    return (GUIDES / name).read_text(encoding="utf-8")


def _prose(text):
    """The guide without code spans and fenced blocks."""
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return re.sub(r"`[^`]*`", "", text)


def _slug(heading):
    """GitHub's anchor for a heading."""
    s = heading.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def _anchors(text):
    return {_slug(h) for h in re.findall(r"^#{1,6} (.+)$", _prose(text), flags=re.M)}


@pytest.mark.parametrize("name", sorted(SOURCES))
def test_every_image_exists_and_is_local(name):
    images = IMAGE.findall(_text(name))
    assert images, f"{name} has no screenshots"
    for alt, src in images:
        assert "://" not in src, f"{name}: remote image {src}"
        assert alt.strip(), f"{name}: {src} has no alt text"
        assert (GUIDES / src).resolve().is_file(), f"{name}: missing image {src}"


@pytest.mark.parametrize("name", sorted(SOURCES))
def test_screenshots_are_numbered_in_reading_order(name):
    numbers = [int(m.group(1)) for _, src in IMAGE.findall(_text(name))
               for m in [re.search(r"/(\d+)-[^/]+\.png$", src)] if m]
    assert numbers == list(range(1, len(numbers) + 1)), numbers


@pytest.mark.parametrize("name", sorted(SOURCES))
def test_every_link_resolves(name):
    text = _text(name)
    for target in LINK.findall(text):
        if "://" in target or target.startswith("mailto:"):
            continue
        path, _, anchor = target.partition("#")
        doc = (GUIDES / path).resolve() if path else GUIDES / name
        assert doc.exists(), f"{name}: broken link {target}"
        if anchor and doc.suffix == ".md":
            assert anchor in _anchors(doc.read_text(encoding="utf-8")), \
                f"{name}: no heading for #{anchor} in {doc.name}"


@pytest.mark.parametrize("name", sorted(SOURCES))
def test_no_decision_or_issue_numbers(name):
    """Written for clinicians: no D-numbers (D1-D3 are diagonal branches, not
    decisions) and no issue numbers."""
    prose = _prose(_text(name))
    assert not re.findall(r"\bD(?:[4-9]|\d{2,})\b", prose)
    assert not re.findall(r"(?<![\w&])#\d+\b", prose)


@pytest.mark.parametrize("name", sorted(SOURCES))
def test_says_which_version_it_describes(name):
    head = "\n".join(_text(name).splitlines()[:6])
    assert re.search(r"This guide describes (the )?\*\*[^*]+ \d+\.\d+\.\d+\*\*", head)


@pytest.mark.parametrize("name,pdf", sorted(SOURCES.items()))
def test_the_pdf_is_committed(name, pdf):
    path = GUIDES / pdf
    assert path.is_file(), f"run tools/docs/build_guides.py ({pdf} is missing)"
    data = path.read_bytes()
    assert data.startswith(b"%PDF-") and len(data) > 50_000


def test_the_build_script_knows_every_guide():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "build_guides", REPO / "tools" / "docs" / "build_guides.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert {md: pdf for md, pdf, _ in module.GUIDES} == SOURCES


def test_the_guides_are_linked_from_the_readmes():
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    for name, pdf in SOURCES.items():
        assert f"docs/guides/{name}" in readme and f"docs/guides/{pdf}" in readme
    segqueue = (REPO / "slicer" / "SegQueue14" / "README.md").read_text(encoding="utf-8")
    assert "docs/guides/annotator.md" in segqueue and "docs/guides/reviewer.md" in segqueue
    inference = (REPO / "slicer" / "InferenceEngine" / "README.md").read_text(encoding="utf-8")
    assert "docs/guides/inference-engine.md" in inference
