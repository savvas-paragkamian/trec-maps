#!/usr/bin/env python
"""Save the lidar terrain window of a transect (network step; config/rem.yml, apart from params.yml).

Without `--grid` the window over the land positions, at the source's own cells (for the REM: a coverage service only);
with `--grid` the window over the transect's grid, for a block from lidar (30_render_3d.py --lidar, 60_web_3d.py).
A transect whose place has no lidar terrain gets no file, and the script says which terrain is there instead.
"""
import time

import numpy as np

from _common import C, parser, setup
from trecmaps import fetch, rem, terrain


def tile_window(params: dict, tcfg: dict, src: dict, points: list, dest, dry_run: bool, log) -> None:
    """The window of a terrain tile set over the land of the transect's grid, with a note of its sources beside it."""
    if dest.exists():
        return log(f"have {dest.name} ({dest.stat().st_size / 2**20:.1f} MiB), skipped")
    grid = terrain.load_grid(params["paths"]["derived_dir"] / tcfg["name"])
    m, lonlats = grid["meta"], [(p["lon"], p["lat"]) for p in points]
    rows, cols = np.nonzero(grid["land"])
    if not len(rows):
        return log("the grid has no land: no window")
    pad = float(src["buffer_m"]) / m["cell_m"]              # the land's box and a margin, inside the grid
    r0, r1 = max(rows.min() - pad, 0), min(rows.max() + 1 + pad, m["height"])
    c0, c1 = max(cols.min() - pad, 0), min(cols.max() + 1 + pad, m["width"])
    lonlat = terrain.bbox_lonlat({"crs": m["crs"], "minx": m["minx"] + c0 * m["cell_m"], "maxx": m["minx"] + c1 * m["cell_m"],
                                  "miny": m["maxy"] - r1 * m["cell_m"], "maxy": m["maxy"] - r0 * m["cell_m"]}, 0.0)
    # which sources lie under the land positions and under a lattice over the window; the finest at a place is the one seen
    lattice = [(lon, lat) for lon in np.linspace(lonlat[0], lonlat[2], 6)[1:-1] for lat in np.linspace(lonlat[1], lonlat[3], 6)[1:-1]]
    catalogue = {s["source"]: s for s in fetch.get_json(src["catalogue"], {})}
    under = fetch.tile_sources(src["coverage"], lonlats + lattice)
    best = [min(ids & set(catalogue), key=lambda s: float(catalogue[s]["resolution"]), default=None) for ids in under]
    fine = lambda s: s is not None and float(catalogue[s]["resolution"]) <= float(src["max_res_m"])
    at_land = best[:len(lonlats)]
    zoom = fetch.tile_zoom(src["url"], lonlats, src["zoom"], src["min_zoom"])
    name = lambda s: "nothing" if s is None else f"{s} ({catalogue[s]['name']}, {float(catalogue[s]['resolution']):g} m)"
    log("under the land positions: " + ", ".join(f"{name(s)} x {at_land.count(s)}" for s in dict.fromkeys(at_land))
        + (f"; tiles of zoom {zoom}" if zoom else f"; no tiles of zoom {src['min_zoom']}"))
    if zoom is None or 2 * sum(map(fine, at_land)) < len(at_land):
        return log(f"no lidar terrain here (a source of {float(src['max_res_m']):g} m or finer under half of the land positions, "
                   f"and tiles of zoom {src['min_zoom']}): no window")
    used = [s for s in dict.fromkeys(sorted(filter(fine, best), key=lambda s: -best.count(s)))]
    info = fetch.read_tile_window(src["url"], zoom, lonlat, dest, dry_run=dry_run, log=log)
    if info is None:
        return
    lat = 0.5 * (lonlat[1] + lonlat[3])
    lines = list(dict.fromkeys(f"{catalogue[s]['name']}, {catalogue[s]['producer']} ({catalogue[s]['license']}), {float(catalogue[s]['resolution']):g} m"
                               for s in used))                 # (a product in several parts of the catalogue is one line)
    C.write_json({"source": "mapterhorn", "citation": "; ".join(lines + [src["citation"]]), "datum": src["datum"],
                  "res_m": round(2 * 20037508.342789244 / (512 * 2 ** zoom) * float(np.cos(np.radians(lat))), 3),
                  "sources": [{k: catalogue[s].get(k) for k in ("source", "name", "producer", "license", "website", "resolution", "access_year")}
                              for s in used],
                  "fetched": time.strftime("%Y-%m-%d %H:%M"), "window_lonlat": [round(v, 5) for v in lonlat], **info}, dest.with_suffix(".json"))
    log(f"{dest.with_suffix('.json').name}: {'; '.join(lines)}")


def coverage_window(src: dict, box: dict, dest, dry_run: bool, log) -> bool:
    """The answer of a coverage service for the box. Where the service has a largest answer (`max_px` a side) the box
    is asked for in pieces that size, which are then joined (and removed)."""
    import rasterio
    from rasterio.windows import Window

    n = int(src.get("max_px") or 0)
    if not n or max(box["width"], box["height"]) <= n or dest.exists():
        return fetch.get_coverage(src["url"], rem.coverage_query(src, box), dest, dry_run=dry_run, log=log)
    res, pieces = box["cell_m"], []
    for r in range(0, box["height"], n):
        for c in range(0, box["width"], n):
            w, h = min(n, box["width"] - c), min(n, box["height"] - r)
            sub = dict(box, minx=box["minx"] + c * res, maxx=box["minx"] + (c + w) * res, maxy=box["maxy"] - r * res,
                       miny=box["maxy"] - (r + h) * res, width=w, height=h)
            pieces.append((dest.with_name(f"{dest.stem}.{r}_{c}.piece"), r, c, w, h))
            if not fetch.get_coverage(src["url"], rem.coverage_query(src, sub), pieces[-1][0], dry_run=dry_run, log=log):
                return False                                   # a dry run: one request shown
    with rasterio.open(pieces[0][0]) as ds:
        profile = {"driver": "GTiff", "count": 1, "dtype": ds.dtypes[0], "crs": ds.crs or box["crs"], "nodata": ds.nodata, "width": box["width"],
                   "height": box["height"], "transform": terrain.grid_transform(box), "compress": "deflate", "tiled": True,
                   "blockxsize": 512, "blockysize": 512, "BIGTIFF": "IF_SAFER"}
    part = dest.with_name(dest.name + ".part")
    with rasterio.open(part, "w", **profile) as out:
        for piece, r, c, w, h in pieces:
            with rasterio.open(piece) as ds:
                a = ds.read(1)
            if abs(a.shape[0] - h) > 1 or abs(a.shape[1] - w) > 1:
                raise SystemExit(f"{piece.name}: {a.shape[1]} x {a.shape[0]} cells where {w} x {h} were asked for")
            h, w = min(h, a.shape[0]), min(w, a.shape[1])
            out.write(a[:h, :w], 1, window=Window(c, r, w, h))
    part.rename(dest)
    for piece, *_ in pieces:
        piece.unlink()
    log(f"joined {len(pieces)} pieces: {dest.name} ({dest.stat().st_size / 2**20:.1f} MiB)")
    return True


def main() -> None:
    ap = parser(__doc__)
    ap.add_argument("--rem", default=None, help="alternative rem.yml")
    ap.add_argument("--dry-run", action="store_true", help="print the request without sending it")
    ap.add_argument("--grid", action="store_true", help="the window over the transect's grid (for a block from lidar)")
    ap.add_argument("--survey", action="store_true", help="for every transect, its source and the grid window it has (nothing downloaded)")
    args = ap.parse_args()
    params, tcfg = setup(args)
    cfg = rem.load_cfg(args.rem)
    log = lambda m: C.log("lidar", m)
    if args.survey:
        for name, t in C.all_transects(params).items():
            source, src = rem.transect_source(params, t, cfg)
            path = rem.lidar_grid_path(cfg, source, name) if source else None
            have = f"{path.stat().st_size / 2**20:7.1f} MiB  {rem.lidar_info(path, src)['citation']}" if path and path.exists() else "-"
            print(f"{name:<24} {t['land_site']}  {source or '-':<12} {have}")
        return
    points = rem.land_points(params, tcfg)[1]
    source, src = rem.transect_source(params, tcfg, cfg)
    if source is None:
        raise SystemExit(f"no source of {', '.join(cfg['sources'])} covers {tcfg['name']} (config/rem.yml)")
    derived = params["paths"]["derived_dir"] / tcfg["name"]
    if args.grid and not (derived / "grid.json").exists():
        raise SystemExit(f"no grid for {tcfg['name']}: run scripts/10_build_grid.py first")
    if src["kind"] == "terrarium":                           # a tile set has one window, over the grid: the REM reads that one too
        if not (derived / "grid.json").exists():
            raise SystemExit(f"no grid for {tcfg['name']}: run scripts/10_build_grid.py first")
        return tile_window(params, tcfg, src, points, rem.lidar_grid_path(cfg, source, tcfg["name"]), args.dry_run, log)
    if args.grid:
        box = rem.source_box(C.read_json(derived / "grid.json"), src, float(cfg["grid"]["res_m"]))
        dest = rem.lidar_grid_path(cfg, source, tcfg["name"])
    else:
        box = rem.rem_box(cfg, src, points, download=True)
        dest = rem.lidar_path(cfg, source, tcfg["name"])
    log(f"{source}: box {box['width']} x {box['height']} cells of {box['cell_m']:g} m in {box['crs']}")
    if coverage_window(src, box, dest, args.dry_run, log):
        import rasterio
        with rasterio.open(dest) as ds:
            a = ds.read(1, masked=True).astype(float).filled(np.nan)
        ok = np.isfinite(a) & (a > -500) & (a < 9000)
        log(f"{dest}: {ds.width} x {ds.height}, {ok.mean():.1%} valid, {np.nanmin(a[ok]):.2f} to {np.nanmax(a[ok]):.2f} m")


if __name__ == "__main__":
    main()
