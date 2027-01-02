"""Build the user guides' PDFs from their Markdown (``docs/guides``).

    pip install -r tools/docs/requirements.txt
    python tools/docs/build_guides.py            # writes the three PDFs
    python tools/docs/build_guides.py --check    # builds into a temporary folder, and fails
                                                 # if a committed PDF's text is out of date

Each guide (``docs/guides/<name>.md``) is converted to HTML with Python-Markdown and
printed to ``docs/guides/Asclepius-<...>-Guide.pdf`` with WeasyPrint: pure Python
packages, plus Pango, which every Linux desktop, the GitHub runners and the cloud
sessions have. Links from one guide to another become links to the other PDF, and every
image a guide uses must exist, or the build fails. The PDFs set no creation date, so a
rebuild on the same machine gives the same file; another machine's fonts can change the
bytes, not the content.
"""

import argparse
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GUIDES_DIR = REPO / "docs" / "guides"

#: (Markdown source, PDF name, title in the page header)
GUIDES = (
    ("annotator.md", "Asclepius-Annotator-Guide.pdf", "SegQueue annotator guide"),
    ("reviewer.md", "Asclepius-Reviewer-Guide.pdf", "SegQueue reviewer guide"),
    ("inference-engine.md", "Asclepius-Inference-Engine-Guide.pdf", "Inference Engine guide"),
)
EXTENSIONS = ["tables", "attr_list", "toc", "sane_lists", "fenced_code"]

CSS = """
@page {
  size: A4;
  margin: 18mm 17mm 20mm 17mm;
  @top-right { content: "%(title)s"; font-size: 8pt; color: #777; }
  @bottom-center { content: "Page " counter(page) " of " counter(pages);
                   font-size: 8pt; color: #777; }
}
@page :first { @top-right { content: none; } }
html { font-family: "DejaVu Sans", "Liberation Sans", Arial, sans-serif; font-size: 10pt;
       line-height: 1.45; color: #1d1d1d; }
h1 { font-size: 22pt; color: #0b4f8a; margin: 0 0 6pt 0; }
h2 { font-size: 15pt; color: #0b4f8a; border-bottom: 1px solid #c9d6e3;
     padding-bottom: 2pt; margin-top: 18pt; break-after: avoid; }
h3 { font-size: 12pt; margin-top: 14pt; break-after: avoid; }
p, li { orphans: 3; widows: 3; }
a { color: #0b5cad; text-decoration: none; }
code { font-family: "DejaVu Sans Mono", monospace; font-size: 9pt; background: #f1f3f5;
       padding: 0 2pt; border-radius: 2pt; }
img { max-width: 100%%; max-height: 120mm; display: block; margin: 6pt auto 2pt auto;
      border: 1px solid #d0d0d0; break-inside: avoid; }
p:has(> img) { break-inside: avoid; margin-bottom: 2pt; }
p > em:only-child { display: block; text-align: center; color: #555; font-size: 9pt; }
table { border-collapse: collapse; width: 100%%; margin: 6pt 0; font-size: 9pt;
        break-inside: auto; }
th, td { border: 1px solid #c8c8c8; padding: 3pt 5pt; vertical-align: top; text-align: left; }
th { background: #eef3f8; }
tr { break-inside: avoid; }
blockquote { margin: 6pt 0; padding: 4pt 10pt; border-left: 3pt solid #e0a800;
             background: #fff8e1; }
"""


def to_html(md_path: Path, title: str, pdf_names: dict) -> str:
    import markdown

    text = md_path.read_text(encoding="utf-8")
    body = markdown.markdown(text, extensions=EXTENSIONS, output_format="html5")

    def relink(match):
        target, anchor = match.group(1), match.group(2) or ""
        return f'href="{pdf_names.get(target, target)}{anchor}"'

    # Links between guides point at the other guide's PDF.
    body = re.sub(r'href="([\w.-]+\.md)(#[^"]*)?"', relink, body)
    style = CSS % {"title": title.replace('"', "")}
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{title}</title>"
            f"<style>{style}</style></head><body>{body}</body></html>")


def missing_images(html: str, base: Path) -> list:
    out = []
    for src in re.findall(r'<img[^>]+src="([^"]+)"', html):
        if "://" in src:
            out.append(src + " (remote images are not allowed)")
        elif not (base / src).is_file():
            out.append(src)
    return out


def build(out_dir: Path, only=None) -> list:
    from weasyprint import HTML

    pdf_names = {md: pdf for md, pdf, _ in GUIDES}
    written, problems = [], []
    for md, pdf, title in GUIDES:
        if only and md not in only:
            continue
        source = GUIDES_DIR / md
        html = to_html(source, title, pdf_names)
        gone = missing_images(html, source.parent)
        if gone:
            problems.append(f"{md}: missing images: {', '.join(gone)}")
            continue
        target = out_dir / pdf
        HTML(string=html, base_url=str(source.parent)).write_pdf(str(target))
        written.append(target)
        print(f"{md} -> {target.relative_to(REPO) if target.is_relative_to(REPO) else target}"
              f" ({target.stat().st_size // 1024} KB)")
    if problems:
        raise SystemExit("\n".join(problems))
    return written


def pdf_text(path: Path) -> str:
    """The words of a PDF, without the page header and footer, whitespace collapsed: what
    must match between a fresh build and the committed PDF. (Fonts can move page breaks
    from one machine to another, so pages and bytes are not compared, and pypdf's word
    order depends on where those breaks fall, so ``stale`` compares the words sorted.
    pypdf can also put a space inside a kerned pair such as "T wo" on one machine and not
    another, so a lone capital is joined to the lowercase word after it, on both sides.)"""
    from pypdf import PdfReader

    titles = {re.escape(title) for _, _, title in GUIDES}
    words = []
    for page in PdfReader(str(path)).pages:
        text = page.extract_text() or ""
        text = re.sub(r"Page \d+ of \d+", " ", text)
        text = re.sub("|".join(titles), " ", text)
        words.extend(text.split())
    return re.sub(r"\b([A-Z]) (?=[a-z])", r"\1", " ".join(words))


def stale(built: list) -> list:
    """The committed PDFs whose text differs from the fresh builds in ``built``.

    The words are compared sorted: pypdf extracts a table row or list that breaks across
    a page in a different order, and the page breaks differ between machines. Any added,
    removed or changed word is still caught."""
    out = []
    for fresh in built:
        committed = GUIDES_DIR / fresh.name
        if not committed.is_file():
            out.append(f"{fresh.name} is not committed")
        else:
            new, old = Counter(pdf_text(fresh).split()), Counter(pdf_text(committed).split())
            if new != old:
                out.append(f"{fresh.name} is out of date with its Markdown"
                           f" (new words: {sorted((new - old).elements())[:20]};"
                           f" gone: {sorted((old - new).elements())[:20]})")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true",
                    help="Build into a temporary folder; change nothing in the repository.")
    ap.add_argument("guides", nargs="*", help="Only these sources, e.g. annotator.md.")
    args = ap.parse_args(argv)
    if args.check:
        with tempfile.TemporaryDirectory() as tmp:
            problems = stale(build(Path(tmp), args.guides))
        if problems:
            raise SystemExit("\n".join(problems)
                             + "\nRun python tools/docs/build_guides.py and commit the PDFs.")
        print("The committed PDFs match their Markdown.")
    else:
        build(GUIDES_DIR, args.guides)
    return 0


if __name__ == "__main__":
    sys.exit(main())
