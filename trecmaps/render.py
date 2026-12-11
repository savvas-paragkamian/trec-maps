"""forge3d path-traced terrain plate, rendered in tiles, plus the camera maths for overlays.

Engine conventions (verified on forge3d 1.44.0, Metal, in ~/projects/crete3d; unchanged in 1.52.0):
  * grid column -> +X (east), grid row -> +Z (south), height -> +Y;
  * the plate is centred on the origin, in units of ``spacing`` (metres here);
  * ``sun_azimuth_deg`` is counted from +X (east) towards +Z (south): a compass bearing b is b - 90 (measured on
    1.52.0 on 2026-12-06 from a box's shadow, top-down and oblique; 360 - b, used until then, mirrored the sun
    about the north-east / south-west line);
  * every native call has a hard 512 MiB budget (about 50 bytes per cell plus the tile);
  * tile sizes must be the frame size divided by a power of two (float32 sensor_rect check).
"""
from __future__ import annotations

import math
import time

import numpy as np
from scipy import ndimage

from .config import hex_to_rgb


def srgb_to_linear(rgb: np.ndarray) -> np.ndarray:
    rgb = np.clip(np.asarray(rgb, dtype=np.float32), 0.0, 1.0)
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(rgb: np.ndarray) -> np.ndarray:
    rgb = np.clip(np.asarray(rgb, dtype=np.float32), 0.0, 1.0)
    return np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * rgb ** (1 / 2.4) - 0.055).astype(np.float32)


def compass_to_engine_azimuth(compass_deg: float) -> float:
    """Compass bearing of the sun -> forge3d's `sun_azimuth_deg` (from +X east towards +Z south)."""
    return (float(compass_deg) - 90.0) % 360.0


def compass_unit(compass_deg: float) -> tuple[float, float]:
    """Compass bearing -> engine (x, z) unit vector (east = +x, north = -z)."""
    a = math.radians(compass_deg)
    return math.sin(a), -math.cos(a)


def make_camera(dem_shape: tuple[int, int], cell_m: float, size_px: tuple[int, int], cfg: dict, exaggeration: float,
                y_range: float = 0.0, y_low: float | None = None) -> dict:
    """Pinhole camera on a compass bearing, placed so the plate's near edge spans `fill` of the frame width
    and its depth plus the block's height (`y_range`, world units) fit `fill_vertical` of the frame height.
    With `max_bottom_frac` and the block's base height `y_low` (world units), the camera is then lowered
    until the base corners sit above that fraction of the frame height (the legend row), stepping back
    when lifting the block would push its top above `min_top_frac` (the title)."""
    rows, cols = dem_shape
    ew, ns = cols * cell_m, rows * cell_m
    az = math.radians(float(cfg["azimuth_deg"]))
    # the plate's extent across the view (its near edge) and along it, for this azimuth
    plate_w = abs(ew * math.cos(az)) + abs(ns * math.sin(az))
    plate_d = abs(ew * math.sin(az)) + abs(ns * math.cos(az))
    el = math.radians(cfg["elevation_deg"])
    fov_y = math.radians(cfg["fov_y_deg"])
    aspect = size_px[0] / size_px[1]
    tan_half_x = math.tan(fov_y / 2) * aspect
    distance = (plate_w / 2) / (cfg["fill"] * tan_half_x) + (plate_d / 2) * math.cos(el)
    apparent_h = plate_d * math.sin(el) + y_range * math.cos(el)      # the block's extent up the frame
    distance_v = (apparent_h / 2) / (float(cfg.get("fill_vertical", 0.6)) * math.tan(fov_y / 2))
    distance = max(distance, distance_v)
    ux, uz = compass_unit(cfg["azimuth_deg"])
    # target shifts: "north" means away from the camera, "east" means to the camera's right
    away, right = cfg.get("target_shift_north_frac", 0.0) * plate_d, cfg.get("target_shift_east_frac", 0.0) * plate_w

    def build(distance: float, drop: float) -> dict:
        target = (-ux * away + uz * right, cfg.get("target_lift_m", 0.0) * exaggeration - drop, -uz * away - ux * right)
        horiz = distance * math.cos(el)
        origin = (target[0] + ux * horiz, target[1] + distance * math.sin(el), target[2] + uz * horiz)
        return {"model": "pinhole", "origin": origin, "look_at": target, "up": (0.0, 1.0, 0.0), "fov_y": cfg["fov_y_deg"]}

    camera, drop = build(distance, 0.0), 0.0
    bottom, top = cfg.get("max_bottom_frac"), float(cfg.get("min_top_frac", 0.0) or 0.0)
    if bottom and y_low is not None:
        W, H = size_px
        box = np.array([[sx * ew / 2, y, sz * ns / 2] for sx in (-1, 1) for sz in (-1, 1)
                        for y in (y_low, y_low + y_range)], float)
        for _ in range(40):
            p = world_to_pixel(box, camera, W, H)
            low = int(np.argmax(p["py"]))
            excess = float(p["py"][low]) - float(bottom) * H           # pixels of the base below the limit
            if excess <= 0.5:
                break
            if float(p["py"].min()) - excess < top * H:                # no room to lift it: step back
                distance *= 1.03
            else:                                                      # lower the camera: the block rises in the frame
                drop += excess * 2.0 * float(p["zc"][low]) * math.tan(fov_y / 2) / (H * math.cos(el))
            camera = build(distance, drop)
    return camera


def tile_grid(width: int, height: int, max_tile: int) -> tuple[int, int]:
    """Tile sizes W/2^j, H/2^k so every sensor_rect boundary is an exact binary fraction."""
    sizes = []
    for extent in (width, height):
        j = 0
        while extent / 2 ** j > max_tile:
            j += 1
        if extent % 2 ** j:
            raise ValueError(f"frame size {extent} is not divisible by 2^{j}; pick a size like 3840, 2560 or 1600")
        sizes.append(extent // 2 ** j)
    return sizes[0], sizes[1]


def render_plate(dem: np.ndarray, albedo_rgba: np.ndarray, *, cell_m: float, size_px: tuple[int, int], frames: int,
                 camera_cfg: dict, sun_cfg: dict, exaggeration: float, env_intensity: float, tile: int = 960,
                 albedo_sampling: str = "bilinear", turbidity: float = 1.0, seed: int = 11,
                 earth_model: str | None = None, refraction_model: str | None = None, camera: dict | None = None,
                 log=print) -> dict:
    """Render the full frame as tiles; returns rgba (uint8) plus the depth/albedo/normal AOVs and the camera.
    `camera` replaces the one fitted to the plate (the Europe layer spike map fits it to spikes drawn later)."""
    from forge3d.path_tracing import hybrid_render_terrain_reference  # needs the GPU wheel: import late

    dem = np.ascontiguousarray(dem, dtype=np.float32)
    albedo_rgba = np.ascontiguousarray(albedo_rgba, dtype=np.float32)
    assert albedo_rgba.shape[:2] == dem.shape, (albedo_rgba.shape, dem.shape)
    width, height = size_px
    if camera is None:
        camera = make_camera(dem.shape, cell_m, size_px, camera_cfg, exaggeration,
                             y_range=float(dem.max() - dem.min()) * exaggeration, y_low=float(dem.min()) * exaggeration)
    sun_az = compass_to_engine_azimuth(sun_cfg["azimuth_deg"])
    extra = {}
    if earth_model:
        extra["earth_model"] = earth_model
    if refraction_model:
        extra["refraction_model"] = refraction_model

    rgba = np.zeros((height, width, 4), np.uint8)
    depth = np.full((height, width), np.nan, np.float32)
    albedo = np.zeros((height, width, 3), np.float32)
    normal = np.zeros((height, width, 3), np.float32)
    tw, th = tile_grid(width, height, tile)
    n_x, n_y = width // tw, height // th
    t0 = time.time()
    for iy in range(n_y):
        for ix in range(n_x):
            x0, y0 = ix * tw, iy * th
            rect = (x0 / width, y0 / height, (x0 + tw) / width, (y0 + th) / height)
            res = hybrid_render_terrain_reference(
                dem, tw, th, camera, spacing=(cell_m, cell_m), exaggeration=exaggeration,
                albedo_map=albedo_rgba, albedo_sampling=albedo_sampling,
                sensor_rect=rect, full_width=width, full_height=height, pixel_offset=(x0, y0),
                sun_azimuth_deg=sun_az, sun_elevation_deg=sun_cfg["elevation_deg"],
                sun_intensity=sun_cfg["intensity"], env_intensity=env_intensity,
                turbidity=turbidity, spp=1, min_frames=max(2, frames), max_frames=max(2, frames),
                variance_threshold=1e9, seed=seed, **extra,
            )
            rgba[y0:y0 + th, x0:x0 + tw] = res["rgba"]
            depth[y0:y0 + th, x0:x0 + tw] = res["depth"]
            albedo[y0:y0 + th, x0:x0 + tw] = res["albedo"]
            normal[y0:y0 + th, x0:x0 + tw] = res["normal"]
            log(f"tile {iy * n_x + ix + 1}/{n_x * n_y} ({tw}x{th}) {time.time() - t0:5.1f}s "
                f"host {res.get('peak_host_visible_bytes', 0) / 2**20:.0f} MiB")
    return {"rgba": rgba, "depth": depth, "albedo": albedo, "normal": normal, "camera": camera,
            "seconds": time.time() - t0}


# ----------------------------------------------------------------------------- albedo

def ramp_rgb(values: np.ndarray, stops: list) -> np.ndarray:
    """Per-channel linear interpolation of sRGB hex stops [[height_m, '#rrggbb'], ...] -> floats (..., 3)."""
    stops = sorted(stops, key=lambda s: float(s[0]))
    xs = np.array([float(s[0]) for s in stops])
    cols = np.array([hex_to_rgb(s[1]) for s in stops])      # (n, 3)
    v = np.asarray(values, dtype=np.float32)
    return np.stack([np.interp(v, xs, cols[:, c]) for c in range(3)], axis=-1).astype(np.float32)


def soften_hex(color: str, soften) -> np.ndarray:
    """Scale the HSV saturation and value of a colour (trec-coastal-microbiome's `landcover_palette`)."""
    import colorsys
    h, s_, v = colorsys.rgb_to_hsv(*hex_to_rgb(color))
    return np.array(colorsys.hsv_to_rgb(h, s_ * float(soften[0]), v * float(soften[1])), np.float32)


def landcover_lut(classes: dict, soften, water: str, fallback: str) -> np.ndarray:
    """(256, 3) sRGB look-up table: class code -> softened legend colour; 80 (water) and unknown codes aside."""
    lut = np.tile(hex_to_rgb(fallback), (256, 1)).astype(np.float32)
    for code, (_, colour) in classes.items():
        lut[int(code)] = soften_hex(colour, soften)
    lut[80] = hex_to_rgb(water)
    return lut


def land_layer(mode: str, grid: dict, sources: dict) -> dict | None:
    """The class layer that colours the block's land. `coastal_zones`: Copernicus Coastal Zones 2018, or
    WorldCover where the transect has none (outside the layer's coverage, not fetched); `landcover`: ESA
    WorldCover; anything else, or no classes on the land at all: None (the hypsometric ramp).
    Returns the layer's key, its code raster, {code: softened sRGB}, {code: label}, the colour of cells
    without a class, the citation and each class's share of the land.
    The block's land is the DEM's and its coastline lies a cell or two off the layer's, so a land cell the
    layer calls sea (`sea_classes`) takes the nearest other class when one lies within `shore_fill_m`."""
    land = grid["land"]
    for key in {"coastal_zones": ["coastal_zones", "landcover"], "landcover": ["landcover"]}.get(mode, []):
        codes, S = grid[key], sources[key]
        if not (codes[land] > 0).any():
            continue
        sea = np.isin(codes, S.get("sea_classes", []))
        if (land & sea).any() and (~sea & (codes > 0)).any():
            dist, nearest = ndimage.distance_transform_edt(sea | (codes == 0), return_indices=True)
            near = dist * float(grid["meta"]["cell_m"]) <= float(S.get("shore_fill_m", 0.0))
            codes = np.where(land & sea & near, codes[tuple(nearest)], codes)
        colours = {int(c): soften_hex(v[1], S.get("soften_3d", [0.55, 0.92])) for c, v in S["classes"].items()}
        if key == "landcover":
            colours[80] = hex_to_rgb(S.get("water_color", "#a9c6d8"))
        classes, counts = np.unique(codes[land], return_counts=True)
        return {"key": key, "codes": codes, "colours": colours, "labels": {int(c): v[0] for c, v in S["classes"].items()},
                "fallback": hex_to_rgb(sources["landcover"].get("fallback_color", "#cfc6b4")), "citation": S["citation"],
                "fractions": {int(c): float(n) / land.sum() for c, n in zip(classes, counts) if c > 0}}
    return None


_OKLAB_LMS = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
                       [0.0883024619, 0.2817188376, 0.6299787005]], np.float32)
_OKLAB_LAB = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
                       [0.0259040371, 0.7827717662, -0.8086757660]], np.float32)


def srgb_to_oklab(rgb: np.ndarray) -> np.ndarray:
    """sRGB floats (..., 3) -> OKLab (lightness, green-red, blue-yellow; Ottosson 2020): a space in which a
    step is about as large to the eye wherever it is taken."""
    return np.cbrt(srgb_to_linear(rgb) @ _OKLAB_LMS.T) @ _OKLAB_LAB.T


def oklab_to_srgb(lab: np.ndarray) -> np.ndarray:
    return linear_to_srgb((np.asarray(lab, np.float32) @ np.linalg.inv(_OKLAB_LAB).T) ** 3 @ np.linalg.inv(_OKLAB_LMS).T)


def sea_layer(grid: dict, source: dict) -> dict:
    """The class layer of the block's sea floor (`grid["seabed"]`, the numbers of
    `sources.seabed_habitats.classes`; 0 = not mapped), for `water_surface(seabed=...)`: the code raster, the
    sea cells, {code: softened sRGB}, {code: label} with 0 = the `unmapped` label, each class's share of
    the sea and the citation."""
    codes, sea = grid["seabed"], ~grid["land"]
    soften = source.get("soften_3d", [1.0, 1.0])
    colours = {int(v[0]): soften_hex(v[2], soften) for v in source["classes"].values()}
    labels = {0: source["unmapped"], **{int(v[0]): v[1] for v in source["classes"].values()}}
    classes, counts = np.unique(codes[sea], return_counts=True)
    return {"codes": codes, "sea": sea, "colours": colours, "labels": labels, "citation": source["citation"],
            "fractions": {int(c): float(n) / max(int(sea.sum()), 1) for c, n in zip(classes, counts)}}


def paint_classes(codes: np.ndarray, colours: dict, fallback: np.ndarray) -> np.ndarray:
    """sRGB (..., 3) of an integer class raster from {code: rgb}; other codes take `fallback`."""
    keys = np.array(sorted(colours))
    table = np.vstack([np.array([colours[k] for k in keys], np.float32), np.asarray(fallback, np.float32)[None, :]])
    i = np.minimum(np.searchsorted(keys, codes), len(keys) - 1)
    return table[np.where(keys[i] == codes, i, len(keys))]


def make_albedo(z: np.ndarray, land: np.ndarray, cfg: dict, layer: dict | None = None) -> np.ndarray:
    """A class layer (`land_layer`) or the hypsometric tint on land, depth tint at sea, a light shoreline ring;
    linear RGB, alpha 1."""
    land_rgb = paint_classes(layer["codes"], layer["colours"], layer["fallback"]) if layer else ramp_rgb(z, cfg["land"])
    rgb = np.where(land[..., None], land_rgb, ramp_rgb(z, cfg["sea"]))
    shore = cfg.get("shoreline") or {}
    if int(shore.get("width_cells", 0)) > 0:
        ring = ndimage.binary_dilation(land, iterations=int(shore["width_cells"])) & ~land
        rgb[ring] = hex_to_rgb(shore["color"])
    out = np.ones(z.shape + (4,), np.float32)
    out[..., :3] = srgb_to_linear(rgb)
    return out


def legend_gradient(stops: list, lo: float, hi: float, n: int = 256) -> np.ndarray:
    """(1, n, 3) sRGB strip of a ramp between two heights, for the figure legend."""
    return ramp_rgb(np.linspace(lo, hi, n), stops)[None, :, :]


# ----------------------------------------------------------------------------- projection for overlays

def world_y(z, exaggeration: float, sea_factor: float = 1.0) -> np.ndarray:
    """Height -> engine Y: `exaggeration` on land, `exaggeration * sea_factor` below sea level (continuous at 0)."""
    z = np.asarray(z, float)
    return np.where(z < 0, z * exaggeration * sea_factor, z * exaggeration)


def exaggerate_sea(z: np.ndarray, sea_factor: float) -> np.ndarray:
    """The heightmap handed to the tracer: depths stretched by `sea_factor` (the tracer applies `exaggeration` on top)."""
    out = np.array(z, dtype=np.float32, copy=True)
    out[out < 0] *= float(sea_factor)
    return np.ascontiguousarray(out)


def pad_block(z: np.ndarray, albedo: np.ndarray, pad: int, base_z: float, cut_rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Surround the heightmap with `pad` cells: the heightfield then drops to `base_z` along its rim, which
    renders as cut walls (the sea floor and the land as a solid block). The rim takes the cut colour. With
    pad > 1 the first ring repeats the edge heights, so the wall below it is the cut colour from top to
    bottom (one ring blends the edge cells' land cover down the whole wall: vertical streaks)."""
    inner = 1 if pad > 1 else 0
    zp = np.pad(z, inner, mode="edge")
    zp = np.pad(zp, pad - inner, mode="constant", constant_values=float(base_z)).astype(np.float32)
    ap = np.pad(albedo, ((pad, pad), (pad, pad), (0, 0)), mode="edge")
    ring = np.ones(zp.shape, bool)
    ring[pad:-pad, pad:-pad] = False
    ap[ring, :3] = srgb_to_linear(cut_rgb)
    ap[ring, 3] = 1.0
    return np.ascontiguousarray(zp), np.ascontiguousarray(ap)


def grid_to_world(x, y, z, meta: dict, exaggeration: float, sea_factor: float = 1.0) -> np.ndarray:
    """Map coordinates (metres in the grid CRS) and height -> engine world coordinates (N, 3) = (X east, Y up, Z south).
    The plate is centred on the origin, so symmetric padding does not move the real cells. A grid that
    does not lie north-up (`terrain.section_grid`) says where its columns and rows run in `meta["axes"]`."""
    cell = meta["cell_m"]
    ax = meta.get("axes") or {"origin": (meta["minx"], meta["maxy"]), "col": (1.0, 0.0), "row": (0.0, -1.0)}
    dx, dy = np.asarray(x, float) - ax["origin"][0], np.asarray(y, float) - ax["origin"][1]
    col = (dx * ax["col"][0] + dy * ax["col"][1]) / cell
    row = (dx * ax["row"][0] + dy * ax["row"][1]) / cell
    X = (col - meta["width"] / 2.0) * cell
    Z = (row - meta["height"] / 2.0) * cell
    return np.column_stack([X, world_y(z, exaggeration, sea_factor), Z])


def block_outline(meta: dict, pad: int) -> dict:
    """World X/Z of the block's outer faces (the rim's outer edge) and of the real data's edge."""
    cell = meta["cell_m"]
    W, H = meta["width"], meta["height"]
    return {"x_west": -(W / 2.0 + pad) * cell, "x_east": (W / 2.0 + pad) * cell,
            "z_north": -(H / 2.0 + pad) * cell, "z_south": (H / 2.0 + pad) * cell,
            "xs": (np.arange(W) + 0.5 - W / 2.0) * cell, "zs": (np.arange(H) + 0.5 - H / 2.0) * cell}


def front_edge(meta: dict, pad: int, azimuth_deg: float) -> np.ndarray:
    """Sea level (Y = 0) along the plate edge nearest a camera at `azimuth_deg`, world points (N, 3)."""
    o = block_outline(meta, pad)
    az = azimuth_deg % 360
    if 135 <= az < 225:
        return np.column_stack([o["xs"], np.zeros_like(o["xs"]), np.full_like(o["xs"], o["z_south"])])
    if az >= 315 or az < 45:
        return np.column_stack([o["xs"], np.zeros_like(o["xs"]), np.full_like(o["xs"], o["z_north"])])
    if 45 <= az < 135:
        return np.column_stack([np.full_like(o["zs"], o["x_east"]), np.zeros_like(o["zs"]), o["zs"]])
    return np.column_stack([np.full_like(o["zs"], o["x_west"]), np.zeros_like(o["zs"]), o["zs"]])


def front_left_corner(meta: dict, pad: int, azimuth_deg: float, offset_cells: float = 2.0) -> tuple[float, float]:
    """World (X, Z) for the vertical axis: the block corner nearest the camera, moved towards the camera
    and to the viewer's left, so the axis and its labels sit on the background in front of the block."""
    o = block_outline(meta, pad)
    cell = meta["cell_m"]
    ux, uz = compass_unit(azimuth_deg)            # from the plate centre towards the camera
    lx, lz = -uz, ux                              # the viewer's left
    corners = [(o["x_west"], o["z_north"]), (o["x_east"], o["z_north"]), (o["x_west"], o["z_south"]), (o["x_east"], o["z_south"])]
    # the leftmost corner in the view (ties, e.g. a camera due south, broken by nearness to the camera)
    leftness = [round(c[0] * lx + c[1] * lz, 3) for c in corners]
    nearness = [round(c[0] * ux + c[1] * uz, 3) for c in corners]
    i = max(range(4), key=lambda k: (leftness[k], nearness[k]))
    cx, cz = corners[i]
    d = offset_cells * cell
    return cx + lx * 1.5 * d + ux * 0.5 * d, cz + lz * 1.5 * d + uz * 0.5 * d


def depth_axis(meta: dict, pad: int, base_z: float, top_z: float, exaggeration: float, sea_factor: float,
               step_land_m: float, step_sea_m: float, azimuth_deg: float = 180.0, offset_cells: float = 2.0,
               max_ticks: int = 8, base_tick_m: float | None = None) -> dict:
    """A vertical axis just outside the block corner at the camera's front-left: its line (2, 3) and ticks
    [(world point, label)]. A step that would give more than `max_ticks` ticks on either side of sea
    level is coarsened (Kotor's 1700 m at 100 m steps was a stack of labels). `base_tick_m`: the base
    gets a tick of its own when it lies at least so far under the last one (a base that is no multiple
    of the step)."""
    def coarser(step: float, span: float) -> float:
        return next((float(s) for s in (step, 10, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000)
                     if s >= step and span / s <= max_ticks), step)

    step_land_m, step_sea_m = coarser(step_land_m, max(top_z, 0.0)), coarser(step_sea_m, max(-base_z, 0.0))
    x, zc = front_left_corner(meta, pad, azimuth_deg, offset_cells)
    values = [0.0]
    v = -step_sea_m
    while v >= base_z:
        values.append(v)
        v -= step_sea_m
    if base_tick_m is not None and min(values) - base_z >= base_tick_m:
        values.append(base_z)
    v = step_land_m
    while v <= top_z:
        values.append(v)
        v += step_land_m
    ticks = [(np.array([x, float(world_y(val, exaggeration, sea_factor)), zc]),
              "0 (sea level)" if val == 0 else f"{val:+.0f}") for val in sorted(values)]
    line = np.array([[x, float(world_y(base_z, exaggeration, sea_factor)), zc],
                     [x, float(world_y(max(top_z, 0.0), exaggeration, sea_factor)), zc]])
    return {"line": line, "ticks": ticks}


def camera_basis(camera: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    origin = np.asarray(camera["origin"], float)
    forward = np.asarray(camera["look_at"], float) - origin
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, np.asarray(camera["up"], float))
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    return origin, forward, right, up


def world_to_pixel(points: np.ndarray, camera: dict, width: int, height: int) -> dict:
    """Inverse of the engine's pinhole ray generation: continuous pixel coordinates (centre of pixel i at i),
    the ray distance and the camera-axis depth of each point, and whether it lies in front of the camera."""
    origin, forward, right, up = camera_basis(camera)
    d = np.asarray(points, float) - origin
    zc, xc, yc = d @ forward, d @ right, d @ up
    half_h = math.tan(math.radians(float(camera["fov_y"])) / 2.0)
    half_w = half_h * width / height
    with np.errstate(divide="ignore", invalid="ignore"):
        ndc_x = xc / (zc * half_w)
        ndc_y = yc / (zc * half_h)
    px = (ndc_x + 1.0) / 2.0 * width - 0.5
    py = (1.0 - ndc_y) / 2.0 * height - 0.5
    return {"px": px, "py": py, "dist": np.linalg.norm(d, axis=1), "zc": zc, "in_front": zc > 0}


def depth_kind(proj: dict, depth: np.ndarray, mask: np.ndarray | None = None) -> tuple[str, float]:
    """Does the depth AOV hold the ray distance or the camera-axis depth? Returns the better match and its median ratio."""
    h, w = depth.shape
    ix, iy = np.rint(proj["px"]).astype(int), np.rint(proj["py"]).astype(int)
    ok = proj["in_front"] & (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
    if mask is not None:
        ok &= mask
    dd = depth[iy[ok], ix[ok]]
    ok2 = np.isfinite(dd)
    if not ok2.any():
        return "dist", float("nan")
    r_dist = np.median(dd[ok2] / proj["dist"][ok][ok2])
    r_zc = np.median(dd[ok2] / proj["zc"][ok][ok2])
    return ("dist", float(r_dist)) if abs(r_dist - 1) <= abs(r_zc - 1) else ("zc", float(r_zc))


def visible(proj: dict, depth: np.ndarray, kind: str = "dist", rel_tol: float = 0.02, miss_ok: bool = False) -> np.ndarray:
    """True where the projected point is inside the frame and not behind the rendered surface.
    `miss_ok` counts pixels where the ray hits nothing (depth NaN) as visible: points in the air."""
    h, w = depth.shape
    ix, iy = np.rint(proj["px"]).astype(int), np.rint(proj["py"]).astype(int)
    ok = proj["in_front"] & (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
    out = np.zeros(len(ix), bool)
    dd = depth[iy[ok], ix[ok]]
    ref = proj[kind][ok]
    hit = np.isfinite(dd)
    out[ok] = np.where(hit, ref <= np.where(hit, dd, np.inf) * (1.0 + rel_tol), miss_ok)
    return out


def fill_pinholes(rgba: np.ndarray, depth: np.ndarray, cut: np.ndarray | None = None, max_px: int = 4):
    """Heal the pinholes of a render: a ray that slips through the block is a miss of a pixel or two in the
    middle of it, which the page keys to its background (grown by a pixel: a small cross, white in the water
    of a paper panel). A group of up to `max_px` misses takes the median colour, depth and wall mark of the
    hits around it. Returns (rgba, depth, cut, the number of pixels filled); the saved render stays raw."""
    lab, n = ndimage.label(~np.isfinite(depth))
    holes = [(k + 1, sl) for k, sl in enumerate(ndimage.find_objects(lab))
             if (sl[0].stop - sl[0].start) * (sl[1].stop - sl[1].start) <= max_px ** 2 and (lab[sl] == k + 1).sum() <= max_px]
    if not holes:
        return rgba, depth, cut, 0
    rgba, depth, cut, filled = rgba.copy(), depth.copy(), None if cut is None else cut.copy(), 0
    for k, sl in holes:
        win = tuple(slice(max(s.start - 1, 0), s.stop + 1) for s in sl)   # the hole and the ring round it
        hole, hit = lab[win] == k, np.isfinite(depth[win])
        if not hit.any():
            continue
        depth[win][hole] = np.median(depth[win][hit])
        rgba[win][hole] = np.median(rgba[win][hit], axis=0).astype(rgba.dtype)
        if cut is not None:
            cut[win][hole] = cut[win][hit].mean() > 0.5
        filled += int(hole.sum())
    return rgba, depth, cut, filled


def marker_on_water(point, land: np.ndarray, meta: dict, depth: np.ndarray, camera: dict, size_px: float,
                    max_m: float, cut: np.ndarray | None = None, rim_cells: int = 2):
    """Where the marker of a water sample goes: the centre of the sea cell nearest `point` (world X, Y, Z,
    its recorded place) around which a square of 1.5 x `size_px` on the page shows open water only: sea
    more than `rim_cells` from the land, whose first cells carry the pale shoreline ring. In a low view a
    marker is tens of metres of ground tall, so one on the first sea cell off a beach covers the ring and
    the land behind it and reads as a sample on land. Returns (world point at sea level, metres from `point`,
    True), or with False the nearest sea cell when no such place lies within `max_m`, or None without
    a sea cell that near."""
    cell = meta["cell_m"]
    rows, cols = np.nonzero(~land)
    X, Z = (cols + 0.5 - meta["width"] / 2.0) * cell, (rows + 0.5 - meta["height"] / 2.0) * cell
    dist = np.hypot(X - point[0], Z - point[2])
    near = np.flatnonzero(dist <= max_m)
    if not len(near):
        return None
    near = near[np.argsort(dist[near])]
    cand = np.column_stack([X[near], np.zeros(len(near)), Z[near]])
    h, w = depth.shape
    origin, rays = np.asarray(camera["origin"], float), pixel_rays(camera, w, h)
    wet = np.isfinite(depth) & (origin[1] + rays[..., 1] * depth < 0.0)
    if cut is not None:
        wet &= ~cut                                            # the walls under sea level are ground
    with np.errstate(divide="ignore", invalid="ignore"):       # the cell where each pixel's ray meets the sea surface (the
        t = np.where(rays[..., 1] < 0, -origin[1] / rays[..., 1], np.nan)   # floor it shows lies under the shore where that is steep)
        col = np.floor((origin[0] + rays[..., 0] * t) / cell + meta["width"] / 2.0)
        row = np.floor((origin[2] + rays[..., 2] * t) / cell + meta["height"] / 2.0)
        inside = (row >= 0) & (row < land.shape[0]) & (col >= 0) & (col < land.shape[1])
    open_sea = ndimage.distance_transform_edt(~land) > rim_cells
    wet &= inside
    wet[inside] &= open_sea[row[inside].astype(int), col[inside].astype(int)]
    pr, half = world_to_pixel(cand, camera, w, h), int(math.ceil(0.75 * size_px))   # half as large again: off the waterline
    for i in range(len(near)):
        r0, c0 = int(round(float(pr["py"][i]))), int(round(float(pr["px"][i])))
        if half <= r0 < h - half and half <= c0 < w - half and \
                wet[r0 - half:r0 + half + 1, c0 - half:c0 + half + 1].mean() >= 0.995:   # a stray pixel is no land
            return cand[i], float(dist[near[i]]), True
    return cand[0], float(dist[near[0]]), False


def pixel_rays(camera: dict, width: int, height: int) -> np.ndarray:
    """Unit ray direction of every pixel centre, (H, W, 3): the engine's pinhole ray generation."""
    origin, forward, right, up = camera_basis(camera)
    half_h = math.tan(math.radians(float(camera["fov_y"])) / 2.0)
    half_w = half_h * width / height
    ndc_x = (np.arange(width) + 0.5) / width * 2.0 - 1.0
    ndc_y = 1.0 - (np.arange(height) + 0.5) / height * 2.0
    d = (ndc_x[None, :, None] * half_w * right[None, None, :] + ndc_y[:, None, None] * half_h * up[None, None, :]
         + forward[None, None, :])
    return d / np.linalg.norm(d, axis=-1, keepdims=True)


def water_color(depth_m, cfg: dict) -> np.ndarray:
    """Water body colour (0-255 floats, (..., 3)) for a true depth: a ramp over `color_stops`
    ([[depth_m, '#rrggbb'], ...], turquoise to deep blue) or the single `color`."""
    stops = cfg.get("color_stops")
    if stops:
        return ramp_rgb(-np.clip(np.asarray(depth_m, float), 0.0, None), [[-float(d), c] for d, c in stops]) * 255.0
    d = np.asarray(depth_m, float)
    return np.broadcast_to(hex_to_rgb(cfg.get("color", "#1b4f7a")) * 255.0, d.shape + (3,)).astype(np.float32)


def water_alpha(depth_m, cfg: dict) -> np.ndarray:
    """Opacity of the water tint for a true depth below sea level (metres)."""
    d = np.clip(np.asarray(depth_m, float), 0.0, None)
    return float(cfg.get("max_alpha", 0.75)) * (1.0 - np.exp(-d / float(cfg.get("depth_scale_m", 40.0))))


def sea_legend_gradient(stops: list, lo: float, hi: float, water_cfg: dict | None, n: int = 256) -> np.ndarray:
    """(1, n, 3) strip of the sea floor albedo with the water tint applied, as it appears in the render."""
    depths = np.linspace(lo, hi, n)
    strip = ramp_rgb(depths, stops)
    if water_cfg and water_cfg.get("enabled", True):
        a = water_alpha(-depths, water_cfg)[:, None]
        strip = strip * (1.0 - a) + water_color(-depths, water_cfg) / 255.0 * a
        S = water_cfg.get("surface") or {}
        veil = float(S.get("base_alpha", 0.16)) + float(S.get("fresnel_f0", 0.02))
        strip = strip * (1.0 - veil) + hex_to_rgb(S.get("sky_color", "#e4ebf0"))[None, :] * veil
    return strip[None, :, :]


# ----------------------------------------------------------------------------- water surface (post-processing)

def sun_vector(sun_cfg: dict) -> np.ndarray:
    """Unit vector towards the sun in engine axes (+X east, +Y up, +Z south) from a compass bearing and elevation."""
    b, e = math.radians(float(sun_cfg["azimuth_deg"])), math.radians(float(sun_cfg["elevation_deg"]))
    return np.array([math.sin(b) * math.cos(e), math.sin(e), -math.cos(b) * math.cos(e)], np.float32)


def wave_slopes(X: np.ndarray, Z: np.ndarray, outline: dict, cfg: dict) -> tuple[np.ndarray, np.ndarray]:
    """Surface slopes (dh/dx, dh/dz) of a few directional swells plus a smoothed random ripple field,
    evaluated at world (X, Z). Wavelengths in metres, scaled by `wave_scale`; amplitudes are slopes."""
    scale = float(cfg.get("wave_scale", 1.0))
    sx = np.zeros(X.shape, np.float32)
    sz = np.zeros(X.shape, np.float32)
    for i, (wavelength, slope, direction) in enumerate(cfg.get("waves", [])):
        k = 2.0 * math.pi / (float(wavelength) * scale)
        d = math.radians(float(direction))
        dx, dz = math.sin(d), -math.cos(d)
        arg = k * (X * dx + Z * dz) + 1.7 * i
        c = (float(slope) * np.cos(arg)).astype(np.float32)
        sx += c * dx
        sz += c * dz
    ripple = cfg.get("ripple") or {}
    if ripple.get("slope", 0):
        spacing = float(ripple.get("scale_m", 60.0)) * scale / 4.0
        rng = np.random.default_rng(int(cfg.get("seed", 3)))
        nx = int((outline["x_east"] - outline["x_west"]) / spacing) + 4
        nz = int((outline["z_south"] - outline["z_north"]) / spacing) + 4
        field = ndimage.gaussian_filter(rng.standard_normal((nz, nx)).astype(np.float32), float(ripple.get("smooth", 3.0)))
        field /= max(float(field.std()), 1e-6)
        height = field * float(ripple["slope"]) * float(ripple.get("scale_m", 60.0)) * scale
        gz, gx = np.gradient(height, spacing)
        col = (X - outline["x_west"]) / spacing + 1.0
        row = (Z - outline["z_north"]) / spacing + 1.0
        sx += ndimage.map_coordinates(gx, [row, col], order=3, mode="nearest").astype(np.float32)
        sz += ndimage.map_coordinates(gz, [row, col], order=3, mode="nearest").astype(np.float32)
    return sx, sz


def far_water(depth: np.ndarray, camera: dict, z: np.ndarray, meta: dict, base_z: float, exaggeration: float,
              sea_factor: float) -> tuple[np.ndarray, np.ndarray]:
    """Where the sea reaches a far face of the block, a ray through the water leaves the block before it
    meets the floor and the tracer reports a miss (or the rim behind the far wall): the sea surface stopped
    short of the block's edge, by the floor's depth over the tangent of the camera's elevation. For those
    pixels (`far`) the depth becomes that of a floor going on at the depth it has where the ray leaves.
    A miss of a pixel or two that is then shut in between that water and the floor (a ray that slipped
    through the floor by the far edge) is water too: left a miss, it was a small cross in the page's colour.
    Returns depth and mask."""
    h, w = depth.shape
    cell = float(meta["cell_m"])
    origin = np.asarray(camera["origin"], float)
    dirs = pixel_rays(camera, w, h)

    def crossing(pad: float) -> tuple[np.ndarray, np.ndarray]:    # where a ray enters and leaves an outline
        o = block_outline(meta, pad)
        with np.errstate(divide="ignore", invalid="ignore"):
            tx = np.stack([(o["x_west"] - origin[0]) / dirs[..., 0], (o["x_east"] - origin[0]) / dirs[..., 0]])
            tz = np.stack([(o["z_north"] - origin[2]) / dirs[..., 2], (o["z_south"] - origin[2]) / dirs[..., 2]])
        return np.maximum(np.maximum(tx.min(axis=0), tz.min(axis=0)), 0.0), np.minimum(tx.max(axis=0), tz.max(axis=0))

    t_in, t_out = crossing(0.5)                           # the top of the walls: the water ends there
    c_in, c_out = crossing(-0.5)                          # the centres of the outermost cells: the rim's colour starts there
    hit = np.isfinite(depth)                              # a hit past them is the rim seen from inside, through the water
    far = (~hit | ((np.where(hit, depth, 0.0) >= c_out) & (c_in < c_out))) & np.isfinite(t_out) & (t_in < t_out)
    t = np.where(far, np.where(hit, c_out, t_out), 0.0)   # where the ray leaves the water (the rim's top lies on the floor's level)
    y_out = origin[1] + dirs[..., 1] * t
    col = (origin[0] + dirs[..., 0] * t) / cell + meta["width"] / 2.0 - 0.5
    row = (origin[2] + dirs[..., 2] * t) / cell + meta["height"] / 2.0 - 0.5
    y_floor = world_y(np.minimum(ndimage.map_coordinates(z.astype(np.float32), [row, col], order=1, mode="nearest"), -0.5),
                      exaggeration, sea_factor)
    through = far                                         # every ray through the block that the render did not stop
    far = through & (y_out < 0.0) & (y_out > y_floor) & (y_out > float(world_y(base_z, exaggeration, sea_factor)))
    lab, n = ndimage.label(through & ~far & ~hit & ndimage.binary_fill_holes(hit | far))
    if n:
        far |= np.isin(lab, 1 + np.flatnonzero(ndimage.sum_labels(lab > 0, lab, np.arange(1, n + 1)) <= 4))
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(far, (y_floor - origin[1]) / dirs[..., 1], depth)
    return out.astype(np.float32), far


def water_surface(rgb: np.ndarray, depth: np.ndarray, camera: dict, meta: dict, pad: int, exaggeration: float,
                  sea_factor: float, sun_cfg: dict, cfg: dict, cut: np.ndarray | None = None,
                  far: np.ndarray | None = None, seabed: dict | None = None) -> np.ndarray:
    """Composite a semi-transparent, wavy sea surface at Y = 0 over everything seen through it.

    Per pixel: the ray's crossing of sea level inside the block (the surface point), the hit point
    below it (the floor, attenuated towards the water colour by its true depth and displaced a little
    by the wave slope: refraction), a wave normal and Fresnel reflection of the sky. Rays that pass
    under sea level through the front of the block and hit the floor behind it get the depth tint only
    (the water column in cross-section). The cut walls (`cut`, pixels with the wall albedo) are the
    ground under the sea floor and keep their own colour. The pixels of `far_water` (`far`) have no
    render under them: they take the median colour of the floor seen through the water.

    `seabed` (`sea_layer`, with `strength` and `fade`): the sea is as above, with a little of the colour of
    the class of the floor under it. The cell under a pixel's surface point gives the class; the sea's
    colour there (floor and water body, before the surface's reflection) keeps its lightness (OKLab), loses
    `fade` of its own colourfulness and takes `strength` of the class's: the hue shifts, the depth's light
    and dark and the waves stay (a grey class only fades the sea). Sea without a class and the water
    column of a cut are left as they are. The function writes `seabed["seen"]`, {code: the median colour
    the class has in the picture}, for a legend."""
    h, w = depth.shape
    S = cfg.get("surface") or {}
    origin = np.asarray(camera["origin"], np.float32)
    dirs = pixel_rays(camera, w, h).astype(np.float32)
    hit = np.isfinite(depth)
    dd = np.where(hit, depth, 0.0).astype(np.float32)
    y_hit = origin[1] + dirs[..., 1] * dd
    with np.errstate(divide="ignore", invalid="ignore"):
        t0 = np.where(dirs[..., 1] < 0, -origin[1] / dirs[..., 1], np.inf).astype(np.float32)
    o = block_outline(meta, pad)
    Xs = origin[0] + dirs[..., 0] * t0
    Zs = origin[2] + dirs[..., 2] * t0
    inside = (Xs >= o["x_west"]) & (Xs <= o["x_east"]) & (Zs >= o["z_north"]) & (Zs <= o["z_south"])
    under = hit & (y_hit < 0.0)
    water = under & inside & (t0 < dd)
    depth_m = np.where(under, -y_hit / (exaggeration * sea_factor), 0.0)

    # the floor as seen through the water: refracted a little, then attenuated towards the water colour
    body = water_color(depth_m, cfg)
    sx, sz = wave_slopes(np.where(water, Xs, 0.0), np.where(water, Zs, 0.0), o, S)
    shift = float(S.get("refraction_gain", 150.0)) * w / 3840.0      # pixels per unit slope, at 3840 wide
    rows, cols = np.mgrid[0:h, 0:w].astype(np.float32)
    r2 = np.clip(rows + np.where(water, sz, 0.0) * shift, 0, h - 1)
    c2 = np.clip(cols + np.where(water, sx, 0.0) * shift, 0, w - 1)
    base = rgb.astype(np.float32)
    floor = np.stack([ndimage.map_coordinates(base[..., c], [r2, c2], order=1, mode="nearest") for c in range(3)], axis=-1)
    floor = np.where(water[..., None], floor, base)
    if far is not None and far.any():
        seen_floor = under & ~far & ~(cut if cut is not None else False)
        floor[far] = np.median(base[seen_floor], axis=0) if seen_floor.any() else water_color(depth_m, cfg)[far]
    a_body = water_alpha(depth_m, cfg)
    if cut is not None:
        a_body = np.where(cut & ~water, 0.0, a_body)                  # the wall below the sea floor is ground, not water
    a_body = a_body[..., None]
    seen = floor * (1.0 - a_body) + body * a_body
    if seabed is not None:                                           # a little of the colour of the class under the surface point
        cell = float(meta["cell_m"])
        col = np.clip(np.floor(np.where(water, Xs, 0.0) / cell + meta["width"] / 2.0), 0, meta["width"] - 1).astype(np.intp)
        row = np.clip(np.floor(np.where(water, Zs, 0.0) / cell + meta["height"] / 2.0), 0, meta["height"] - 1).astype(np.intp)
        codes = np.where(water & seabed["sea"][row, col], seabed["codes"][row, col], -1)   # -1: not sea seen from above
        lab = srgb_to_oklab(seen / 255.0)                            # the sea's lightness stays; its hue is pulled towards the class's
        cls = srgb_to_oklab(paint_classes(np.maximum(codes, 0), seabed["colours"], np.zeros(3, np.float32)))
        lab[..., 1:] = (1.0 - float(seabed.get("fade", 0.0))) * lab[..., 1:] + float(seabed.get("strength", 0.4)) * cls[..., 1:]
        seen = np.where((codes > 0)[..., None], oklab_to_srgb(lab) * 255.0, seen)

    # the surface: wave normal, Fresnel, sky reflection shaded by the sun
    n = np.stack([-sx, np.ones_like(sx), -sz], axis=-1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    v = -dirs
    cos_v = np.clip(np.sum(n * v, axis=-1), 0.0, 1.0)
    f0 = float(S.get("fresnel_f0", 0.02))
    fresnel = f0 + (1.0 - f0) * (1.0 - cos_v) ** 5
    # A mirror-like surface reflects a sky gradient: a small tilt of the normal swings the reflected
    # direction a lot, so the tilt towards the sun is amplified (`wave_shading`) rather than used as
    # a Lambert term. Crests brighter than `crest` get a touch of white.
    L = sun_vector(sun_cfg)
    tilt = np.sum(n * L[None, None, :], axis=-1) - L[1]
    shade = np.clip(1.0 + float(S.get("wave_shading", 8.0)) * tilt, 0.45, 1.7)
    crest = float(S.get("crest", 1.3))
    foam = np.clip(shade - crest, 0.0, None) * float(S.get("crest_white", 0.5))
    sky = hex_to_rgb(S.get("sky_color", "#e4ebf0")) * 255.0
    A = np.clip(float(S.get("base_alpha", 0.16)) + fresnel, 0.0, 0.95)[..., None]
    surface = seen * (1.0 - A) + (sky[None, None, :] * shade[..., None]) * A + 255.0 * foam[..., None]
    out = np.clip(np.rint(np.where(water[..., None], surface, seen)), 0, 255).astype(np.uint8)
    if seabed is not None:
        seabed["seen"] = {int(c): np.median(out[codes == c], axis=0) / 255.0 for c in np.unique(codes[codes >= 0])}
    return out


def ground_tone(rgb: np.ndarray, cut: np.ndarray | None, colour: str) -> np.ndarray:
    """The ground of the cut faces (`cut`, the wall pixels of a raw render) in one solid colour: every wall
    pixel takes `colour`. A wall in shadow and a sunlit one (the renders before and after the sun's azimuth
    was corrected) so come out alike, and the grain the tracer leaves on a lit wall is gone. Returns RGB
    uint8."""
    if cut is None or not cut.any():
        return rgb
    out = rgb.copy()
    out[cut] = np.rint(hex_to_rgb(colour) * 255.0).astype(np.uint8)
    return out


def mend_walls(depth: np.ndarray, cut: np.ndarray | None) -> tuple[np.ndarray, int]:
    """A ray that slips over the top of a cut face comes back with the wall's albedo (so it is `cut`) and
    the depth of a hit far behind the wall, near the block's base: a pixel or two in half of the renders.
    Such a wall pixel, over 1% further away than the wall pixel under it, takes that pixel's depth and so
    stands on the wall. (Left as it was, it is tinted as water seen from above, has no place on the floor's
    line, and a block cut off at a higher base loses it: a white dot on the sea floor.) Returns depth and
    the number of pixels mended."""
    if cut is None:
        return depth, 0
    out, n = depth.copy(), 0
    for _ in range(2):                                     # two such pixels can stand one over the other
        dd = np.where(cut & np.isfinite(out), out, 0.0)
        odd = np.zeros(cut.shape, bool)
        odd[:-1] = (dd[1:] > 0) & (dd[:-1] > 1.01 * dd[1:])
        out[:-1][odd[:-1]] = out[1:][odd[:-1]]
        n += int(odd.sum())
    return out, n


def trim_base(depth: np.ndarray, cut: np.ndarray | None, camera: dict, y_base: float):
    """The block cut off at a higher base: every pixel whose ray meets the block under world height `y_base`
    becomes a miss. Seen from above such a ray would pass under a block that ends there, so this is what a
    render of the shallower block shows (only walls lie under a base that is under the deepest floor).
    Only the block's foot goes, the pixels joined to the misses round it: a ray that slipped through the
    block and met the inside of a wall under the new base stays the pixel it was (taken away it was a white
    dot in the sea). Returns depth, the wall mask and the number of pixels taken away."""
    h, w = depth.shape
    origin = np.asarray(camera["origin"], float)
    with np.errstate(invalid="ignore"):
        gone = np.isfinite(depth) & (origin[1] + pixel_rays(camera, w, h)[..., 1] * depth < y_base)
    gone = ndimage.binary_propagation(gone & ndimage.binary_dilation(~np.isfinite(depth)), mask=gone)
    return np.where(gone, np.nan, depth).astype(depth.dtype), (cut & ~gone if cut is not None else None), int(gone.sum())


EDGES = (np.s_[-1, :], np.s_[0, :], np.s_[:, -1], np.s_[:, 0])   # a grid's south, north, east and west edge (its last row is the front of a cut)


def cut_geometry(depth: np.ndarray, camera: dict, meta: dict, z: np.ndarray, cut: np.ndarray, exaggeration: float,
                 sea_factor: float) -> dict | None:
    """Where the pixels of the cut faces (`cut`) stand on the block. Per pixel: `edge`, the edge of the grid the
    wall stands under (an index of `EDGES`; -1: no wall), `at`, its place along that edge in cells from the
    first centre, `floor`, the world height of the ground's surface there (the edge's row or column of `z`,
    which is the wall's top), `to_px`, the pixels to a unit of height, and `below`, how many pixels it lies
    under that surface's line. `focal` (pixels per unit at unit distance) and `along` (the wall points'
    median distance along the view) give the size of a cell on the page. None without wall pixels."""
    h, w = depth.shape
    origin, forward, _, _ = camera_basis(camera)
    dirs = pixel_rays(camera, w, h)
    dd = np.where(cut & np.isfinite(depth), depth, 0.0)
    if not (dd > 0).any():
        return None
    point = origin[None, None, :] + dirs * dd[..., None]
    cell, cols, rows = float(meta["cell_m"]), int(meta["width"]), int(meta["height"])
    colf, rowf = point[..., 0] / cell + cols / 2.0, point[..., 2] / cell + rows / 2.0
    focal = (h / 2.0) / math.tan(math.radians(float(camera["fov_y"])) / 2.0)
    along = np.maximum(dd * (dirs @ forward), 1.0)                                  # the point's distance along the view
    over = np.stack([rowf - rows, -rowf, colf - cols, -colf])                       # how far past the south, north, east, west edge
    edge = np.where(dd > 0, np.argmax(over, axis=0), -1)
    at = np.where(edge < 2, colf, rowf).astype(np.float32) - 0.5
    floor = np.zeros((h, w), np.float32)
    for k, index in enumerate(EDGES):
        here = edge == k
        if here.any():
            floor[here] = world_y(np.interp(at[here], np.arange(z[index].size), z[index].astype(np.float32)), exaggeration, sea_factor)
    to_px = (focal * math.sqrt(max(1.0 - forward[1] ** 2, 0.0)) / along).astype(np.float32)
    return {"edge": edge, "at": at, "floor": floor, "to_px": to_px, "below": ((floor - point[..., 1]) * to_px).astype(np.float32),
            "focal": focal, "along": float(np.median(along[dd > 0]))}


def seabed_band(rgb: np.ndarray, depth: np.ndarray, camera: dict, meta: dict, z: np.ndarray, cut: np.ndarray, seabed: dict,
                exaggeration: float, sea_factor: float, cfg: dict, scale: float = 1.0, y_base: float | None = None) -> np.ndarray:
    """The ground of the cut faces takes, just under the sea floor, the colour of the floor's class: a thin
    band along the floor's profile that eases into the ground below it (over `fade_px`, pixels of a
    3840 px frame, x `scale`; strongest, `opacity`, at the floor's line) and from one class into the next
    along the cut (the class colours `seabed["band"]`, {code: sRGB}, and their presence are smoothed along
    each edge of the block over `blend_px`). Per wall pixel (`cut_geometry`): the edge it stands under and
    its place along it give the colour, and its depth under the floor's line its place in the band. Under
    land the wall stays as it is; towards land and towards sea without a class the band fades out (it
    starts at the shore with nothing and is whole a blend's width out). `y_base`: the block's base (world
    height): where the ground under the floor is thinner than the fade, the band ends within 0.8 of it.
    Returns RGB uint8."""
    geo = cut_geometry(depth, camera, meta, z, cut, exaggeration, sea_factor)
    if geo is None:
        return rgb
    h, w = depth.shape
    edge, at, floor, to_px, below = geo["edge"], geo["at"], geo["floor"], geo["to_px"], geo["below"]
    sigma = float(cfg.get("blend_px", 30)) * scale / (geo["focal"] * float(meta["cell_m"]) / geo["along"])   # the blend, in cells of a wall seen from the front
    colour, presence = np.zeros((h, w, 3), np.float32), np.zeros((h, w), np.float32)
    for k, index in enumerate(EDGES):
        here = edge == k
        if not here.any():
            continue
        codes, sea = seabed["codes"][index], seabed["sea"][index]
        has = ((codes > 0) & sea).astype(np.float32)
        mix = ndimage.gaussian_filter1d(paint_classes(codes, seabed["band"], np.zeros(3, np.float32)) * has[:, None], sigma, axis=0, mode="nearest")
        share = ndimage.gaussian_filter1d(has, sigma, mode="nearest")
        mix /= np.maximum(share, 1e-6)[:, None]
        cells = np.arange(len(codes))
        for c in range(3):
            colour[..., c][here] = np.interp(at[here], cells, mix[:, c])
        rise = np.clip(2.0 * share - 1.0, 0.0, 1.0)                                 # nothing at the shore or at the end of a class, all a blend's width in
        presence[here] = np.interp(at[here], cells, rise * rise * (3.0 - 2.0 * rise))
    fade = np.full((h, w), max(float(cfg.get("fade_px", 30)) * scale, 1e-6), np.float32)
    if y_base is not None:
        fade = np.minimum(fade, np.maximum(0.8 * (floor - y_base) * to_px, 1e-6))
    ease = 0.5 * (1.0 + np.cos(np.pi * np.clip(below / fade, 0.0, 1.0)))
    weight = float(cfg.get("opacity", 0.9)) * presence * ease * (edge >= 0) * (below > -2.0 * scale)
    out = rgb.astype(np.float32) * (1.0 - weight[..., None]) + colour * 255.0 * weight[..., None]
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def smooth_floor_line(rgb: np.ndarray, depth: np.ndarray, camera: dict, meta: dict, z: np.ndarray, cut: np.ndarray,
                      exaggeration: float, sea_factor: float, reach: int = 6) -> np.ndarray:
    """The sea floor's line in the cut faces, smooth. The wall mask of a render (`cut`) is whole pixels, so
    the line between the ground of a cut and the water over it runs in pixel steps (plain on a flat floor
    under shallow water, a saw on a steep one). The line itself is known exactly (`cut_geometry`: the
    height of every wall pixel under it; the mask takes a pixel whose centre lies under it), so each pixel
    near it takes ground and water by the share of it that lies under the line: half at the line, all or
    nothing half a pixel from it, measured across the line (a steep floor so reaches further up and down a
    column, `reach` pixels at most). The ground's colour is that of the wall's top pixel in the column,
    the water's that of the second pixel above it (the first has a little of the render's own wall in
    it). Under the sea only: the land's edge stays as rendered. Returns RGB uint8."""
    geo = cut_geometry(depth, camera, meta, z, cut, exaggeration, sea_factor)
    if geo is None:
        return rgb
    h, w = cut.shape
    edge, wall, behind = geo["edge"], geo["edge"] >= 0, np.isfinite(depth) & ~cut      # behind: what is seen over a wall's top
    s = np.where(wall, geo["below"], np.nan)
    top = wall & (geo["floor"] < 0.0) & (np.abs(geo["below"] - 0.5) <= 1.0)             # the wall's top pixels under the sea
    top[1:] &= behind[:-1]
    top[0] = False
    ys, xs = np.nonzero(top)
    if not len(ys):
        return rgb
    lean = np.full((h, w), np.nan, np.float32)                                          # the line's slope on the page, where both neighbours are the same wall
    lean[:, 1:-1] = np.where((edge[:, 2:] == edge[:, 1:-1]) & (edge[:, :-2] == edge[:, 1:-1]), 0.5 * (s[:, 2:] - s[:, :-2]), np.nan)
    slope = np.full(len(ys), np.nan, np.float32)
    for j in range(reach + 2):                                                          # ... which a steep line has some rows down the wall (the slope is the same down a column)
        slope = np.where(np.isnan(slope), lean[np.minimum(ys + j, h - 1), xs], slope)
    across = 1.0 / np.sqrt(1.0 + np.nan_to_num(slope) ** 2)                             # pixels down a column -> pixels across the line
    src = rgb.astype(np.float32)
    out = src.copy()
    ground = src[ys, xs]
    clear = behind[np.maximum(ys - 2, 0), xs] & (ys >= 2)
    water = np.where(clear[:, None], src[np.maximum(ys - 2, 0), xs], src[ys - 1, xs])
    for k in range(-reach, reach + 1):                                                  # k rows above the wall's top pixel (under it: k < 0)
        yy = np.clip(ys - k, 0, h - 1)
        if k <= 0:
            share = np.clip(s[yy, xs] * across + 0.5, 0.0, 1.0)                         # NaN where the wall has ended
            part = (yy == ys - k) & (share < 1.0)
            under = src[yy, xs]
        else:
            share = np.clip((s[ys, xs] - k) * across + 0.5, 0.0, 1.0)
            part = (yy == ys - k) & behind[yy, xs] & ((share > 0.0) | (k == 1))
            under = ground
        over = water if k <= 1 else src[yy, xs]
        out[yy[part], xs[part]] = share[part, None] * under[part] + (1.0 - share[part, None]) * over[part]
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def coastline(land: np.ndarray, z: np.ndarray, meta: dict, exaggeration: float, smooth_cells: float = 1.0, lift_m: float = 1.0,
              min_length_m: float = 300.0) -> list[np.ndarray]:
    """The coastline of a grid as world polylines (N, 3): the edge between the land and the sea proper
    (the largest body of sea cells: ponds and basins cut off from it count as land), smoothed over
    `smooth_cells` so the line does not step from cell to cell, without the lines shorter than
    `min_length_m` (rocks, the mouths of ditches), laid on the ground or the sea, whichever is higher, and
    `lift_m` above it (the smoothed edge runs a cell inland in places, under a cliff's foot)."""
    from contourpy import contour_generator

    bodies, n = ndimage.label(~land)
    if n == 0:
        return []
    main = bodies == 1 + int(np.argmax(ndimage.sum_labels(~land, bodies, np.arange(1, n + 1))))
    field = (~main).astype(np.float32)
    if smooth_cells > 0:
        field = ndimage.gaussian_filter(field, float(smooth_cells))
    cell, (rows, cols) = float(meta["cell_m"]), land.shape
    out = []
    for line in contour_generator(z=field).lines(0.5):     # x = column, y = row, at the cells' centres
        if np.hypot(*np.diff(line, axis=0).T).sum() * cell >= min_length_m:
            height = np.maximum(ndimage.map_coordinates(z.astype(np.float32), [line[:, 1], line[:, 0]], order=1, mode="nearest"), 0.0)
            out.append(np.column_stack([(line[:, 0] + 0.5 - cols / 2.0) * cell, (height + lift_m) * exaggeration,
                                        (line[:, 1] + 0.5 - rows / 2.0) * cell]))
    return out


def view_right(azimuth_deg: float) -> tuple[float, float]:
    """The viewer's right in world (x, z) for a camera on a compass bearing (180 -> east, 0 -> west)."""
    a = math.radians(azimuth_deg)
    return -math.cos(a), -math.sin(a)


def side_view_azimuth(path_dx: float, path_dz: float, seaward_bearing_deg: float, candidates=(0.0, 90.0, 180.0, 270.0)) -> dict:
    """The camera bearing (one of `candidates`) that lays the transect path out left to right.

    Score: how much of the path (start -> end, world dx east / dz south) runs along the viewer's right,
    plus a bonus when it runs land -> sea (left to right as in the schematic), minus a penalty for a
    camera on the land side of the coast (its front wall would cut the land, not the sea floor)."""
    length = math.hypot(path_dx, path_dz) or 1.0
    best = None
    for az in candidates:
        rx, rz = view_right(az)
        lr = (path_dx * rx + path_dz * rz) / length
        on_land_side = max(0.0, -math.cos(math.radians(seaward_bearing_deg - az)))
        score = abs(lr) + (0.5 if lr > 0 else 0.0) - 0.6 * on_land_side
        if best is None or score > best["score"]:
            best = {"azimuth_deg": float(az), "lr": float(lr), "score": float(score)}
    return best


def nice_length(max_m: float) -> float:
    """The largest of 1, 2, 5 x 10^k metres that is not over `max_m` (a scale bar)."""
    k = 10.0 ** math.floor(math.log10(max(max_m, 1.0)))
    return max(f * k for f in (1, 2, 5) if f * k <= max_m)
