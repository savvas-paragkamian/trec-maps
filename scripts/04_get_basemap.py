#!/usr/bin/env python
"""Download the Natural Earth country polygons for the Europe maps (network step; one GeoJSON file)."""
import argparse

from _common import C
from trecmaps import europe, fetch


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=None, help="alternative europe.yml")
    ap.add_argument("--dry-run", action="store_true", help="show the file and its size without downloading it")
    args = ap.parse_args()
    cfg = europe.load_config(args.config)
    url, dest = europe.basemap_file(cfg)
    fetch.download(url, dest, dry_run=args.dry_run, log=lambda m: C.log("basemap", m))


if __name__ == "__main__":
    main()
