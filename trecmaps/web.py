"""The interactive 3D block of a transect: config/web.yml, apart from the figures of params.yml.

A static site after Brian Busch's "Scent Strata": the block of the figures' section view as a solid that can be
turned, cut from its front and read by elevation band. The viewer is one element, <trec-block> (web/block.js,
block.css; three.js), which the site's own pages hold (web/block.html, notes.html) and another site's can
(web/README.md, web/hub.html: the TREC Data Hub).
This module makes what the element reads: the block's heights, classes and light as one binary file, the record of
a site (its classes, samples, scales, texts), the list of the sites, and the menu of that list for a navbar. No
coordinates leave it: the samples stand at places of the block.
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

from . import profile, render, terrain
from .config import ROOT

WEB_FILE = ROOT / "config" / "web.yml"


def load_cfg(path: Path | str | None = None) -> dict:
    with open(Path(path) if path else WEB_FILE) as f:
        cfg = yaml.safe_load(f)
    for key, value in cfg["paths"].items():
        p = Path(value)
        cfg["paths"][key] = p if p.is_absolute() else ROOT / p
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


def pack(z: np.ndarray, index: np.ndarray, shade: np.ndarray, stride: int) -> tuple[bytes, dict]:
    """The block as the page reads it, gzipped: the mesh's heights (int16 decimetres, every `stride`-th cell: the one
    whose class the vertex takes), then the class and the light of every cell (uint8 each), row 0 at the front."""
    h, w = z.shape[0] // stride, z.shape[1] // stride
    crop = (slice(0, h * stride), slice(0, w * stride))
    heights = z[crop][stride // 2::stride, stride // 2::stride]
    assert heights.shape == (h, w)
    raw = (np.rint(heights * 10.0).astype("<i2").tobytes() + np.ascontiguousarray(index[crop]).tobytes()
           + np.ascontiguousarray(shade[crop]).tobytes())
    return gzip.compress(raw, 9, mtime=0), {"w": w, "h": h, "tw": w * stride, "th": h * stride, "stride": stride}


def water_ramp(water_cfg: dict, deepest_m: float, steps: int) -> dict:
    """The blocks' water by depth for the page: colour and opacity at `steps` depths from 0 to `deepest_m`."""
    depths = np.linspace(0.0, deepest_m, steps)
    rgb = render.water_color(depths, water_cfg) / 255.0
    alpha = render.water_alpha(depths, water_cfg)
    return {"max_depth_m": deepest_m, "colors": [to_hex(c) for c in rgb], "alphas": [round(float(a), 3) for a in alpha]}


# ----------------------------------------------------------------------------- the samples

def samples(g: dict, index: np.ndarray, land: pd.DataFrame, shallow_xy, shallow: dict | None, stations: pd.DataFrame,
            colours: dict, log=print) -> list:
    """The land team's positions, the shallow water's place and the stations as places of the block (`c`, `r`: column
    and row of its cells, row 0 at the front; `z`: the block's height there), with what the page says of each.
    A point outside the block is left out and logged."""
    meta, z = g["meta"], g["z"]
    out = []

    def place(x, y):
        c, r = (float(v) for v in cell_of(meta, x, y))
        if not (0 <= c <= meta["width"] - 1 and 0 <= r <= meta["height"] - 1):
            return None
        height = float(ndimage.map_coordinates(z, [[r], [c]], order=1, mode="nearest")[0])
        return round(c, 2), round(r, 2), height, int(index[int(round(r)), int(round(c))])

    ls = land.sort_values("shore_distance_m").reset_index(drop=True)
    soil = [i for i, r in ls.iterrows() if str(r.medium) != "sediment"]
    for i, r in ls.iterrows():
        at = place(r.x, r.y)
        kind = "sediment" if str(r.medium) == "sediment" else "soil"
        name = f"{'Sediment' if kind == 'sediment' else 'Soil'}, {r.zone}"
        if at is None:
            log(f"{name} is outside the block: not shown")
            continue
        text = [f"{r.shore_distance_m:g} m from the shore", f"{int(r.n_samples)} samples", f"ground {max(at[2], 0.0):.1f} m"]
        recorded = r.get("elevation_m", math.nan)
        if isinstance(recorded, (int, float)) and not math.isnan(recorded):
            text.append(f"recorded elevation {recorded:g} m")
        out.append({"kind": kind, "label": "Sediment" if kind == "sediment" else "Soil", "name": name, "c": at[0], "r": at[1],
                    "z": round(max(at[2], 0.0), 2), "class": at[3], "color": colours[kind], "text": text,
                    "labelled": kind == "sediment" or (bool(soil) and i == soil[len(soil) // 2])})
    if shallow is not None and shallow_xy is not None:
        at = place(*shallow_xy)
        if at is None:
            log("the shallow water's place is outside the block: not shown")
        else:
            out.append({"kind": "water", "label": "Shoreline water", "name": "Shoreline water", "c": at[0], "r": at[1],
                        "z": round(max(at[2], 0.0), 2), "class": at[3], "color": colours["water"], "labelled": True,
                        "text": [f"{shallow['depth_min_m']:g}-{shallow['depth_max_m']:g} m deep", f"{int(shallow['n_samples'])} samples",
                                 "at its recorded place"]})
    for r in stations.itertuples():
        at = place(r.x, r.y)
        if at is None:
            log(f"{r.alias} is outside the block: not shown")
            continue
        name = str(r.station_name) if isinstance(r.station_name, str) and r.station_name != r.alias else ""
        casts = [c for c in profile.casts_of(r.cast_depths_m) if c > 0]
        text = [f"sea floor of the block {-at[2]:.1f} m" if at[2] < 0 else f"the block has land here ({at[2]:.1f} m)"]
        if not math.isnan(float(r.bathymetry_m)):
            text.append(f"recorded depth {float(r.bathymetry_m):g} m")
        if casts:
            text.append("sampling depths " + ", ".join(f"{c:g}" for c in casts) + " m")
        text.append(f"{int(r.n_samples)} samples")
        out.append({"kind": "station", "label": str(r.alias), "name": f"{r.alias}" + (f", {name}" if name else ""), "c": at[0],
                    "r": at[1], "z": round(at[2], 2), "class": at[3], "color": colours["station"], "depths": casts, "text": text,
                    "labelled": True})
    return out


def write_index(root: Path) -> int:
    """sites/index.json, the list the page shows without a site: id, title, country and stations of every site there is.
    Jobs that run side by side each write it from what they find, so a batch writes it once more at its end."""
    import json
    import os
    from .config import read_json
    sites_ = []
    for p in sorted((Path(root) / "sites").glob("*.json")):
        if p.stem == "index":
            continue
        s = read_json(p)
        sites_.append({"id": p.stem, "title": s.get("title", p.stem), "place": s.get("place", ""),
                       "stations": [q["label"] for q in s.get("samples", []) if q["kind"] == "station"],
                       "length_km": round(s["block"]["length_m"] / 1000, 1), "terrain": s.get("terrain", "")})
    part = Path(root) / "sites" / f"index.json.{os.getpid()}.part"   # a name of its own: jobs side by side each write the list
    part.write_text(json.dumps(sites_, separators=(",", ":")), encoding="utf-8")
    os.replace(part, Path(root) / "sites" / "index.json")
    return len(sites_)


def copy_pages(cfg: dict, root: Path, log=print) -> None:
    """The pages of `web/` into the site, as they are; the libraries of `paths.vendor` into its vendor/ (in their .js
    files the texts of `vendor.rewrite` replaced: a bare module name by a path beside the file); and the menu."""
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
    """menu.html: the sites as a menu for the navbar of another site (Bootstrap 4 markup, as the TREC Data Hub's own
    menus): all transects, then one entry a country. The links go to `hub.page`, the page that holds the element there."""
    from collections import Counter
    from html import escape
    from urllib.parse import quote
    from .config import read_json
    index = Path(root) / "sites" / "index.json"
    if not index.exists():
        return
    sites_ = read_json(index)
    page, count = escape(str(H["page"])), '<span class="badge badge-light ml-3">{}</span>'
    item = 'class="dropdown-item d-flex justify-content-between align-items-center"'   # the name left, the number of transects right
    rows = [f'      <a {item} href="{page}?country={quote(c)}"><span>{escape(c)}</span>{count.format(n)}</a>'
            for c, n in sorted(Counter(s["place"] for s in sites_).items())]
    menu = f"""<!-- The menu of the TREC 3D blocks for a Bootstrap 4 navbar: one <li> to put among the navbar's own (web/README.md).
     Written by scripts/60_web_3d.py from sites/index.json; its links go to "{page}", the page that holds <trec-block>. -->
<li class="nav-item dropdown">
  <a class="nav-link dropdown-toggle" href="#" id="maps3dDropdown" data-toggle="dropdown" aria-haspopup="true" aria-expanded="false"><i class="{escape(str(H["icon"]))}"></i> {escape(str(H["label"]))}</a>
  <div class="dropdown-menu dropdown-menu-right" aria-labelledby="maps3dDropdown" style="max-height: calc(100vh - 60px); overflow-y: auto">
      <a {item} href="{page}"><span><i class="far fa-th-list"></i> All transects</span>{count.format(len(sites_))}</a>
      <div class="dropdown-divider"></div>
      <h6 class="dropdown-header">By country</h6>
{chr(10).join(rows)}
  </div>
</li>
"""
    (Path(root) / "menu.html").write_text(menu, encoding="utf-8")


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
