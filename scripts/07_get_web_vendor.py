#!/usr/bin/env python
"""Fetch what the interactive 3D block loads besides its own files: three.js and the typeface (network step; config/web.yml).

They are kept in `paths.vendor` and copied into the site by scripts/60_web_3d.py, so the site asks nothing of the network.
"""
import argparse

from _common import C
from trecmaps import fetch, web


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--web", default=None, help="alternative web.yml")
    ap.add_argument("--dry-run", action="store_true", help="show the files and their sizes without downloading them")
    args = ap.parse_args()
    cfg = web.load_cfg(args.web)
    for name, address in cfg["vendor"]["files"].items():
        fetch.download(cfg["vendor"]["base"] + address, cfg["paths"]["vendor"] / name, dry_run=args.dry_run, log=lambda m: C.log("vendor", m))


if __name__ == "__main__":
    main()
