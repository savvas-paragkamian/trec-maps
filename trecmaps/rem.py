"""Lidar terrain and the relative elevation model (REM) of a transect: config/rem.yml, apart from the grid of params.yml.

REM = terrain - water surface. The water is Copernicus Coastal Zones 2018 (the transect's saved polygons): the sea
classes stand at the datum's zero, an inland water body at a low percentile of the lidar on it (or on its bank).
Every land cell takes the inverse-distance mean of the levels of its nearest water-edge cells, as in forge3d's
REM example. Nothing here goes online: scripts/05_get_lidar.py saves the windows.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import yaml
from pyproj import Transformer
from scipy import ndimage
from scipy.spatial import cKDTree

from . import sites, terrain
from .config import ROOT, hex_to_rgb

REM_FILE = ROOT / "config" / "rem.yml"


# ----------------------------------------------------------------------------- config, box, source

def load_cfg(path: Path | str | None = None) -> dict:
    with open(Path(path) if path else REM_FILE) as f:
        cfg = yaml.safe_load(f)
    for key, value in cfg["paths"].items():
        p = Path(value)
        cfg["paths"][key] = (p if p.is_absolute() else ROOT / p).resolve()
    return cfg


def land_points(params: dict, tcfg: dict) -> tuple[pd.DataFrame, list[dict]]:
    """The land positions of the transect's site and the shallow water samples' place: the points the box holds."""
    land = sites.load_land_positions(params, tcfg["land_site"])
    points = [{"lon": float(r.lon), "lat": float(r.lat)} for r in land.itertuples()]
    shallow = sites.load_shoreline_water(params, tcfg["land_site"])
    if shallow:
        points.append({"lon": shallow["lon"], "lat": shallow["lat"]})
    return land, points


def source_for(cfg: dict, points: list[dict]) -> tuple[str, dict] | tuple[None, None]:
    """The first source whose lon/lat extent holds every point and its margin (about 0.02 degrees)."""
    lon = [p["lon"] for p in points]
    lat = [p["lat"] for p in points]
    pad = cfg["box"]["margin_m"] / 111_000 * 1.5
    for name, src in cfg["sources"].items():
        e = src["extent"]
        if e[0] <= min(lon) - pad and e[1] <= min(lat) - pad and e[2] >= max(lon) + pad and e[3] >= max(lat) + pad:
            return name, src
    return None, None


def rem_box(cfg: dict, src: dict, points: list[dict], download: bool = False) -> dict:
    """The REM box in the source's CRS, snapped to the REM cell; `download`: the same box at the source's own
    cells, snapped outward to the REM cell, with no cap on the number of cells."""
    B = cfg["box"]
    box = terrain.metric_bbox(points, src["crs"], B["margin_m"], float(B["cell_m"]), B.get("max_cells"))
    if not download:
        return box
    res = float(src["res_m"])
    out = dict(box, cell_m=res)
    out["minx"], out["miny"] = math.floor(box["minx"] / res) * res, math.floor(box["miny"] / res) * res
    out["maxx"], out["maxy"] = math.ceil(box["maxx"] / res) * res, math.ceil(box["maxy"] / res) * res
    out["width"], out["height"] = int(round((out["maxx"] - out["minx"]) / res)), int(round((out["maxy"] - out["miny"]) / res))
    return out


def lidar_path(cfg: dict, source: str, transect: str) -> Path:
    return cfg["paths"]["lidar_dir"] / source / f"{source}_{transect}.tif"


def lidar_grid_path(cfg: dict, source: str, transect: str) -> Path:
    """The lidar window over the transect's whole grid box (for a block from lidar), at `grid.res_m`."""
    return cfg["paths"]["lidar_dir"] / source / f"{source}_{transect}_grid.tif"


def source_box(meta: dict, src: dict, res: float, pad_m: float = 20.0) -> dict:
    """A box of the grid (`meta`, its CRS) in the source's CRS, padded and snapped outward to `res`."""
    tr = Transformer.from_crs(meta["crs"], src["crs"], always_xy=True)
    xs = np.r_[np.linspace(meta["minx"], meta["maxx"], 25), np.linspace(meta["minx"], meta["maxx"], 25),
               np.full(25, meta["minx"]), np.full(25, meta["maxx"])]
    ys = np.r_[np.full(25, meta["miny"]), np.full(25, meta["maxy"]),
               np.linspace(meta["miny"], meta["maxy"], 25), np.linspace(meta["miny"], meta["maxy"], 25)]
    x, y = tr.transform(xs, ys)
    box = {"crs": src["crs"], "cell_m": float(res),
           "minx": math.floor((x.min() - pad_m) / res) * res, "miny": math.floor((y.min() - pad_m) / res) * res,
           "maxx": math.ceil((x.max() + pad_m) / res) * res, "maxy": math.ceil((y.max() + pad_m) / res) * res}
    box["width"], box["height"] = int(round((box["maxx"] - box["minx"]) / res)), int(round((box["maxy"] - box["miny"]) / res))
    return box


def coverage_query(src: dict, box: dict) -> dict:
    """The request for the box at the source's own cells."""
    if src["kind"] == "wcs10":
        return {"service": "WCS", "version": "1.0.0", "request": "GetCoverage", "coverage": src["coverage"],
                "crs": src["crs"], "bbox": f"{box['minx']},{box['miny']},{box['maxx']},{box['maxy']}",
                "resx": box["cell_m"], "resy": box["cell_m"], "format": "GeoTIFF",
                **({"interpolation": "bilinear"} if float(box["cell_m"]) != float(src["res_m"]) else {})}
    if src["kind"] == "wcs20":
        return {"service": "WCS", "version": "2.0.1", "request": "GetCoverage", "coverageid": src["coverage"],
                "subset": [f"x({box['minx']},{box['maxx']})", f"y({box['miny']},{box['maxy']})"],
                "format": "image/tiff"}
    raise SystemExit(f"source kind {src['kind']!r} is not implemented yet")


# ----------------------------------------------------------------------------- terrain and water

def read_dtm(path: Path, src: dict, bbox: dict) -> np.ndarray:
    """The lidar window onto the REM box, averaged to its cell; NaN where the source has no data."""
    with rasterio.open(path) as ds:
        nodata = ds.nodata if ds.nodata is not None else src.get("nodata")
        dtm = terrain._reproject(rasterio.band(ds, 1), bbox, "average", src_nodata=nodata)
    dtm[(dtm < -500) | (dtm > 9000)] = np.nan                  # fill values the file does not declare
    return dtm


def water_mask(dtm: np.ndarray, codes: np.ndarray, cfg: dict) -> tuple[np.ndarray, np.ndarray]:
    """(water, sea). A sea-class cell whose lidar stands more than `sea_land_tol_m` above sea level is land (the
    polygons are generalised); a cell without lidar inside a water polygon is water; lidar at or under sea level
    connected to the sea is sea."""
    W = cfg["water"]
    water = np.isin(codes, W["codes"])
    sea = np.isin(codes, W["sea_codes"])
    high = np.isfinite(dtm) & (dtm > float(W["sea_level_m"]) + float(W["sea_land_tol_m"]))
    sea &= ~high
    water &= ~(np.isin(codes, W["sea_codes"]) & high)
    # lidar at or under sea level that runs into the sea is sea (a harbour, wet rock the polygons call land);
    # land under sea level behind higher ground (a polder behind its dyke) does not touch it and stays land
    low = np.isfinite(dtm) & (dtm <= float(W["sea_level_m"]))
    labels, _ = ndimage.label(low | sea)
    wet = np.unique(labels[sea])
    joined = np.isin(labels, wet[wet > 0]) & low & ~water
    sea |= joined
    water |= joined
    return water, sea


def water_levels(dtm: np.ndarray, water: np.ndarray, sea: np.ndarray, cfg: dict) -> tuple[np.ndarray, list[dict]]:
    """The level of every water cell (NaN elsewhere) and one record per inland water body."""
    W = cfg["water"]
    level = np.full(dtm.shape, np.nan, np.float32)
    level[sea] = float(W["sea_level_m"])
    inland = water & ~sea
    labels, n = ndimage.label(inland, structure=np.ones((3, 3)))
    bodies = []
    q = float(W["inland_percentile"])
    for i, sl in enumerate(ndimage.find_objects(labels), start=1):
        body = labels[sl] == i
        z = dtm[sl][body]
        z = z[np.isfinite(z)]
        how = "lidar on it"
        if z.size < max(10, 0.05 * body.sum()):                # no lidar on the water: its bank
            pad = tuple(slice(max(s.start - 4, 0), s.stop + 4) for s in sl)
            ring = ndimage.binary_dilation(labels[pad] == i, iterations=3) & ~water[pad]
            z = dtm[pad][ring]
            z = z[np.isfinite(z)]
            how = "its bank"
        lv = float(np.percentile(z, q)) if z.size else float(W["sea_level_m"])
        level[sl][body] = lv
        bodies.append({"cells": int(body.sum()), "level_m": round(lv, 2), "from": how if z.size else "no lidar: sea level"})
    return level, sorted(bodies, key=lambda b: -b["cells"])


def water_surface(level: np.ndarray, water: np.ndarray, codes: np.ndarray, cell_m: float, cfg: dict) -> dict:
    """At every cell the water level it is measured against: its own on water, on land the inverse-distance
    mean of the levels of the `k_nearest` water-edge cells. Also the distance to the nearest water and its class."""
    W = cfg["water"]
    edge = water & ndimage.binary_dilation(~water)
    if not edge.any():
        raise SystemExit("no water in the REM box (Coastal Zones has none there)")
    er, ec = np.nonzero(edge)
    tree = cKDTree(np.column_stack([er, ec]).astype(np.float32) * cell_m)
    surface = np.where(water, level, np.nan).astype(np.float32)
    dist = np.zeros(level.shape, np.float32)
    nearest = np.where(water, codes, 0).astype(np.int32)
    lr, lc = np.nonzero(~water)
    k = min(int(W["k_nearest"]), len(er))
    d, idx = tree.query(np.column_stack([lr, lc]).astype(np.float32) * cell_m, k=k, workers=-1)
    d, idx = d.reshape(len(lr), k), idx.reshape(len(lr), k)
    w = 1.0 / np.maximum(d, 1e-3) ** float(W["idw_power"])
    lv = level[er[idx], ec[idx]]
    surface[lr, lc] = (w * lv).sum(1) / w.sum(1)
    dist[lr, lc] = d[:, 0]
    nearest[lr, lc] = codes[er[idx[:, 0]], ec[idx[:, 0]]]
    return {"surface": surface, "dist": dist, "nearest": nearest}


def build_rem(dtm: np.ndarray, codes: np.ndarray, bbox: dict, cfg: dict) -> dict:
    """The REM of the box: terrain (gaps on land filled from their neighbours), water, levels, surface, REM."""
    water, sea = water_mask(dtm, codes, cfg)
    empty = ~np.isfinite(dtm)
    filled = empty & ~water
    z = dtm.copy()
    if filled.any():
        z = terrain.nearest_fill(z, ~empty)
    level, bodies = water_levels(dtm, water, sea, cfg)
    z = np.where(water & empty, level, z).astype(np.float32)
    ws = water_surface(level, water, codes, bbox["cell_m"], cfg)
    rem = (z - ws["surface"]).astype(np.float32)
    return {"z": z, "dtm": dtm, "rem": rem, "water": water, "sea": sea, "filled": filled, "codes": codes,
            "level": level, "bodies": bodies, **ws, "meta": dict(bbox)}


def save_rem(R: dict, derived: Path) -> None:
    np.savez_compressed(derived / "rem.npz", **{k: R[k] for k in ("z", "dtm", "rem", "water", "sea", "filled", "codes",
                                                                    "surface", "dist", "nearest")})
    m = R["meta"]
    profile = {"driver": "GTiff", "width": m["width"], "height": m["height"], "count": 2, "dtype": "float32",
               "crs": m["crs"], "transform": terrain.grid_transform(m), "nodata": np.nan, "compress": "deflate"}
    part = derived / "rem.tif.part"
    with rasterio.open(part, "w", **profile) as dst:
        dst.write(R["z"], 1)
        dst.write(np.where(R["water"], np.nan, R["rem"]).astype(np.float32), 2)
        dst.set_band_description(1, "terrain_m")
        dst.set_band_description(2, "rem_m")
    part.rename(derived / "rem.tif")


def load_rem(derived: Path, meta: dict) -> dict:
    data = np.load(derived / "rem.npz")
    R = {k: data[k] for k in data.files}
    R["meta"] = meta
    return R


def lidar_grid(params: dict, tcfg: dict, cfg: dict, grid: dict, log=print) -> dict:
    """The transect's grid at `block.cell_m` with the lidar on land: heights from the lidar where it has data (the
    GLO-30 / EMODnet grid elsewhere, the sea floor under the water), the land where the REM's water is not, and
    the REM (`rem`, NaN on water and off the lidar) for the land's colours. Same keys as `terrain.load_grid`."""
    _, points = land_points(params, tcfg)
    source, src = source_for(cfg, points)
    path = lidar_grid_path(cfg, source, tcfg["name"]) if source else None
    if path is None or not path.exists():
        raise SystemExit(f"no lidar over the grid of {tcfg['name']}: run scripts/05_get_lidar.py --transect {tcfg['name']} --grid")
    m = grid["meta"]
    cell = float(cfg["block"]["cell_m"])
    fine = dict(m, cell_m=cell, width=int(round((m["maxx"] - m["minx"]) / cell)), height=int(round((m["maxy"] - m["miny"]) / cell)))
    dtm = read_dtm(path, src, fine)
    codes = terrain.read_polygons(terrain.coastal_zones_path(params, tcfg["name"]), fine)
    R = build_rem(dtm, codes, fine, cfg)
    c, r = np.meshgrid(np.arange(fine["width"]) + 0.5, np.arange(fine["height"]) + 0.5)
    src_rc = list(terrain.xy_to_rowcol(fine["minx"] + c * cell, fine["maxy"] - r * cell, m))
    up = lambda a, order: ndimage.map_coordinates(a, src_rc, order=order, mode="nearest")
    z_old = up(grid["z"].astype(np.float32), 1)
    have = np.isfinite(dtm) | R["water"]
    land = np.where(have, ~R["water"], up(grid["land"].astype(np.uint8), 0).astype(bool))
    z = np.where(land, np.where(np.isfinite(dtm), R["z"], z_old), np.minimum(z_old, -0.5)).astype(np.float32)
    rem = np.where(land & np.isfinite(dtm), R["rem"], np.nan).astype(np.float32)
    log(f"lidar block: {source}, {fine['width']} x {fine['height']} cells of {cell:g} m; lidar on {np.isfinite(dtm)[land].mean():.1%} "
        f"of the land; land {land.mean():.1%} of the grid (GLO-30: {grid['land'].mean():.1%})")
    return {"z": z, "land": land, "dem": z, "bathy": z_old, "landcover": up(grid["landcover"], 0), "coastal_zones": codes,
            "rem": rem, "meta": fine, "source": (source, src)}


# ----------------------------------------------------------------------------- the samples

def sample_rows(params: dict, site_id: str) -> pd.DataFrame:
    """One row per land sample of the site: ID, context, zone, medium, shore distance, lon/lat (the event's, else the site's)."""
    df = sites.read_export(params, "samples_xlsx")
    rows = df[df["Site ID"] == site_id].copy()
    attrs = rows["Event specific attributes"].map(sites.parse_attributes)
    out = pd.DataFrame({
        "sample_id": rows["Sample ID"].astype(str),
        "site_id": site_id,
        "context": rows["Local environmental context"].astype(str).str.strip(),
        "medium": rows["Environmental medium"].astype(str).str.strip(),
        "shore_distance_m": attrs.map(lambda a: sites.to_float(a.get("shore_distance"))),
        "lat": sites._numeric(rows, "Event latitude start (DD)").fillna(sites._numeric(rows, "Site latitude (DD)")),
        "lon": sites._numeric(rows, "Event longitude start (DD)").fillna(sites._numeric(rows, "Site longitude (DD)")),
    })
    out["zone"] = out["context"].str.split().str[0]
    return out.reset_index(drop=True)


def at(arr: np.ndarray, rows, cols, order: int = 1) -> np.ndarray:
    return ndimage.map_coordinates(arr.astype(np.float32), [rows, cols], order=order, mode="nearest")


def sample_table(R: dict, samples: pd.DataFrame, cfg: dict, glo30: dict | None, info: dict) -> pd.DataFrame:
    """The REM table: one row per sample, read at its event coordinates. No coordinates in the table."""
    m = R["meta"]
    x, y = Transformer.from_crs("EPSG:4326", m["crs"], always_xy=True).transform(samples.lon.to_numpy(), samples.lat.to_numpy())
    row, col = terrain.xy_to_rowcol(x, y, m)
    inside = (row >= 0) & (col >= 0) & (row <= m["height"] - 1) & (col <= m["width"] - 1)
    r = max(1, int(round(float(cfg["table"]["radius_m"]) / m["cell_m"])))
    med = []
    for i, j in zip(np.rint(row).astype(int), np.rint(col).astype(int)):
        win = R["dtm"][max(i - r, 0):i + r + 1, max(j - r, 0):j + r + 1]
        yy, xx = np.mgrid[max(i - r, 0) - i:min(i + r + 1, m["height"]) - i, max(j - r, 0) - j:min(j + r + 1, m["width"]) - j]
        win = win[(yy ** 2 + xx ** 2) * m["cell_m"] ** 2 <= float(cfg["table"]["radius_m"]) ** 2]
        med.append(float(np.nanmedian(win)) if np.isfinite(win).any() else math.nan)
    nearest = R["nearest"][np.clip(np.rint(row).astype(int), 0, m["height"] - 1), np.clip(np.rint(col).astype(int), 0, m["width"] - 1)]
    out = samples.drop(columns=["lat", "lon"]).copy()
    out["transect"] = info["transect"]
    out["elev_lidar_m"] = np.where(inside, at(R["dtm"], row, col), np.nan).round(2)
    out["elev_lidar_r5_median_m"] = np.where(inside, med, np.nan).round(2)
    out["rem_m"] = np.where(inside, at(R["rem"], row, col), np.nan).round(2)
    out["water_level_m"] = np.where(inside, at(R["surface"], row, col), np.nan).round(2)
    out["water_dist_m"] = np.where(inside, at(R["dist"], row, col), np.nan).round(1)
    out["water_class"] = np.where(inside, nearest, 0)
    out["on_water"] = np.where(inside, at(R["water"].astype(np.float32), row, col, order=0) > 0.5, False)
    if glo30 is not None:
        gm = glo30["meta"]
        gx, gy = Transformer.from_crs("EPSG:4326", gm["crs"], always_xy=True).transform(samples.lon.to_numpy(), samples.lat.to_numpy())
        out["elev_glo30_m"] = at(np.nan_to_num(glo30["dem"], nan=0.0), *terrain.xy_to_rowcol(gx, gy, gm)).round(2)
    out["filled"] = np.where(inside, at(R["filled"].astype(np.float32), row, col, order=0) > 0.5, False)
    out["source"], out["source_res_m"], out["datum"] = info["source"], info["res_m"], info["datum"]
    return out


# ----------------------------------------------------------------------------- the plate

def rem_rgb(R: dict, P: dict) -> tuple[np.ndarray, float]:
    """sRGB colours of the REM (forge3d's stretch), the water and the land below its water level; and the clip value."""
    rem, water = R["rem"], R["water"]
    land = ~water & np.isfinite(rem)
    hi = max(float(np.percentile(rem[land & (rem > 0)], P["clip_percentile"])) if (land & (rem > 0)).any() else 1.0, 0.5)
    if P.get("clip_m"):
        hi = min(hi, float(P["clip_m"]))
    t = ramp_t(rem, hi, P["low_scale_m"], P.get("gamma", 0.5))
    rgb = ramp(t, P["ramp"])
    rgb[land & (rem < 0)] = hex_to_rgb(P["below"])
    rgb[water] = hex_to_rgb(P["water"])
    return rgb.astype(np.float32), hi


def ramp_frac(rem, hi: float, low: float, gamma: float = 0.5) -> np.ndarray:
    """Where a REM value falls along the ramp, 0 at the water's level to 1 at the clip value: the example's
    log1p(rem / low) / log1p(hi / low), raised to `gamma` (0.5 in the example)."""
    norm = np.log1p(np.clip(rem, 0.0, hi) / low) / math.log1p(hi / low)
    return np.clip(norm, 0.0, 1.0) ** float(gamma)


def ramp_t(rem, hi: float, low: float, gamma: float = 0.5) -> np.ndarray:
    """The ramp's position: 0.93 (cream) at the water's level to 0.03 (dark) at the clip value, as in the example."""
    return 0.03 + 0.90 * (1.0 - ramp_frac(rem, hi, low, gamma))


def ramp(t: np.ndarray, stops: list) -> np.ndarray:
    pos = np.array([s[0] for s in stops], float)
    cols = np.array([hex_to_rgb(s[1]) for s in stops], float)
    return np.stack([np.interp(t, pos, cols[:, c]) for c in range(3)], axis=-1)


def flat_water(rgba: np.ndarray, depth: np.ndarray, camera: dict, water: np.ndarray, meta: dict, colour: str) -> np.ndarray:
    """Paint every pixel whose ray meets a water cell in the flat water colour: the tracer's noise on a flat plate
    seen from straight above makes rings round the centre (moire) at final size."""
    from . import render
    H, W = depth.shape
    hit = np.asarray(camera["origin"], float)[None, None, :] + render.pixel_rays(camera, W, H) * depth[..., None]
    col = np.floor(hit[..., 0] / meta["cell_m"] + meta["width"] / 2.0).astype(np.int64)
    row = np.floor(hit[..., 2] / meta["cell_m"] + meta["height"] / 2.0).astype(np.int64)
    ok = np.isfinite(depth) & (col >= 0) & (row >= 0) & (col < meta["width"]) & (row < meta["height"])
    wet = np.zeros(depth.shape, bool)
    wet[ok] = water[row[ok], col[ok]]
    out = rgba.copy()
    out[wet, :3] = np.rint(hex_to_rgb(colour) * 255).astype(np.uint8)
    return out


def top_down_camera(shape: tuple[int, int], cell_m: float, size_px: tuple[int, int], top_y: float, P: dict) -> dict:
    """A pinhole straight above the plate's centre, north up (row 0 is north = -Z), the plate filling `fill` of the frame."""
    rows, cols = shape
    fov = math.radians(float(P["camera"]["fov_y_deg"]))
    aspect = size_px[0] / size_px[1]
    half = max(rows * cell_m / 2, cols * cell_m / 2 / aspect) / float(P["camera"]["fill"])
    dist = half / math.tan(fov / 2) + top_y
    return {"model": "pinhole", "origin": (0.0, dist, 0.0), "look_at": (0.0, 0.0, 0.0), "up": (0.0, 0.0, -1.0),
            "fov_y": float(P["camera"]["fov_y_deg"])}
