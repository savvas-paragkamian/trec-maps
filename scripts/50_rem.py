#!/usr/bin/env python
"""The relative elevation model (REM) of a transect from its lidar window: the table of its samples and a top-down plate.

REM = lidar terrain - the water surface (the level of the nearest sea, lagoon, estuary, river or lake, inverse-distance
weighted). Settings in config/rem.yml; the lidar comes from scripts/05_get_lidar.py. Apart from the grid and the
figures of params.yml: nothing here changes them.
"""
import math

import numpy as np
import pandas as pd
from pyproj import Transformer

from _common import C, parser, setup
from trecmaps import compose, rem, render, sites, terrain


def main() -> None:
    ap = parser(__doc__)
    ap.add_argument("--rem", default=None, help="alternative rem.yml")
    ap.add_argument("--quality", default="preview", help="key of plate.quality in rem.yml")
    ap.add_argument("--prepare-only", action="store_true", help="the REM and the table, no render")
    ap.add_argument("--recompose", action="store_true", help="reuse the saved render, redo the page only")
    ap.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE", help="override rem.yml, e.g. box.cell_m=1")
    ap.add_argument("--dpi", type=int, default=200)
    args = ap.parse_args()
    params, tcfg = setup(args)
    cfg = C.apply_overrides(rem.load_cfg(args.rem), args.set)
    log = lambda m: C.log("rem", m)
    derived, out, stem = C.transect_dirs(params, tcfg)
    t = tcfg["name"]

    # --- the REM
    land, points = rem.land_points(params, tcfg)
    source, src = rem.transect_source(params, tcfg, cfg)
    if source is None:
        raise SystemExit(f"no lidar source covers {t} (config/rem.yml)")
    path = rem.lidar_path(cfg, source, t)
    if not path.exists():                                    # the window over the grid holds the REM box too (a tile set has only that one)
        path = rem.lidar_grid_path(cfg, source, t)
    if not path.exists():
        raise SystemExit(f"missing {path}: run scripts/05_get_lidar.py --transect {t}" + (" --grid" if src["kind"] == "terrarium" else ""))
    src = {**src, **rem.lidar_info(path, src)}               # what the window is: its citation, datum and cell
    bbox = rem.rem_box(cfg, src, points)
    cz = terrain.coastal_zones_path(params, t)
    if not cz.exists() or not terrain.polygons_cover(cz, terrain.bbox_lonlat(bbox, 0.0)):
        raise SystemExit(f"{cz.name} is missing or does not cover the REM box: run scripts/03_get_coastal_zones.py")
    dtm = rem.read_dtm(path, src, bbox)
    codes = terrain.read_polygons(cz, bbox)
    R = rem.build_rem(dtm, codes, bbox, cfg)
    rem.save_rem(R, derived)
    land_cells = ~R["water"]
    lr = R["rem"][land_cells]
    log(f"{source} ({src['res_m']:g} m, {src['datum']}): box {bbox['width']} x {bbox['height']} cells of {bbox['cell_m']:g} m "
        f"in {bbox['crs']}; terrain {np.nanmin(dtm):.2f} to {np.nanmax(dtm):.2f} m, "
        f"{np.isnan(dtm).mean():.1%} without lidar ({R['filled'].mean():.2%} filled on land)")
    log(f"water {R['water'].mean():.1%} of the box (sea {R['sea'].mean():.1%}); inland water bodies: "
        + (", ".join(f"{b['cells']} cells at {b['level_m']:g} m ({b['from']})" for b in R["bodies"][:6]) or "none"))
    log("REM on land, percentiles 1/10/50/90/99: " + " / ".join(f"{v:.2f}" for v in np.percentile(lr, [1, 10, 50, 90, 99]))
        + f" m; below the water level: {(lr < 0).mean():.1%} of the land")

    grid = terrain.load_grid(derived) if (derived / "grid.npz").exists() else None
    tr = Transformer.from_crs("EPSG:4326", bbox["crs"], always_xy=True)
    lx, ly = tr.transform(land.lon.to_numpy(), land.lat.to_numpy())
    row, col = terrain.xy_to_rowcol(lx, ly, bbox)
    z_lidar = rem.at(R["dtm"], row, col)
    rem_at = rem.at(R["rem"], row, col)
    if grid is not None:
        gx, gy = Transformer.from_crs("EPSG:4326", grid["meta"]["crs"], always_xy=True).transform(land.lon.to_numpy(), land.lat.to_numpy())
        z_glo = rem.at(np.nan_to_num(grid["dem"], nan=0.0), *terrain.xy_to_rowcol(gx, gy, grid["meta"]))
    else:
        z_glo = np.full(len(land), np.nan)
    for i, r in enumerate(land.itertuples()):
        log(f"  {r.zone:<11} {r.shore_distance_m:6.0f} m from the shore ({r.medium}): lidar {z_lidar[i]:7.2f} m, "
            f"GLO-30 {z_glo[i]:7.2f} m, REM {rem_at[i]:7.2f} m")

    # --- the table
    info = {"transect": t, "source": source, "res_m": src["res_m"], "datum": src["datum"]}
    table = rem.sample_table(R, rem.sample_rows(params, tcfg["land_site"]), cfg, grid, info)
    table.to_csv(out / f"{stem}_rem_samples.csv", index=False)
    allp = params["paths"]["output_dir"] / "rem" / "rem_samples.csv"
    allp.parent.mkdir(parents=True, exist_ok=True)
    if allp.exists():
        old = pd.read_csv(allp, dtype={"site_id": str, "sample_id": str})
        table = pd.concat([old[old.transect != t], table], ignore_index=True)
    table.to_csv(allp, index=False)
    log(f"table: {out / f'{stem}_rem_samples.csv'} ({len(table[table.transect == t])} samples); {allp} ({len(table)} rows)")
    if args.prepare_only:
        return

    # --- the plate
    P = cfg["plate"]
    q = P["quality"][args.quality]
    size = tuple(q["size"])
    rgb, hi = rem.rem_rgb(R, P)
    exag = float(P["exaggeration"])
    cache = derived / f"rem_render_{args.quality}.npz"
    if args.recompose and cache.exists():
        c = np.load(cache, allow_pickle=True)
        res = {"rgba": c["rgba"], "depth": c["depth"], "camera": c["camera"].item()}
        log(f"render from {cache.name}")
    else:
        albedo = np.ones(rgb.shape[:2] + (4,), np.float32)
        albedo[..., :3] = render.srgb_to_linear(rgb)
        camera = rem.top_down_camera(R["z"].shape, bbox["cell_m"], size, float(np.nanmax(R["z"])) * exag, P)
        res = render.render_plate(R["z"], albedo, cell_m=bbox["cell_m"], size_px=size, frames=q["frames"], camera_cfg={},
                                  sun_cfg=P["sun"], exaggeration=exag, env_intensity=P["env_intensity"],
                                  camera=camera, log=log)
        np.savez_compressed(cache, rgba=res["rgba"], depth=res["depth"], camera=np.array(res["camera"], dtype=object))
        log(f"rendered in {res['seconds']:.0f} s")
    page_plate(res, R, bbox, land, hi, cfg, params, tcfg, src, out / f"{stem}_rem_{args.quality}", args.dpi, log)


def page_plate(res, R, bbox, land, hi, cfg, params, tcfg, src, out_base, dpi, log) -> None:
    P = cfg["plate"]
    style = params["render"]["page"]
    W, H = res["rgba"].shape[1], res["rgba"].shape[0]
    rgba = rem.flat_water(res["rgba"], res["depth"], res["camera"], R["water"], bbox, P["water"])
    plate = compose.key_background(rgba, res["depth"], style["background"], shadow=0.0)
    side = int(round(W * 0.42))
    canvas = np.empty((H, W + side, 3), np.uint8)
    canvas[:] = (C.hex_to_rgb(style["background"]) * 255).astype(np.uint8)
    canvas[:, :W] = plate
    page = compose.Page(canvas, dpi=dpi)
    page.scale = H / 2160.0                      # sizes in reference pixels of a 2160 px tall frame
    cam = res["camera"]
    proj = lambda x, y, z: render.world_to_pixel(render.grid_to_world(x, y, z, bbox, float(P["exaggeration"])), cam, W, H)

    # the check of the projection: rendered ray distance at the land cells against the projected one
    rr, cc = np.mgrid[5:bbox["height"] - 5:97, 5:bbox["width"] - 5:97]
    xs = bbox["minx"] + (cc.ravel() + 0.5) * bbox["cell_m"]
    ys = bbox["maxy"] - (rr.ravel() + 0.5) * bbox["cell_m"]
    pr = proj(xs, ys, R["z"][rr.ravel(), cc.ravel()])
    ix, iy = np.rint(pr["px"]).astype(int), np.rint(pr["py"]).astype(int)
    ok = (ix >= 0) & (iy >= 0) & (ix < W) & (iy < H)
    ratio = res["depth"][iy[ok], ix[ok]] / pr["dist"][ok]
    log(f"median rendered/projected = {np.nanmedian(ratio):.4f}x")

    text, muted = style["text"], style["muted"]
    x0 = W + page.px(70)
    y = page.px(110)
    page.text(x0, y, tcfg.get("title", tcfg["name"]), size=78, color=text, serif=True, weight="bold")
    y += page.px(105)
    page.text(x0, y, f"{tcfg['land_site']}, {sites.load_sites(params).loc[tcfg['land_site'], 'country']}", size=36, color=muted)
    y += page.px(80)
    page.text(x0, y, "Relative elevation model:\nheight above the nearest water", size=40, color=text, linespacing=1.3)
    y += page.px(150)

    # the colour bar: cream at the water's level to dark at the clip value, stretched as the plate
    bw, bh = side - page.px(160), page.px(46)
    frac = np.linspace(0, 1, 256)
    strip = rem.ramp(0.93 - 0.90 * frac, P["ramp"])[None]
    page.gradient_bar(x0, y, bw, bh, strip, edge=muted)
    low = float(P["low_scale_m"])
    ticks = [v for v in (0, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500) if v < 0.9 * hi] + [round(hi)]
    if hi > 100:
        ticks = [v for v in ticks if v not in (0.5, 50, 200)]
    for v in ticks:
        f = float(rem.ramp_frac(v, hi, low, P.get("gamma", 0.5)))
        page.segment(x0 + f * bw, y + bh, x0 + f * bw, y + bh + page.px(14), color=muted, width=2)
        page.text(x0 + f * bw, y + bh + page.px(20), f"{v:g}", size=26, color=text, ha="center")
    page.text(x0 + bw, y - page.px(10), f"m above the water (darkest from {hi:.0f} m)", size=24, color=muted, ha="right", va="bottom")
    y += bh + page.px(90)
    for label, colour in (("water (Copernicus Coastal Zones 2018)", P["water"]), ("land below its water level", P["below"])):
        page.swatch(x0, y, page.px(46), page.px(32), colour)
        page.text(x0 + page.px(64), y + page.px(16), label, size=28, color=text, va="center")
        y += page.px(52)
    y += page.px(30)

    # the land positions, as the blocks' triangles
    tr = Transformer.from_crs("EPSG:4326", bbox["crs"], always_xy=True)
    lx, ly = tr.transform(land.lon.to_numpy(), land.lat.to_numpy())
    rr_, cc_ = terrain.xy_to_rowcol(lx, ly, bbox)
    pr = proj(lx, ly, rem.at(R["z"], rr_, cc_))
    sed = (land.medium == "sediment").to_numpy()
    for i in np.argsort(sed, kind="stable"):
        page.marker(pr["px"][i], pr["py"][i], size=26, face=style["sediment"] if sed[i] else style["sample"], edge="white", shape="v")
    keys = [("soil sampling position", style["sample"])]
    if sed.any():
        keys.append(("shoreline sediment", style["sediment"]))
    shallow = sites.load_shoreline_water(params, tcfg["land_site"])
    if shallow:
        sx, sy = tr.transform([shallow["lon"]], [shallow["lat"]])
        sp = proj(sx, sy, [0.0])
        page.marker(sp["px"][0], sp["py"][0], size=26, face=style["shore_water"], edge="white", shape="v")
        keys.append((f"shallow water, {shallow['depth_min_m']:g}-{shallow['depth_max_m']:g} m (recorded place)", style["shore_water"]))
    for label, colour in keys:
        compose.draw_symbol(page, x0 + page.px(23), y + page.px(16), "v", colour)
        page.text(x0 + page.px(64), y + page.px(16), label, size=28, color=text, va="center")
        y += page.px(52)

    # the scale bar and north, at the plate's foot
    a = proj([bbox["minx"], bbox["maxx"]], [bbox["miny"], bbox["miny"]], [0.0, 0.0])
    px_per_m = (a["px"][1] - a["px"][0]) / (bbox["maxx"] - bbox["minx"])
    L = render.nice_length(0.3 * (bbox["maxx"] - bbox["minx"]))
    y += page.px(50)
    page.segment(x0, y, x0 + L * px_per_m, y, color=text, width=5)
    for xx in (x0, x0 + L * px_per_m):
        page.segment(xx, y - page.px(10), xx, y + page.px(10), color=text, width=3)
    page.text(x0 + L * px_per_m / 2, y + page.px(18), f"{L / 1000:g} km" if L >= 1000 else f"{L:g} m", size=28, color=text, ha="center")
    page.text(x0 + L * px_per_m + page.px(60), y, "N ↑  north up", size=28, color=text, va="center")

    note = (f"Terrain: {src['citation']}; {src['res_m']:g} m lidar averaged to {bbox['cell_m']:g} m cells. "
            f"Heights: {src['datum']}; the sea stands at 0 m of this datum, an inland water body at the "
            f"{cfg['water']['inland_percentile']}th percentile of the lidar on it or on its bank. "
            f"Water: {params['sources']['coastal_zones']['citation']}. "
            f"Exaggeration x{float(P['exaggeration']):g}, sun from {P['sun']['azimuth_deg']} degrees. "
            "Rendered with forge3d. REM method after forge3d's REM example (inverse-distance water surface).")
    import textwrap
    page.text(x0, H - page.px(110), "\n".join(textwrap.wrap(note, 62)), size=22, color=muted, va="bottom", linespacing=1.35)
    page.save(out_base.with_suffix(".png"), out_base.with_suffix(".pdf"), title=f"{tcfg.get('title', '')} REM")
    log(f"saved {out_base.with_suffix('.png')}")


if __name__ == "__main__":
    main()
