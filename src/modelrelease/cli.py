"""``model-release package|upload|tag|deprecate`` (#447, #495). See tools/model-release/README.md.

``package`` runs anywhere the weights are (Trillium, through ``trillium-run model-release
package``). ``upload`` and ``tag`` are the lead's, or run on the lead's word: every release is.
``deprecate`` (#495) cannot be undone: the PM runs it through ``trillium-run``, on the lead's word.
"""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import __version__, deprecate, package, tag, upload


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="model-release", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"model-release {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    package.add_parser(sub)
    upload.add_parser(sub)
    tag.add_parser(sub)
    deprecate.add_parser(sub)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
