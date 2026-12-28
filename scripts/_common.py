"""Shared argument parsing for the numbered scripts (run them from anywhere)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trecmaps import config as C  # noqa: E402


def parser(doc: str) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=doc)
    ap.add_argument("--transect", default="anavyssos", help="name in config/transects.yml")
    ap.add_argument("--params", default=None, help="alternative params.yml")
    return ap


def setup(args) -> tuple[dict, dict]:
    params = C.load_params(args.params)
    tcfg = C.load_transect(args.transect, params)
    return C.apply_transect_overrides(params, tcfg), tcfg


if __name__ == "__main__":          # `python scripts/_common.py` lists the transects (explicit, then auto); `--sites` the sites' own blocks
    P = C.load_params()
    for name, cfg in (C.site_transects(P) if "--sites" in sys.argv else C.all_transects(P)).items():
        print(f"{name:<22} {cfg['land_site']}  {' '.join(cfg.get('marine_sites') or []) or '-':<14} {cfg.get('subtitle', '')}")
