#!/usr/bin/env python
"""The interactive 3D block of a transect, or of a site that has a block of its own (config/web.yml; apart from the
figures), in output/web: the block of the section view as one binary file (heights, the classes of every map type,
light), the block's record with every event that falls in it, and the names of the events' samples; read by the
element of web/block.js (three.js).
With the lidar of config/rem.yml over the transect's grid (scripts/05_get_lidar.py --grid) the block's cells are split
and its land is the lidar's; without it the grid's. `--serve` serves the site on localhost (opening the page as a file
shows nothing).
"""
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer

from _common import C, parser, setup
from trecmaps import events, rem, sites, terrain, web


def main() -> None:
    ap = parser(__doc__)
    ap.add_argument("--web", default=None, help="alternative web.yml")
    ap.add_argument("--lidar-dir", default=None, help="where the lidar windows are, instead of paths.lidar_dir of rem.yml")
    ap.add_argument("--serve", action="store_true", help="serve output/web on http://localhost:<serve.port> and stop there")
    ap.add_argument("--index", action="store_true", help="write the list of the sites in output/web and copy the pages again, and stop there (after a batch)")
    ap.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE", help="override web.yml, e.g. block.max_vertices=250000")
    args = ap.parse_args()
    cfg = C.apply_overrides(web.load_cfg(args.web), args.set)
    log = lambda m: C.log("web", m)
    root = Path(cfg["paths"]["web_dir"])
    port = int(cfg["serve"]["port"])
    if args.index:
        n = web.write_index(root, C.load_params())
        web.copy_pages(cfg, root, log)
        rows = C.read_json(root / "sites" / "index.json")
        log(f"sites/index.json: {n} blocks hold {sum(len(q['sites']) for q in rows)} sites ({sum(len(q['sites']) > 1 for q in rows)} of them more than one); "
            "the pages, the libraries and the menu's item copied again")
        return
    if args.serve:
        pages = sorted(p.stem for p in (root / "sites").glob("*.json") if p.stem != "index")
        if not pages:
            raise SystemExit(f"nothing in {root}: run scripts/60_web_3d.py --transect <name> first")
        for stem in pages:
            log(f"http://localhost:{port}/block.html?id={stem}")
        log("Ctrl-C stops the server")
        try:
            web.serve(root, port)
        except KeyboardInterrupt:
            pass
        return

    params, tcfg = setup(args)
    derived, figures, stem = C.transect_dirs(params, tcfg)
    t, own = tcfg["name"], bool(tcfg.get("site"))            # own: a site's own block (events.py), not a land-sea transect
    if not (derived / "grid.npz").exists() or not (own or (derived / "land_samples.csv").exists()):
        raise SystemExit(f"no grid or tables for {t}: run scripts/10_build_grid.py" + ("" if own else " and scripts/20_profile_2d.py") + " first")
    S, B, K = params["sources"], cfg["block"], cfg["colours"]

    # --- the transect's grid and the seabed habitats
    grid = terrain.load_grid(derived)
    cz = bool(grid["meta"].get("coastal_zones_file"))
    cover_name = "Copernicus Coastal Zones 2018" if cz else "ESA WorldCover 2021"
    sources = [f"Land: {S['dem']['citation']}", f"Sea floor: {S['bathymetry']['citation']}",
               f"Land cover / land use: {S['coastal_zones' if cz else 'landcover']['citation']}"]
    credit = ["Copernicus DEM GLO-30", "EMODnet Bathymetry", cover_name]
    terrain_note = "Copernicus DEM GLO-30 on land (30 m), EMODnet Bathymetry at sea (about 115 m)"
    terrain_kind = "GLO-30"
    rem_cfg = rem.load_cfg()
    if args.lidar_dir:
        rem_cfg["paths"]["lidar_dir"] = Path(args.lidar_dir).expanduser().resolve()
    lidar = None if own else rem.lidar_file(params, tcfg, rem_cfg)   # the lidar window over the grid, where the transect has one
    habitats = terrain.seabed_habitats_path(params, t)
    if habitats.exists():
        H = S["seabed_habitats"]
        grid["seabed"] = terrain.read_polygons(habitats, grid["meta"], codes={k: v[0] for k, v in H["classes"].items()},
                                               fill_cells=float(H.get("fill_m", 0.0)) / float(grid["meta"]["cell_m"]))
        sources.append(f"Seabed habitat: {H['citation']}")
        credit.append("EUSeaMap 2025")
    else:
        log(f"{habitats.name} is missing (scripts/06_get_seabed_habitats.py): the sea floor has one colour")

    # --- the block of the section view, its front first
    SEC = params["render"].get("section") or {}
    if own:                                                  # cut through the middle of the site's events (as 30_render_3d.py cuts it)
        frame, SB = events.site_frame(params, tcfg, grid), params["events"]["site_block"]
        g = terrain.section_grid(grid, frame["named"]["a"], frame["named"]["b"], frame["keep"],
                                 {**SEC, "clearance_m": float(SB["near_m"]), "station_clearance_m": float(SB["near_m"]), "turn": False},
                                 pivots=frame["pivots"])
        through = None
    else:
        land = pd.read_csv(derived / "land_samples.csv")
        stations = pd.read_csv(derived / "stations.csv")
        prof = pd.read_csv(derived / "profile.csv")
        shallow = sites.load_shoreline_water(params, tcfg["land_site"])
        shallow_xy = None
        if shallow:
            shallow_xy = Transformer.from_crs("EPSG:4326", grid["meta"]["crs"], always_xy=True).transform(shallow["lon"], shallow["lat"])
        g, through = web.section(grid, land, stations, (prof.x.iloc[-1], prof.y.iloc[-1]), shallow_xy, SEC)
    if lidar:                                                # the cut's cells split, the land's heights and coastline from the lidar
        g = rem.lidar_grid(params, tcfg, rem_cfg, g, log=log)
        info = g.pop("lidar")
        sources[0] = f"Land: {info['citation']}; heights: {info['datum']}"
        credit[0] = info["citation"].split(",")[0]
        terrain_note = f"{info['citation']} on land, at cells of {g['meta']['cell_m']:.3g} m; EMODnet Bathymetry at sea (about 115 m)"
        terrain_kind = f"lidar, {g['meta']['cell_m']:.3g} m"
    elif not own:
        source = rem.transect_source(params, tcfg, rem_cfg)[0]
        log(f"no lidar window over the grid of {t}" + (f" (scripts/05_get_lidar.py --transect {t} --grid fetches one where {source} has lidar)" if source
                                                      else " (no source of config/rem.yml covers it)") + ": the grid's GLO-30")
    g = web.front_first(g)
    meta, sec = g["meta"], g["meta"]["section"]
    cell = float(meta["cell_m"])

    # --- the map types: one class per cell each
    index, classes = web.class_layer(g, params, K)
    layers, indexes = [{"key": cfg["layers"][0]["key"], "title": cfg["layers"][0]["title"], "source": cover_name, "classes": classes}], [index]
    for L in cfg["layers"][1:]:
        path = cfg["paths"].get(L["path"])
        path = Path(str(path).format(year=L.get("year", ""))) if path is not None else None   # a map type of a year: its year's raster
        if path is None or not path.exists():
            log(f"map type {L['title']!r}: {path} is not on this machine, left out")
            continue
        legend = None
        if L["path"] == "corine":                            # the product's own legend: code, r, g, b, a, name; line k is the raster's value k
            rows = [line.strip().split(",", 5) for line in cfg["paths"]["corine_legend"].read_text().splitlines() if line.strip()]
            legend = [(r[5][0].lower() + r[5][1:], web.to_hex([int(v) / 255 for v in r[1:4]])) for r in rows]
        idx, cls = web.map_layer(L, web.raster_values(path, g, cfg["layer_every_m"]), g["land"], index, classes, K, legend)
        layers.append({"key": L["key"], "title": L["title"], "source": L["source"], "classes": cls})
        indexes.append(idx)
        cited = f"{L.get('credit_title', L['title'])}: {L['citation']}"   # a product of several years is named once
        if cited not in sources:
            sources.append(cited)
        log(f"map type {L['title']!r}: {sum(c['group'] == 'land' for c in cls)} classes on land: "
            + ", ".join(f"{c['label']} {c['cells'] / max(int(g['land'].sum()), 1):.0%}" for c in cls if c["group"] == "land")[:160])

    V = web.scales(g["z"], sec["length_m"], B)
    stride = max(1, int(np.ceil(np.sqrt(meta["width"] * meta["height"] / float(B["max_vertices"])))))
    shade = web.relief_shade(g["z"], cell, V["exaggeration"], cfg["shade"])
    data, dims = web.pack(g["z"], indexes, shade, stride)
    (root / "blocks").mkdir(parents=True, exist_ok=True)
    (root / "blocks" / f"{stem}.bin").write_bytes(data)
    ax = meta["axes"]
    right = float(np.degrees(np.arctan2(ax["col"][0], ax["col"][1])) % 360)
    half = meta["width"] // 2
    land_left = bool(g["land"][:, :half].mean() >= g["land"][:, half:].mean())
    log(("block of the site's own" if own else f"block through {through[0]} and {through[1]}") + f": front {sec['length_m'] / 1000:.2f} km, {sec['depth_m'] / 1000:.2f} km deep, "
        f"{meta['width']} x {meta['height']} cells of {cell:.3g} m, seen looking towards {sec['view_bearing_deg']:.0f} deg; heights "
        f"{V['z_min']:.1f} to {V['z_max']:.1f} m, base {V['base_m']:g} m, x{V['exaggeration']}, steps of {V['step_m']:g} m")
    log(f"blocks/{stem}.bin: mesh {dims['w']} x {dims['h']} (every {stride}. cell), {len(data) / 2 ** 20:.1f} MiB; {len(layers)} map types; "
        f"{len(classes)} classes: " + ", ".join(f"{c['label']} {c['cells'] / index.size:.0%}" for c in classes[:5]) + " ...")

    # --- the events in the block, their samples' names, and the block's record
    E = web.block_events(g, params, t, log=log)
    names = web.sample_names(params, [e["id"] for e in E["events"]])
    C.write_json(names, root / "samples" / f"{stem}.json")
    stations_in = [q["alias"] for q in E["sites"] if q["type"] == "TARA"]
    site = sites.load_sites(params).loc[tcfg["land_site"]]
    if own:
        where = f"through {tcfg['title']}, " + ("from the land towards the sea" if frame["found_shore"] else "from west to east")
    elif through[0] in stations_in and through[1] in stations_in:   # a cut set by hand through two stations (Anavyssos)
        where = f"through Tara stations {through[0]} and {through[1]}, past the land transect"
    else:
        where = f"from the land transect to Tara station {through[1]}" if through[1] in stations_in else "from the land transect out to sea"
    block = {**dims, "file": f"blocks/{stem}.bin", "layers": len(layers), "cell_m": cell, "length_m": round(sec["length_m"], 1), "depth_m": round(sec["depth_m"], 1),
             **V, "north": [round(float(ax["col"][1]), 4), round(float(ax["row"][1]), 4)],
             "ends": [web.compass(right + 180), web.compass(right)], "looking": web.compass(sec["view_bearing_deg"])}
    area_ha = (cell * stride) ** 2 / 1e4
    each = f"{area_ha:.3g} ha each" if area_ha >= 0.1 else f"{area_ha * 1e4:.0f} m² each"
    n_events, n_samples = len(E["events"]), sum(e["n"] for e in E["events"])
    beyond = "; ".join(f"{q['events']} {q['label'].lower()} ({q['nearest_km']:g} km or more away)" for q in E["outside"])
    field_notes = [
        f"The block is cut along a line {where}: its front face is that section, "
        f"{sec['length_m'] / 1000:.1f} km long, seen looking towards {block['looking']}, with the land on the "
        f"{'left' if land_left else 'right'}. It reaches {sec['depth_m'] / 1000:.1f} km back from the cut.",
        f"Drag to turn the block, scroll to zoom, drag with the right button to move it. It opens at {V['exaggeration']}× vertical "
        "scale. Choose 1× for true proportions.",
        f"Every event of the TREC exports that falls in the block is marked at its own place, {n_events} in all with {n_samples:,} samples: "
        "a triangle on the ground or on the sea surface; for the ship's casts a ring at the surface with a line down to the sea floor "
        "and a dot at the depth of the cast. An event up to "
        f"{params['events']['front_reach_m'] / 1000:g} km in front of the cut stands in the cut face."
        + (f" Outside the block: {beyond}." if beyond else ""),
        "The event types under the block are switches: select one to turn its events off or on again, twice quickly to see that type alone, All for every type. "
        + ("The select over the list narrows the block to the events of one of its sites. " if len(E["sites"]) > 1 else "") +
        "The list beside the block has every event; select one to see where it stands, the class under it and the names of its "
        "samples, each a link to the sample's record.",
        f"Drag the elevation slider or play the climb, from the deepest sea floor to the highest ground. The coloured band is "
        f"{2 * V['step_m']:g} m high; the rest of the block turns grey. Shares count the mesh's samples, one every {cell * stride:.3g} m "
        f"(about {each}), on the full block, also behind a cut.",
        "Move the lower slider to cut into the block from the front. The profile under it follows the exposed face. Trace it, or "
        "select a patch or the face, to see the class there.",
        f"Lines on the sides stand {V['line_m']:g} m apart; the dark line is sea level. Turn on the contours to follow those levels "
        "across the surface.",
        "Map type chooses what colours the land: " + "; ".join(f"{q['title']} ({q['source']})" if q["source"] not in q["title"] and not q["title"][-4:].isdigit()
                                                               else q["title"] for q in layers) + ". Under the sea it is "
        "always the seabed habitat of the floor, seen through the water, which darkens with depth. Turn the water off to see the floor "
        "alone. Each bar of the chart spans the middle 80% of the class's samples on this block; the dot is their mean.",
        f"Terrain: {terrain_note}. The floor between the shore and the first bathymetry cells is interpolated. Land heights and "
        "sea-floor depths are joined as their sources give them; their zeros are not the same (a geoid on land, the lowest "
        "astronomical tide at sea).",
        "The page follows Brian Busch's Scent Strata (buschbrian.github.io/projects/scent-strata/).",
    ]
    record = {"id": stem, "title": tcfg.get("title", t), "place": str(site.country), "subtitle": tcfg.get("subtitle", ""),
              "terrain": terrain_kind,
              "lede": f"A section of the coast {where}, from the sea floor to the highest ground, with every event sampled there", "block": block,
              "layers": layers, **E, "sample_url": cfg["events"]["sample_url"], "samples_file": f"samples/{stem}.json",
              "water": web.water_ramp(params["render"]["water"], max(-V["z_min"], 1.0), int(K["water_steps"])),
              "colours": {"ground": K["ground"], "waterline": params["render"]["block"]["waterline_color"], "sand": K["unmapped"]},
              "credit": credit,
              "sources": sources + ["Events and samples: TREC data portal (EMBL), the event and sample exports"], "field_notes": field_notes}

    # --- the notes: the figure and how to read it
    spec = [sp for sp in events.specs(params, t) if sp["whole"]]
    fig, composite = (spec[0]["out"] if spec else None), True
    if fig is None or not fig.exists() or cfg["notes"]["figure"] != "composite":   # no composite yet: the site report
        fig, composite = figures / str(cfg["notes"]["site_report"]).format(stem=stem), False
    if fig.exists():
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        im = Image.open(fig).convert("RGB")
        width = int(cfg["notes"]["figure_width"])
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        (root / "figures").mkdir(parents=True, exist_ok=True)
        im.save(root / "figures" / f"{stem}.jpg", quality=88)
        record["figure"] = {"file": f"figures/{stem}.jpg", "width": im.width, "height": im.height,
                            "alt": f"A block of the coast at {record['title']}, cut {where}: the land coloured by land cover, "
                                   "the sea by depth and seabed habitat, " + ("every event marked at its place." if composite else "the samples marked at their places.")}
    else:
        log(f"{fig.name} is missing: the notes have no figure")
    same = True                                              # figure and block are drawn from one terrain (the lidar window where the transect has one, else its grid)
    caption = ("The composite map: every event on the block of the site reports, " if composite else "The figure of the site reports: the same cut, ") + \
        "path traced with forge3d from " + ("the same terrain." if same else "the 30 m terrain model.")
    made = derived / f"camera_final_section{'_lidar' if lidar else ''}.json"   # the figure's render: its vertical scales are not on the figure
    if made.exists():                                        # (the log's first line of them is not the last word: a saved render keeps its own)
        cam = C.read_json(made)
        land_x, sea_x = float(cam["exaggeration"]), float(cam["exaggeration"]) * float(cam["sea_factor"])
        caption += f" Vertical scale: x{land_x:g} on land, x{sea_x:g} below sea level" + (" (the sea is drawn flatter than true)." if sea_x < 1 else ".")
    n_land, n_sea = (sum(c["group"] == k for c in classes) for k in ("land", "sea"))
    kinds = ", ".join(f"{q['label'].lower()} ({q['events']})" for q in E["types"])
    record["notes"] = {
        "lede": f"A block of the coast at {record['title']}, cut along a line {where}. The land is coloured by its land cover, the sea "
                "by its depth and the habitat of its floor, and every sampling event stands at its place.",
        "caption": caption,
        "sections": [
            {"title": "How to read the figure", "text": [
                "The block is cut along a line " + ("through the middle of the site's events" if own else "from the land transect to the nearest Tara Europa station") +
                " and seen side-on. The land, the sea surface and the water column down to the sea floor are so in one picture.",
                [f"Land: the terrain, coloured by its land cover / land use class ({cover_name}).",
                 "Sea: the water is coloured by the depth of the sea floor and tinted by the seabed habitat under it (EUSeaMap 2025, "
                 "MSFD benthic broad habitat types). The same classes colour a band along the sea floor in the cut face.",
                 "Events: a triangle marks an event on the ground or on the sea surface; a cast from the ship is a pin: a ring at the "
                 "sea surface, a dashed line down to the sea floor and, where recorded, a dot at its depth. Each event type has "
                 "its colour and one label.",
                 "The axis at the front corner is in metres above and below sea level, the scale bar runs along the cut, and the "
                 "north arrow lies on the plane of the sea."],
                "Between the shoreline and the first bathymetry cells the sea floor is interpolated, not measured. The seabed "
                "habitats are a predictive model on cells of about 100 m. An event stands at its own recorded start position."]},
            {"title": "The interactive block", "text": [
                f"The page shows the same cut as a solid that can be turned: {sec['length_m'] / 1000:.1f} km along the cut and "
                f"{sec['depth_m'] / 1000:.1f} km back from it, from {-V['z_min']:.0f} m under the sea to {V['z_max']:.0f} m above it. "
                f"Its terrain: {terrain_note}. It opens at {V['exaggeration']} times vertical scale, heights and depths alike.",
                [f"The events: {n_events} in the block ({kinds}). Their types are switches, and each event lists the names of its samples, "
                 "linked to the samples' records.",
                 f"The elevation band: a slider, or the climb played from the sea floor to the highest ground, colours {2 * V['step_m']:g} m of "
                 "height at a time and says which classes share it.",
                 "The cut: a second slider moves the front face back through the block; the profile under it follows the exposed face.",
                 f"The chart: each of the {n_land} land cover classes and {n_sea} seabed habitats of the block has a bar for the heights "
                 "or depths it occupies, and its share of the block or of the band."
                 + ((" Map type puts another map's classes in their place: " + "; ".join(q["title"] for q in layers[1:]) + ".") if len(layers) > 1 else "")],
                "The block has a sheet of water at sea level and the water of the cut on its sides. Its files hold no coordinates: "
                "an event is a place on the block."]},
            {"title": "What to keep in mind", "text": [
                "Land heights and sea-floor depths are joined as their sources give them. Their zeros are not the same (a geoid on land, "
                "the lowest astronomical tide at sea), which matters on a coast with large tides.",
                "The figure and the block need not agree in every detail: " + ("both are drawn from the same terrain, at their own cells." if same else
                "the figure is drawn from the 30 m terrain model, the block from the finest terrain the transect has."),
                "The coarse map types are coarse here too: a cell of HILDA+ is a kilometre wide, one of the human modification 300 m, one of CORINE 100 m."]}]}
    record["details"] = [["Block", f"{record['title']} ({tcfg['land_site']}), {site.country}"],
                         ["Sites in the block", ", ".join(f"{q['alias']} ({q['id']}, {q['type']}; {q['events']} events)" for q in E["sites"]) or "none"],
                         ["Events", f"{n_events} in the block, {n_samples:,} samples" + (f"; outside it: {beyond}" if beyond else "")],
                         ["Cut", f"{sec['length_m'] / 1000:.1f} km long, {sec['depth_m'] / 1000:.1f} km deep, seen looking towards {block['looking']}"],
                         ["Terrain", terrain_note],
                         ["Made with", "Python (trec-maps), forge3d (the figure), three.js (the interactive block)"]]
    C.write_json(record, root / "sites" / f"{stem}.json")
    web.write_index(root, params)
    web.copy_pages(cfg, root, log)
    log(f"wrote sites/{stem}.json, samples/{stem}.json ({sum(len(v) for v in names.values())} sample names) and the pages")
    log(f"to look at it: python scripts/60_web_3d.py --serve, then http://localhost:{port}/block.html?id={stem}")

if __name__ == "__main__":
    main()
