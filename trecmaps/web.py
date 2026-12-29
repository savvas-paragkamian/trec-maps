"""The interactive 3D block of a transect: config/web.yml, apart from the figures of params.yml.

A static site after Brian Busch's "Scent Strata": the block of the figures' section view as a solid that can be
turned, cut from its front and read by elevation band. The viewer is one element, <trec-block> (web/block.js,
block.css; three.js), which the site's own pages hold (web/block.html, notes.html) and another site's can
(web/README.md, web/hub.html: the TREC Data Hub).
This module makes what the element reads: the block's heights, classes and light as one binary file (the classes of
every map type: land cover, CORINE, HILDA+, human modification), the record of a block (its classes, the events that
fall in it, scales, texts), the names of the events' samples, the list of the sites, and the item for another site's
menu. No coordinates leave it: an event is a place of the block.
Nothing here goes online, and nothing here downloads (the libraries: scripts/07_get_web_vendor.py); `serve` is a
local server for looking at the result.
"""
from __future__ import annotations

import gzip
import math
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy import ndimage

from . import events, render, sites, terrain
from .config import ROOT, output_stem


def C_all(params: dict) -> dict:
    """Every block there is, by its transect's name: the land-sea transects, then the sites' own blocks."""
    from . import config
    return {**config.all_transects(params), **config.site_transects(params)}

WEB_FILE = ROOT / "config" / "web.yml"


def load_cfg(path: Path | str | None = None) -> dict:
    with open(Path(path) if path else WEB_FILE) as f:
        cfg = yaml.safe_load(f)
    for key, value in cfg["paths"].items():                  # a list: the places a product may lie, the first that is there
        places = [Path(v).expanduser() for v in (value if isinstance(value, list) else [value])]
        places = [p if p.is_absolute() else ROOT / p for p in places]
        cfg["paths"][key] = next((p for p in places if p.exists()), places[0])
    layers = []                                              # a map type with `years` is one map type a year: `{year}` in its title, source and path
    for L in cfg["layers"]:
        years = L.get("years") or [None]
        said = ", ".join(str(y) for y in sorted(years)[:-1]) + (" and " if len(years) > 1 else "") + str(sorted(years)[-1]) if L.get("years") else ""
        for year in years:
            q = {**L, "path": L["key"]}
            if year is not None:
                q.update(key=f"{L['key']}_{year}", year=year, title=str(L["title"]).format(year=year), source=str(L["source"]).format(year=year),
                         citation=str(L["citation"]).format(year=year, years=said))
            layers.append(q)
    cfg["layers"] = layers
    return cfg


def to_hex(rgb) -> str:
    return "#" + "".join(f"{int(round(float(np.clip(c, 0, 1)) * 255)):02x}" for c in rgb)


# ----------------------------------------------------------------------------- the block

def section(grid: dict, land: pd.DataFrame, stations: pd.DataFrame, end_xy, shallow_xy, S: dict) -> tuple[dict, list]:
    """The grid of the figures' section view, cut as `30_render_3d.py --view section` cuts it: along the line through
    the land position nearest the shore and the nearest station (`render.section.through`; without a station the end
    of the path), turned about the station so that the land positions (and the shallow water recorded by them) keep
    their room behind the cut. Returns the cut grid (`terrain.section_grid`) and the two names of `through`."""
    ls = land.sort_values("shore_distance_m")
    named = {"shoreline": (ls.x.iloc[0], ls.y.iloc[0]), "end": tuple(end_xy),
             **{st.alias: (st.x, st.y) for st in stations.itertuples()}}
    through = S.get("through", "auto")
    if str(through).lower() == "auto":
        through = ["shoreline", stations.alias.iloc[0] if len(stations) else "end"]
    keep = ls[["x", "y"]].to_numpy()
    if shallow_xy is not None:
        off = float(np.hypot(keep[:, 0] - shallow_xy[0], keep[:, 1] - shallow_xy[1]).min())
        if off <= float(S.get("clearance_m", 30.0)):
            keep = np.vstack([keep, [list(shallow_xy)]])
    about = [t for t in through if t in set(stations.alias)] or [through[1]]
    return terrain.section_grid(grid, named[through[0]], named[through[1]], keep, S, pivots=[named[t] for t in about]), list(through)


def front_first(g: dict) -> dict:
    """The cut grid with its rows turned round: row 0 is the front (the cut), as the page counts them."""
    return {k: (v[::-1] if isinstance(v, np.ndarray) else v) for k, v in g.items()}


def cell_of(meta: dict, x, y) -> tuple[np.ndarray, np.ndarray]:
    """Map coordinates -> continuous (col, row) of the cut grid, row 0 at the front; the centre of cell (i, j) is (i, j)."""
    ax, cell = meta["axes"], float(meta["cell_m"])
    dx, dy = np.asarray(x, float) - ax["origin"][0], np.asarray(y, float) - ax["origin"][1]
    col = (dx * ax["col"][0] + dy * ax["col"][1]) / cell - 0.5
    row = (dx * ax["row"][0] + dy * ax["row"][1]) / cell - 0.5
    return col, (meta["height"] - 1) - row


def compass(bearing_deg: float) -> str:
    names = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return names[int(round((bearing_deg % 360) / 22.5)) % 16]


def scales(z: np.ndarray, length_m: float, B: dict) -> dict:
    """The page's vertical measures: the step of the elevation slider, the block's base and the scale it opens at."""
    zmin, zmax = float(z.min()), float(z.max())
    step = next((s for s in B["band_steps"] if (zmax - zmin) / s <= B["max_bands"]), B["band_steps"][-1])
    depth = max(-zmin, 0.0)
    options = sorted(float(e) for e in B["exaggerations"])
    for ex in reversed(options):
        under = max(float(B["ground_under_floor"]) * depth, float(B["ground_min_frac"]) * length_m / ex)
        base = -math.ceil((depth + under) / step) * step
        if (zmax - base) * ex <= float(B["max_height_frac"]) * length_m or ex == options[0]:
            break
    return {"z_min": round(zmin, 2), "z_max": round(zmax, 2), "step_m": step, "line_m": 5 * step, "base_m": base,
            "exaggerations": [int(e) if e == int(e) else e for e in options], "exaggeration": int(ex) if ex == int(ex) else ex}


def class_layer(g: dict, params: dict, K: dict) -> tuple[np.ndarray, list]:
    """One class per cell: on land the class that colours the blocks (`render.land_layer`: Coastal Zones 2018, else
    WorldCover), at sea the seabed habitat (`g["seabed"]`, EUSeaMap 2025) where the grid has it. Returns the raster
    of class numbers (uint8) and the classes in that order: label, colour, group (land or sea), source, cells."""
    S, land = params["sources"], g["land"]
    index, classes = np.zeros(land.shape, np.uint8), []

    def add(mask, label, colour, group, source):
        index[mask] = len(classes)
        classes.append({"label": label, "color": colour, "group": group, "source": source, "cells": int(mask.sum())})

    def largest_first(codes, where):
        present, counts = np.unique(codes[where], return_counts=True)
        return [int(c) for c in present[np.argsort(-counts)]]

    rest = land.copy()
    layer = render.land_layer("coastal_zones", g, S)
    if layer:
        source = "Copernicus Coastal Zones 2018" if layer["key"] == "coastal_zones" else "ESA WorldCover 2021"
        for c in largest_first(layer["codes"], land):
            if c in layer["labels"]:
                mask = land & (layer["codes"] == c)
                add(mask, layer["labels"][c], to_hex(layer["colours"][c]), "land", source)
                rest &= ~mask
    if rest.any():
        add(rest, "land without a class", K["other"], "land", "")
    rest = ~land
    if "seabed" in g and rest.any():
        H = S["seabed_habitats"]
        by_number = {int(v[0]): (v[1], v[2]) for v in H["classes"].values()}
        soften = ((params["render"].get("habitats") or {}).get("band") or {}).get("soften", [0.6, 0.93])
        for n in largest_first(g["seabed"], ~land):
            if n in by_number:
                mask = ~land & (g["seabed"] == n)
                add(mask, by_number[n][0], to_hex(render.soften_hex(by_number[n][1], soften)), "sea", "EUSeaMap 2025")
                rest &= ~mask
        if rest.any():
            add(rest, f"sea floor, {H['unmapped']}", K["unmapped"], "sea", "")
    elif rest.any():
        add(rest, "sea floor", K["unmapped"], "sea", "")
    return index, classes


def cell_xy(meta: dict, every: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Map coordinates of the centres of a cut grid's cells, every `every`-th, the rows counted from the front."""
    ax, cell, H, W = meta["axes"], float(meta["cell_m"]), int(meta["height"]), int(meta["width"])
    c, r = np.meshgrid(np.arange(every // 2, W, every) + 0.5, (H - 1) - np.arange(every // 2, H, every) + 0.5)
    return (ax["origin"][0] + ax["col"][0] * c * cell + ax["row"][0] * r * cell,
            ax["origin"][1] + ax["col"][1] * c * cell + ax["row"][1] * r * cell)


def raster_values(path: Path, g: dict, every_m: float) -> np.ndarray:
    """A raster's values at the block's cells (nearest), NaN where it has none: read on a lattice `every_m` wide and
    spread over the cells between. `g` has its front first."""
    import rasterio
    from pyproj import Transformer
    meta = g["meta"]
    H, W = g["z"].shape
    every = max(1, int(round(float(every_m) / float(meta["cell_m"]))))
    x, y = cell_xy(meta, every)
    with rasterio.open(path) as src:
        X, Y = Transformer.from_crs(meta["crs"], src.crs, always_xy=True).transform(x.ravel(), y.ravel())
        rows, cols = (np.asarray(v, int) for v in rasterio.transform.rowcol(src.transform, X, Y))
        r0, r1 = max(int(rows.min()), 0), min(int(rows.max()), src.height - 1)
        c0, c1 = max(int(cols.min()), 0), min(int(cols.max()), src.width - 1)
        values = np.full(len(rows), np.nan)
        if r1 >= r0 and c1 >= c0:
            window = src.read(1, window=((r0, r1 + 1), (c0, c1 + 1))).astype(float)
            if src.nodata is not None:
                window[window == src.nodata] = np.nan
            ok = (rows >= r0) & (rows <= r1) & (cols >= c0) & (cols <= c1)
            values[ok] = window[rows[ok] - r0, cols[ok] - c0]
    lattice = values.reshape(x.shape)
    wide = np.repeat(np.repeat(lattice, every, axis=0), every, axis=1)
    return np.pad(wide, ((0, max(H - wide.shape[0], 0)), (0, max(W - wide.shape[1], 0))), mode="edge")[:H, :W]


def map_layer(L: dict, values: np.ndarray, land: np.ndarray, base_index: np.ndarray, base_classes: list, K: dict, legend: list | None = None) -> tuple[np.ndarray, list]:
    """A map type as one class per cell: on land the classes of the raster `values` (`kind: classes`: its numbers by
    `L["classes"]` or the product's legend; `kind: steps`: a class for every step of `L["steps"]`, coloured along
    `L["ramp"]`), land without a value apart; under the sea the classes the first layer has there (the seabed habitats)."""
    index, classes = np.zeros(land.shape, np.uint8), []

    def add(mask, label, colour, group, source):
        if mask.any():
            index[mask] = len(classes)
            classes.append({"label": label, "color": colour, "group": group, "source": source, "cells": int(mask.sum())})

    rest = land.copy()
    known = np.isfinite(values)
    if L["kind"] == "classes":
        names = {int(k): v for k, v in (L.get("classes") or {}).items()} or {k + 1: v for k, v in enumerate(legend or [])}
        codes = np.where(known, values, -1).astype(int)
        codes[np.isin(codes, [int(v) for v in L.get("drop") or []])] = -1
        present, counts = np.unique(codes[land & (codes >= 0)], return_counts=True)
        for v in present[np.argsort(-counts)]:
            if int(v) in names:
                mask = land & (codes == v)
                add(mask, names[int(v)][0], names[int(v)][1], "land", L["source"])
                rest &= ~mask
    else:
        edges, ramp = [float(v) for v in L["steps"]], np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in L["ramp"]], float) / 255.0
        step = np.where(known, np.clip(np.digitize(np.where(known, values, 0.0), edges[1:-1]), 0, len(edges) - 2), -1)
        for k in range(len(edges) - 1):
            at = k / max(len(edges) - 2, 1) * (len(ramp) - 1)
            lo = int(min(math.floor(at), len(ramp) - 2))
            mask = land & (step == k)
            add(mask, str(L["name"]).format(lo=edges[k], hi=edges[k + 1]), to_hex(ramp[lo] + (ramp[lo + 1] - ramp[lo]) * (at - lo)), "land", L["source"])
            rest &= ~mask
    add(rest, "land without a value", K["other"], "land", "")
    for i, c in enumerate(base_classes):                       # the sea as the first layer has it
        if c["group"] == "sea":
            add(~land & (base_index == i), c["label"], c["color"], "sea", c["source"])
    return index, classes


def relief_shade(z: np.ndarray, cell_m: float, exaggeration: float, P: dict) -> np.ndarray:
    """The block's light per cell, baked (uint8, 200 = flat open ground): how much sky a cell sees (the highest
    horizon in eight directions at `radii_cells`, as Scent Strata does per vertex) times a sun on its slope. `z` has
    row 0 at the front; the page's x runs along the columns, its z from the back rows to the front."""
    zz = z.astype(np.float32) * float(exaggeration)
    rows, cols = zz.shape
    radii = [int(r) for r in P["radii_cells"]]
    R = max(radii)
    pad = np.pad(zz, R, mode="edge")
    total = np.zeros_like(zz)
    for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        slope = np.zeros_like(zz)
        for r in radii:
            there = pad[R + b * r:R + b * r + rows, R + a * r:R + a * r + cols]
            np.maximum(slope, (there - zz) / (r * cell_m * math.hypot(a, b)), out=slope)
        total += np.arctan(slope)
    sky = np.exp(-float(P["occlusion"]) * total)
    d_col = np.gradient(zz, cell_m, axis=1)                    # rise per metre to the right (x)
    d_row = np.gradient(zz, cell_m, axis=0)                    # ... per metre away from the viewer (-z)
    sun = np.asarray(P["sun"], float) / np.linalg.norm(P["sun"])
    facing = (-d_col * sun[0] + sun[1] + d_row * sun[2]) / np.sqrt(d_col ** 2 + 1.0 + d_row ** 2)
    light = (float(P["ambient"]) + float(P["diffuse"]) * np.clip(facing, 0.0, None)) / (float(P["ambient"]) + float(P["diffuse"]) * sun[1])
    return np.clip(np.rint(sky * light * 200.0), 0, 255).astype(np.uint8)


def pack(z: np.ndarray, indexes: list, shade: np.ndarray, stride: int) -> tuple[bytes, dict]:
    """The block as the page reads it, gzipped: the mesh's heights (int16 decimetres, every `stride`-th cell: the one
    whose class the vertex takes), then the classes of every cell, map type after map type, and its light (uint8 each),
    row 0 at the front."""
    h, w = z.shape[0] // stride, z.shape[1] // stride
    crop = (slice(0, h * stride), slice(0, w * stride))
    heights = z[crop][stride // 2::stride, stride // 2::stride]
    assert heights.shape == (h, w)
    raw = (np.rint(heights * 10.0).astype("<i2").tobytes() + b"".join(np.ascontiguousarray(index[crop]).tobytes() for index in indexes)
           + np.ascontiguousarray(shade[crop]).tobytes())
    return gzip.compress(raw, 9, mtime=0), {"w": w, "h": h, "tw": w * stride, "th": h * stride, "stride": stride}


def water_ramp(water_cfg: dict, deepest_m: float, steps: int) -> dict:
    """The blocks' water by depth for the page: colour and opacity at `steps` depths from 0 to `deepest_m`."""
    depths = np.linspace(0.0, deepest_m, steps)
    rgb = render.water_color(depths, water_cfg) / 255.0
    alpha = render.water_alpha(depths, water_cfg)
    return {"max_depth_m": deepest_m, "colors": [to_hex(c) for c in rgb], "alphas": [round(float(a), 3) for a in alpha]}


# ----------------------------------------------------------------------------- the events

def block_events(g: dict, params: dict, name: str, log=print) -> dict:
    """Every event of the exports that falls in the block, as places of it (`c`, `r`: column and row of its cells, row 0
    at the front; `z`: the block's height there, the sea floor under the sea): {events, types, sites, outside}.
    An event up to `events.front_reach_m` in front of the cut stands in the cut face (`moved`: by how many metres).
    `sites`: the sites with an event in the block, `home` where the block is the site's own; `outside`: what the
    home sites have beyond the block, by type. `g` has its front first; `name`: the block's transect."""
    from pyproj import Transformer
    from scipy import ndimage
    meta, z = g["meta"], g["z"]
    H, W = z.shape
    t = events.table(params)
    back = Transformer.from_crs(meta["crs"], "EPSG:4326", always_xy=True)
    ax, cell = meta["axes"], float(meta["cell_m"])
    corners = [(ax["origin"][k] + ax["col"][k] * c * cell + ax["row"][k] * r * cell for k in (0, 1)) for c in (0, W) for r in (0, H)]
    lon, lat = (np.asarray(v) for v in back.transform(*zip(*[tuple(q) for q in corners])))   # where the block lies: only the events near it are placed
    home = set(events.at_home(params, name))
    near = t[((t.lon > lon.min() - 0.2) & (t.lon < lon.max() + 0.2) & (t.lat > lat.min() - 0.1) & (t.lat < lat.max() + 0.1)) | t.site_id.isin(home)]
    x, y = Transformer.from_crs("EPSG:4326", meta["crs"], always_xy=True).transform(near.lon.to_numpy(), near.lat.to_numpy())
    at = events.place(x, y, meta, float(params["events"]["front_reach_m"]))
    inside = at.inside.to_numpy()
    out, kinds = [], events.order(params, near.kind[inside].unique())
    for i in np.flatnonzero(inside):
        e, c, r = near.iloc[i], float(at["col"].iloc[i]), float((H - 1) - at.row.iloc[i])
        height = float(ndimage.map_coordinates(z, [[r], [c]], order=1, mode="nearest")[0])
        out.append({"id": e.event_id, "kind": e.kind, "sdl": e.sdl, "site": e.site_id, "alias": e.alias, "c": round(c, 2), "r": round(r, 2),
                    "z": round(height, 2), "depths": [min(d, max(-height, 0.0)) for d in e.depths if d > 0], "n": int(e.n), "what": e.what,
                    "date": e.date, "moved": int(round(float(at.moved_m.iloc[i])))})
    out.sort(key=lambda e: (kinds.index(e["kind"]), e["site"], e["sdl"], e["date"]))
    for kind in kinds:                                         # one label a type: over the event in the middle of its columns
        mine = [e for e in out if e["kind"] == kind]
        middle = float(np.median([e["c"] for e in mine]))
        min(mine, key=lambda e: abs(e["c"] - middle))["labelled"] = True
    types = [{**events.style(params, k), "events": sum(e["kind"] == k for e in out), "samples": sum(e["n"] for e in out if e["kind"] == k)} for k in kinds]
    S = sites.load_sites(params)
    there = sorted({e["site"] for e in out}, key=lambda sid: (sid not in home, sid))
    places = [{"id": sid, "alias": str(S.alias[sid]), "type": str(S.site_type[sid]), "home": sid in home,
               "events": sum(e["site"] == sid for e in out), "samples": sum(e["n"] for e in out if e["site"] == sid)} for sid in there]
    beyond = []
    far = near[~inside & near.site_id.isin(home).to_numpy()]
    off = at.off_m.to_numpy()[~inside & near.site_id.isin(home).to_numpy()]
    for kind in events.order(params, far.kind.unique()):
        d = off[(far.kind == kind).to_numpy()]
        beyond.append({"label": events.style(params, kind)["label"], "events": int(len(d)), "nearest_km": round(float(d.min()) / 1000, 1)})
    log(f"{len(out)} events in the block ({', '.join(str(k['events']) + ' ' + k['label'].lower() for k in types)}) of {len(places)} sites "
        f"({', '.join(q['alias'] for q in places)}); {sum(e['moved'] > 0 for e in out)} of them stand in the cut face; "
        + (f"outside the block: {', '.join(str(q['events']) + ' ' + q['label'].lower() for q in beyond)}" if beyond else "none of its sites' events lies outside"))
    return {"events": out, "types": types, "sites": places, "outside": beyond}


def sample_names(params: dict, event_ids) -> dict:
    """The names of the samples of each event, as the sample export has them (a name ends with the sample's accession)."""
    df = sites.read_samples(params)
    df = df[df["Event ID"].isin(set(event_ids))]
    return {e: sorted(rows) for e, rows in df.groupby("Event ID")["Sample name"]}


def join(records: dict, params: dict) -> dict:
    """site ID -> the id of the block the site is listed under: the join of the sites into as few blocks as the blocks
    themselves allow. `records`: the blocks' records by id (each with the events that fall in it).
    - E(s) are the events of site s that are not under way (an event under way lies along the ship's track), all of
      its events where it has no others; own(s) is the block made for s (`events.homes`: a land site's transect, the
      transect whose cut runs to a station, else the site's own block).
    - A block holds s when it shows every event of E(s) that own(s) shows, and at least one: s loses nothing there.
    - A land site stays in its transect's block. Every other site that a transect's block holds joins the one with
      the most of its events (own(s) first among equals, then the lower id).
    - The sites then left are covered by their own blocks, the fewest first: the block, among those of the sites
      left, that holds the most of them takes them all (among equals the one with the most of their events, then the
      lower id), until none is left. A site's own block holds it, so this ends.
    A site without an event in any block has no entry."""
    T = C_all(params)
    stem_of = {name: output_stem(t) for name, t in T.items()}
    transects = {stem_of[name] for name in T if name in stem_of and not T[name].get("site")}
    own = {sid: stem_of[name] for sid, name in events.homes(params)[0].items() if stem_of.get(name) in records}
    S = sites.load_sites(params)
    still, every = {}, {}                                      # block -> site -> the ids of its events there
    for b, r in records.items():
        for e in r["events"]:
            every.setdefault(b, {}).setdefault(e["site"], set()).add(e["id"])
            if not e["kind"].endswith("underway"):
                still.setdefault(b, {}).setdefault(e["site"], set()).add(e["id"])
    table = events.table(params)
    has_still = set(table.site_id[~table.kind.str.endswith("underway")])
    of = lambda b, s: (still if s in has_still else every).get(b, {}).get(s, set())
    count = lambda b, s: len(every.get(b, {}).get(s, ()))

    def holds(b, s):
        mine = of(b, s)
        return bool(mine) and mine >= of(own.get(s), s)

    home = {}
    seen = sorted({s for b in every for s in every[b]})
    for s in seen:                                             # a land site: its transect's block
        if s in own and own[s] in transects and S.site_type[s] == "LSI":
            home[s] = own[s]
    for s in seen:                                             # held by a transect's block: the one with the most of its events
        if s not in home:
            held = [b for b in transects if b in own.values() and holds(b, s)]
            if held:
                home[s] = min(held, key=lambda b: (-count(b, s), b != own.get(s), b))
    rest = [s for s in seen if s not in home]
    while rest:                                                # the others: their own blocks, the fewest that hold them all
        blocks = sorted({own[s] for s in rest if s in own})
        if not blocks:
            break
        best = min(blocks, key=lambda b: (-sum(holds(b, s) for s in rest), -sum(count(b, s) for s in rest), b))
        got = [s for s in rest if holds(best, s)]
        if not got:                                            # (a block that shows none of its own site's events: the site stays out)
            rest = [s for s in rest if own.get(s) != best]
            continue
        home.update({s: best for s in got})
        rest = [s for s in rest if s not in got]
    return home


def write_index(root: Path, params: dict) -> int:
    """sites/index.json, the list the page shows without a site: one row per block that is the home of a site (`join`):
    the block's id, its own site, country, cut and terrain, the events and samples it shows, and `sites`: the sites
    listed under it (ID, name, type, their events and samples there), its own first. A land-sea transect that is no
    site's home has a row too (a zoom). Returns the number of rows.
    Jobs that run side by side each write it from what they find, so a batch writes it once more at its end."""
    import json
    import os
    from .config import read_json
    records = {p.stem: read_json(p) for p in sorted((Path(root) / "sites").glob("*.json")) if p.stem != "index"}
    home, S = join(records, params), sites.load_sites(params)
    T = C_all(params)
    rows = []
    for b, r in records.items():
        t = next((t for t in T.values() if output_stem(t) == b), None)
        mine = sorted((s for s, at in home.items() if at == b), key=lambda s: (t is None or s != t["land_site"], s))
        if not mine and (t is None or t.get("site")):
            continue
        n = {q["id"]: q for q in r.get("sites", [])}
        rows.append({"id": b, "site": t["land_site"] if t else "", "title": r.get("title", b), "place": r.get("place", ""),
                     "type": str(S.site_type[t["land_site"]]) if t else "",
                     "sites": [{"site": s, "title": str(S.alias[s]).replace("_", " "), "type": str(S.site_type[s]),
                                "events": n[s]["events"], "samples": n[s]["samples"]} for s in mine if s in n],
                     "events": len(r["events"]), "samples": sum(e["n"] for e in r["events"]),
                     "length_km": round(r["block"]["length_m"] / 1000, 1), "terrain": r.get("terrain", "")})
    rows.sort(key=lambda q: (q["site"], q["id"]))
    part = Path(root) / "sites" / f"index.json.{os.getpid()}.part"   # a name of its own: jobs side by side each write the list
    part.write_text(json.dumps(rows, separators=(",", ":")), encoding="utf-8")
    os.replace(part, Path(root) / "sites" / "index.json")
    return len(rows)


def copy_pages(cfg: dict, root: Path, log=print) -> None:
    """The pages of `web/` into the site, as they are; the libraries of `paths.vendor` into its vendor/ (in their .js
    files the texts of `vendor.rewrite` replaced: a bare module name by a path beside the file); and the menu's item."""
    import shutil
    root = Path(root)
    for page in sorted(Path(cfg["paths"]["pages"]).iterdir()):
        if page.is_file():
            shutil.copyfile(page, root / page.name)
    V, missing = cfg["vendor"], []
    for name in V["files"]:
        source, dest = Path(cfg["paths"]["vendor"]) / name, root / "vendor" / name
        if not source.exists():
            missing.append(name)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix == ".js":
            text = source.read_text(encoding="utf-8")
            for old, new in (V.get("rewrite") or {}).items():
                text = text.replace(old, new)
            dest.write_text(text, encoding="utf-8")
        else:
            shutil.copyfile(source, dest)
    if missing:
        log(f"WARNING: {len(missing)} of the libraries are not in {cfg['paths']['vendor']} ({', '.join(missing[:3])} ...): "
            "run scripts/07_get_web_vendor.py; without them the pages draw nothing")
    write_menu(root, cfg["hub"])


def write_menu(root: Path, H: dict) -> None:
    """menu.html: the item that opens the 3D blocks from another site's menu, in Bootstrap 4 markup as the TREC Data
    Hub's own: one `dropdown-item` for its "Browse" menu, below "Map search" (the user, 2026-12-25). Its link goes to
    `hub.page`, the page that holds the element there, which opens with the list of the transects."""
    from html import escape
    page, label, icon = (escape(str(H[k])) for k in ("page", "label", "icon"))
    item = f"""<!-- "{label}" for the TREC Data Hub's "Browse" menu: one item, to put below "Map search" (web/README.md).
     Written by scripts/60_web_3d.py (hub in config/web.yml); its link goes to "{page}", the page that holds <trec-block>. -->
<a class="dropdown-item" href="{page}"><i class="{icon}"></i> {label}</a>
"""
    (Path(root) / "menu.html").write_text(item, encoding="utf-8")


# ----------------------------------------------------------------------------- looking at it

def serve(root: Path, port: int) -> None:
    """A local server of the site (a browser does not read the block's files from a page opened as a file)."""
    import functools
    import http.server

    class Handler(http.server.SimpleHTTPRequestHandler):
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".mjs": "text/javascript"}

        def end_headers(self):
            self.send_header("Cache-Control", "no-cache")     # a site built again shows at once
            super().end_headers()

        def log_message(self, *args):
            pass

    http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=str(root))).serve_forever()
