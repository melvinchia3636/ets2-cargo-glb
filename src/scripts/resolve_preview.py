#!/usr/bin/env python3
"""Resolve a job's preview image dynamically (no stored path).

    from resolve_preview import resolve
    resolve("vinegar", "villco", None)
    # -> "out/previews/trailers/box/villco.png"

Rules:
  1. unknown cargo_id           -> cargo/_default.png
  2. cargo with a model         -> cargo/<cargo_id>.png
  3. enclosed/bulk cargo        -> trailers/<type>/<company>.png
                                   try comp_src_id, then comp_dst_id
  4. no company combo           -> cargo/<cargo_id>.png
"""
import glob
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "data"))

from cargo_preview_map import CARGO  # noqa: E402
PREVIEWS = os.path.join(ROOT, "out", "previews")
DEFAULT = "out/previews/_default.png"


# which trailer skin folders are valid for a cargo trailer type
TYPE_DIRS = {
    "box": ["box", "cool", "krone"],
    "tank": ["tank", "fuel", "food", "feldbinder"],
    "food": ["food", "tank", "feldbinder"],
    "fuel": ["fuel", "tank"],
    "silo": ["silo", "feldbinder"],
    "dumper": ["dumper"],
    "flatbed": ["flatbed"],
}

_listing = {}


def _files(ttype):
    if ttype not in _listing:
        paths = []
        for d in TYPE_DIRS.get(ttype, []):
            for p in glob.glob(os.path.join(PREVIEWS, "trailers", d, "*.png")):
                if os.path.basename(p) != "_default.png":
                    paths.append(p)
        _listing[ttype] = paths
    return _listing[ttype]


def _company_skin(ttype, company):
    for p in _files(ttype):
        stem = os.path.basename(p)[:-4]
        if stem == company or stem.startswith(company + "_"):
            return os.path.relpath(p, ROOT)
    return None


def resolve(cargo_id, comp_src_id=None, comp_dst_id=None):
    """Return a preview path relative to the project root."""
    entry = CARGO.get(cargo_id)
    if entry is None:
        return DEFAULT
    kind, ttype, default = entry
    if kind == "model":
        return default

    for company in (comp_src_id, comp_dst_id):
        if not company:
            continue
        skin = _company_skin(ttype, company)
        if skin:
            return skin

    return default


if __name__ == "__main__":
    import sys
    cid = sys.argv[1]
    src = sys.argv[2] if len(sys.argv) > 2 else None
    dst = sys.argv[3] if len(sys.argv) > 3 else None
    print(resolve(cid, src, dst))
