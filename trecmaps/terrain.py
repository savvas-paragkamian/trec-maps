"""One metric grid for a transect: Copernicus GLO-30 on land, EMODnet bathymetry at sea.

Nothing here goes online. The DEM tiles and the EMODnet extract are fetched by
scripts/00_get_dem.py and scripts/01_get_bathymetry.py; this module only decides which
files they need (`dem_tiles_for`, `wcs_request`) and merges them (`build_grid`).
The metric CRS is the path's UTM zone when `grid.crs` is `auto`.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from scipy import ndimage

from .config import ROOT, read_json

RESAMPLING = {"nearest": Resampling.nearest, "bilinear": Resampling.bilinear,
              "cubic": Resampling.cubic, "average": Resampling.average}
SIDES = ("north", "south", "east", "west")


# ----------------------------------------------------------------------------- grid definition

def utm_crs(points: list[dict]) -> str:
    """The WGS 84 / UTM zone of the path's centre (EPSG:326xx north, 327xx south)."""
    lon = sum(p["lon"] for p in points) / len(points)
    lat = sum(p["lat"] for p in points) / len(points)
    zone = int((lon + 180) // 6) + 1
    return f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"


def metric_bbox(points: list[dict], crs: str, margin, cell_m: float, max_cells: int | None = None) -> dict:
    """Bounding box of the path in the metric CRS plus margins, snapped outward to whole cells.
    `crs: auto` = the path's UTM zone; above `max_cells` the cell is coarsened to a multiple of 5 m."""
    if str(crs).lower() == "auto":
        crs = utm_crs(points)
    tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xs, ys = tr.transform([p["lon"] for p in points], [p["lat"] for p in points])
    m = {k: float(margin.get(k, 0)) for k in SIDES} if isinstance(margin, dict) else {k: float(margin) for k in SIDES}
    minx = math.floor((min(xs) - m["west"]) / cell_m) * cell_m
    maxx = math.ceil((max(xs) + m["east"]) / cell_m) * cell_m
    miny = math.floor((min(ys) - m["south"]) / cell_m) * cell_m
    maxy = math.ceil((max(ys) + m["north"]) / cell_m) * cell_m
    width, height = int(round((maxx - minx) / cell_m)), int(round((maxy - miny) / cell_m))
    if max_cells and width * height > max_cells:
        coarser = math.ceil(cell_m * math.sqrt(width * height / max_cells) / 5) * 5
        return metric_bbox(points, crs, margin, coarser)
    return {"crs": crs, "cell_m": float(cell_m), "minx": minx, "miny": miny, "maxx": maxx, "maxy": maxy,
            "width": width, "height": height}


def grid_box(G: dict, points: list[dict]) -> tuple[dict, tuple]:
    """(metric bbox, lon/lat box) of a transect's grid from the `grid` section of params.yml."""
    bbox = metric_bbox(points, G["crs"], G["margin_m"], G["cell_m"], G.get("max_cells"))
    return bbox, bbox_lonlat(bbox)


def grid_transform(bbox: dict):
    """The affine transform of a grid: north-up from its corner, or, for a grid that says where its columns and rows
    run on the map (`axes`: the section view's cut grid), turned with them."""
    ax, cell = bbox.get("axes"), bbox["cell_m"]
    if ax:
        from rasterio.transform import Affine
        return Affine(ax["col"][0] * cell, ax["row"][0] * cell, ax["origin"][0], ax["col"][1] * cell, ax["row"][1] * cell, ax["origin"][1])
    return from_origin(bbox["minx"], bbox["maxy"], cell, cell)


def bbox_lonlat(bbox: dict, pad_deg: float = 0.003) -> tuple[float, float, float, float]:
    """(minlon, minlat, maxlon, maxlat) enclosing the metric box: its edges sampled, then padded."""
    tr = Transformer.from_crs(bbox["crs"], "EPSG:4326", always_xy=True)
    xs = np.linspace(bbox["minx"], bbox["maxx"], 25)
    ys = np.linspace(bbox["miny"], bbox["maxy"], 25)
    ex = np.concatenate([xs, xs, np.full(25, bbox["minx"]), np.full(25, bbox["maxx"])])
    ey = np.concatenate([np.full(25, bbox["miny"]), np.full(25, bbox["maxy"]), ys, ys])
    lon, lat = tr.transform(ex, ey)
    return (float(lon.min()) - pad_deg, float(lat.min()) - pad_deg, float(lon.max()) + pad_deg, float(lat.max()) + pad_deg)


# ----------------------------------------------------------------------------- sources

def tiles_for(lonlat: tuple, size_deg: int = 1) -> list[tuple[str, str]]:
    """Tile names by south-west corner ('N37', 'E023') for `size_deg`-degree tiles covering a lon/lat box."""
    minlon, minlat, maxlon, maxlat = lonlat
    corner = lambda v: math.floor(v / size_deg) * size_deg
    tiles = []
    for lat in range(corner(minlat), corner(maxlat) + 1, size_deg):
        for lon in range(corner(minlon), corner(maxlon) + 1, size_deg):
            tiles.append((f"{'N' if lat >= 0 else 'S'}{abs(lat):02d}", f"{'E' if lon >= 0 else 'W'}{abs(lon):03d}"))
    return tiles


def dem_tiles_for(lonlat: tuple) -> list[tuple[str, str]]:
    """GLO-30 tile names (1-degree tiles) covering a lon/lat box."""
    return tiles_for(lonlat, 1)


def landcover_tiles_for(params: dict, lonlat: tuple) -> list[tuple[str, str]]:
    return tiles_for(lonlat, int(params["sources"]["landcover"].get("tile_deg", 3)))


def landcover_url(params: dict, lat_s: str, lon_s: str) -> str:
    return params["sources"]["landcover"]["url"].format(lat=lat_s, lon=lon_s)


def landcover_path(params: dict, name: str, lat_s: str, lon_s: str) -> Path:
    return params["paths"]["raw_dir"] / "landcover" / f"worldcover_2021_{name}_{lat_s}{lon_s}.tif"


def landcover_paths(params: dict, name: str) -> list[Path]:
    return sorted((params["paths"]["raw_dir"] / "landcover").glob(f"worldcover_2021_{name}_*.tif"))


def dem_tile_url(params: dict, lat_s: str, lon_s: str) -> str:
    return params["sources"]["dem"]["url"].format(lat=lat_s, lon=lon_s)


def dem_path(params: dict, name: str, lat_s: str, lon_s: str) -> Path:
    """The window of one GLO-30 tile over a transect's grid (scripts/00_get_dem.py reads it from the COG)."""
    return params["paths"]["raw_dir"] / "dem" / f"glo30_{name}_{lat_s}{lon_s}.tif"


def dem_paths(params: dict, name: str) -> list[Path]:
    return sorted((params["paths"]["raw_dir"] / "dem").glob(f"glo30_{name}_*.tif"))


def dem_all_sea(params: dict, name: str) -> Path:
    """The note scripts/00_get_dem.py leaves where no GLO-30 tile is published over a grid box (open sea)."""
    return params["paths"]["raw_dir"] / "dem" / f"glo30_{name}.all_sea.txt"


def bathy_path(params: dict, name: str) -> Path:
    return params["paths"]["raw_dir"] / "bathy" / f"emodnet_mean_{name}.tif"


def coastal_zones_path(params: dict, name: str) -> Path:
    """The Coastal Zones 2018 polygons cut to a transect's grid box (scripts/03_get_coastal_zones.py)."""
    return params["paths"]["raw_dir"] / "coastal_zones" / f"cz_2018_{name}.geojson.gz"


def seabed_habitats_path(params: dict, name: str) -> Path:
    """The EUSeaMap 2025 polygons cut to a transect's grid box (scripts/06_get_seabed_habitats.py)."""
    return params["paths"]["raw_dir"] / "seabed_habitats" / f"euseamap_2025_{name}.geojson.gz"


def gpkg_features(path: Path, layer: str, lonlat: tuple, fields: list[str]) -> list[dict]:
    """The features of a GeoPackage layer whose boxes touch a lon/lat box, as {"properties": {field: value},
    "geometry": shapely geometry in EPSG:4326}. Read with sqlite3 through the layer's R-tree: a GeoPackage is an
    SQLite file, and the environment has no OGR reader for Python. A layer in another CRS (Coastal Zones: EPSG:3035)
    is asked for the box in its own, and each geometry is cut to the box there, a little wider, before it is brought
    to lon/lat: its sea polygons span whole basins."""
    import sqlite3

    import shapely

    con = sqlite3.connect(f"{Path(path).as_uri()}?mode=ro", uri=True)
    try:
        geom, srs = con.execute("select column_name, srs_id from gpkg_geometry_columns where table_name = ?", (layer,)).fetchone()
        box, rect, back = tuple(lonlat), None, None
        if int(srs) != 4326:
            there = Transformer.from_crs("EPSG:4326", f"EPSG:{int(srs)}", always_xy=True)
            back = Transformer.from_crs(f"EPSG:{int(srs)}", "EPSG:4326", always_xy=True)
            t = np.linspace(0.0, 1.0, 21)                    # the lon/lat box's outline in the layer's CRS (its sides curve)
            lon = np.r_[lonlat[0] + t * (lonlat[2] - lonlat[0]), np.full(21, lonlat[2]), lonlat[2] - t * (lonlat[2] - lonlat[0]), np.full(21, lonlat[0])]
            lat = np.r_[np.full(21, lonlat[1]), lonlat[1] + t * (lonlat[3] - lonlat[1]), np.full(21, lonlat[3]), lonlat[3] - t * (lonlat[3] - lonlat[1])]
            rect = shapely.Polygon(np.column_stack(there.transform(lon, lat))).buffer(100.0)
            box = rect.bounds
        key = next(r[1] for r in con.execute(f'pragma table_info("{layer}")') if r[5])        # the primary key: the R-tree's id
        columns = ", ".join(f't."{f}"' for f in fields)
        rows = con.execute(
            f'select t."{geom}", {columns} from "{layer}" t join "rtree_{layer}_{geom}" r on t."{key}" = r.id '
            "where r.maxx >= ? and r.minx <= ? and r.maxy >= ? and r.miny <= ?",
            (box[0], box[2], box[1], box[3])).fetchall()
    finally:
        con.close()
    out = []
    for blob, *values in rows:      # GeoPackage binary: "GP", version, flags, SRS id, an envelope of 0, 32, 48 or 64 bytes, then WKB
        wkb = blob[8 + {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(blob[3] >> 1) & 7]:]
        g = shapely.from_wkb(wkb)
        if back is not None:
            try:
                g = g.intersection(rect)
            except shapely.errors.GEOSException:             # an outline that crosses itself
                g = shapely.make_valid(g).intersection(rect)
            if g.is_empty:
                continue
            g = shapely.transform(g, lambda xy: np.column_stack(back.transform(xy[:, 0], xy[:, 1])))
        out.append({"properties": dict(zip(fields, values)), "geometry": g})
    return out


def wcs_request(lonlat: tuple, cfg: dict) -> dict:
    """EMODnet WCS GetCoverage (WCS 2.0.1: the box as two `subset`s) snapped to the native grid (1/960 degree), so
    nothing is resampled server side."""
    per_deg = int(round(1.0 / float(cfg["native_deg"])))
    pad = int(cfg.get("margin_cells", 0))
    i0, i1 = math.floor(lonlat[0] * per_deg) - pad, math.ceil(lonlat[2] * per_deg) + pad
    j0, j1 = math.floor(lonlat[1] * per_deg) - pad, math.ceil(lonlat[3] * per_deg) + pad
    bbox = (i0 / per_deg, j0 / per_deg, i1 / per_deg, j1 / per_deg)
    query = [("service", "WCS"), ("version", "2.0.1"), ("request", "GetCoverage"), ("coverageId", cfg["coverage"]),
             ("format", "image/tiff"), ("subset", f"Lat({bbox[1]:.10f},{bbox[3]:.10f})"), ("subset", f"Long({bbox[0]:.10f},{bbox[2]:.10f})")]
    return {"url": cfg["wcs"] + "?" + urlencode(query), "bbox": bbox, "width": i1 - i0, "height": j1 - j0}


def tile_extent(lat_s: str, lon_s: str, size_deg: int) -> tuple[float, float, float, float]:
    """(minlon, minlat, maxlon, maxlat) of a tile named by its south-west corner ('N37', 'E023')."""
    lat = int(lat_s[1:]) * (1 if lat_s[0] == "N" else -1)
    lon = int(lon_s[1:]) * (1 if lon_s[0] == "E" else -1)
    return float(lon), float(lat), float(lon + size_deg), float(lat + size_deg)


def window_is_short(path: Path, lonlat: tuple, extent: tuple) -> bool:
    """Does an existing window file fall short of the box (clipped to its tile's extent)? -> fetch it again.
    One cell is allowed: GLO-30 tiles start half a cell off the whole degree, so a window at a tile edge
    is always that much short of the nominal extent."""
    clipped = (max(lonlat[0], extent[0]), max(lonlat[1], extent[1]), min(lonlat[2], extent[2]), min(lonlat[3], extent[3]))
    return (path.exists() and clipped[2] > clipped[0] and clipped[3] > clipped[1]
            and not covers(path, clipped, tol_cells=1.0))


def covers(raster_path: Path, lonlat: tuple, tol_deg: float = 1e-6, tol_cells: float = 0.0) -> bool:
    """Does the EPSG:4326 raster's extent contain the (minlon, minlat, maxlon, maxlat) box?"""
    with rasterio.open(raster_path) as src:
        b, tol = src.bounds, tol_deg + tol_cells * max(src.res)
    return (b.left <= lonlat[0] + tol and b.bottom <= lonlat[1] + tol
            and b.right >= lonlat[2] - tol and b.top >= lonlat[3] - tol)


def polygons_cover(path: Path, lonlat: tuple, tol_deg: float = 1e-6) -> bool:
    """Was the polygon file (its `bbox` member) cut to a box that contains this one?"""
    b = read_json(path).get("bbox") or (0, 0, 0, 0)
    return (b[0] <= lonlat[0] + tol_deg and b[1] <= lonlat[1] + tol_deg
            and b[2] >= lonlat[2] - tol_deg and b[3] >= lonlat[3] - tol_deg)


def clip_polygons(features: list[dict], lonlat: tuple, field: str, *, numeric: bool = True, keep=(),
                  decimals: int | None = None) -> list[dict]:
    """GeoJSON polygon features (EPSG:4326; the geometry a GeoJSON dict or a shapely geometry) cut to a
    lon/lat box, as features with `code` (the class in `field`: a whole number, or with `numeric=False`
    the value as text), `area` (square degrees) and the properties named in `keep`, the largest first.
    `decimals` rounds the coordinates. The sea polygons of Coastal Zones span whole basins; only the piece
    inside the box is kept."""
    import shapely
    from shapely.geometry import mapping, shape

    rect = shapely.box(*lonlat)
    out = []
    for f in features:
        if f.get("geometry") is None:
            continue
        g = f["geometry"] if hasattr(f["geometry"], "geom_type") else shape(f["geometry"])
        g = (g if g.is_valid else shapely.make_valid(g)).intersection(rect)
        # a polygon that only touches the box leaves lines and points: keep the polygons
        parts = [q for p in shapely.get_parts(g) for q in shapely.get_parts(p) if q.geom_type == "Polygon" and q.area > 0]
        if parts:
            g = shapely.MultiPolygon(parts)
            if decimals is not None:
                g = shapely.transform(g, lambda xy: np.round(xy, decimals))
            code = f["properties"][field]
            out.append({"type": "Feature", "properties": {"code": int(code) if numeric else str(code), "area": float(g.area),
                                                          **{k: f["properties"].get(k) for k in keep}},
                        "geometry": mapping(g)})
    return sorted(out, key=lambda f: -f["properties"]["area"])


# ----------------------------------------------------------------------------- reprojection

def _reproject(source, bbox: dict, resampling: str, *, src_transform=None, src_crs=None, src_nodata=None) -> np.ndarray:
    dst = np.full((bbox["height"], bbox["width"]), np.nan, np.float32)
    reproject(source, dst, src_transform=src_transform, src_crs=src_crs, src_nodata=src_nodata,
              dst_transform=grid_transform(bbox), dst_crs=bbox["crs"], dst_nodata=np.nan,
              resampling=RESAMPLING[resampling])
    return dst


def read_dem(paths: list[Path], bbox: dict, resampling: str = "bilinear") -> np.ndarray:
    """DEM tiles onto the grid; later tiles only fill cells the earlier ones left NaN."""
    dem = np.full((bbox["height"], bbox["width"]), np.nan, np.float32)
    for path in paths:
        with rasterio.open(path) as src:
            tmp = _reproject(rasterio.band(src, 1), bbox, resampling, src_nodata=src.nodata)
        fill = np.isnan(dem) & np.isfinite(tmp)
        dem[fill] = tmp[fill]
    return dem


def read_classes(paths: list[Path], bbox: dict) -> np.ndarray:
    """Class rasters (uint8) onto the grid by nearest neighbour; 0 where nothing maps."""
    out = np.zeros((bbox["height"], bbox["width"]), np.uint8)
    for path in paths:
        with rasterio.open(path) as src:
            tmp = _reproject(rasterio.band(src, 1), bbox, "nearest", src_nodata=src.nodata)
        fill = (out == 0) & np.isfinite(tmp)
        out[fill] = tmp[fill].astype(np.uint8)
    return out


def read_polygons(path: Path, bbox: dict, *, codes: dict | None = None, fill_cells: float = 2.0) -> np.ndarray:
    """Class polygons (`clip_polygons` features) burnt onto the grid as int32 codes, in the file's order
    (the largest first, so a small polygon is never hidden); 0 where nothing maps. Cells within
    `fill_cells` (two) cells of a polygon take the nearest class: the generalised outlines leave slivers
    one cell wide. `codes`: {the file's class as text: the number on the grid}, for classes that are names
    (a class that is not in it is left out)."""
    from rasterio.features import rasterize
    from rasterio.warp import transform_geom

    number = (lambda c: int(codes.get(str(c), 0))) if codes is not None else int
    features = [(f["geometry"], number(f["properties"]["code"])) for f in read_json(path)["features"]]
    features = [f for f in features if f[1] > 0]
    shape = (bbox["height"], bbox["width"])
    if not features:
        return np.zeros(shape, np.int32)
    geoms = transform_geom("EPSG:4326", bbox["crs"], [g for g, _ in features])
    out = rasterize(zip(geoms, (c for _, c in features)), out_shape=shape, transform=grid_transform(bbox), fill=0, dtype="int32")
    if (out > 0).any():
        dist, idx = ndimage.distance_transform_edt(out == 0, return_indices=True)
        out = np.where(dist <= float(fill_cells), out[tuple(idx)], out)
    return out


def read_countries(path: Path, crs: str, extent: list, clip_lonlat: list, exclude: list | None = None) -> list:
    """The country polygons of a GeoJSON file inside `extent` (xmin, ymin, xmax, ymax in `crs`), as
    [(name, shapely Polygon)]: the land of a panel's locator map (`europe.read_land` does the same for the
    Europe maps, which stay apart)."""
    import shapely
    from shapely.geometry import box, shape

    to_map = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    clip, frame = box(*clip_lonlat), box(*extent)
    project = lambda xy: np.column_stack(to_map.transform(xy[:, 0], xy[:, 1]))
    out = []
    for feature in read_json(path)["features"]:
        name = feature["properties"].get("ADMIN")
        geom = shapely.make_valid(shape(feature["geometry"])).intersection(clip)
        if name in (exclude or []) or geom.is_empty:
            continue
        # straight lon/lat edges are curves in the map CRS: add vertices before projecting
        geom = shapely.make_valid(shapely.transform(shapely.segmentize(geom, 0.2), project)).intersection(frame)
        out += [(name, g) for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]
    return out


def read_bathy(path: Path, bbox: dict, resampling: str = "cubic") -> tuple[np.ndarray, dict]:
    """EMODnet extract onto the grid. Fill values, land and zero cells become nodata before resampling,
    and the sign is checked: the grid must hold negative metres below the datum."""
    with rasterio.open(path) as src:
        raw = src.read(1).astype(np.float32)
        src_transform, src_crs, nodata = src.transform, src.crs, src.nodata
    valid = np.isfinite(raw) & (np.abs(raw) < 12000)
    if nodata is not None and np.isfinite(nodata):
        valid &= raw != nodata
    info = {"raw_shape": list(raw.shape), "raw_nodata": None if nodata is None else float(nodata),
            "raw_valid_fraction": float(valid.mean()),
            "raw_min": float(raw[valid].min()) if valid.any() else None,
            "raw_max": float(raw[valid].max()) if valid.any() else None}
    # EMODnet stores elevations: negative below the datum at sea, positive on land. A grid with no
    # negative value at all holds depths as positive numbers and is flipped.
    flipped = bool(valid.any() and raw[valid].min() >= 0)
    if flipped:
        raw = -raw
    info["sign_flipped"] = flipped
    clean = np.where(valid & (raw < 0), raw, np.nan).astype(np.float32)
    bathy = _reproject(clean, bbox, resampling, src_transform=src_transform, src_crs=src_crs, src_nodata=np.nan)
    return bathy, info


# ----------------------------------------------------------------------------- land / sea merge

def land_mask(dem: np.ndarray, threshold_m: float, min_cells: int) -> np.ndarray:
    land = np.isfinite(dem) & (dem > threshold_m)
    if min_cells > 1 and land.any():
        labels, n = ndimage.label(land)
        sizes = ndimage.sum(land, labels, index=np.arange(1, n + 1))
        small = np.zeros(n + 1, bool)
        small[1:] = sizes < min_cells
        land &= ~small[labels]
    return land


def nearest_fill(arr: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Every cell takes the value of the nearest valid cell."""
    if valid.all():
        return arr
    if not valid.any():
        raise ValueError("nothing to fill from")
    idx = ndimage.distance_transform_edt(~valid, return_indices=True)[1]
    return arr[tuple(idx)]


def merge_land_sea(dem: np.ndarray, bathy: np.ndarray, land: np.ndarray, cfg: dict) -> tuple[np.ndarray, dict]:
    """Land cells take the DEM. Sea cells take the EMODnet floor where it exists; where it does not
    (the 115 m grid stops short of the 30 m coastline) the floor slopes from the cap at the shoreline
    down to the nearest known depth, weighted by the two distances, and the whole sea floor gets a
    light Gaussian so the coarse source cells do not read as terraces."""
    cap = float(cfg["sea_floor_cap_m"])
    cell = float(cfg.get("cell_m", 10.0))
    sea = ~land
    dem_filled = nearest_fill(dem, np.isfinite(dem))
    sigma = float(cfg.get("land_smooth_sigma_cells", 0) or 0)
    if sigma > 0:
        dem_filled = ndimage.gaussian_filter(dem_filled, sigma)
    valid_b = np.isfinite(bathy) & sea
    if valid_b.any():
        d_valid, idx = ndimage.distance_transform_edt(~valid_b, return_indices=True)
        nearest = np.minimum(bathy[tuple(idx)], cap)
        d_shore = ndimage.distance_transform_edt(sea)       # sea cells: distance in cells to the nearest land cell
        w = d_shore / np.maximum(d_shore + d_valid, 1e-6)   # 0 at the shoreline, 1 at a known cell
        floor = np.where(valid_b, nearest, cap + (nearest - cap) * w)
    else:
        floor = np.full_like(dem, cap)
    seam = float(cfg.get("seam_cells", 0) or 0)
    if seam > 0:                                            # soften the first cells off the beach as well
        d_shore = ndimage.distance_transform_edt(sea)
        floor = cap + (floor - cap) * np.clip(d_shore / seam, 0.0, 1.0)
    sigma_sea = float(cfg.get("bathy_smooth_sigma_m", 0) or 0) / cell
    if sigma_sea > 0:
        smooth = ndimage.gaussian_filter(floor, sigma_sea, mode="nearest")
        floor = np.where(sea, np.minimum(smooth, cap), floor)
    z = np.ascontiguousarray(np.where(land, dem_filled, floor).astype(np.float32))
    assert np.isfinite(z).all()
    stats = {"z_min": float(z.min()), "z_max": float(z.max()), "land_fraction": float(land.mean()),
             "sea_cells_filled_from_neighbours": int((sea & ~valid_b).sum()),
             "dem_nan_cells": int((~np.isfinite(dem)).sum())}
    return z, stats


# ----------------------------------------------------------------------------- build / load

def build_grid(params: dict, tcfg: dict, points: list[dict], *, force: bool = False, log=print) -> dict:
    G = params["grid"]
    name = tcfg["name"]
    derived = params["paths"]["derived_dir"] / name
    derived.mkdir(parents=True, exist_ok=True)
    npz, tif, meta_path = derived / "grid.npz", derived / "z.tif", derived / "grid.json"
    bbox, lonlat = grid_box(G, points)
    cz_path = coastal_zones_path(params, name)
    cz_file = cz_path.name if cz_path.exists() else None
    if npz.exists() and meta_path.exists() and not force:
        old = json.loads(meta_path.read_text())
        same_box = all(old.get(k) == bbox[k] for k in ("crs", "cell_m", "minx", "miny", "maxx", "maxy"))
        if same_box and old.get("coastal_zones_file") == cz_file:
            log(f"have {npz.relative_to(ROOT)} (use --force to rebuild)")
            return load_grid(derived)
        log(f"the grid box changed ({old.get('width')} x {old.get('height')} -> {bbox['width']} x {bbox['height']} cells); rebuilding"
            if not same_box else f"the grid has no Coastal Zones layer and {cz_file} is there; rebuilding")
    log(f"grid {bbox['width']} x {bbox['height']} cells of {bbox['cell_m']:g} m in {bbox['crs']} "
        f"({bbox['width'] * bbox['height'] / 1e6:.2f} M cells)")
    present = dem_paths(params, name)
    if not present and not dem_all_sea(params, name).exists():
        raise SystemExit(f"no DEM windows for {name} in data/raw/dem; run scripts/00_get_dem.py first")
    if present:
        dem = read_dem(present, bbox, G.get("dem_resampling", "bilinear"))
    else:                                                    # open sea: no land tile is published over the box
        dem = np.zeros((bbox["height"], bbox["width"]), np.float32)
        log("no GLO-30 tile over the box (open sea): the grid has no land")
    bpath = bathy_path(params, name)
    if not bpath.exists():
        raise SystemExit(f"missing {bpath.relative_to(ROOT)}; run scripts/01_get_bathymetry.py first")
    if not covers(bpath, lonlat):
        raise SystemExit(f"{bpath.relative_to(ROOT)} does not cover the grid; run scripts/01_get_bathymetry.py again")
    bathy, binfo = read_bathy(bpath, bbox, G.get("bathy_resampling", "cubic"))
    log(f"bathymetry raw {binfo['raw_min']:.1f}..{binfo['raw_max']:.1f} m, valid {binfo['raw_valid_fraction']:.0%}"
        + (", sign flipped" if binfo["sign_flipped"] else ""))
    land = land_mask(dem, G["land_threshold_m"], G["min_land_component_cells"])
    lc_paths = landcover_paths(params, name)
    landcover = read_classes(lc_paths, bbox) if lc_paths else np.zeros_like(land, dtype=np.uint8)
    if not lc_paths:
        log("no land cover extract (scripts/02_get_landcover.py); the land keeps the hypsometric tint")
    elif G.get("landcover_as_land", False):
        # WorldCover is a 10 m land/sea mask too: it keeps polders, marshes and flats below the
        # DEM threshold on land (the Dutch, German and Danish coasts); 0 = no data, 80 = water
        extra = np.isin(landcover, [c for c in np.unique(landcover) if c not in (0, 80)]) & ~land
        land |= extra
        log(f"land cover adds {int(extra.sum())} land cells under the {G['land_threshold_m']:g} m threshold")
    coastal = read_polygons(cz_path, bbox) if cz_file else np.zeros(land.shape, np.int32)
    if cz_file and not polygons_cover(cz_path, lonlat):
        raise SystemExit(f"{cz_path.relative_to(ROOT)} does not cover the grid; run scripts/03_get_coastal_zones.py again")
    if not cz_file:
        log("no Coastal Zones extract (scripts/03_get_coastal_zones.py); the figures go without that layer")
    z, stats = merge_land_sea(dem, bathy, land, G)
    log(f"z {stats['z_min']:.1f}..{stats['z_max']:.1f} m, land {stats['land_fraction']:.0%}, "
        f"{stats['sea_cells_filled_from_neighbours']} sea cells filled from neighbours")
    lc_fractions = {}
    if lc_paths:
        codes, counts = np.unique(landcover[land], return_counts=True)
        lc_fractions = {int(c): float(n / max(1, land.sum())) for c, n in zip(codes, counts)}
        log("land cover on land: " + ", ".join(f"{c}: {f:.0%}" for c, f in sorted(lc_fractions.items(), key=lambda kv: -kv[1])))
    codes, counts = np.unique(coastal[land], return_counts=True)
    cz_fractions = {int(c): float(n / max(1, land.sum())) for c, n in zip(codes, counts) if c > 0}
    if cz_file:
        log(f"Coastal Zones: {len(np.unique(coastal[coastal > 0]))} classes, {(coastal > 0).mean():.0%} of the grid, "
            f"{sum(cz_fractions.values()):.0%} of the land; largest on land: "
            + ", ".join(f"{c}: {f:.0%}" for c, f in sorted(cz_fractions.items(), key=lambda kv: -kv[1])[:6]))

    np.savez_compressed(npz, z=z, land=land, dem=dem, bathy=bathy, landcover=landcover, coastal_zones=coastal)
    with rasterio.open(tif, "w", driver="GTiff", width=bbox["width"], height=bbox["height"], count=2, dtype="float32",
                       crs=bbox["crs"], transform=grid_transform(bbox), compress="deflate", tiled=True) as dst:
        dst.write(z, 1)
        dst.write(land.astype(np.float32), 2)
        dst.set_band_description(1, "z_m (DEM on land, EMODnet sea floor at sea)")
        dst.set_band_description(2, "land mask")
    meta = {**bbox, "transform": list(grid_transform(bbox))[:6], "lonlat_bbox": list(lonlat),
            "dem_files": [p.name for p in present],
            "bathymetry_file": bpath.name, "bathymetry": binfo, **stats,
            "landcover_files": [p.name for p in lc_paths], "landcover_fractions_on_land": lc_fractions,
            "coastal_zones_file": cz_file, "coastal_zones_fractions_on_land": cz_fractions,
            "built": time.strftime("%Y-%m-%d %H:%M")}
    meta_path.write_text(json.dumps(meta, indent=2))
    return {"z": z, "land": land, "dem": dem, "bathy": bathy, "landcover": landcover, "coastal_zones": coastal, "meta": meta}


def load_grid(derived: Path) -> dict:
    data = np.load(derived / "grid.npz")
    meta = json.loads((derived / "grid.json").read_text())
    landcover = data["landcover"] if "landcover" in data.files else np.zeros(data["z"].shape, np.uint8)
    coastal = data["coastal_zones"] if "coastal_zones" in data.files else np.zeros(data["z"].shape, np.int32)
    return {"z": data["z"], "land": data["land"].astype(bool), "dem": data["dem"], "bathy": data["bathy"],
            "landcover": landcover, "coastal_zones": coastal, "meta": meta}


def xy_to_rowcol(x, y, meta: dict) -> tuple[np.ndarray, np.ndarray]:
    """Continuous (row, col) array indices; the centre of cell (i, j) is (i, j). Also for a grid with `axes`."""
    ax = meta.get("axes")
    if ax:
        dx, dy = np.asarray(x, float) - ax["origin"][0], np.asarray(y, float) - ax["origin"][1]
        return ((dx * ax["row"][0] + dy * ax["row"][1]) / meta["cell_m"] - 0.5,
                (dx * ax["col"][0] + dy * ax["col"][1]) / meta["cell_m"] - 0.5)
    col = (np.asarray(x, float) - meta["minx"]) / meta["cell_m"] - 0.5
    row = (meta["maxy"] - np.asarray(y, float)) / meta["cell_m"] - 0.5
    return row, col


def height_at(grid: dict, x, y) -> np.ndarray:
    """The grid's height at map coordinates (bilinear)."""
    return ndimage.map_coordinates(grid["z"].astype(np.float32), list(xy_to_rowcol(x, y, grid["meta"])), order=1, mode="nearest")


def section_grid(grid: dict, a_xy, b_xy, keep_xy, cfg: dict, *, pivots=None) -> dict:
    """The grid of the section view: a rectangle standing on the line through `a_xy` and `b_xy` (map
    coordinates), resampled so that the line is its front edge: rendered like any other plate from its
    'south', the block's front wall is a section through both points.

    The cut passes `station_clearance_m` in front of a pivot (a station; at 30 m its pin hangs in the cut face) and
    is turned about it by the least angle that leaves `clearance_m` of ground in front of every point of
    `keep_xy` (the land positions, the shallow water). `pivots`: the points the cut may turn about (b when
    none is given); of two stations on the line the one that asks for the smaller turn, the other then
    stands further behind the cut. Where no turn gives that room (a station nearer to a point than the
    room asked for) the line is moved towards the viewer instead, its points with it; with `turn: false` it is
    only ever moved (a site's own block: its events lie all round the pivot).
    The front runs on beyond the outermost point
    at either end (`margin_m`: one number or [before a, beyond b]; else `margin_frac` of the line's
    length, at least `margin_min_m`) and the rectangle reaches `depth_frac` of the front's length behind
    it, all inside the grid (the margins shrink for depth, not under `clearance_m` unless a far point would
    fall behind the block: at first the largest rectangle won outright and five long transects had their
    station and inland position on the block's side edges). `side`: the side of a -> b that is kept, left (a is then on the viewer's
    left), right, or auto = left unless that side has under `min_land_frac` of land and the other more.
    Returns a grid like `load_grid`'s (z bilinear, the land mask and the classes nearest) whose `meta`
    holds `axes` (where its columns and rows run on the map) and `section` (what was cut)."""
    meta = grid["meta"]
    cell = float(meta["cell_m"])
    A, B = np.asarray(a_xy, float), np.asarray(b_xy, float)
    pts = np.vstack([np.atleast_2d(np.asarray(keep_xy, float)).reshape(-1, 2), A[None], B[None]])
    lo = np.array([meta["minx"], meta["miny"]]) + 2 * cell             # the grid, less a rim
    hi = np.array([meta["maxx"], meta["maxy"]]) - 2 * cell
    clear, near = float(cfg.get("clearance_m", 30.0)), float(cfg.get("station_clearance_m", 30.0))
    gap = np.r_[np.full(len(pts) - 2, clear - near), 0.0, 0.0]         # how far behind the line through b each point must be
    span = float(np.linalg.norm(B - A))
    margin = cfg.get("margin_m")
    if margin is None:
        margin = max(float(cfg.get("margin_min_m", 400.0)), float(cfg.get("margin_frac", 0.15)) * span)
    margin = [float(m) for m in margin] if isinstance(margin, (list, tuple)) else [float(margin)] * 2
    u0 = (B - A) / span

    def room(p, v) -> float:                                   # from p along v to the edge of the grid
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.where(v > 0, (hi - p) / v, np.where(v < 0, (lo - p) / v, np.inf))
        return float(max(t.min(), 0.0))

    pivots = [B] if pivots is None else [np.asarray(p, float) for p in pivots]

    def build(side: int) -> dict:                              # side +1: the left of a -> b is kept
        into = lambda v: side * np.array([-v[1], v[0]])        # into the block, away from the viewer
        short = lambda q, v: float((gap - (pts - q) @ into(v)).max())   # what the points lack behind the line through q
        pivot, u = len(pivots) - 1, u0
        for k, q in enumerate(pivots):
            cands = [u0]
            for p, g in zip(pts, gap) if cfg.get("turn", True) else ():   # the lines through q that pass a point at just its distance

                r = float(np.linalg.norm(q - p))
                if r > max(cell, abs(g)):
                    base = math.atan2(q[1] - p[1], q[0] - p[0])
                    for t in (base + math.asin(g / r), base - math.asin(g / r)):
                        c = np.array([math.cos(t), math.sin(t)])
                        cands.append(c if c @ u0 >= 0 else -c)  # a -> b stays the sense of the line
            fits = [c for c in cands if short(q, c) <= 1e-6]
            if fits:
                c = max(fits, key=lambda c: float(c @ u0))      # the least turned
                if short(pivots[pivot], u) > 1e-6 or c @ u0 > u @ u0:
                    pivot, u = k, c
        n = into(u)
        origin = pivots[pivot] - n * (near + max(0.0, short(pivots[pivot], u)))
        al = (pts - origin) @ u
        need = float(((pts - origin) @ n).max()) + clear       # the depth that holds every point
        frac = float(cfg.get("depth_frac", 0.45))
        for least in ([min(m, clear) for m in margin], [0.0, 0.0]):   # no point nearer to the block's side than to its front,
            best = None                                               # unless a far point then falls behind the block
            for k in np.linspace(1.0, 0.0, 41):                # the margins shrink until the rectangle is largest inside the
                a0 = float(al.min()) - min(max(k * margin[0], least[0]), room(origin + u * al.min(), -u))   # grid: an end on the
                a1 = float(al.max()) + min(max(k * margin[1], least[1]), room(origin + u * al.max(), u))    # grid's edge can leave
                ends = (origin + u * a0, origin + u * a1)                                                    # no depth behind it
                depth = min(max(frac * (a1 - a0), need), room(ends[0], n), room(ends[1], n))
                score = (min(depth, need), (a1 - a0) * depth)  # first deep enough for every point, then the largest
                if best is None or score > best[0]:
                    best = (score, a0, a1, ends, depth)
            if best[4] >= need - clear + 2 * cell:             # every point is inside
                break
        _, a0, a1, ends, depth = best
        rows, cols = max(int(round(depth / cell)), 2), max(int(round((a1 - a0) / cell)), 2)
        lr = u * side                                          # the viewer's left -> right
        corner = (ends[0] if side > 0 else ends[1]) + n * rows * cell   # the far left corner: cell (0, 0)
        c, r = np.meshgrid(np.arange(cols) + 0.5, np.arange(rows) + 0.5)
        x = corner[0] + lr[0] * c * cell - n[0] * r * cell
        y = corner[1] + lr[1] * c * cell - n[1] * r * cell
        src = list(xy_to_rowcol(x, y, meta))
        land = ndimage.map_coordinates(grid["land"].astype(np.uint8), src, order=0, mode="nearest").astype(bool)
        return {"u": u, "n": n, "lr": lr, "corner": corner, "rows": rows, "cols": cols, "src": src, "land": land,
                "holds": bool(((pts - origin) @ n).min() >= 0 and ((pts - origin) @ n).max() <= rows * cell),   # every point in the block
                "pivot": pivot, "turned_deg": math.degrees(math.acos(min(1.0, float(u @ u0)))),
                "pivot_m": float((pivots[pivot] - origin) @ n), "room_m": float(((pts[:-2] - origin) @ n).min(initial=np.inf))}

    side = str(cfg.get("side", "auto")).lower()
    if side in ("left", "right"):
        s = build(1 if side == "left" else -1)
    else:
        s, other = build(1), build(-1)
        if s["land"].mean() < float(cfg.get("min_land_frac", 0.08)) and other["land"].mean() > s["land"].mean():
            s = other
        if cfg.get("hold_all") and other["holds"] != s["holds"]:   # first the side whose block holds every point (two stations)
            s = other if other["holds"] else build(1)
    land, src = s["land"], s["src"]
    z = ndimage.map_coordinates(grid["z"].astype(np.float32), src, order=1, mode="nearest")
    z_near = ndimage.map_coordinates(grid["z"].astype(np.float32), src, order=0, mode="nearest")
    z = np.where(land, np.where(z_near > 0, np.maximum(z, np.minimum(z_near, 0.5)), z), np.minimum(z, -0.5))   # dry land, a floor under the sea
    out = {"z": np.ascontiguousarray(z, np.float32), "land": land,
           **{k: ndimage.map_coordinates(grid[k], src, order=0, mode="nearest") for k in ("landcover", "coastal_zones", "seabed")
              if k in grid}}
    if "rem" in grid:                                          # the lidar block's relative elevation (rem.lidar_grid)
        out["rem"] = ndimage.map_coordinates(grid["rem"], src, order=1, mode="nearest", cval=np.nan)
    out["meta"] = {"crs": meta["crs"], "cell_m": cell, "width": s["cols"], "height": s["rows"],
                   "axes": {"origin": s["corner"].tolist(), "col": s["lr"].tolist(), "row": (-s["n"]).tolist()},
                   "section": {"length_m": s["cols"] * cell, "depth_m": s["rows"] * cell, "land_fraction": float(land.mean()),
                               "turned_deg": s["turned_deg"], "pivot": s["pivot"], "holds": s["holds"],
                               "pivot_m": s["pivot_m"], "room_m": s["room_m"],   # the pivot and the nearest kept point behind the cut
                               "view_bearing_deg": math.degrees(math.atan2(s["n"][0], s["n"][1])) % 360.0}}
    return out
