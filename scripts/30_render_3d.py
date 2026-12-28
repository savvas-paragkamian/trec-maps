#!/usr/bin/env python
"""Path-trace the land-sea block with forge3d and draw the transect path, the stations and a depth axis on it.

The block is a solid: the grid is rimmed with cells at a base depth, so the heightfield drops into cut
walls along its edges; sea level is drawn along the walls and a vertical axis stands at the south-west
corner. Depths are exaggerated `exaggeration * sea_exaggeration_factor`, land `exaggeration` (legend note).

`--view section` cuts the block along the line through the land transect and a Tara station and looks at
that face: the soil positions stand on its edge, the station's casts hang in the water of the section.
The land team's positions are triangles: soil, the shoreline sediment and the shallow water sampled there.
`--paper` makes the panel for a figure of any view: short labels, no title or credits, cropped.
`--site-report` makes a more compact panel (`render.site_report` over `render.paper`), `..._site-reports`.
`--lidar` takes the land's heights and coastline from the transect's lidar window (config/rem.yml), at finer cells.
`--events` makes, from the same render, the maps of the event level and the composite of the sites whose block this
is (trecmaps/events.py): every event at its own place, one map per event type of a site, one with all events together.
A site that no land-sea transect holds has a block of its own (`--transect te_002`), cut through the middle of its events.
"""
import json
import math

import numpy as np
import pandas as pd
from pyproj import Transformer

from _common import C, parser, setup
from trecmaps import compose, events, profile as P, render, sites, terrain


def main() -> None:
    ap = parser(__doc__)
    ap.add_argument("--quality", default="preview", help="key of render.quality in params.yml")
    ap.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE",
                    help="override render settings, e.g. camera.azimuth_deg=200 exaggeration=4")
    ap.add_argument("--tag", default="", help="suffix for the output files, e.g. _try")
    ap.add_argument("--recompose", action="store_true", help="reuse the cached render, redo the page only")
    ap.add_argument("--no-overlay", action="store_true", help="skip the path, station and axis overlay")
    ap.add_argument("--dpi", type=int, default=200, help="dpi of the page (changes the physical size only)")
    ap.add_argument("--view", choices=["front", "side", "section"], default="front",
                    help="front: camera over the sea looking at the coast; side: camera 90 degrees round, "
                         "land on the left and sea on the right, the transect running left to right; "
                         "section: the block cut along the line from the land transect to the station")
    ap.add_argument("--paper", action="store_true",
                    help="the panel for a figure: short labels off the block, no title, credits or notes, "
                         "cropped to the drawing (with --recompose it reuses the view's render)")
    ap.add_argument("--site-report", action="store_true",
                    help="the compact panel for the site reports: the paper panel with render.site_report merged "
                         "over render.paper (station ids as labels, the north arrow and the depth bar under the block)")
    ap.add_argument("--lidar", action="store_true",
                    help="the land's heights and coastline from the transect's lidar window (config/rem.yml, "
                         "scripts/05_get_lidar.py --grid), the block's cells split to about a metre; a transect without "
                         "a window is drawn from its grid as ever. Its own render cache (`_lidar`), the figures' names stay")
    ap.add_argument("--rem", action="store_true",
                    help="with the lidar: the land coloured by its relative elevation (REM), the height above the nearest "
                         "water, instead of the land cover; the files get `_rem`")
    ap.add_argument("--multiple", action="store_true",
                    help="section view of a transect with two or more stations: the cut runs to the farthest station and "
                         "the block holds them all (the default cut goes to the nearest only); files get `_multiple`")
    ap.add_argument("--habitats", action="store_true",
                    help="the sea tinted a little by the seabed habitat under it (EUSeaMap 2025, MSFD benthic broad habitat "
                         "types; scripts/06_get_seabed_habitats.py), with the classes in the legend; the view's saved render "
                         "is reused (--recompose), the figures get `_habitats`")
    ap.add_argument("--events", action="store_true",
                    help="instead of the view's own figure: the maps of the event level (one per event type of a site, in "
                         "<events_dir>/<type>/) and the composite (every event of the block's sites, in <composite_dir>/) of the sites "
                         "whose block this is; a section view and a panel (--view section --site-report), PNG only")
    ap.add_argument("--only", default="", help="with --events: only the maps whose file name holds this text (a type, a station, `composite`)")
    args = ap.parse_args()
    if args.events and (args.view != "section" or not (args.paper or args.site_report)):
        raise SystemExit("--events needs the section view and a panel: --view section --site-report")
    if args.multiple:
        args.tag = "_multiple" + args.tag                    # its own render cache and figure names
    if args.rem:
        args.lidar, args.tag = True, "_rem" + args.tag
    params, tcfg = setup(args)
    R = params["render"]
    if args.site_report:                                     # a paper panel with its own settings and name
        R["paper"] = C.deep_update(R.get("paper") or {}, R.get("site_report") or {})
        args.paper = True
    section = args.view == "section"
    S = R.get("section") or {}
    if section and isinstance(S.get("overrides"), dict):
        C.deep_update(R, S["overrides"])
    HB = (R.get("habitats") or {}) if args.habitats else None  # the sea tinted by the seabed habitat under it
    log = lambda m: C.log("render", m)
    lidar = None
    if args.lidar and tcfg.get("site"):
        log(f"{tcfg['name']} is a site's own block: drawn from its grid (no lidar window is fetched for these)")
    elif args.lidar:                                         # the land from the transect's lidar window, where it has one
        from trecmaps import rem as rem_mod
        rem_cfg = rem_mod.load_cfg()
        if rem_mod.lidar_file(params, tcfg, rem_cfg):
            lidar = {"cfg": rem_cfg}
            C.deep_update(R, rem_cfg["block"].get("render") or {})   # what a block from lidar is rendered with (its light)
        elif args.rem:
            raise SystemExit(f"no lidar window for {tcfg['name']}: run scripts/05_get_lidar.py --transect {tcfg['name']} --grid")
        else:
            log(f"no lidar window for {tcfg['name']} (scripts/05_get_lidar.py --transect {tcfg['name']} --grid): the block is drawn from its grid")
    R = C.apply_overrides(R, args.set)
    derived, out, stem = C.transect_dirs(params, tcfg)
    grid = terrain.load_grid(derived)
    if HB is not None:                                       # the habitat polygons burnt onto the grid (not kept in grid.npz)
        SH = params["sources"]["seabed_habitats"]
        hab_file = terrain.seabed_habitats_path(params, tcfg["name"])
        if not hab_file.exists():
            raise SystemExit(f"{hab_file.name} is missing: run scripts/06_get_seabed_habitats.py --transect {tcfg['name']}")
        grid["seabed"] = terrain.read_polygons(hab_file, grid["meta"], codes={k: v[0] for k, v in SH["classes"].items()},
                                               fill_cells=float(SH.get("fill_m", 0.0)) / float(grid["meta"]["cell_m"]))
    frame = None
    if tcfg.get("site"):                                     # a site's own block: no path, no land positions, no station table
        if not section:
            raise SystemExit(f"{tcfg['name']} is a site's own block: it has the section view only (--view section)")
        frame = events.site_frame(params, tcfg, grid)
        prof, shallow = frame["prof"], None
        stations = pd.DataFrame(columns=sites.STATION_COLUMNS + ["x", "y", "s", "z_grid"])
        land_samples = pd.DataFrame(columns=sites.LAND_COLUMNS + ["x", "y", "s", "z", "ground"])
    else:
        prof = pd.read_csv(derived / "profile.csv")
        stations = pd.read_csv(derived / "stations.csv")
        land_samples = pd.read_csv(derived / "land_samples.csv")
        # a triangle stands on the ground at its recorded place (the table's `z` is the path's height at s = -shore distance:
        # St Abbs' sediment, recorded at the foot of the cliff, was drawn 31 m up, on the cliff top behind it)
        land_samples["ground"] = np.maximum(terrain.height_at(grid, land_samples.x, land_samples.y), 0.0)
        shallow = sites.load_shoreline_water(params, tcfg["land_site"])   # the land team's water samples at the shoreline
        if shallow:                                          # their recorded place, in the grid's coordinates
            shallow["x"], shallow["y"] = Transformer.from_crs("EPSG:4326", grid["meta"]["crs"], always_xy=True).transform(
                shallow["lon"], shallow["lat"])
    ls = land_samples.sort_values("shore_distance_m")
    anchor = frame["anchor"] if frame else (float(ls.lon.iloc[0]), float(ls.lat.iloc[0]))   # where north is taken, the locator's dot
    camera_cfg = R["camera"]
    side = args.view == "side"
    rotated = False
    if section and frame:                                    # a site's own block: the cut through the middle of its events,
        SB = params["events"]["site_block"]                  # moved (never turned) until they all stand behind it
        S = {**S, "clearance_m": float(SB["near_m"]), "station_clearance_m": float(SB["near_m"]), "turn": False}
        named, through, about = frame["named"], frame["through"], frame["about"]
        full = grid
        grid = terrain.section_grid(grid, named["a"], named["b"], frame["keep"], S, pivots=frame["pivots"])
        sec = grid["meta"]["section"]
        camera_cfg["azimuth_deg"] = 180.0
        log(f"block of {tcfg['title']} ({tcfg['site']}): cut through the middle of its events, " +
            ("from the land towards the sea" if frame["found_shore"] else "from west to east (no shore near it in the grid)") +
            f": front {sec['length_m'] / 1000:.2f} km, {sec['depth_m'] / 1000:.2f} km deep, {sec['land_fraction']:.0%} land, "
            f"{len(frame['keep'])} events held {sec['room_m']:.0f} m or more behind the cut, seen looking towards {sec['view_bearing_deg']:.0f} deg")
    elif section:                                            # the grid becomes the rectangle behind the cut, seen from its front
        named = {"shoreline": (ls.x.iloc[0], ls.y.iloc[0]), "end": (prof.x.iloc[-1], prof.y.iloc[-1]),
                 **{st.alias: (st.x, st.y) for _, st in stations.iterrows()}}
        through = S.get("through", "auto")
        if str(through).lower() == "auto":                   # the nearest station; without one the end of the path
            through = ["shoreline", stations.alias.iloc[0] if len(stations) else "end"]
        keep = ls[["x", "y"]].to_numpy()                      # every point drawn on the land side stays behind the cut
        if args.multiple:                                    # the cut runs to the farthest station, the others stand in the block
            if len(stations) < 2 or str(S.get("through", "auto")).lower() != "auto":
                log("--multiple: fewer than two stations, or the cut is set by hand (`section.through`): nothing to do")
                return
            far = stations.alias.iloc[int(np.argmax(np.hypot(stations.x - ls.x.iloc[0], stations.y - ls.y.iloc[0])))]
            through, land_keep = ["shoreline", far], keep
            S = {**S, "hold_all": True}                      # the side of the cut whose block holds them
            keep = np.vstack([keep, stations.loc[stations.alias != far, ["x", "y"]].to_numpy()])
        if shallow:                                          # the shallow water too, where it was recorded by the land positions
            off = float(np.hypot(keep[:, 0] - shallow["x"], keep[:, 1] - shallow["y"]).min())
            if off <= float(S.get("clearance_m", 30.0)):
                keep = np.vstack([keep, [[shallow["x"], shallow["y"]]]])
            else:
                log(f"the shallow water samples are recorded {off:.0f} m from the land positions: not counted for the cut")
        about = [t for t in through if t in set(stations.alias)] or [through[1]]   # the cut turns about a station (else the path's end)
        full = grid                                          # the transect's whole grid, for another cut
        grid = terrain.section_grid(grid, named[through[0]], named[through[1]], keep, S, pivots=[named[t] for t in about])
        if args.multiple:                                    # every station and land position a cell or more inside the block? else the
            near = stations.alias[stations.alias != far].iloc[0]   # cut through both stations (as Anavyssos'), then less room in front
            px_, py_ = np.r_[stations.x, land_keep[:, 0]], np.r_[stations.y, land_keep[:, 1]]

            def fits(g) -> bool:
                m = g["meta"]
                w = render.grid_to_world(px_, py_, np.zeros(len(px_)), m, 1.0, 1.0)
                return bool(g["meta"]["section"]["holds"] and (np.abs(w[:, 0]) <= (0.5 * m["width"] - 1) * m["cell_m"]).all()
                            and (np.abs(w[:, 2]) <= (0.5 * m["height"] - 1) * m["cell_m"]).all())

            base, tries = full, [(grid, through, about, S.get("clearance_m"))]
            for room_m in (S.get("clearance_m"), float(S.get("multiple_clearance_m", 150.0))):
                if fits(tries[-1][0]):
                    break
                S2 = {**S, "clearance_m": room_m}
                if room_m != S.get("clearance_m"):
                    tries.append((terrain.section_grid(base, named["shoreline"], named[far], keep, S2, pivots=[named[far]]),
                                  ["shoreline", far], [far], room_m))
                if not fits(tries[-1][0]):
                    tries.append((terrain.section_grid(base, named[near], named[far], land_keep, S2, pivots=[named[near], named[far]]),
                                  [near, far], [near, far], room_m))
            if fits(tries[-1][0]):
                grid, through, about, room_m = tries[-1]
                if room_m != S.get("clearance_m"):
                    log(f"--multiple: the grid has no room for {S.get('clearance_m'):g} m in front of the land points: {room_m:g} m")
            else:
                log("WARNING: --multiple: no cut inside the grid holds every station and the land positions: no figure "
                    "(wider `grid.margin_m` for this transect would give it room)")
                return
        sec = grid["meta"]["section"]
        camera_cfg["azimuth_deg"] = 180.0                    # in the cut grid's own frame: its front
        log(f"section through {through[0]} and {through[1]}: front {sec['length_m'] / 1000:.2f} km, {sec['depth_m'] / 1000:.2f} km deep, "
            f"{sec['land_fraction']:.0%} land, line turned {sec['turned_deg']:.1f} deg about {about[sec['pivot']]} "
            f"({sec['room_m']:.0f} m in front of the land points), seen looking towards {sec['view_bearing_deg']:.0f} deg")
    if lidar:                                                # the block's cells split, with the lidar's heights and coastline
        grid = rem_mod.lidar_grid(params, tcfg, lidar["cfg"], grid, log=log, with_rem=args.rem)
        lidar.update(grid.pop("lidar"))
        land_samples["ground"] = np.maximum(terrain.height_at(grid, land_samples.x, land_samples.y), 0.0)
    to_block = Transformer.from_crs("EPSG:4326", grid["meta"]["crs"], always_xy=True)
    meta, z, land = grid["meta"], grid["z"], grid["land"]
    fine = int(meta.get("refined", 1))                       # what was set in cells of the transect's grid, in the block's cells
    albedo_cfg = {**R["albedo"], "shoreline": {**(R["albedo"].get("shoreline") or {}),
                                              "width_cells": fine * int((R["albedo"].get("shoreline") or {}).get("width_cells", 0))}}
    layer = None if args.rem else render.land_layer(R["albedo"].get("land_mode"), grid, params["sources"])   # the classes that colour the land
    if args.rem:                                             # the REM's colours and the value of the darkest
        PL = lidar["cfg"]["plate"]
        rem_g = grid["rem"]
        known = land & np.isfinite(rem_g) & (rem_g > 0)
        rem_hi = max(float(np.percentile(rem_g[known], PL["clip_percentile"])) if known.any() else 1.0, 0.5)
        rem_hi = min(rem_hi, float(PL.get("clip_m") or rem_hi))
    if not section and (side or str(camera_cfg.get("azimuth_deg", "auto")).lower() == "auto"):
        from pyproj import Geod
        shore, inland = ls.iloc[0], ls.iloc[-1]
        bearing, _, _ = Geod(ellps="WGS84").inv(float(inland.lon), float(inland.lat), float(shore.lon), float(shore.lat))
        snap = float(camera_cfg.get("azimuth_snap_deg", 90) or 0)
        snapped = lambda a: (round(a / snap) * snap) % 360 if snap else a % 360
        front_az = snapped(bearing) if str(camera_cfg.get("azimuth_deg", "auto")).lower() == "auto" \
            else float(camera_cfg["azimuth_deg"])
        if side:
            # the plate-edge bearing that lays the path out left to right (land left where the geometry allows)
            dx = float(prof.x.iloc[-1] - prof.x.iloc[0])
            dz = -float(prof.y.iloc[-1] - prof.y.iloc[0])
            if camera_cfg.get("side_azimuth_deg") is not None:
                choice = {"azimuth_deg": float(camera_cfg["side_azimuth_deg"]), "lr": float("nan")}
            else:
                cands = (0.0, 90.0, 180.0, 270.0) if snap else tuple((bearing + d) % 360 for d in (0, 90, 180, 270))
                choice = render.side_view_azimuth(dx, dz, bearing, cands)
            az = choice["azimuth_deg"]
            rotated = abs((az - front_az + 180) % 360 - 180) > 1
            log(f"camera azimuth {az:.0f} deg (side view; the path runs {choice['lr']:+.2f} along the viewer's right"
                + ("" if rotated else "; this is the front view, which already lays the transect out left to right") + ")")
        else:
            az = front_az
            log(f"camera azimuth {az:.0f} deg (seaward bearing {bearing % 360:.0f} deg of the land transect)")
        camera_cfg["azimuth_deg"] = float(az)
    view_tag = {"front": "", "side": "_side", "section": "_section"}[args.view]
    if str(R["sun"].get("azimuth_deg", "auto")).lower() == "auto":
        R["sun"]["azimuth_deg"] = (float(camera_cfg["azimuth_deg"]) + float(R["sun"].get("offset_from_camera_deg", -55))) % 360
    if rotated and isinstance(R.get("side_overrides"), dict):
        C.deep_update(R, R["side_overrides"])
    q = R["quality"][args.quality]
    size, frames = (int(q["size"][0]), int(q["size"][1])), int(q["frames"])
    W, H = size
    exag = float(R["exaggeration"])
    sea_f = float(R.get("sea_exaggeration_factor", 1.0))
    B = R.get("block") or {}
    pad = int(B.get("pad_cells", 0) or 0)
    top_z = float(z[land].max()) if land.any() else 0.0
    base_z = B.get("base_depth_m")
    if base_z is None:
        base_z = math.floor((float(z.min()) - 25.0) / 50.0) * 50.0
    base_z = float(base_z)
    cap = float(R.get("max_block_height_frac", 0) or 0)
    if cap > 0:                                              # scale both exaggerations down when the block would be taller than
        height = exag * max(top_z, 0.0) + exag * sea_f * max(-base_z, 0.0)   # `cap` x the plate's shorter side (deep fjords
        limit = cap * min(meta["width"], meta["height"]) * meta["cell_m"]    # close to the shore); a section: x its front
        if section:
            limit = cap * sec["length_m"]
        if height > limit:
            exag = max(1.0, math.floor(exag * limit / height * 10) / 10)   # one decimal; the sea factor (land/sea ratio) stays
            log(f"block {height / 1000:.1f} km tall against a {limit / cap / 1000:.1f} km plate: "
                f"exaggeration reduced to x{exag:g} on land, x{exag * sea_f:g} at sea")
    tall = float((params["events"].get("site_block") or {}).get("max_height_frac", 0) or 0) if tcfg.get("site") else 0.0
    if tall > 0 and section:                                 # a site's own block over deep water (a station off the shelf): the land's
        room = tall * sec["length_m"] - exag * max(top_z, 0.0)   # scale stays at 1 or more, the sea's shrinks, under 1 where it must,
        if exag * sea_f * max(-base_z, 0.0) > room:          # until the block is no taller than `tall` x its front
            sea_scale = max(0.1, math.floor(room / max(-base_z, 1.0) * 10) / 10)
            sea_f = sea_scale / exag
            log(f"a site's block over {-base_z:.0f} m of water on a front of {sec['length_m'] / 1000:.1f} km: the sea is drawn at x{sea_scale:g}"
                + (" (flatter than true)" if sea_scale < 1 else ""))
    cache_tag = args.tag + ("_lidar" if lidar else "")       # a render from the lidar has its own cache; the figure's name is the view's
    cache = derived / f"render_{args.quality}{view_tag}{cache_tag}.npz"
    cam_file = derived / f"camera_{args.quality}{view_tag}{cache_tag}.json"
    stamp = json.loads(json.dumps(meta.get("axes")))         # the section's cut, as it comes back from the camera file

    saved = json.loads(cam_file.read_text()) if args.recompose and cache.exists() and cam_file.exists() else None
    if saved is not None and (saved.get("axes") != stamp or saved.get("cells", [meta["width"], meta["height"]]) != [meta["width"], meta["height"]]):
        log(f"{cache.name} was rendered for another cut: rendering again")
        saved = None
    if saved is not None:
        data = np.load(cache)
        rgba, depth = data["rgba"], data["depth"]
        cut = data["cut"] if "cut" in data.files else None
        camera = {k: saved[k] for k in ("model", "origin", "look_at", "up", "fov_y")}
        exag, sea_f, pad, base_z = saved.get("exaggeration", exag), saved.get("sea_factor", sea_f), \
            saved.get("pad", pad), saved.get("base_z", base_z)
        if "azimuth_deg" in saved:
            camera_cfg["azimuth_deg"] = float(saved["azimuth_deg"])
        log(f"reusing {cache.name}")
    else:
        cut_rgb = C.hex_to_rgb(B.get("cut_face_color", "#c9bfae"))
        albedo = render.make_albedo(z, land, albedo_cfg, layer)
        if args.rem:                                         # the land by its height above the nearest water
            rem_rgb = rem_mod.ramp(rem_mod.ramp_t(rem_g, rem_hi, PL["low_scale_m"], PL.get("gamma", 0.5)), PL["ramp"])
            rem_rgb[rem_g < 0] = C.hex_to_rgb(PL["below"])
            paint = land & np.isfinite(rem_g)
            albedo[paint, :3] = render.srgb_to_linear(rem_rgb[paint])
        z_render = render.exaggerate_sea(z, sea_f)
        if pad > 0:
            z_render, albedo = render.pad_block(z_render, albedo, pad, base_z * sea_f, cut_rgb)
        log(f"{W}x{H} px, {frames} frames, {z_render.shape[1]}x{z_render.shape[0]} cells, exaggeration x{exag:g} "
            f"(sea x{exag * sea_f:g}), block base {base_z:g} m")
        res = render.render_plate(z_render, albedo, cell_m=meta["cell_m"], size_px=size, frames=frames,
                                  camera_cfg=R["camera"], sun_cfg=R["sun"], exaggeration=exag,
                                  env_intensity=R["env_intensity"], tile=int(R["tile_px"]),
                                  albedo_sampling=R["albedo_sampling"], turbidity=R["turbidity"], seed=int(R["seed"]),
                                  earth_model=R.get("earth_model"), refraction_model=R.get("refraction_model"), log=log)
        rgba, depth, camera = res["rgba"], res["depth"], res["camera"]
        cut_lin = render.srgb_to_linear(cut_rgb)
        cut = np.all(np.abs(res["albedo"] - cut_lin[None, None, :]) < 0.005, axis=-1) if pad > 0 else np.zeros(depth.shape, bool)
        np.savez_compressed(cache, rgba=rgba, depth=depth, cut=cut)
        cam_file.write_text(json.dumps({**camera, "size": size, "exaggeration": exag, "sea_factor": sea_f, "pad": pad,
                                        "base_z": base_z, "azimuth_deg": float(camera_cfg["azimuth_deg"]), "axes": stamp,
                                        "cells": [meta["width"], meta["height"]]}, indent=2))
        log(f"rendered in {res['seconds']:.0f} s; misses {np.isnan(depth).mean():.1%} of the frame")
    rgba, depth, cut, holes = render.fill_pinholes(rgba, depth, cut)   # rays that slipped through the block
    if holes:
        log(f"{holes} pinhole pixels inside the block filled from their neighbours")

    page_style = R["page"]
    paper = (R.get("paper") or {}) if args.paper else None     # the panel for a figure
    callouts = paper is not None or bool(page_style.get("callouts"))
    background = paper.get("background", "#ffffff") if paper is not None else page_style["background"]
    rgb = rgba[..., :3]
    zoom = float(paper.get("zoom", 1.0)) if paper is not None else 1.0
    base_draw, depth_step, base_tick = base_z, None, None      # the base the block is drawn with, and its axis below sea level
    if HB is not None:                                         # rays that slipped over a cut's top stand on the wall
        depth, mended = render.mend_walls(depth, cut)
        if mended:
            log(f"{mended} wall pixels with the depth of a hit behind the wall mended")
    U = HB.get("underground") if HB is not None else None
    if U and pad > 0:                                          # less ground under a shallow sea: the block is cut off higher
        corner = render.front_left_corner(meta, pad, float(camera_cfg["azimuth_deg"]), 2.0 * fine)
        ends = render.world_to_pixel(np.array([[corner[0], float(render.world_y(v, exag, sea_f)), corner[1]] for v in (0.0, -1.0)]), camera, W, H)
        px_m = float(np.hypot(ends["px"][1] - ends["px"][0], ends["py"][1] - ends["py"][0]))   # page pixels to a metre of depth, at the axis
        deepest = max(-float(z.min()), 0.0)
        ground = max(float(U.get("share", 0.5)) * deepest, float(U.get("min_px", 30)) * W / 3840.0 * zoom / px_m)
        wanted = math.floor(-(deepest + ground) / 5.0) * 5.0
        if wanted > base_z:
            base_draw = wanted
            depth, cut, gone = render.trim_base(depth, cut, camera, float(render.world_y(base_draw, exag, sea_f)))
            gap = float(U.get("tick_px", 26)) * W / 3840.0 * zoom / px_m      # the least depth between two ticks' labels
            depth_step = next((float(v) for v in (5, 10, 25, 50, 100, 250, 500, 1000) if v >= gap), 1000.0)
            base_tick = gap
            log(f"the sea is {deepest:.0f} m deep at most: the block is drawn down to {base_draw:g} m, not to the render's {base_z:g} m "
                f"({ground:.0f} m of ground under the deepest floor; {gone} wall pixels taken away)")
    if HB is not None and HB.get("ground"):                    # the cut's ground in one solid brown, whatever the render gave the walls
        rgb = render.ground_tone(rgb, cut, HB["ground"])
    water = R.get("water") or {}
    if water.get("enabled", True):
        far = None
        if water.get("fill_far", True):                        # the sea up to the block's far faces
            depth, far = render.far_water(depth, camera, z, meta, base_z, exag, sea_f)
            cut = cut & ~far if cut is not None else None
        if HB is not None:                                     # a little of the colour of the sea floor's class in the sea over it
            sea = {**render.sea_layer(grid, SH), "strength": float(HB.get("strength", 0.4)), "fade": float(HB.get("fade", 0.0))}
        rgb = render.water_surface(rgb, depth, camera, meta, pad, exag, sea_f, R["sun"], water, cut=cut, far=far,
                                   seabed=sea if HB is not None else None)
        if HB is not None and HB.get("band") and cut is not None:   # the ground of the cut, just under the sea floor, in the class colours
            sea["band"] = {int(v[0]): render.soften_hex(v[2], HB["band"].get("soften", [1.0, 1.0])) for v in SH["classes"].values()}
            rgb = render.seabed_band(rgb, depth, camera, meta, z, cut, sea, exag, sea_f, HB["band"], scale=W / 3840.0 * zoom,
                                     y_base=float(render.world_y(base_draw, exag, sea_f)))
        if HB is not None and HB.get("floor_line") and cut is not None:   # the sea floor's line in the cut without the wall mask's pixel steps
            rgb = render.smooth_floor_line(rgb, depth, camera, meta, z, cut, exag, sea_f, reach=int(HB["floor_line"].get("reach_px", 6)))
    rgb = compose.key_background(np.dstack([rgb, rgba[..., 3]]), depth, background,
                                 shadow=float(paper.get("shadow", 0.0)) if paper is not None else 0.45)
    occupied0 = np.isfinite(depth)                             # the block on the page
    if paper is None:
        rgb = compose.vignette(rgb, float(page_style["vignette"]))
    else:                                                      # room under the block for the legend; cropped in the end
        extra = int(float(paper.get("extra_rows_frac", 0.4)) * H)
        rgb = np.concatenate([rgb, np.broadcast_to(np.rint(C.hex_to_rgb(background) * 255).astype(np.uint8), (extra, W, 3))])
        occupied0 = np.pad(occupied0, ((0, extra), (0, 0)))
    def project(points):
        return render.world_to_pixel(np.asarray(points, float), camera, W, H)

    EVENT_MAPS, ONCE = [], {}                                  # what each map of the event level shows, for its index; what every page of a block shares

    def draw_events(page, ev, whole, out_png) -> list:
        """The events of one map as marks on the block; returns their labels for the page (callouts): one label a type,
        on a map of the event level with the number of its events under it. An event
        stands at its own place: a triangle on the ground or on the sea surface, or (`mark: pin`, at sea) a ring at
        the surface with a line down to the floor and a dot at each depth. One up to `events.front_reach_m` in front
        of the cut is drawn in the cut face. One outside the block is a hollow triangle on the block's nearest edge on
        a map of the event level (its label says how far and which way) and is left out of a composite (`whole`)."""
        E = params["events"]
        x, y = to_block.transform(ev.lon.to_numpy(), ev.lat.to_numpy())
        at = events.place(x, y, meta, float(E["front_reach_m"]))
        rc = [np.clip(np.rint(at.row.to_numpy()).astype(int), 0, meta["height"] - 1), np.clip(np.rint(at["col"].to_numpy()).astype(int), 0, meta["width"] - 1)]
        ground, dry = z[rc[0], rc[1]].astype(float), land[rc[0], rc[1]]
        over, items, drawn_n = paper if paper is not None else page_style, [], 0
        for kind in events.order(params, ev.kind.unique()):
            st, top, edge = events.style(params, kind), None, None   # the marks of this type highest on the page: in the block, on its edge
            for i in np.flatnonzero((ev.kind == kind).to_numpy()):
                px_, py_ = float(at.x.iloc[i]), float(at.y.iloc[i])
                if not at.inside.iloc[i]:
                    if whole:
                        continue
                    pr = project(render.grid_to_world([px_], [py_], [max(ground[i], 0.0) + 1.0], meta, exag, sea_f))
                    page.marker(pr["px"][0], pr["py"][0], size=16, face="white", edge=st["color"], edge_width=2.5, shape="v")
                    if edge is None or at.off_m.iloc[i] < at.off_m.iloc[edge[2]]:
                        edge = (float(pr["px"][0]), float(pr["py"][0]), i)
                    continue
                elif st["mark"] == "pin" and not dry[i]:       # at sea: the ring at the surface, the line to the floor, a dot at each depth
                    deep = [min(d, -ground[i]) for d in ev.depths.iloc[i] if d > 0]
                    pr = project(render.grid_to_world([px_] * (2 + len(deep)), [py_] * (2 + len(deep)), [0.0, ground[i]] + [-d for d in deep],
                                                      meta, exag, sea_f))
                    page.segment(pr["px"][0], pr["py"][0], pr["px"][1], pr["py"][1], color=st["color"], width=3, ls=(0, (2, 2)), alpha=0.9)
                    page.marker(pr["px"][0], pr["py"][0], size=18, face="white", edge=st["color"], edge_width=2.5)
                    for k in range(len(deep)):
                        page.marker(pr["px"][2 + k], pr["py"][2 + k], size=float(over.get("cast_dot_px", 22)), face=st["color"], edge="white")
                else:                                          # on the ground, or on the sea surface
                    w = render.grid_to_world([px_], [py_], [ground[i] + 1.0 if dry[i] else 0.0], meta, exag, sea_f)
                    if kind == E["shoreline_water"] and not dry[i]:   # the shoreline water's triangle wholly on water, as on the site reports
                        spot = render.marker_on_water(w[0], land, meta, depth, camera, page.px(16), float(R.get("shore_water_search_m", 200)), cut=cut,
                                                      rim_cells=fine * (int((R["albedo"].get("shoreline") or {}).get("width_cells", 0)) + 2))
                        w = spot[0][None] if spot is not None else w
                    pr = project(w)
                    page.marker(pr["px"][0], pr["py"][0], size=16, face=st["color"], edge="white", shape="v")
                drawn_n += 1
                if top is None or pr["py"][0] < top[1]:
                    top = (float(pr["px"][0]), float(pr["py"][0]), i)
            mine = (ev.kind == kind).to_numpy()
            n_in, n_out = int(at.inside[mine].sum()), int((~at.inside[mine]).sum())
            if top is not None:
                items.append((top[0], top[1] - page.px(14), st["label"] if whole else f"{st['label']}\n{n_in} event{'s' if n_in != 1 else ''}", st["color"]))
            if edge is not None:                               # the events outside the block: how many, how far the nearest and which way
                far_ = float(at.off_m.iloc[edge[2]])
                where = (f"{far_ / 1000:.1f} km" if far_ >= 950 else f"{far_:.0f} m") + f" {at.towards.iloc[edge[2]]} of the block"
                count = f"{n_out} events, the nearest\n" if n_out > 1 else ("1 event\n" if top is None else "1 more\n")
                items.append((edge[0], edge[1] - page.px(14), (st["label"] + "\n" if top is None else "") + count + where, st["color"]))
        EVENT_MAPS.append({"file": str(out_png.relative_to(params["paths"]["output_dir"])), "events": len(ev), "samples": int(ev.n.sum()),
                           "in_block": int(at.inside.sum()), "moved_to_the_cut": int((at.moved_m > 0).sum()),
                           "moved_max_m": round(float(at.moved_m.max()), 0), "outside": int((~at.inside).sum()),
                           "outside_nearest_m": round(float(at.off_m[~at.inside].min()), 0) if (~at.inside).any() else ""})
        return items

    def compose_page(spec=None) -> None:
        """The page of the view. `spec`: a map of the event level or a composite (events.specs): its events are marked
        in the place of the land team's positions and the stations, and it is saved under its own name, PNG only."""
        nonlocal shallow, land_samples
        occupied = occupied0.copy()
        page = compose.Page(rgb, dpi=args.dpi, zoom=float(paper.get("zoom", 1.0)) if paper is not None else 1.0)
        rows_on, cols_on = np.flatnonzero(occupied.any(axis=1)), np.flatnonzero(occupied.any(axis=0))
        page.mark(cols_on[[0, -1]], rows_on[[0, -1]])

        def stand(items, top, under=()):                           # the labels on the page above the block (callouts)
            for name in page.callouts(items, occupied, top=top, under=under):
                log(f"WARNING: no room above the block for the label {name!r}: it covers the block")

        north_sign = None                                          # the panel's north arrow, drawn in its legend row
        band = [float(cols_on[0]), float(cols_on[-1]), float(rows_on[-1]) + page.px(40), False]   # under the block: left, right, the line's height, a scale bar there
        if not args.no_overlay:
            lift = 2.0 * exag   # metres above the surface so the path does not z-fight with the terrain
            world = render.grid_to_world(prof.x, prof.y, prof.z, meta, exag, sea_f)
            world[:, 1] += lift
            proj = project(world)
            # the section shows the land transect only: its marine legs run in front of the cut or along it
            drawn = prof.s.to_numpy() <= 0 if section else np.ones(len(prof), bool)
            kind, ratio = render.depth_kind(proj, depth, mask=drawn)
            log(f"depth AOV matches the {'ray distance' if kind == 'dist' else 'camera-axis depth'} "
                f"(median rendered/projected = {ratio:.4f}; 1.0000 means the overlay is calibrated)")
            vis = render.visible(proj, depth, kind)
            log(f"path: {vis[drawn].mean():.0%} of {int(drawn.sum())} points visible")

            # sea level along the walls, and the vertical axis at the south-west corner
            if pad > 0:
                az = float(camera_cfg["azimuth_deg"])
                wl = project(render.front_edge(meta, pad, az))
                wl_vis = render.visible(wl, depth, kind, rel_tol=0.03, miss_ok=True)
                page.polyline(wl["px"], wl["py"], wl_vis, color=B.get("waterline_color", "#2f6fa3"), width=3.0, occluded_alpha=0.0)
                A = B.get("axis") or {}
                ax_geo = render.depth_axis(meta, pad, base_draw, top_z, exag, sea_f,
                                           float(A.get("step_land_m", 100)), depth_step or float(A.get("step_sea_m", 50)), azimuth_deg=az, offset_cells=2.0 * fine,
                                           max_ticks=int(A.get("max_ticks", 8)), base_tick_m=base_tick)
                ln = project(ax_geo["line"])
                axis_col = A.get("color", page_style["text"])
                page.segment(ln["px"][0], ln["py"][0], ln["px"][1], ln["py"][1], color=axis_col, width=3)
                for pt, label in ax_geo["ticks"]:
                    t = project([pt])
                    page.segment(t["px"][0] - page.px(12), t["py"][0], t["px"][0], t["py"][0], color=axis_col, width=2.5)
                    page.text(t["px"][0] - page.px(18), t["py"][0], label.split()[0] if paper is not None else label,
                              size=26, color=axis_col, ha="right", va="center")
                top = project([ax_geo["line"][1]])
                page.text(top["px"][0] - page.px(14), top["py"][0] - page.px(40),
                          "m" if paper is not None else f"metres above /\nbelow sea level\n(x{exag:g} land, x{exag * sea_f:g} sea)",
                          size=26, color=page_style["text" if paper is not None else "muted"], ha="right", va="bottom", linespacing=1.15)
                if section:                                      # a scale along the foot of the cut (true along it only)
                    length = render.nice_length(float(S.get("scale_bar_frac", 0.25)) * sec["length_m"])
                    o, y_base = render.block_outline(meta, pad), float(render.world_y(base_draw, exag, sea_f))
                    bar = project([[x, y_base, o["z_south"]] for x in (o["x_east"] - length, o["x_east"], o["x_west"])])
                    y = float(bar["py"][:2].max()) + page.px(40)
                    band = [float(bar["px"][2]), float(bar["px"][0]), y, True]
                    bar = {k: bar[k][:2] for k in ("px", "py")}
                    page.segment(bar["px"][0], y, bar["px"][1], y, color=axis_col, width=3.5)
                    for x in bar["px"]:
                        page.segment(x, y - page.px(10), x, y + page.px(10), color=axis_col, width=3.5)
                    page.text(float(bar["px"].mean()), y + page.px(16), f"{length / 1000:g} km" if length >= 1000 else f"{length:g} m",
                              size=28, color=axis_col, ha="center", va="top")

            if HB is not None and HB.get("coastline"):           # the coastline as a chart draws it: a fine solid line along the land's edge
                CL = HB["coastline"]
                if "coast" not in ONCE:                       # the same lines on every page of this block
                    ONCE["coast"] = list(render.coastline(land, z, meta, exag, fine * float(CL.get("smooth_cells", 1.0)), float(CL.get("lift_m", 1.0)),
                                                          float(CL.get("min_length_m", 300.0))))
                for line in ONCE["coast"]:
                    shore = project(line)
                    page.polyline(shore["px"], shore["py"], render.visible(shore, depth, kind, rel_tol=float(CL.get("rel_tol", 0.004))),
                                  color=CL.get("color", page_style["text"]), width=float(CL.get("width", 2.4)), occluded_alpha=0.0)
            over = paper if paper is not None else page_style    # what stands on this page besides the samples
            if paper is not None and paper.get("compass"):       # true north at the shoreline position, for the viewer
                to_grid = Transformer.from_crs("EPSG:4326", meta["crs"], always_xy=True)
                lon, lat = anchor
                (x_, xn), (y_, yn) = to_grid.transform([lon, lon], [lat, lat + 0.01])
                north = np.array([xn - x_, yn - y_]) / math.hypot(xn - x_, yn - y_)
                step = np.array([[0.0, 0.0], [north[1], -north[0]], north]) * 100.0   # the place, 100 m east of it, 100 m north
                g = render.grid_to_world(x_ + step[:, 0], y_ + step[:, 1], np.zeros(3), meta, exag, sea_f)
                g[:, [0, 2]] -= g[0, [0, 2]]                     # the same steps at the middle of the block: off it the
                g = project(g)                                   # perspective leans every line into the scene towards the middle
                north_sign = {"east": (g["px"][1] - g["px"][0], g["py"][1] - g["py"][0]),
                              "north": (g["px"][2] - g["px"][0], g["py"][2] - g["py"][0]),
                              "radius": float(paper["compass"].get("radius_px", 44))}
                if paper["compass"].get("flat"):                 # on the plane of the water, in the band under the block
                    band[1] = compose.draw_compass_flat(page, band[1] - page.px(50 if band[3] else 0), band[2] + page.px(15),
                                                        north_sign["east"], north_sign["north"], page_style,
                                                        north_sign["radius"]) - page.px(50)
                    north_sign = None
            if paper is not None and paper.get("depth_bar") == "band":   # the depth bar in that band too, from the block's left
                compose.draw_depth_strip(page, band[0], band[1], band[2], (render.sea_legend_gradient(
                    R["albedo"]["sea"], 0.0, math.floor(float(z.min()) / 25) * 25, water), 0.0, math.floor(float(z.min()) / 25) * 25), page_style)
            if over.get("draw_path", True):
                page.polyline(proj["px"][drawn], proj["py"][drawn], vis[drawn], color=page_style["path"], width=5)

            if spec is not None:                                 # the events of a map of the event level, or all of a site's
                items, pinned, cast_drawn, station_name, soil = draw_events(page, spec["events"], spec["whole"], spec["out"]), [], False, "", land_samples.iloc[:0]
                short_of = dict(over.get("labels") or {})
            else:
                pins, items, pinned, cast_drawn = [], [], [], False  # items: labels that stand off the block (callouts); pinned: the stations drawn
                station_name = str(over.get("station_name", "Tara"))
                by_id = over.get("station_label") == "id"            # the label over a pin is the station's id (TE_067)
                short_of = {"soil": "soil\ntransect", "sediment": "shoreline\nsediment", "shore_water": "shallow\nwater",
                            **(over.get("labels") or {})}            # the panel's labels of the land team's steps
                outside = lambda p: max(abs(p[0, 0]) / meta["width"], abs(p[0, 2]) / meta["height"]) > 0.5 * meta["cell_m"]
                for _, st in stations.iterrows():
                    casts = P.casts_of(st.cast_depths_m)
                    if over.get("drop_zero_casts"):                  # a cable_out of 0 (a net towed at the surface) is no sampling depth
                        casts = [d for d in casts if d > 0]
                    pts = render.grid_to_world([st.x] * (2 + len(casts)), [st.y] * (2 + len(casts)),
                                               [0.0, float(st.z_grid)] + [-d for d in casts], meta, exag, sea_f)
                    if outside(pts):
                        log(f"{st.alias} lies outside the block: not drawn")
                        continue
                    pr = project(pts)
                    v = render.visible(pr, depth, kind, rel_tol=0.03, miss_ok=True)
                    sx, sy, fx, fy = pr["px"][0], pr["py"][0], pr["px"][1], pr["py"][1]
                    # the pin: sea level (hollow circle) -> sampling depth (filled) -> sea floor (square)
                    page.segment(sx, sy, fx, fy, color=page_style["station"], width=3, ls=(0, (2, 2)), alpha=0.9 if v[1] else 0.4)
                    sb = over.get("seabed_sounding")
                    if sb:                                           # no square: the depth of the sea floor as a chart sounding (sloping figures) under
                        rec = float(st.bathymetry_m) if sb.get("value", "recorded") == "recorded" and np.isfinite(st.bathymetry_m) else -float(st.z_grid)
                        low = any(0 <= y_ - fy < page.px(90) for y_ in pr["py"][2:])   # the pin's foot, on the ground's side; beside it where a dot stands there
                        foot = project(render.grid_to_world([st.x], [st.y], [base_draw], meta, exag, sea_f))["py"][0] - fy   # the ground under the foot, in pixels
                        drop = min(page.px(34), max(0.5 * float(foot), page.px(16)))   # in the middle of a thin ground
                        r_, c_ = int(np.clip(fy + drop, 0, page.h - 1)), int(np.clip(fx, 0, page.w - 1))
                        on_block = bool(occupied[r_, c_])            # under a thin block the figure stands on the page: dark there
                        page.soundings(fx - page.px(22) if low else fx, fy + drop, [rec], size=float(sb.get("size", 30)),
                                       color=sb.get("color", "#ffffff") if on_block else page_style["text"],
                                       halo=sb.get("halo", "#43301f") if on_block else "white", italic=True, align="right" if low else "center")
                    elif over.get("seabed_square", True):            # (a panel may leave the pin's foot bare: the dashed line ends on the floor)
                        page.marker(fx, fy, size=16, face="white", edge=page_style["station"], edge_width=2.5, shape="s")
                    page.marker(sx, sy, size=18, face="white", edge=page_style["station"], edge_width=2.5)
                    for i, d in enumerate(casts):
                        page.marker(pr["px"][2 + i], pr["py"][2 + i], size=float(over.get("cast_dot_px", 22)), face=page_style["station"], edge="white")
                    if casts and over.get("soundings") and sb:       # the sampling depths as soundings beside their dots (dots that touch share one)
                        cy, groups = pr["py"][2:], []
                        for i in np.argsort(cy):
                            if groups and cy[i] - cy[groups[-1][-1]] < page.px(34):
                                groups[-1].append(i)
                            else:
                                groups.append([i])
                        for g in groups:
                            page.soundings(pr["px"][2] + page.px(22), float(np.mean(cy[g])), [casts[i] for i in g],
                                           size=float(over["soundings"].get("size", 30)), color=page_style["station"])
                    elif casts and over.get("soundings"):            # ... or all beside the sea-floor square
                        page.soundings(fx + page.px(22), fy, casts, size=float(over["soundings"].get("size", 30)), color=page_style["station"])
                    elif casts and over.get("cast_labels"):          # the depths beside their dots; dots that touch share a label
                        from matplotlib import patheffects as pe
                        cy, groups = pr["py"][2:], []
                        for i in np.argsort(cy):
                            if groups and cy[i] - cy[groups[-1][-1]] < page.px(30):
                                groups[-1].append(i)
                            else:
                                groups.append([i])
                        for g in groups:
                            ds = sorted({round(casts[i], 1) for i in g})
                            page.text(pr["px"][2] + page.px(24), float(np.mean(cy[g])),
                                      (", ".join(f"{d:g}" for d in ds) if len(ds) <= 3 else f"{ds[0]:g}-{ds[-1]:g}") + " m",
                                      size=24, color=page_style["station"], ha="left", va="center",
                                      path_effects=[pe.withStroke(linewidth=page.pt(5), foreground="white", alpha=0.85)])
                    cast_drawn = cast_drawn or bool(casts)
                    depth_txt = P.floor_label(st)
                    cast_txt = ("sampled at " + ", ".join(f"{d:g}" for d in casts) + " m") if casts else ""
                    label = "\n".join(t for t in (P.station_title(st), cast_txt, depth_txt, f"{int(st.n_samples)} samples") if t)
                    pins.append((sx, sy))
                    pinned.append(str(st.alias))
                    if callouts:                                     # the panel says "Tara Europa", a word to a line; which station is in its key
                        items.append((sx, sy - page.px(12), (str(st.alias) if by_id else station_name.replace(" ", "\n")) if paper is not None else label,
                                      page_style["station"]))
                    elif rotated:                                    # the sea is on the right: label beside the pin, on the water
                        lab = page.text(sx + page.px(34), sy, label, size=34, color=page_style["station"], ha="left",
                                        va="center", linespacing=1.15, weight="bold")
                        if lab.get_window_extent(page.fig.canvas.get_renderer()).x1 > W - page.px(40):
                            lab.set_ha("right")                      # off the right edge (Pisa 4 side): the other side of the pin
                            lab.set_x(sx - page.px(34))
                    else:
                        ha = "right" if sx > 0.72 * W else "left"    # near the right edge: label on the water side
                        below = sy < 0.42 * H                        # a pin high in the frame: label under it, off the land behind
                        page.text(sx + page.px(30) * (1 if ha == "left" else -1), sy + page.px(40) * (1 if below else -0.75), label,
                                  size=34, color=page_style["station"], ha=ha, va="top" if below else "bottom",
                                  linespacing=1.15, weight="bold")

                # the land team: soil positions, the shoreline sediment and the shallow water sampled there, as triangles
                pts = render.grid_to_world(land_samples.x, land_samples.y, land_samples.ground + 1.0, meta, exag, sea_f)
                inside = (np.abs(pts[:, 0]) <= 0.5 * meta["width"] * meta["cell_m"]) & (np.abs(pts[:, 2]) <= 0.5 * meta["height"] * meta["cell_m"])
                if not inside.all():                                 # a section too shallow for a far position (Ancona 2's lie 2.3 km inland)
                    log(f"WARNING: {int((~inside).sum())} of {len(inside)} land positions lie outside the block: not drawn")
                    land_samples, pts = land_samples[inside], pts[inside]
                pr = project(pts)
                sed = (land_samples.medium == "sediment").to_numpy()
                sed_col, water_col = page_style.get("sediment", page_style["sample"]), page_style.get("shore_water", page_style["sample"])
                for i in np.argsort(sed, kind="stable"):             # the sediment over the soil positions
                    page.marker(pr["px"][i], pr["py"][i], size=16, face=sed_col if sed[i] else page_style["sample"], edge="white", shape="v")
                if shallow:
                    wp = render.grid_to_world([shallow["x"]], [shallow["y"]], [0.0], meta, exag, sea_f)
                    if outside(wp):
                        log("the shallow water samples lie outside the block: not drawn")
                        shallow = None
                    else:                                            # the triangle stands wholly on water, as near as that allows
                        reach = float(R.get("shore_water_search_m", 200))
                        spot = render.marker_on_water(wp[0], land, meta, depth, camera, page.px(16), reach, cut=cut,
                                                      rim_cells=fine * (int((R["albedo"].get("shoreline") or {}).get("width_cells", 0)) + 2))
                        if spot is not None:
                            wp = spot[0][None]
                            log(f"shallow water samples: marker {spot[1]:.0f} m from the recorded place, " +
                                ("where it stands on water" if spot[2] else f"on the nearest sea cell (no room on water within {reach:g} m)"))
                        else:
                            log(f"shallow water samples: no sea cell within {reach:g} m, marker at the recorded place")
                        wp = project(wp)
                        page.marker(wp["px"][0], wp["py"][0], size=16, face=water_col, edge="white", shape="v")
                soil = land_samples[~sed]
                soil_label = (f"{tcfg['land_site']} soil transect\n{len(soil)} positions, "
                              f"{soil.shore_distance_m.min():g}-{soil.shore_distance_m.max():g} m from the shore") if len(soil) else ""
                if callouts:                                         # each from its marker highest on the page
                    for mask, text, short, colour in (
                            (~sed, soil_label, short_of["soil"], page_style["sample"]),
                            (sed, f"shoreline sediment\n{int(land_samples.n_samples[sed].sum())} samples", short_of["sediment"], sed_col)):
                        if mask.any():
                            i = int(np.flatnonzero(mask)[np.argmin(pr["py"][mask])])
                            items.append((pr["px"][i], pr["py"][i] - page.px(14), short if paper is not None else text, colour))
                    if shallow:
                        items.append((wp["px"][0], wp["py"][0] - page.px(14), short_of["shore_water"] if paper is not None else
                                      f"shallow water {shallow['depth_min_m']:g}-{shallow['depth_max_m']:g} m\n{shallow['n_samples']} samples", water_col))
                elif len(soil):
                    i = int(np.argmax(np.asarray(land_samples.shore_distance_m)))   # the inland-most position
                    crowded = any(abs(px - pr["px"][i]) < 0.25 * W and abs(py - pr["py"][i]) < 0.16 * H for px, py in pins)
                    renderer, margin = page.fig.canvas.get_renderer(), page.px(40)
                    avoid = [t.get_window_extent(renderer) for t in page.ax.texts]   # station labels, the axis and its title
                    x, y = pr["px"][i], pr["py"][i]
                    above = (x, y - page.px(44), "center", "bottom")
                    # beside the markers on the land when the land is on the left (or a station pin is close by), else
                    # above the inland-most position; then below it; the first spot inside the frame that covers no
                    # other label wins (Riga 1 side ran off the frame, Galway 2 side covered TE_076), else above
                    spots = ([(x - page.px(34), y, "right", "center")] if rotated or crowded else []) + \
                        [above, (x, y + page.px(44), "center", "top"), above]
                    lab = page.text(x, y, soil_label, size=34, color=page_style["sample"], linespacing=1.15, weight="bold")
                    for px_, py_, ha_, va_ in spots:
                        lab.set_position((px_, py_))
                        lab.set_ha(ha_)
                        lab.set_va(va_)
                        box = lab.get_window_extent(renderer)
                        if box.x0 >= margin and box.x1 <= W - margin and not any(box.overlaps(b) for b in avoid):
                            break
                    if ha_ == "center":                              # kept inside the frame
                        lab.set_x(px_ + max(margin - box.x0, 0.0) - max(box.x1 - (W - margin), 0.0))
            renderer = page.fig.canvas.get_renderer()
            if callouts:                                         # on the page above the block; the axis texts count as taken
                for t in page.ax.texts:
                    b = t.get_window_extent(renderer)
                    occupied[max(int(page.h - b.y1), 0):int(page.h - b.y0) + 1, max(int(b.x0), 0):int(b.x1) + 1] = True
                if paper is not None:
                    stand(items, 0.0)
            for t in page.ax.texts:                              # a label off the page is a placement bug: say so
                box = t.get_window_extent(renderer)
                if box.x0 < 0 or box.x1 > page.w or box.y0 < 0 or box.y1 > page.h:
                    log(f"WARNING: label {t.get_text().splitlines()[0]!r} runs off the frame")

        lo_sea = math.floor(float(z.min()) / 25) * 25
        hi_land = max(25.0, math.ceil(top_z / 25) * 25)
        note = f"Vertical exaggeration x{exag:g} on land" + (f", x{exag * sea_f:g} below sea level" if sea_f != 1 else "") \
            + f". Block base {base_draw:g} m. Grid {meta['cell_m']:.3g} m, {meta['crs']}."
        if section:
            at = {"end": "the end of the path"}.get(about[sec["pivot"]], about[sec["pivot"]])
            note = (f"The cut runs {sec['pivot_m']:.0f} m in front of {at} and {sec['room_m']:.0f} m in front of the land team's "
                    f"positions ({tcfg['land_site']}). ") + note
        legend = {"land": (render.legend_gradient(R["albedo"]["land"], 0.0, hi_land), 0.0, hi_land),
                  "sea": (render.sea_legend_gradient(R["albedo"]["sea"], 0.0, lo_sea, water), 0.0, lo_sea),
                  "note": note,
                  "symbols": [("Tara station: sea level, sampling depth, sea floor", "pin", page_style["station"]),
                              ("soil sampling position", "v", page_style["sample"])]}
        if (land_samples.medium == "sediment").any():
            legend["symbols"].append(("shoreline sediment", "v", page_style.get("sediment", page_style["sample"])))
        if shallow and not args.no_overlay:
            legend["symbols"].append((f"shallow water at the shoreline, {shallow['depth_min_m']:g}-{shallow['depth_max_m']:g} m",
                                      "v", page_style.get("shore_water", page_style["sample"])))
        caption = []
        if paper is not None and not args.no_overlay and spec is None:   # the panel's keys: the site's name over the samples marked in the block,
            signs = [(name, "v", page_style.get(style, page_style["sample"])) for name, style, there in (
                ("soil", "sample", (land_samples.medium != "sediment").any()),
                ("shoreline sediment", "sediment", (land_samples.medium == "sediment").any()),
                ("shallow water", "shore_water", bool(shallow))) if there and paper.get("key_samples", True)]
            legend["keys"] = [(f"{tcfg['title']} ({tcfg['land_site']})", signs)]
            country = str(sites.load_sites(params).country.get(tcfg["land_site"], ""))
            legend["key_sub"] = country if country not in ("", "nan", "None") else None   # under the site's name
            if not paper.get("key_site", True):                    # no site name or country on the panel: the signs alone, if any
                legend["keys"], legend["key_sub"] = ([("", signs)] if signs else []), None
            figures = bool(paper.get("soundings") and paper.get("seabed_sounding"))   # the pin's depths stand on the block as chart soundings
            if pinned and paper.get("key_station", True):          # ... the station over the marks of its pin, as the block draws them,
                marks = [("sea surface", "ring", page_style["station"])]
                if figures:
                    marks += [("sampling depth (m)", "dot_figure", page_style["station"])] * cast_drawn
                    marks.append(("sea floor depth (m)", "floor_figure", (paper["seabed_sounding"].get("color", "#ffffff"),
                                                                          paper["seabed_sounding"].get("halo", "#43301f"))))
                else:
                    marks += [("sampling depth", "dot", page_style["station"])] * cast_drawn
                    marks += [("sea floor", "square", page_style["station"])] * bool(paper.get("seabed_square", True))
                legend["keys"].append((station_name + (" station " if len(pinned) == 1 else " stations ") + ", ".join(pinned), marks))
            ST = paper.get("soil_table")
            if ST and len(soil):                                   # under the site's name: how far from the shore and how high its soil positions lie
                if "elevation_m" not in soil.columns:              # the samples' own elevation (a table written before it was read has none)
                    soil = soil.merge(sites.load_land_positions(params, tcfg["land_site"])[["context", "shore_distance_m", "elevation_m"]],
                                      on=["context", "shore_distance_m"], how="left")
                high = soil.elevation_m.where(soil.elevation_m.notna() & (ST.get("value", "recorded") == "recorded"), soil.ground.round())
                order = np.argsort(soil.shore_distance_m.to_numpy(), kind="stable")
                legend["table"] = {"kind": "v", "colour": page_style["sample"], "name": short_of["soil"].replace("\n", " "),
                                   "head": ["from shore (m)", "altitude (m)"],
                                   "rows": [(float(soil.shore_distance_m.iloc[i]), float(high.iloc[i])) for i in order]}
                log("soil positions, from the shore / altitude (m): " + ", ".join(f"{d:g} / {a:g}" for d, a in legend["table"]["rows"])
                    + ("" if soil.elevation_m.notna().all() or ST.get("value", "recorded") != "recorded" else
                       f" ({int(soil.elevation_m.isna().sum())} without a recorded elevation: the grid's height)"))
            if (figures and pinned) or legend.get("table"):        # ... and what the figures are: "12" with a small "5" = 12.5 m
                note = (f"= {compose.FIGURE_SIGNS['figure']:g} m", "figure", page_style["text"])
                if len(legend["keys"]) > 1:
                    legend["keys"][-1][1].append(note)
                elif legend.get("table"):
                    legend["table"]["after"] = [note]
                elif legend["keys"]:
                    legend["keys"][0][1].append(note)
            L = paper.get("locator")
            if L and not params["paths"]["basemap"].exists():
                log(f"{params['paths']['basemap']} is missing (scripts/04_get_basemap.py fetches it): the panel has no locator map")
            elif L:                                                # ... and before them a small map of Europe with the site
                dot = Transformer.from_crs("EPSG:4326", L["crs"], always_xy=True).transform(*anchor)
                legend["locator"] = {"land": terrain.read_countries(params["paths"]["basemap"], L["crs"], L["extent"],
                                                                    L["clip_lonlat"], L.get("exclude")),
                                     "extent": L["extent"], "dot": dot, "colors": L["colors"]}
                caption = [f"Locator map: {params['sources']['basemap']['citation']}"]
        credits = [f"Land: {params['sources']['dem']['citation']}"]
        if lidar:                                                # the land is the lidar's
            credits = [f"Land: {lidar['citation']}; heights: {lidar['datum']}; elsewhere {params['sources']['dem']['citation']}"]
        if args.rem:
            credits.append("Land colour: relative elevation, the height above the nearest water (Copernicus Coastal Zones 2018 water; "
                           "inverse-distance water surface as in forge3d's REM example)")
            frac = np.linspace(0, 1, 256)
            legend["land"] = (rem_mod.ramp(0.93 - 0.90 * frac, PL["ramp"])[None], 0.0, rem_hi)
            legend["land_title"] = "Height above the nearest water (m)"
            legend["land_ticks"] = [(float(rem_mod.ramp_frac(v, rem_hi, PL["low_scale_m"], PL.get("gamma", 0.5))), f"{v:g}")
                                    for v in (0, 1, 2, 5, 10) if v < 0.8 * rem_hi] + [(1.0, f"{rem_hi:.0f}+")]
        if layer:
            what, product = {"coastal_zones": ("Land cover / land use", "Copernicus Coastal Zones 2018"),
                             "landcover": ("Land cover", "ESA WorldCover 2021")}[layer["key"]]
            present = [c for c, f in sorted(layer["fractions"].items(), key=lambda kv: -kv[1]) if c in layer["labels"] and f >= 0.01]
            shown = present[:int(R["albedo"].get("legend_max_classes", 12))]
            legend["classes"] = [(layer["labels"][c], tuple(float(v) for v in layer["colours"][c])) for c in shown]
            legend["classes_title"] = what if paper is not None else \
                f"{what} ({product}" + (f", the {len(shown)} largest classes)" if len(shown) < len(present) else ")")
            credits.append(f"{what}: {layer['citation']}")
        if not land.any():                                       # a block of open sea: no land, no legend of it
            legend.pop("land", None)
        credits.append(f"Sea floor: {params['sources']['bathymetry']['citation']}")
        if HB is not None and water.get("enabled", True):          # the classes of the block's sea floor, the largest first
            present = [c for c, f in sorted(sea["fractions"].items(), key=lambda kv: -kv[1]) if f >= 0.01]
            shown = present[:int(HB.get("legend_max_classes", 10))]
            shown = [c for c in shown if c in sea["seen"]]         # a class under water that is seen from above
            rgb_of = lambda v: tuple(float(x) for x in v)          # a class as the block shows it: the sea over it, and before
            legend["sea_classes"] = [(sea["labels"][c], (rgb_of(sea["band"][c]), rgb_of(sea["seen"][c])) if c in sea.get("band", {})
                                      else rgb_of(sea["seen"][c])) for c in shown]   # that half, where the cut has the band, the band's colour
            if any(c in sea.get("band", {}) for c in shown):       # what the two halves of a swatch are
                legend["sea_classes_sub"] = "sea floor in the cut | the sea over it"
            legend["sea_classes_title"] = "Seabed habitat" if paper is not None else \
                "Seabed habitat (EUSeaMap 2025, MSFD broad habitat types" + (f", the {len(shown)} largest)" if len(shown) < len(present) else ")")
            credits.append(f"Seabed habitat: {sea['citation'] if paper is not None else SH['credit']}")   # a page has room for the short form only
            log("seabed habitats: " + ", ".join(f"{sea['labels'][c]} {sea['fractions'][c]:.0%}" for c in present))
        credits.append("Samples: TREC (EMBL) data portal. Rendered with forge3d.")
        kind = ("_site-reports" if args.site_report else "_paper") if paper is not None else ""
        out_png = spec["out"] if spec is not None else \
            out / f"{stem}_block_{args.quality}{view_tag}{args.tag}{'_habitats' if HB is not None else ''}{kind}.png"
        if paper is None:
            head = compose.draw_furniture(page, title=tcfg["title"], subtitle=tcfg.get("subtitle", ""), credits=credits,
                                          legend=legend, style=page_style)
            if callouts and not args.no_overlay:                   # once the head of the page is there: the labels stay under it
                stand(items, page.px(float(page_style.get("callouts_top_px", 400))), head)
        elif paper.get("legend", True):                            # the locator, the keys, the classes and the depth bar
            x0, _, x1, y1 = page.extent()                          # under the drawing, from its left edge
            if paper.get("depth_bar") == "band":                   # the depth bar stands under the block already
                legend["sea"] = None
            if paper.get("legend_head"):                           # the locator and the keys in a row of their own, the classes under it
                head = {k: legend.pop(k) for k in ("locator", "keys", "key_sub", "table") if legend.get(k)}
                if head:
                    head["keys_across"] = True                     # each key a column: the site with its soil positions, the station
                    tall = [len(signs) + (k == 0 and "table" in head) * (1 + len(head["table"]["rows"]) + len(head["table"].get("after") or []))
                            for k, (_, signs) in enumerate(head.get("keys") or [])]
                    rows = max(tall + [3])
                    end = compose.draw_legend(page, head, page_style, x0, y1 + page.px(238 + 44 * (rows - 4)), rows=rows)
                    if end > page.w - page.px(30):
                        log("WARNING: the legend's first row (locator and keys) is wider than the frame: its right end is cut")
                    y1 = page.extent()[3]
            need = sum(len(signs) for _, signs in legend.get("keys") or []) + len(legend.get("keys") or [0]) - 1   # the keys' rows
            if paper.get("keys_across"):                           # the keys side by side: the longest one's rows
                legend["keys_across"] = True
                need = max([len(signs) for _, signs in legend.get("keys") or []] + [0])
            if north_sign:
                legend["compass"] = north_sign
            first = max(int(paper.get("legend_rows", 5 if north_sign else 4)), need)   # the compass over the depth bar needs five rows
            before, room, most = page.state(), page.w - page.px(30), max(first, int(paper.get("legend_max_rows", 9)))
            for rows in range(first, most + 1):
                bar, y = page.px(620), y1 + page.px(238 + 44 * (rows - 4))
                end = compose.draw_legend(page, legend, page_style, x0, y, rows=rows)
                if end > x1:                                       # wider than the drawing: a shorter depth bar,
                    bar = max(bar - (end - x1), page.px(300))
                    page.undo(before)
                    end = compose.draw_legend(page, legend, page_style, x0, y, sea_bar=bar, rows=rows)
                if end > room:                                     # wider than the frame: from further left,
                    page.undo(before)
                    end = compose.draw_legend(page, legend, page_style, max(x0 - (end - room), page.px(30)), y, sea_bar=bar, rows=rows)
                if end <= room + 1 or rows == most:
                    break
                page.undo(before)                                  # and still too wide: more classes to a column
            if end > room + 1:
                log("WARNING: the legend is wider than the frame: its right end is cut")
            elif rows > first:
                log(f"the legend's classes stand {rows} to a column: with {first} the row is wider than the frame")
        page.save(out_png, out_png.with_suffix(".pdf") if spec is None else None, title=f"{tcfg['title']} land-sea block",
                  crop=float(paper.get("crop_px", 30)) if paper is not None else None,
                  png_scale=float(paper.get("png_scale", 1.0)) if paper is not None else 1.0)
        if spec is not None:
            return log(f"wrote {out_png.relative_to(params['paths']['output_dir'])}")
        log(f"wrote {out_png} and .pdf")
        if args.site_report and args.habitats and args.view == "section" and args.quality == "final" and not (args.tag or args.rem):
            events.collect_site_reports(params, tcfg["name"], log=log)   # the final design: a copy under its name in paths.site_reports_dir
        if paper is not None:
            log(f"for the caption: vertical exaggeration x{exag:g} on land, x{exag * sea_f:g} below sea level; "
                f"{meta['cell_m']:.3g} m grid; {'; '.join(credits[:-1] + caption)}")


    if args.events:                                            # every map of the sites whose block this is, from the one render
        todo = [sp for sp in events.specs(params, tcfg["name"]) if args.only in sp["out"].name]
        for spec in todo:
            compose_page(spec)
        if todo and not args.only:                            # what each map shows, for the index of the level (no coordinates)
            pd.DataFrame([{"block": tcfg["name"], "site": " ".join(sp["sites"]), "station": sp["alias"], "type": sp["kind"], **m}
                          for sp, m in zip(todo, EVENT_MAPS)]).to_csv(derived / "event_maps.csv", index=False)
        whole = [m for sp, m in zip(todo, EVENT_MAPS) if sp["kind"] == "composite"]   # a site's composite counts each of its events once
        log(f"{len(todo) - len(whole)} maps of the event level and {len(whole)} composite for {len({sp['site_id'] for sp in todo})} sites "
            f"({', '.join(sorted({sp['alias'] for sp in todo}))}); of {sum(m['events'] for m in whole)} events "
            f"{sum(m['moved_to_the_cut'] for m in whole)} are drawn in the cut face and {sum(m['outside'] for m in whole)} lie outside the block")
    else:
        compose_page()


if __name__ == "__main__":
    main()
