#!/usr/bin/env python
"""The interactive 3D page of a transect (config/web.yml; apart from the figures): its terrain and colours as PMTiles
for MapLibre GL JS, its samples as GeoJSON, in output/web. With the lidar of config/rem.yml over the transect's grid
(scripts/05_get_lidar.py --grid) the page has two terrains to switch between, the lidar and GLO-30; without it GLO-30
alone. `--serve` serves the site on localhost (PMTiles needs HTTP range requests; opening the file does not work).
"""
import shutil
from pathlib import Path

import pandas as pd

from _common import C, parser, setup
from trecmaps import rem, sites, terrain, web


def main() -> None:
    ap = parser(__doc__)
    ap.add_argument("--web", default=None, help="alternative web.yml")
    ap.add_argument("--lidar-dir", default=None, help="where the lidar windows are, instead of paths.lidar_dir of rem.yml")
    ap.add_argument("--serve", action="store_true", help="serve output/web on http://localhost:<serve.port> and stop there")
    ap.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE", help="override web.yml, e.g. view.exaggeration=3")
    args = ap.parse_args()
    cfg = C.apply_overrides(web.load_cfg(args.web), args.set)
    log = lambda m: C.log("web", m)
    root = Path(cfg["paths"]["web_dir"])
    if args.serve:
        port = int(cfg["serve"]["port"])
        pages = sorted(p.stem for p in (root / "sites").glob("*.json") if p.stem != "index")
        if not pages:
            raise SystemExit(f"nothing in {root}: run scripts/60_web_3d.py --transect <name> first")
        for stem in pages:
            log(f"http://localhost:{port}/site.html?id={stem}")
        log("Ctrl-C stops the server")
        try:
            web.serve(root, port)
        except KeyboardInterrupt:
            pass
        return

    params, tcfg = setup(args)
    derived, _, stem = C.transect_dirs(params, tcfg)
    t = tcfg["name"]
    if not (derived / "grid.npz").exists() or not (derived / "land_samples.csv").exists():
        raise SystemExit(f"no grid or tables for {t}: run scripts/10_build_grid.py and scripts/20_profile_2d.py first")
    T, D, S = cfg["terrain"], cfg["drape"], params["sources"]
    zmin = int(cfg["tiles"]["min_zoom"])

    # --- the terrains: the transect's grid (GLO-30, EMODnet) and, where there is lidar over it, the lidar block
    base = terrain.load_grid(derived)
    grids = {"glo30": base}
    short = {"glo30": "GLO-30"}
    credit = {"glo30": "Copernicus DEM GLO-30 · EMODnet Bathymetry"}
    sources = [f"Land: {S['dem']['citation']}", f"Sea floor: {S['bathymetry']['citation']}"]
    rem_cfg = rem.load_cfg()
    if args.lidar_dir:
        rem_cfg["paths"]["lidar_dir"] = Path(args.lidar_dir).expanduser().resolve()
    _, points = rem.land_points(params, tcfg)
    source, src = rem.source_for(rem_cfg, points)
    lidar_file = rem.lidar_grid_path(rem_cfg, source, t) if source else None
    if lidar_file is not None and lidar_file.exists():
        fine = rem.lidar_grid(params, tcfg, rem_cfg, base, log=log)
        fine.pop("source")
        grids = {"lidar": fine, "glo30": base}
        short["lidar"] = "lidar"
        credit["lidar"] = src["citation"].split(",")[0] + " (lidar) · EMODnet Bathymetry"
        sources.insert(0, f"Land, lidar: {src['citation']}; heights {src['datum']}")
    else:
        log(f"no lidar over the grid of {t}" + (f" ({lidar_file} is missing: scripts/05_get_lidar.py --transect {t} --grid)"
                                               if lidar_file else " (no source of config/rem.yml covers it)") + ": GLO-30 alone")
    best = next(iter(grids.values()))                         # the finest grid: the colours are made on it
    bounds = web.lonlat_bounds(base["meta"])

    record = {"id": stem, "title": tcfg.get("title", t), "subtitle": tcfg.get("subtitle", ""), "bounds": [round(b, 6) for b in bounds],
              "terrain": [], "drapes": []}
    for key, g in grids.items():
        tiles = web.terrain_tiles(g["z"], g["meta"], range(zmin, int(T[key]["max_zoom"]) + 1), float(cfg["tiles"]["outside_m"]))
        name = f"terrain/{stem}_{key}.pmtiles"
        size = web.write_pmtiles(root / name, tiles, bounds, {"name": f"{stem} {key}", "encoding": "terrarium", "attribution": credit[key]})
        record["terrain"].append({"key": key, "label": T[key]["label"], "file": name, "attribution": credit[key]})
        log(f"{name}: {len(tiles)} tiles, zoom {zmin} to {T[key]['max_zoom']} ({web.ground_px_m(int(T[key]['max_zoom']), bounds[1]):.1f} m "
            f"a pixel), {size / 2 ** 20:.1f} MiB; heights {float(g['z'].min()):.1f} to {float(g['z'].max()):.1f} m")

    # --- the colours laid on the terrain
    drapes = {"landcover": ("Land cover", "Copernicus Coastal Zones 2018", lambda: web.landcover_drape(best, params, D))}
    if "rem" in best:
        drapes["rem"] = ("Height above the water", "", lambda: web.rem_drape(best, rem_cfg, params, D))
        sources.append("Height above the nearest water: the lidar terrain minus a water surface interpolated from the levels of the "
                       "nearest water of Copernicus Coastal Zones 2018 (inverse distance, as in forge3d's REM example)")
    zmax = min(int(D["max_zoom"]), max(int(T[k]["max_zoom"]) for k in grids))
    for key, (label, attribution, make) in drapes.items():
        rgb, legend = make()
        tiles = web.colour_tiles(rgb, best["meta"], range(zmin, zmax + 1))
        name = f"drape/{stem}_{key}.pmtiles"
        size = web.write_pmtiles(root / name, tiles, bounds, {"name": f"{stem} {key}", "attribution": attribution})
        record["drapes"].append({"key": key, "label": label, "file": name, "attribution": attribution, "legend": legend})
        log(f"{name}: {len(tiles)} tiles, zoom {zmin} to {zmax}, {size / 2 ** 20:.1f} MiB")
    sources.append(f"Land cover / land use: {S['coastal_zones']['citation']}")

    # --- the samples
    P = params["render"]["page"]
    colours = {"soil": P["sample"], "sediment": P["sediment"], "water": P["shore_water"], "station": P["station"]}
    land = pd.read_csv(derived / "land_samples.csv").sort_values("shore_distance_m")
    stations = pd.read_csv(derived / "stations.csv")
    geo = web.samples_geojson(land, sites.load_shoreline_water(params, tcfg["land_site"]), stations, grids, short, colours)
    C.write_json(geo, root / "points" / f"{stem}.geojson")
    record["points"] = f"points/{stem}.geojson"
    record["key"] = [{"kind": k, "label": lab, "color": colours[k]} for k, lab in
                     (("soil", "Soil"), ("sediment", "Sediment"), ("water", "Shoreline water"), ("station", "Tara station"))
                     if any(f["properties"]["kind"] == k for f in geo["features"])]
    home, record["views"] = web.views(geo, bounds, cfg["view"])
    record["view"] = dict(home, **{k: cfg["view"][k] for k in ("exaggeration", "max_exaggeration", "background")})
    record["sources"] = sources + ["Samples: TREC data portal (EMBL)"]
    record["notes"] = ["The sea is drawn as its floor, coloured by depth: the page has no water surface, and a station's mark lies on the floor.",
                       "Outside the block the page stands at sea level. One factor exaggerates heights and depths alike.",
                       "Land heights and sea-floor depths are joined as their sources give them: their zeros are not the same "
                       "(a geoid on land, the lowest astronomical tide at sea)."]
    C.write_json(record, root / "sites" / f"{stem}.json")
    index = [{"id": p.stem, "title": C.read_json(p).get("title", p.stem)} for p in sorted((root / "sites").glob("*.json")) if p.stem != "index"]
    C.write_json(index, root / "sites" / "index.json")
    shutil.copyfile(cfg["paths"]["page"], root / "site.html")
    log(f"{len(geo['features'])} points; wrote {root / 'sites' / (stem + '.json')} and site.html")
    log(f"to look at it: python scripts/60_web_3d.py --serve, then http://localhost:{cfg['serve']['port']}/site.html?id={stem}")


if __name__ == "__main__":
    main()
