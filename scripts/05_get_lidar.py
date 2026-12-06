#!/usr/bin/env python
"""Save the lidar terrain window over a transect's land positions (network step; config/rem.yml, apart from params.yml)."""
from _common import C, parser, setup
from trecmaps import fetch, rem


def main() -> None:
    ap = parser(__doc__)
    ap.add_argument("--rem", default=None, help="alternative rem.yml")
    ap.add_argument("--dry-run", action="store_true", help="print the request without sending it")
    ap.add_argument("--grid", action="store_true", help="the window over the transect's whole grid box (for a block from lidar)")
    ap.add_argument("--survey", action="store_true", help="for every transect, the source that covers it (nothing downloaded)")
    args = ap.parse_args()
    params, tcfg = setup(args)
    cfg = rem.load_cfg(args.rem)
    log = lambda m: C.log("lidar", m)
    if args.survey:
        for name, t in C.all_transects(params).items():
            _, points = rem.land_points(params, t)
            source, _ = rem.source_for(cfg, points)
            print(f"{name:<24} {t['land_site']}  {source or '-'}")
        return
    _, points = rem.land_points(params, tcfg)
    source, src = rem.source_for(cfg, points)
    if source is None:
        raise SystemExit(f"no source of {', '.join(cfg['sources'])} covers {tcfg['name']} (config/rem.yml)")
    if args.grid:
        from trecmaps import terrain
        derived = params["paths"]["derived_dir"] / tcfg["name"]
        if not (derived / "grid.json").exists():
            raise SystemExit(f"no grid for {tcfg['name']}: run scripts/10_build_grid.py first")
        box = rem.source_box(C.read_json(derived / "grid.json"), src, float(cfg["grid"]["res_m"]))
        dest = rem.lidar_grid_path(cfg, source, tcfg["name"])
    else:
        box = rem.rem_box(cfg, src, points, download=True)
        dest = rem.lidar_path(cfg, source, tcfg["name"])
    log(f"{source}: box {box['width']} x {box['height']} cells of {box['cell_m']:g} m in {box['crs']}")
    if fetch.get_coverage(src["url"], rem.coverage_query(src, box), dest, dry_run=args.dry_run, log=log):
        import numpy as np
        import rasterio
        with rasterio.open(dest) as ds:
            a = ds.read(1, masked=True).astype(float).filled(np.nan)
        ok = np.isfinite(a) & (a > -500) & (a < 9000)
        log(f"{dest}: {ds.width} x {ds.height}, {ok.mean():.1%} valid, {np.nanmin(a[ok]):.2f} to {np.nanmax(a[ok]):.2f} m")


if __name__ == "__main__":
    main()
