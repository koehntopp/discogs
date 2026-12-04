#!/usr/bin/env -S uv run
# /// script
# dependencies = [
#   "structlog",
# ]
# ///

"""check_artwork_sync.py — Fail when artwork.py has drifted from Tagwright's pipeline/artwork.py.

artwork.py is a copy of the cover-file part of Tagwright's `pipeline/artwork.py`, so that bliss.py
writes `folder.jpg` and `Artwork/` exactly as Tagwright does. The check compares the syntax trees
(docstrings and comments ignored) of the shared constants and functions.

Usage:
    uv run check_artwork_sync.py [path/to/tagwright/pipeline/artwork.py]

The default path is ../tagwright/pipeline/artwork.py. Exits 0 when everything matches, 1 on a
difference, 2 when the Tagwright file is not there.
"""

import ast
import sys
from pathlib import Path

from log import logger

ROOT = Path(__file__).resolve().parent
DEFAULT = ROOT.parent / "tagwright" / "pipeline" / "artwork.py"
BEGIN, END = "# --- begin copy of Tagwright pipeline/artwork.py ---", "# --- end copy ---"


def _strip_docstring(node: ast.AST) -> ast.AST:
    """The node without its docstring, so a changed comment in prose is not a difference."""
    body = getattr(node, "body", None)
    if (
        isinstance(body, list)
        and body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body[:] = body[1:] or [ast.Pass()]
    return node


def _names(path: Path, region_only: bool) -> dict[str, str]:
    """Dump of every top-level function and constant assignment of a file, by name."""
    text = path.read_text(encoding="utf-8")
    if region_only:
        text = text.split(BEGIN, 1)[1].split(END, 1)[0]
    out: dict[str, str] = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef):
            out[node.name] = ast.dump(_strip_docstring(node))
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            out[node.targets[0].id] = ast.dump(node)
    return out


def main() -> int:
    """Compare the copied region of artwork.py with the Tagwright file."""
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    if not source.is_file():
        logger.error(f"check_artwork_sync: {source} not found")
        return 2
    ours = _names(ROOT / "artwork.py", region_only=True)
    theirs = _names(source, region_only=False)
    problems = [f"{n} differs from Tagwright" for n in ours if n in theirs and ours[n] != theirs[n]]
    problems += [f"{n} is not in Tagwright's artwork.py" for n in ours if n not in theirs]
    for problem in problems:
        logger.error(f"artwork.py out of sync: {problem}")
    if problems:
        return 1
    logger.success(f"artwork.py matches Tagwright ({len(ours)} constants and functions)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
