"""The interactive 3D page of a transect: config/web.yml, apart from the figures of params.yml.

A static site for MapLibre GL JS (web/site.html): the terrain and the colours laid on it as Web Mercator tiles in
PMTiles files (one file each, read by HTTP range requests), the samples as GeoJSON and one record per site that
tells the page what there is. Nothing here goes online; `serve` is a local server for looking at the result.
"""
from __future__ import annotations

import io
import math
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from PIL import Image
from pyproj import Geod, Transformer
from rasterio.transform import Affine
from rasterio.warp import Resampling, reproject

from . import profile, rem, render, terrain
from .config import ROOT, hex_to_rgb

WEB_FILE = ROOT / "config" / "web.yml"
MERC = 20037508.342789244          # half the side of the Web Mercator square (EPSG:3857), metres
TILE = 256


def load_cfg(path: Path | str | None = None) -> dict:
    with open(Path(path) if path else WEB_FILE) as f:
        cfg = yaml.safe_load(f)
    for key, value in cfg["paths"].items():
        p = Path(value)
        cfg["paths"][key] = p if p.is_absolute() else ROOT / p
    return cfg


def to_hex(rgb) -> str:
    return "#" + "".join(f"{int(round(float(np.clip(c, 0, 1)) * 255)):02x}" for c in rgb)


# ----------------------------------------------------------------------------- tiles

def lonlat_bounds(meta: dict) -> tuple[float, float, float, float]:
    """West, south, east, north of the grid box (its edges, which are curves in lon/lat)."""
    xs, ys = np.linspace(meta["minx"], meta["maxx"], 33), np.linspace(meta["miny"], meta["maxy"], 33)
    lon, lat = Transformer.from_crs(meta["crs"], "EPSG:4326", always_xy=True).transform(
        np.r_[xs, xs, np.full(33, meta["minx"]), np.full(33, meta["maxx"])],
        np.r_[np.full(33, meta["miny"]), np.full(33, meta["maxy"]), ys, ys])
    return float(lon.min()), float(lat.min()), float(lon.max()), float(lat.max())


def tile_range(bounds: tuple, z: int) -> tuple[int, int, int, int]:
    """The tiles of zoom z that the bounds touch: x0, y0, x1, y1, inclusive (y counts from the north)."""
    n = 2 ** z
    x = lambda lon: (lon + 180.0) / 360.0 * n
    y = lambda lat: (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    return int(x(bounds[0])), int(y(bounds[3])), int(x(bounds[2])), int(y(bounds[1]))


def ground_px_m(z: int, lat: float) -> float:
    """What a tile pixel of zoom z is on the ground at this latitude (metres)."""
    return 2 * MERC / 2 ** z / TILE * math.cos(math.radians(lat))


def mosaic(arr: np.ndarray, meta: dict, z: int, rng: tuple, bounds: tuple) -> np.ndarray:
    """A grid layer on the pixels of the tiles `rng` of zoom z (one array over all of them); NaN outside the grid.
    Averaged where a tile pixel is larger than the grid's cell, bilinear otherwise."""
    x0, y0, x1, y1 = rng
    px = 2 * MERC / 2 ** z / TILE
    coarse = ground_px_m(z, (bounds[1] + bounds[3]) / 2) > 1.5 * float(meta["cell_m"])
    dst = np.full(((y1 - y0 + 1) * TILE, (x1 - x0 + 1) * TILE), np.nan, np.float32)
    reproject(np.asarray(arr, np.float32), dst, src_transform=terrain.grid_transform(meta), src_crs=meta["crs"],
              src_nodata=np.nan, dst_transform=Affine(px, 0.0, -MERC + x0 * TILE * px, 0.0, -px, MERC - y0 * TILE * px),
              dst_crs="EPSG:3857", dst_nodata=np.nan, resampling=Resampling.average if coarse else Resampling.bilinear)
    return dst


def terrarium(height_m: np.ndarray) -> np.ndarray:
    """Heights as Terrarium RGB: height = R * 256 + G + B / 256 - 32768 (steps of 1/256 m)."""
    v = np.clip(np.rint((np.asarray(height_m, np.float64) + 32768.0) * 256.0), 0, 2 ** 24 - 1).astype(np.int64)
    return np.stack([v >> 16, (v >> 8) & 255, v & 255], axis=-1).astype(np.uint8)


def from_terrarium(rgb: np.ndarray) -> np.ndarray:
    v = rgb.astype(np.float64)
    return v[..., 0] * 256.0 + v[..., 1] + v[..., 2] / 256.0 - 32768.0


def png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "PNG", optimize=True)
    return buf.getvalue()


def cut_tiles(image: np.ndarray, z: int, rng: tuple) -> dict:
    x0, y0, x1, y1 = rng
    return {(z, tx, ty): png(np.ascontiguousarray(image[(ty - y0) * TILE:(ty - y0 + 1) * TILE, (tx - x0) * TILE:(tx - x0 + 1) * TILE]))
            for ty in range(y0, y1 + 1) for tx in range(x0, x1 + 1)}


def terrain_tiles(z_m: np.ndarray, meta: dict, zooms: range, outside_m: float) -> dict:
    """{(z, x, y): Terrarium PNG} of a height grid; pixels outside the grid stand at `outside_m`."""
    bounds, tiles = lonlat_bounds(meta), {}
    for z in zooms:
        rng = tile_range(bounds, z)
        h = mosaic(z_m, meta, z, rng, bounds)
        tiles.update(cut_tiles(terrarium(np.where(np.isfinite(h), h, outside_m)), z, rng))
    return tiles


def colour_tiles(rgb: np.ndarray, meta: dict, zooms: range) -> dict:
    """{(z, x, y): RGBA PNG} of a colour grid (sRGB floats, (rows, cols, 3)); transparent outside the grid."""
    bounds, tiles = lonlat_bounds(meta), {}
    for z in zooms:
        rng = tile_range(bounds, z)
        bands = [mosaic(rgb[..., c], meta, z, rng, bounds) for c in range(3)]
        inside = np.isfinite(bands[0])
        rgba = np.stack([np.where(inside, np.clip(np.nan_to_num(b), 0, 1) * 255.0, 0.0) for b in bands] + [inside * 255.0], axis=-1)
        tiles.update(cut_tiles(np.rint(rgba).astype(np.uint8), z, rng))
    return tiles


def write_pmtiles(path: Path, tiles: dict, bounds: tuple, metadata: dict) -> int:
    """The tiles as one PMTiles (v3) file, in the order of their ids; returns its size in bytes."""
    from pmtiles.tile import Compression, TileType, zxy_to_tileid
    from pmtiles.writer import Writer
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    e7 = lambda v: int(round(v * 1e7))
    with open(part, "wb") as f:
        w = Writer(f)
        for tid, data in sorted((zxy_to_tileid(*key), data) for key, data in tiles.items()):
            w.write_tile(tid, data)
        w.finalize({"tile_type": TileType.PNG, "tile_compression": Compression.NONE,
                    "min_lon_e7": e7(bounds[0]), "min_lat_e7": e7(bounds[1]), "max_lon_e7": e7(bounds[2]), "max_lat_e7": e7(bounds[3]),
                    "center_zoom": max(k[0] for k in tiles) - 2, "center_lon_e7": e7((bounds[0] + bounds[2]) / 2),
                    "center_lat_e7": e7((bounds[1] + bounds[3]) / 2)}, metadata)
    part.rename(path)
    return path.stat().st_size


# ----------------------------------------------------------------------------- colours and their legends

def sea_rgb(z_m: np.ndarray, water_cfg: dict) -> np.ndarray:
    """The blocks' water colour by depth (render.water.color_stops), for every cell as if it were sea."""
    return (render.water_color(-np.minimum(z_m, 0.0), water_cfg) / 255.0).astype(np.float32)


def round_up(value: float) -> float:
    """The smallest of 1, 2, 3, 4, 5, 6, 8, 10 x 10^k that is not under `value` (the end of a legend bar)."""
    k = 10.0 ** math.floor(math.log10(max(value, 1.0)))
    return min(f * k for f in (1, 2, 3, 4, 5, 6, 8, 10) if f * k >= value)


def sea_legend(z_m: np.ndarray, land: np.ndarray, water_cfg: dict, steps: int) -> dict | None:
    if land.all():
        return None
    deepest = round_up(float(-z_m[~land].min()))
    depths = np.linspace(0.0, deepest, steps)
    return {"type": "ramp", "title": "Sea floor depth (m)", "colors": [to_hex(c) for c in render.water_color(depths, water_cfg) / 255.0],
            "ticks": [[0.0, "0"], [0.5, f"{deepest / 2:g}"], [1.0, f"{deepest:g}"]]}


def landcover_drape(grid: dict, params: dict, D: dict) -> tuple[np.ndarray, list]:
    """The land by its class (Coastal Zones 2018, else WorldCover: the blocks' colours), the sea by depth; and the legend."""
    W = params["render"]["water"]
    rgb = sea_rgb(grid["z"], W)
    layer = render.land_layer("coastal_zones", grid, params["sources"])
    land, legend = grid["land"], []
    if layer:
        rgb[land] = render.paint_classes(layer["codes"], layer["colours"], layer["fallback"])[land]
        shares = sorted(layer["fractions"].items(), key=lambda kv: -kv[1])
        items = [{"label": layer["labels"].get(c, str(c)), "color": to_hex(layer["colours"].get(c, layer["fallback"]))}
                 for c, share in shares if share >= float(D["legend_min_share"])][:int(D["legend_max_classes"])]
        legend.append({"type": "classes", "title": "Land cover / land use", "items": items})
    else:
        rgb[land] = hex_to_rgb(params["sources"]["landcover"].get("fallback_color", "#cfc6b4"))
    sea = sea_legend(grid["z"], land, W, int(D["sea_ramp_steps"]))
    return rgb, legend + ([sea] if sea else [])


def rem_drape(grid: dict, rem_cfg: dict, params: dict, D: dict) -> tuple[np.ndarray, list]:
    """The land by its height above the nearest water (the REM of the lidar block, its plate's colours), the sea by
    depth; land without lidar keeps the fallback colour."""
    P, W = rem_cfg["plate"], params["render"]["water"]
    rem_g, land = grid["rem"], grid["land"]
    known = land & np.isfinite(rem_g)
    above = known & (rem_g > 0)
    hi = max(float(np.percentile(rem_g[above], P["clip_percentile"])) if above.any() else 1.0, 0.5)
    hi = min(hi, float(P.get("clip_m") or hi))
    low, gamma = P["low_scale_m"], P.get("gamma", 0.5)
    rgb = sea_rgb(grid["z"], W)
    rgb[land] = hex_to_rgb(params["sources"]["landcover"].get("fallback_color", "#cfc6b4"))
    colours = rem.ramp(rem.ramp_t(np.nan_to_num(rem_g), hi, low, gamma), P["ramp"])
    colours[np.nan_to_num(rem_g) < 0] = hex_to_rgb(P["below"])
    rgb[known] = colours[known]
    frac = np.linspace(0.0, 1.0, int(D["sea_ramp_steps"]))
    legend = [{"type": "ramp", "title": "Height above the nearest water (m)",
               "colors": [to_hex(c) for c in rem.ramp(0.93 - 0.90 * frac, P["ramp"])],
               "ticks": [[float(rem.ramp_frac(v, hi, low, gamma)), f"{v:g}"] for v in (0, 1, 2, 5, 10) if v < 0.8 * hi]
                        + [[1.0, f"{hi:.0f}+"]]}]
    if (known & (rem_g < 0)).any():
        legend.append({"type": "classes", "title": "", "items": [{"label": "land below its water level", "color": P["below"]}]})
    sea = sea_legend(grid["z"], land, W, int(D["sea_ramp_steps"]))
    return rgb, legend + ([sea] if sea else [])


# ----------------------------------------------------------------------------- the samples and the site's record

def _lonlat(df: pd.DataFrame, crs: str) -> tuple[np.ndarray, np.ndarray]:
    """lon, lat of a derived table (its own columns, else its x, y in the grid's CRS)."""
    if {"lon", "lat"} <= set(df.columns):
        return df.lon.to_numpy(float), df.lat.to_numpy(float)
    return Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(df.x.to_numpy(float), df.y.to_numpy(float))


def heights_at(grids: dict, lon, lat) -> dict:
    """{terrain key: the height of that terrain at the places}."""
    out = {}
    for key, g in grids.items():
        x, y = Transformer.from_crs("EPSG:4326", g["meta"]["crs"], always_xy=True).transform(np.asarray(lon, float), np.asarray(lat, float))
        out[key] = terrain.height_at(g, x, y)
    return out


def samples_geojson(land: pd.DataFrame, shallow: dict | None, stations: pd.DataFrame, grids: dict, names: dict, colours: dict) -> dict:
    """The land team's positions, the shallow water's place and the Tara stations as points; `title` and `text`
    (lines) are what the page shows for one. `grids`: {terrain key: grid}, `names`: {terrain key: a short name}."""
    crs = next(iter(grids.values()))["meta"]["crs"]
    feats = []

    def add(lon, lat, kind, title, lines):
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(float(lon), 6), round(float(lat), 6)]},
                      "properties": {"kind": kind, "color": colours[kind], "title": title, "text": "\n".join(lines)}})

    lon, lat = _lonlat(land, crs)
    h = heights_at(grids, lon, lat)
    for i, r in enumerate(land.itertuples()):
        kind = "sediment" if str(r.medium) == "sediment" else "soil"
        ground = " · ".join(f"{h[k][i]:.1f} m ({names[k]})" for k in grids)
        recorded = getattr(r, "elevation_m", math.nan)
        lines = [f"{r.shore_distance_m:g} m from the shore", f"{int(r.n_samples)} samples", f"ground: {ground}"]
        if isinstance(recorded, (int, float)) and not math.isnan(recorded):
            lines.append(f"recorded elevation: {recorded:g} m")
        add(lon[i], lat[i], kind, f"{'Sediment' if kind == 'sediment' else 'Soil'}, {r.zone}", lines)
    if shallow:
        add(shallow["lon"], shallow["lat"], "water", "Shoreline water",
            [f"{shallow['depth_min_m']:g}-{shallow['depth_max_m']:g} m deep", f"{int(shallow['n_samples'])} samples"])
    if len(stations):
        lon, lat = _lonlat(stations, crs)
        h = next(iter(heights_at(grids, lon, lat).values()))    # under the sea every terrain is the grid's floor
        for i, r in enumerate(stations.itertuples()):
            name = str(r.station_name) if isinstance(r.station_name, str) and r.station_name != r.alias else ""
            lines = [f"sea floor on this page: {-h[i]:.1f} m" if h[i] < 0 else f"this page has land here ({h[i]:.1f} m)"]
            if not math.isnan(float(r.bathymetry_m)):
                lines.append(f"recorded depth: {float(r.bathymetry_m):g} m")
            casts = profile.casts_of(r.cast_depths_m)
            if casts:
                lines.append("sampling depths: " + ", ".join(f"{c:g}" for c in casts) + " m")
            lines.append(f"{int(r.n_samples)} samples")
            add(lon[i], lat[i], "station", f"{r.alias}" + (f", {name}" if name else ""), lines)
    return {"type": "FeatureCollection", "features": feats}


def views(geo: dict, bounds: tuple, V: dict) -> tuple[dict, list]:
    """Where the page opens (over the land transect, looking from the shore inland) and the places its buttons go to."""
    land = [f["geometry"]["coordinates"] for f in geo["features"] if f["properties"]["kind"] in ("soil", "sediment")]
    stations = [f for f in geo["features"] if f["properties"]["kind"] == "station"]
    centre = [float(np.mean([p[0] for p in land])), float(np.mean([p[1] for p in land]))]
    bearing = 0.0
    if len(land) > 1:                                         # the positions are sorted from the shore inland
        bearing = Geod(ellps="WGS84").inv(land[0][0], land[0][1], land[-1][0], land[-1][1])[0] % 360
    home = {"center": [round(c, 6) for c in centre], "zoom": V["zoom"], "pitch": V["pitch"], "bearing": round(bearing, 1)}
    out = [dict(home, label="Land transect")]
    for f in stations:                                        # from the station towards the land transect
        lon, lat = f["geometry"]["coordinates"]
        to_land = Geod(ellps="WGS84").inv(lon, lat, centre[0], centre[1])[0] % 360
        out.append({"label": f["properties"]["title"].split(",")[0], "center": [lon, lat], "zoom": V["zoom"] - 1.2,
                    "pitch": V["pitch"], "bearing": round(to_land, 1)})
    out.append({"label": "Whole block", "bounds": [[bounds[0], bounds[1]], [bounds[2], bounds[3]]], "pitch": V["block_pitch"],
                "bearing": round(bearing, 1)})
    return home, out


# ----------------------------------------------------------------------------- looking at it

def serve(root: Path, port: int) -> None:
    """A local server of the site, with the HTTP range requests PMTiles is read by (Python's own has none)."""
    import functools
    import http.server
    import os
    import re

    class Handler(http.server.SimpleHTTPRequestHandler):
        def send_head(self):
            self._left = None
            rng = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
            path = self.translate_path(self.path)
            if not rng or rng.groups() == ("", "") or not os.path.isfile(path):
                return super().send_head()
            size = os.path.getsize(path)
            a, b = rng.groups()
            start, end = (max(size - int(b), 0), size - 1) if a == "" else (int(a), min(int(b) if b else size - 1, size - 1))
            if start > end:
                self.send_error(416, "Requested Range Not Satisfiable")
                return None
            f = open(path, "rb")
            f.seek(start)
            self.send_response(206)
            self.send_header("Content-Type", self.guess_type(path))
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self._left = end - start + 1
            return f

        def copyfile(self, source, outputfile):
            if getattr(self, "_left", None) is None:
                return super().copyfile(source, outputfile)
            outputfile.write(source.read(self._left))

        def end_headers(self):
            self.send_header("Cache-Control", "no-cache")     # a site built again shows at once
            super().end_headers()

        def log_message(self, *args):
            pass

    http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=str(root))).serve_forever()
