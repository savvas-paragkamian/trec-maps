"""Lidar terrain and the relative elevation model (REM) of a transect: config/rem.yml, apart from the grid of params.yml.

`lidar_grid` gives a block's grid finer cells with the lidar's heights and coastline (30_render_3d.py --lidar, 60_web_3d.py).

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
from .config import ROOT, hex_to_rgb, read_json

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
    """The land positions of the transect's site and the shallow water samples' place: the points the box holds.
    For a site's own block (events.py): the middle of its events."""
    if tcfg.get("site"):
        from . import events
        return pd.DataFrame(columns=sites.LAND_COLUMNS), [{"lon": q["lon"], "lat": q["lat"]} for q in events.site_points(params, tcfg)[:1]]
    land = sites.load_land_positions(params, tcfg["land_site"])
    points = [{"lon": float(r.lon), "lat": float(r.lat)} for r in land.itertuples()]
    shallow = sites.load_shoreline_water(params, tcfg["land_site"])
    if shallow:
        points.append({"lon": shallow["lon"], "lat": shallow["lat"]})
    return land, points


def source_for(cfg: dict, points: list[dict], country: str | None = None) -> tuple[str, dict] | tuple[None, None]:
    """The first source that holds the transect: its `countries`, where it names any, include the site's, and its
    lon/lat `extent`, where it has one, holds every point and its margin (about 0.02 degrees)."""
    lon = [p["lon"] for p in points]
    lat = [p["lat"] for p in points]
    pad = cfg["box"]["margin_m"] / 111_000 * 1.5
    for name, src in cfg["sources"].items():
        e = src.get("extent")
        if src.get("countries") and country not in src["countries"]:
            continue
        if e is None or (e[0] <= min(lon) - pad and e[1] <= min(lat) - pad and e[2] >= max(lon) + pad and e[3] >= max(lat) + pad):
            return name, src
    return None, None


def transect_source(params: dict, tcfg: dict, cfg: dict) -> tuple[str, dict] | tuple[None, None]:
    """The source of a transect (`source_for` with its land positions and its site's country)."""
    country = str(sites.load_sites(params).country.get(tcfg["land_site"], ""))
    return source_for(cfg, land_points(params, tcfg)[1], country)


def lidar_info(path: Path, src: dict) -> dict:
    """What a saved window is: its citation, the heights' datum and the cell of its source (m). A window cut from a
    tile set has them beside it (<file>.json, written when it was fetched); a service's own are the source's."""
    note = Path(path).with_suffix(".json")
    if note.exists():
        return read_json(note)
    return {"citation": src["citation"], "datum": src["datum"], "res_m": float(src["res_m"])}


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
    if src.get("extent"):                                      # no further than the source reaches (a service answers an error beyond it)
        e = src["extent"]
        ex, ey = Transformer.from_crs("EPSG:4326", src["crs"], always_xy=True).transform([e[0], e[2], e[0], e[2]], [e[1], e[1], e[3], e[3]])
        box["minx"], box["miny"] = max(box["minx"], math.ceil(max(ex[0], ex[2]) / res) * res), max(box["miny"], math.ceil(max(ey[0], ey[1]) / res) * res)
        box["maxx"], box["maxy"] = min(box["maxx"], math.floor(min(ex[1], ex[3]) / res) * res), min(box["maxy"], math.floor(min(ey[2], ey[3]) / res) * res)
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
    """The lidar window onto a grid (the REM box, a block's grid), averaged to its cell, or interpolated where the
    grid's cells are the finer; NaN where the source has no data."""
    with rasterio.open(path) as ds:
        nodata = ds.nodata if ds.nodata is not None else src.get("nodata")
        res = abs(ds.res[0])
        if ds.crs and ds.crs.to_epsg() == 3857:                # Web Mercator stretches a metre by 1 / cos(latitude)
            _, lat = Transformer.from_crs(ds.crs, "EPSG:4326", always_xy=True).transform(*ds.xy(ds.height // 2, ds.width // 2))
            res *= math.cos(math.radians(lat))
        dtm = terrain._reproject(rasterio.band(ds, 1), bbox, "average" if res < float(bbox["cell_m"]) else "bilinear", src_nodata=nodata)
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


def lidar_file(params: dict, tcfg: dict, cfg: dict) -> tuple | None:
    """(source name, source, the saved lidar window over the transect's grid), or None for a transect without one."""
    source, src = transect_source(params, tcfg, cfg)
    path = lidar_grid_path(cfg, source, tcfg["name"]) if source else None
    return (source, src, path) if path is not None and path.exists() else None


def lidar_grid(params: dict, tcfg: dict, cfg: dict, grid: dict, log=print, with_rem: bool = False) -> dict:
    """A block's grid with the lidar's terrain: the transect's grid, or the section cut from it (`terrain.section_grid`),
    with every cell split into k x k (`block.cell_m`, `block.max_cells`), so the block keeps its place and its size.

    Heights on land are the lidar's (`read_dtm`); land without lidar takes the nearest lidar height within `block.fill_m`,
    else the grid's; the sea floor is the grid's. The lidar's own sea is no guide to the coast (a model carries the
    water's surface of the day of its flight, 1 to 2 m above its zero on a tidal coast, and a tile set fills the open
    sea from a coarser model), so the block's water is, at the finer cells: the sea classes of Coastal Zones and
    those the tide covers (`block.tidal_classes`), less what the lidar raises more than `water.sea_land_tol_m` above
    its zero where WorldCover has land too (rocks, skerries, breakwaters, the high flats); and, on the other
    classes, what WorldCover has as water and the lidar no higher than `block.water_level_m` above its zero (a
    foreshore, a harbour, a tidal river, salt pans, a pond: the grid's own water, which is WorldCover's under
    0.5 m of GLO-30). Without lidar the grid's land and sea stand. `with_rem`: also the land's relative elevation.
    Returns a grid like the one it was given (z, land, the class layers, meta) with `meta["refined"]` = k and `lidar`:
    the source's name and what the window is (`lidar_info`)."""
    found = lidar_file(params, tcfg, cfg)
    if found is None:
        raise SystemExit(f"no lidar over the grid of {tcfg['name']}: run scripts/05_get_lidar.py --transect {tcfg['name']} --grid")
    source, src, path = found
    m, W = grid["meta"], cfg["water"]
    B = {**cfg["block"], **((cfg["block"].get("overrides") or {}).get(tcfg["name"]) or {})}   # a transect's own settings
    k = max(1, min(int(m["cell_m"] / float(B["cell_m"]) + 1e-9), int(math.sqrt(float(B["max_cells"]) / (m["width"] * m["height"])))))
    fine = {**m, "cell_m": m["cell_m"] / k, "width": m["width"] * k, "height": m["height"] * k, "refined": k}
    cell = fine["cell_m"]
    dtm = read_dtm(path, src, fine)
    codes = terrain.read_polygons(terrain.coastal_zones_path(params, tcfg["name"]), fine, fill_cells=2.0 * k)
    near = lambda a: np.repeat(np.repeat(a, k, axis=0), k, axis=1)
    rc = np.meshgrid((np.arange(fine["height"]) + 0.5) / k - 0.5, (np.arange(fine["width"]) + 0.5) / k - 0.5, indexing="ij")
    z_old = ndimage.map_coordinates(grid["z"].astype(np.float32), rc, order=1, mode="nearest")
    smooth = lambda mask: ndimage.map_coordinates(mask.astype(np.float32), rc, order=1, mode="nearest") > 0.5   # a mask of the grid without its cells' steps
    land_old, landcover = smooth(grid["land"]), near(grid["landcover"])
    dry = smooth(~np.isin(grid["landcover"], (0, 80)))        # WorldCover has land (80 = water, 0 = none)
    reach = max(1, int(round(float(B["spike_reach_m"]) / m["cell_m"])))   # ground far above everything the grid has near it is no ground
    spikes = dtm > near(ndimage.maximum_filter(np.maximum(grid["z"], 0.0), size=2 * reach + 1)) + float(B["spike_m"])   # (a bridge that a
    if spikes.any():                                           # model kept): it comes down to the ground round it, with all that is joined
        width = int(round(float(B["spike_width_m"]) / cell)) | 1   # to it and stands above that ground (the lidar's opening: without
        ground = ndimage.grey_opening(np.where(np.isfinite(dtm), dtm, -1e3), size=width)   # what is narrower than spike_width_m)
        labels, _ = ndimage.label((dtm - ground > float(B["spike_rim_m"])) | spikes)
        spikes = np.isin(labels, np.unique(labels[spikes]))
        dtm[spikes] = np.where(ground[spikes] > -500, ground[spikes], np.nan)
    known = np.isfinite(dtm)
    zero = float(W["sea_level_m"])
    sea = np.isin(codes, list(params["sources"]["coastal_zones"]["sea_classes"]) + list(B.get("tidal_classes") or []))
    raised = sea & known & dry & (dtm > zero + float(W["sea_land_tol_m"]))
    wet = ~sea & known & ~dry & (dtm <= zero + float(B["water_level_m"]))
    sea = np.where(known, (sea & ~raised) | wet, ~land_old)     # without lidar (AHN has none on water) the grid's own land and sea
    land = ~sea
    dist, idx = ndimage.distance_transform_edt(~known, return_indices=True)
    filled = land & ~known & (dist * cell <= float(B["fill_m"])) & known.any()
    ground = np.where(known, dtm, np.where(filled, dtm[tuple(idx)], z_old))
    z = np.where(land, np.maximum(ground, float(B["min_land_m"])), np.minimum(z_old, -0.5)).astype(np.float32)
    out = {"z": np.ascontiguousarray(z), "land": land, "landcover": landcover, "coastal_zones": codes,
           **({"seabed": near(grid["seabed"])} if "seabed" in grid else {}), "meta": fine,
           "lidar": {"source": source, **lidar_info(path, src)}}
    if with_rem:                                               # the land's height above the nearest water (the REM's own water)
        R = build_rem(dtm, codes, fine, cfg)
        out["rem"] = np.where(land & known, R["rem"], np.nan).astype(np.float32)
    log(f"lidar block: {source}, every cell split into {k} x {k}: {fine['width']} x {fine['height']} cells of {cell:.3g} m; lidar on "
        f"{known[land].mean():.1%} of the land ({filled.sum() / max(land.sum(), 1):.1%} more filled from it); land {land.mean():.1%} of the "
        f"block (the grid's: {grid['land'].mean():.1%}); {int(raised.sum())} cells of the sea classes raised to land, {int(wet.sum())} "
        f"of the other classes water" + (f", {int(spikes.sum())} cells of lidar far above the grid's ground (a bridge) brought down" if spikes.any() else "") + f"; land {z[land].min() if land.any() else 0:.1f} to {z[land].max() if land.any() else 0:.1f} m "
        f"(the grid's: to {grid['z'][grid['land']].max() if grid['land'].any() else 0:.1f} m)")
    return out


# ----------------------------------------------------------------------------- the samples

def sample_rows(params: dict, site_id: str) -> pd.DataFrame:
    """One row per land sample of the site (the samples of its soil and sediment events, `events.land`): ID, context, zone,
    medium, shore distance, lon/lat (the event's, else the site's)."""
    ev = sites.read_all_events(params)
    ev = ev[(ev["Site ID"] == site_id) & ev["kind"].isin(list(params["events"]["land"]))].set_index("Event ID")
    df = sites.read_samples(params)
    rows = df[df["Event ID"].isin(set(ev.index))].copy()
    of = lambda column: rows["Event ID"].map(ev[column])     # the event's own fields (the sample export repeats only some)
    attrs = of("Specific attributes").map(sites.parse_attributes)
    out = pd.DataFrame({
        "sample_id": rows["Sample ID"].astype(str),
        "site_id": site_id,
        "context": rows["Local environmental context"].astype(str).str.strip(),
        "medium": rows["Environmental medium"].astype(str).str.strip(),
        "shore_distance_m": attrs.map(lambda a: sites.to_float(a.get("shore_distance"))),
        "lat": pd.to_numeric(of("Latitude start (DD)"), errors="coerce").fillna(sites._numeric(rows, "Site latitude (DD)")),
        "lon": pd.to_numeric(of("Longitude start (DD)"), errors="coerce").fillna(sites._numeric(rows, "Site longitude (DD)")),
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
