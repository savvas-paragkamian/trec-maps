"""Europe overview maps of a per-sample table, apart from the transect workflow (config/europe.yml).

Three figures per metric: a flat LAEA map with one stacked bar per site (the sites of an area side by
side, the stack following the transect from inland soil to offshore water), a spike map in the manner
of the population-density spike maps (the land as a slab, one spike per site, forge3d), and a layer
spike map: the bar map in that 3D view, every layer of every site a spike in the layer's colour.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from . import compose, render
from .config import ROOT, hex_to_rgb, read_json

CONFIG_FILE = ROOT / "config" / "europe.yml"


def load_config(path: Path | str | None = None) -> dict:
    """europe.yml with every `paths.*` entry made absolute against the repo root."""
    with open(Path(path) if path else CONFIG_FILE) as f:
        cfg = yaml.safe_load(f)
    for key, value in cfg["paths"].items():
        p = Path(value)
        cfg["paths"][key] = p if p.is_absolute() else ROOT / p
    return cfg


def basemap_file(cfg: dict) -> tuple[str, Path]:
    """(url, local file) of the Natural Earth countries at the configured scale."""
    url = cfg["basemap"]["url"].format(scale=cfg["basemap"]["scale"])
    return url, cfg["paths"]["raw_dir"] / url.rsplit("/", 1)[1]


# ----------------------------------------------------------------------------- the table

def area_label(area: str, rename: dict) -> str:
    """An area's name as printed: `rename`, else underscores to spaces and the words capitalised (Baie de Veys)."""
    return rename.get(area) or " ".join(w if w == "de" else w[:1].upper() + w[1:] for w in area.replace("_", " ").split())


def read_samples(cfg: dict, log=print) -> pd.DataFrame:
    """One row per sample: site, area (the site name without its `_LSI_<n>`), number (n, 0 without one),
    lon, lat, layer (a key of `layers`), and the table's own columns as text."""
    T = cfg["table"]
    raw = pd.read_csv(cfg["paths"]["table"], sep="\t", dtype=str, keep_default_na=False)
    raw = raw[raw[T["site"]].str.strip() != ""]
    out = raw.copy()
    out["site"] = raw[T["site"]].str.strip()
    hit = out["site"].str.extract("(" + T["area_pattern"] + ")")
    out["number"] = pd.to_numeric(hit[1], errors="coerce").fillna(0).astype(int)
    out["area"] = [s[:-len(h)] if isinstance(h, str) else s for s, h in zip(out["site"], hit[0])]
    out["lon"], out["lat"] = raw[T["lon"]].astype(float), raw[T["lat"]].astype(float)
    position = pd.to_numeric(raw[T["position"]], errors="coerce")
    out["layer"] = ""
    for layer in cfg["layers"]:
        mine = (raw[T["biome"]] == layer["biome"]) & position.isin(layer["positions"])
        out.loc[mine, "layer"] = layer["key"]
        pooled = position[mine].groupby(out.loc[mine, "site"]).nunique()
        if (pooled > 1).any():
            log(f"{layer['label']} pools positions {layer['positions']} at {', '.join(pooled[pooled > 1].index)}")
    stray = out[out["layer"] == ""]
    if len(stray):
        log(f"WARNING {len(stray)} samples belong to no layer and are left out: "
            f"{stray.groupby([T['biome'], T['position']]).size().to_dict()}")
    moving = out.groupby("site")[["lon", "lat"]].nunique().max(axis=1)
    if (moving > 1).any():
        raise SystemExit(f"sites with more than one position in the table: {list(moving[moving > 1].index)}")
    return out[out["layer"] != ""]


def site_table(samples: pd.DataFrame, cfg: dict, metric: dict, log=print) -> pd.DataFrame:
    """One row per site: area, number, lon, lat, x, y (map CRS), the metric per layer (NaN = no sample with a
    value), `n_<layer>` samples behind it, `stack` (the layers added up: the bar) and `total` (the spike)."""
    from pyproj import Transformer

    keys = [layer["key"] for layer in cfg["layers"]]
    text = samples[metric["column"]].str.strip()
    value = pd.to_numeric(text.where(~text.isin(cfg["missing"])), errors="coerce")
    odd = text[value.isna() & ~text.isin(cfg["missing"])]
    if len(odd):
        raise SystemExit(f"{metric['column']}: values that are neither numbers nor in `missing`: {sorted(set(odd))[:10]}")
    if value.isna().any():
        log(f"{metric['column']}: {int(value.isna().sum())} of {len(value)} samples have no value")
    d = samples.assign(value=value)
    grouped = d.groupby(["site", "layer"])["value"]
    per_layer = (grouped.sum(min_count=1) if metric["agg"] == "sum" else grouped.mean()).unstack("layer").reindex(columns=keys)
    counts = grouped.count().unstack("layer").reindex(columns=keys).fillna(0).astype(int)
    sites = d.groupby("site")[["area", "number", "lon", "lat"]].first().join(per_layer)
    sites = sites.join(counts.add_prefix("n_"))
    sites["stack"] = per_layer.sum(axis=1)
    sites["total"] = per_layer.sum(axis=1) if metric["agg"] == "sum" else per_layer.mean(axis=1)
    empty = sites[per_layer.notna().sum(axis=1) == 0]
    if len(empty):
        log(f"WARNING no value at all for {list(empty.index)}: left out")
        sites = sites.drop(empty.index)
    to_map = Transformer.from_crs("EPSG:4326", cfg["map"]["crs"], always_xy=True)
    sites["x"], sites["y"] = to_map.transform(sites["lon"].values, sites["lat"].values)
    return sites.sort_values(["area", "number"]).reset_index()


# ----------------------------------------------------------------------------- the basemap

def read_land(cfg: dict) -> list:
    """The country polygons inside the map extent, in the map CRS (shapely Polygons)."""
    import shapely
    from pyproj import Transformer
    from shapely.geometry import box, shape

    _, path = basemap_file(cfg)
    if not path.exists():
        raise SystemExit(f"{path} is missing: run scripts/04_get_basemap.py (make basemap)")
    to_map = Transformer.from_crs("EPSG:4326", cfg["map"]["crs"], always_xy=True)
    clip, frame = box(*cfg["basemap"]["clip_lonlat"]), box(*cfg["map"]["extent"])

    def project(xy: np.ndarray) -> np.ndarray:
        return np.column_stack(to_map.transform(xy[:, 0], xy[:, 1]))

    polygons = []
    for feature in read_json(path)["features"]:
        if feature["properties"].get("ADMIN") in (cfg["basemap"].get("exclude") or []):
            continue
        geom = shapely.make_valid(shape(feature["geometry"])).intersection(clip)
        if geom.is_empty:
            continue
        # straight lon/lat edges are curves in the map CRS: add vertices before projecting
        geom = shapely.make_valid(shapely.transform(shapely.segmentize(geom, 0.2), project)).intersection(frame)
        polygons += [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]
    return polygons


# ----------------------------------------------------------------------------- the plain map: stacked bars

def nice_ticks(vmax: float, n: int = 4, cover: bool = False) -> list[float]:
    """Round tick values from 0 up to at most `vmax`, or with `cover` up to the first one at or above it."""
    from matplotlib.ticker import MaxNLocator
    ticks = [float(t) for t in MaxNLocator(nbins=n, steps=[1, 2, 2.5, 5, 10]).tick_values(0, vmax) if t >= 0]
    last = next((i for i, t in enumerate(ticks) if t >= vmax * 0.999), len(ticks) - 1)
    return ticks[:last + 1] if cover else [t for t in ticks if t <= vmax * 1.001]


def segment_hits(r: tuple, p: tuple, q: tuple) -> bool:
    """Does the segment p-q touch the rectangle r = (xmin, ymin, xmax, ymax)? (Liang-Barsky clipping)"""
    t0, t1 = 0.0, 1.0
    for d, lo, hi, o in ((q[0] - p[0], r[0], r[2], p[0]), (q[1] - p[1], r[1], r[3], p[1])):
        if d == 0:
            if o < lo or o > hi:
                return False
            continue
        a, b = sorted(((lo - o) / d, (hi - o) / d))
        t0, t1 = max(t0, a), min(t1, b)
        if t0 > t1:
            return False
    return True


def place_boxes(boxes: list[dict], frame: tuple, fixed: list[tuple], step: float, rings: int, log=print) -> list[dict]:
    """Move the boxes apart. A box = {"anchor": (x, y), "parts": [(left, right, down, up), ...] rectangles round
    the anchor (the bars, the texts), "pad": clear space, "dot": half-size of its anchor mark, "targets": the
    rectangles a leader may end on (the parts when absent)}. A box that would cover one placed before it, a `fixed` rectangle or another box's anchor moves out
    in rings to the nearest free spot inside `frame`. A box that leaves its anchor is tied to it by a leader
    line to its nearest part, which may not cross another box's bars or texts, as no box may sit on a leader.
    Several orders are tried and the one with the shortest moves is kept. Returns per box {"move": (dx, dy), "leader": (p, q) or None}."""
    def rect(b, dx, dy, pad, part=None):
        left, right, down, up = part or [max(p[k] for p in b["parts"]) for k in range(4)]
        x, y = b["anchor"]
        return (x + dx - left - pad, y + dy - down - pad, x + dx + right + pad, y + dy + up + pad)

    def nearest(r, p):
        return (min(max(p[0], r[0]), r[2]), min(max(p[1], r[1]), r[3]))

    def overlap(a, b):
        return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]

    def inside(r, p):
        return r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]

    offsets = [(0.0, 0.0)] + [(k * step * math.cos(a), k * step * math.sin(a)) for k in range(1, rings + 1)
                              for a in (2 * math.pi * j / 24 for j in range(24))]
    dots = [(b["anchor"][0] - b["dot"], b["anchor"][1] - b["dot"], b["anchor"][0] + b["dot"], b["anchor"][1] + b["dot"])
            for b in boxes]
    def area(b):
        r = rect(b, 0.0, 0.0, 0.0)
        return (r[2] - r[0]) * (r[3] - r[1])

    def attempt(order):
        placed, cores, leaders = list(fixed), list(fixed), []
        out, failed = [{"move": (0.0, 0.0), "leader": None} for _ in boxes], []
        for i in order:
            b = boxes[i]
            for dx, dy in offsets:
                r, parts = rect(b, dx, dy, b["pad"]), [rect(b, dx, dy, 0.0, part) for part in b["parts"]]
                if r[0] < frame[0] or r[1] < frame[1] or r[2] > frame[2] or r[3] > frame[3]:
                    continue
                if any(overlap(r, p) for p in placed) or any(overlap(r, d) for j, d in enumerate(dots) if j != i):
                    continue
                if any(segment_hits(r, *seg) for seg in leaders):
                    continue
                leader = None
                if not any(inside(part, b["anchor"]) for part in parts):   # the bars left the area's place: mark it, tie them to it
                    if overlap(r, dots[i]):                   # ... but not with the mark under the box's own labels
                        continue
                    ends = [rect(b, dx, dy, 0.0, part) for part in b.get("targets", b["parts"])]
                    leader = (b["anchor"], min((nearest(end, b["anchor"]) for end in ends), key=lambda q: math.dist(q, b["anchor"])))
                    if any(segment_hits(c, *leader) for c in cores):
                        continue
                out[i] = {"move": (dx, dy), "leader": leader}
                break
            else:
                failed.append(i)
            placed.append(rect(b, *out[i]["move"], b["pad"]))
            cores.append(rect(b, *out[i]["move"], 0.0))
            if out[i]["leader"]:
                leaders.append(out[i]["leader"])
        return out, failed

    # The order decides who keeps its place: several are tried (the largest first, then sweeps across the map)
    # and the one that moves the boxes least wins, long moves counting most. A box hemmed in by those placed
    # before it finds no spot: it goes first in another round.
    ids = range(len(boxes))
    best = None
    for key in (lambda i: -area(boxes[i]), lambda i: -boxes[i]["anchor"][1], lambda i: boxes[i]["anchor"][1],
                lambda i: boxes[i]["anchor"][0], lambda i: -boxes[i]["anchor"][0], lambda i: area(boxes[i])):
        order = sorted(ids, key=key)
        for _ in range(6):
            out, failed = attempt(order)
            if not failed:
                break
            order = failed + [i for i in order if i not in failed]
        cost = (len(failed), sum(math.hypot(*o["move"]) ** 2 for o in out))
        if best is None or cost < best[0]:
            best = (cost, out, failed)
    _, out, failed = best
    for i in failed:
        log(f"WARNING no free spot for {boxes[i].get('name', i)} within {rings * step / 1000:.0f} km: it stays and overlaps")
    return out


def plot_bars(sites: pd.DataFrame, land: list, cfg: dict, metric: dict, out_png: Path, out_pdf: Path | None, log=print,
              dpi: int | None = None) -> None:
    """The flat map: one stacked bar per site. The sites of an area stand side by side on one baseline, numbered,
    with the area's name under them; an area that would cover another is moved and tied to its place by a line.
    `dpi` replaces `bars.dpi` (the page stays the same size in inches: fewer pixels for a web page)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    from matplotlib.patches import Rectangle
    matplotlib.rcParams["pdf.fonttype"] = 42

    B, P, layers = cfg["bars"], cfg["page"], cfg["layers"]
    x0, y0, x1, y1 = (float(v) for v in cfg["map"]["extent"])
    margin, footer = 0.5, 0.5
    fw = float(B["width_in"])
    map_w = fw - 2 * margin
    map_h = map_w * (y1 - y0) / (x1 - x0)
    fh = float(B["header_in"]) + map_h + footer
    dpi = int(dpi or B["dpi"])
    fig = plt.figure(figsize=(fw, fh), dpi=dpi, facecolor=P["background"])
    page = fig.add_axes([0, 0, 1, 1])                       # the page in inches, y down from the top edge
    page.set_xlim(0, fw)
    page.set_ylim(fh, 0)
    page.axis("off")
    ax = fig.add_axes([margin / fw, footer / fh, map_w / fw, map_h / fh])
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_facecolor(P["sea"])
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_edgecolor(P["border"])
        spine.set_linewidth(0.6)
    ax.add_collection(PolyCollection([np.asarray(p.exterior.coords) for p in land], facecolors=P["land"],
                                     edgecolors=P["border"], linewidths=0.35, zorder=1))
    font = {"fontfamily": compose.SANS}
    m_per_pt = (x1 - x0) / (map_w * 72.0)
    renderer = fig.canvas.get_renderer()

    def size_m(text) -> tuple[float, float]:
        bb = text.get_window_extent(renderer)
        return bb.width * 72.0 / fig.dpi * m_per_pt, bb.height * 72.0 / fig.dpi * m_per_pt

    keys = [layer["key"] for layer in layers]
    vmax = float(sites["stack"].max())
    k = float(B["max_height_m"]) / vmax                     # metres of bar per unit of the metric
    w, gap, pad = float(B["bar_width_m"]), float(B["bar_gap_m"]), float(B["box_pad_m"])
    tick_gap = 1.5 * m_per_pt                               # baseline -> site numbers -> area name

    # each area: its bars, its texts (measured), the box they need round the baseline's centre
    areas = []
    for name, g in sites.groupby("area", sort=True):
        g = g.sort_values("number")
        label = ax.text(0, 0, area_label(name, cfg["table"].get("rename") or {}), fontsize=B["label_pt"], color=P["text"],
                        ha="center", va="top", fontweight="bold", zorder=6, **font)
        numbers = [ax.text(0, 0, str(n), fontsize=B["number_pt"], color=P["muted"], ha="center", va="top", zorder=6, **font)
                   if n else None for n in g["number"]]
        num_h = max([size_m(t)[1] for t in numbers if t is not None], default=0.0)
        lab_w, lab_h = size_m(label)
        width = len(g) * w + (len(g) - 1) * gap
        below = tick_gap + (num_h + tick_gap if num_h else 0.0) + lab_h
        up = max(float(g["stack"].max()) * k, float(B["min_area_height_m"]))
        areas.append({"name": name, "sites": g, "label": label, "numbers": numbers, "width": width, "num_h": num_h,
                      "below": below, "anchor": (float(g["x"].mean()), float(g["y"].mean())),
                      "parts": [(width / 2.0, width / 2.0, 0.0, up), (lab_w / 2.0, lab_w / 2.0, below, lab_h - below)],
                      "pad": pad, "dot": 3.5 * m_per_pt})

    # the bar scale: an axis like a bar's, in a corner of the sea, kept free of bars
    sx, sy = (float(v) for v in B["scale_at"])
    ticks = nice_ticks(vmax, cover=True)
    scale_title = ax.text(sx, sy + ticks[-1] * k + 6 * m_per_pt, metric["scale_title"], fontsize=B["label_pt"], color=P["text"],
                          ha="center", va="bottom", fontweight="bold", zorder=6, **font)
    ax.plot([sx, sx], [sy, sy + ticks[-1] * k], color=P["text"], lw=0.8, zorder=6, solid_capstyle="butt")
    tick_w = 0.0
    for t in ticks:
        ax.plot([sx - 3 * m_per_pt, sx], [sy + t * k] * 2, color=P["text"], lw=0.8, zorder=6)
        lab = ax.text(sx - 5 * m_per_pt, sy + t * k, f"{t:g}", fontsize=B["label_pt"] - 1, color=P["muted"], ha="right",
                      va="center", zorder=6, **font)
        tick_w = max(tick_w, size_m(lab)[0])
    tw, th = size_m(scale_title)
    reach = max(tick_w + 5 * m_per_pt, tw / 2) + pad
    fixed = [(sx - reach, sy - pad, sx + max(tw / 2, 0.0) + pad, sy + ticks[-1] * k + 6 * m_per_pt + th + pad)]

    edge = 15000.0
    spots = place_boxes(areas, (x0 + edge, y0 + edge, x1 - edge, y1 - edge), fixed, float(B["search_step_m"]),
                        int(B["search_rings"]), log)
    moved = 0
    for a, spot in zip(areas, spots):
        cx, cy = a["anchor"][0] + spot["move"][0], a["anchor"][1] + spot["move"][1]
        left = cx - a["width"] / 2.0
        if spot["leader"]:                                  # tie a moved area to its place
            moved += 1
            (ax_, ay_), (px, py) = spot["leader"]
            ax.plot([ax_, px], [ay_, py], color=P["muted"], lw=0.5, zorder=3, solid_capstyle="round")
            ax.plot([ax_], [ay_], marker="o", ms=3.2, mfc=P["text"], mec="white", mew=0.6, zorder=4)
        ax.plot([left - gap, left + a["width"] + gap], [cy, cy], color=P["text"], lw=0.6, zorder=5, solid_capstyle="butt")
        for i, (_, s) in enumerate(a["sites"].iterrows()):
            bx, by = left + i * (w + gap), cy
            for layer in layers:
                h = s[layer["key"]]
                if not np.isfinite(h) or h <= 0:
                    continue
                ax.add_patch(Rectangle((bx, by), w, h * k, facecolor=layer["color"], edgecolor="white",
                                       linewidth=float(B["segment_gap_pt"]), zorder=4))
                by += h * k
            if by > cy:
                ax.add_patch(Rectangle((bx, cy), w, by - cy, facecolor="none", edgecolor=P["text"],
                                       linewidth=float(B["outline_pt"]), zorder=5))
            if a["numbers"][i] is not None:
                a["numbers"][i].set_position((bx + w / 2.0, cy - tick_gap))
        a["label"].set_position((cx, cy - tick_gap - (a["num_h"] + tick_gap if a["num_h"] else 0.0)))
    log(f"{len(sites)} bars in {len(areas)} areas, the tallest {vmax:g}; {moved} areas moved off their position (leader lines)")

    # header: title, what a bar is, the layers in stack order
    n_layers = sites[keys].notna().sum(axis=1)
    page.text(margin, 0.42, metric["title"], fontsize=22, color=P["text"], fontweight="bold", va="top", **font)
    page.text(margin, 0.90, f"{len(sites)} sites in {len(areas)} sampling areas  ·  one stacked bar per site, the sites of an area "
              f"side by side and numbered  ·  {metric['bar_note']}", fontsize=10.5, color=P["muted"], va="top", **font)
    x, y = margin, 1.33
    for layer in layers:
        page.add_patch(Rectangle((x, y - 0.065), 0.30, 0.13, facecolor=layer["color"], edgecolor=P["text"],
                                 linewidth=float(B["outline_pt"])))
        t = page.text(x + 0.38, y, layer["label"], fontsize=10.5, color=P["text"], va="center", **font)
        x += 0.38 + t.get_window_extent(renderer).width / fig.dpi + 0.34
    page.text(margin, 1.56, cfg["layer_note"], fontsize=8.5, color=P["muted"], va="top", **font)
    page.text(margin, fh - 0.30, f"{cfg['basemap']['citation']}  ·  {P['credits']}  ·  ETRS89-LAEA Europe ({cfg['map']['crs']})"
              f"  ·  {int((n_layers < len(keys)).sum())} sites lack one or more layers",
              fontsize=8, color=P["muted"], va="center", **font)
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=dpi, facecolor=P["background"])
    if out_pdf:
        fig.savefig(out_pdf, facecolor=P["background"], metadata={"Title": metric["title"], "Creator": "trec-maps"})
    plt.close(fig)


# ----------------------------------------------------------------------------- the spike map

def site_cells(sites: pd.DataFrame, meta: dict) -> tuple[np.ndarray, np.ndarray]:
    """(row, col) of the grid cell each site falls in."""
    col = np.floor((sites["x"].values - meta["minx"]) / meta["cell_m"]).astype(int)
    row = np.floor((meta["maxy"] - sites["y"].values) / meta["cell_m"]).astype(int)
    return row, col


def land_grid(land: list, cfg: dict) -> dict:
    """The grid of the 3D maps over the map extent: its geometry (`meta`) and the land mask."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin

    x0, y0, x1, y1 = (float(v) for v in cfg["map"]["extent"])
    cell = float(cfg["spikes"]["cell_m"])
    W, H = int(round((x1 - x0) / cell)), int(round((y1 - y0) / cell))
    is_land = rasterize([(p, 1) for p in land], out_shape=(H, W), transform=from_origin(x0, y1, cell, cell),
                        fill=0, dtype="uint8").astype(bool)
    return {"land": is_land, "meta": {"cell_m": cell, "minx": x0, "maxy": y1, "width": W, "height": H}}


def spike_grid(sites: pd.DataFrame, land: list, cfg: dict) -> dict:
    """The heightfield and its colours: the floor at 0, the land a slab, a spike per site whose height is the
    site's total over the largest total. A spike's apex stands on the centre of the site's cell, so the cell
    holds the exact height. Heights in metres; `frac` is the value fraction a cell's spike reaches."""
    S = cfg["spikes"]
    base_grid = land_grid(land, cfg)
    is_land, meta = base_grid["land"], base_grid["meta"]
    cell, W, H = meta["cell_m"], meta["width"], meta["height"]
    frac = np.zeros((H, W), np.float32)
    vmax = float(sites["total"].max())
    reach = int(math.ceil(float(S["radius_m"]) / cell))
    for row, col, total in zip(*site_cells(sites, meta), sites["total"].values):
        if not (total > 0 and 0 <= row < H and 0 <= col < W):
            continue
        r0, r1, c0, c1 = max(row - reach, 0), min(row + reach + 1, H), max(col - reach, 0), min(col + reach + 1, W)
        rr, cc = np.mgrid[r0:r1, c0:c1]
        shape = np.clip(1.0 - np.hypot(rr - row, cc - col) * cell / float(S["radius_m"]), 0.0, 1.0) ** float(S["power"])
        frac[r0:r1, c0:c1] = np.maximum(frac[r0:r1, c0:c1], (total / vmax) * shape)
    slab, spike = float(S["land_height_m"]), frac * float(S["max_height_m"])
    base = np.where(is_land, slab, 0.0).astype(np.float32)
    # a spike that stands partly in the sea keeps the slab under it, down to its fringe: no cliff up its flank
    z = base + spike + (slab - base) * np.clip(spike / (2.0 * slab), 0.0, 1.0)
    ground = np.where(is_land[..., None], hex_to_rgb(S["land_color"]), hex_to_rgb(S["floor_color"]))
    blend = np.clip(frac / 0.02, 0.0, 1.0)[..., None]         # the fringe fades into the ground it stands on
    rgb = ground * (1.0 - blend) + render.ramp_rgb(frac, S["ramp"]) * blend
    albedo = np.ones((H, W, 4), np.float32)
    albedo[..., :3] = render.srgb_to_linear(rgb)
    return {"z": z.astype(np.float32), "albedo": albedo, "land": is_land, "vmax": vmax, "meta": meta}


WORLD = 0.001   # the tracer works in kilometres: a plate of some thousand units, like the transect blocks in metres


def render_spikes(grid: dict, cfg: dict, quality: str, cache: Path, recompose: bool = False, log=print,
                  camera: dict | None = None) -> dict:
    """Path-trace the grid (or reuse the cache): rgba, depth, the floor mask and the camera (`camera`, when
    given, instead of one fitted to the grid). A cache of another grid is not reused."""
    import hashlib

    S = cfg["spikes"]
    cam_file = cache.with_suffix(".json")
    stamp = hashlib.md5(grid["z"].tobytes() + grid["albedo"].tobytes()).hexdigest()
    if recompose and cache.exists() and cam_file.exists():
        saved = json.loads(cam_file.read_text())
        if saved.get("grid") == stamp:
            data = np.load(cache)
            log(f"reusing {cache.name}")
            return {"rgba": data["rgba"], "depth": data["depth"], "floor": data["floor"], "camera": saved["camera"]}
        log(f"{cache.name} holds another grid (the data or the layout changed): rendering again")
    q = S["quality"][quality]
    size, frames = (int(q["size"][0]), int(q["size"][1])), int(q["frames"])
    # one ring of floor round the plate: land cut by the frame ends in a wall, not in a floating sheet
    z = np.pad(grid["z"] * WORLD, 1, mode="constant", constant_values=0.0).astype(np.float32)
    floor_lin = render.srgb_to_linear(hex_to_rgb(S["floor_color"]))
    albedo = np.pad(grid["albedo"], ((1, 1), (1, 1), (0, 0)), mode="constant", constant_values=1.0)
    albedo[[0, -1], :, :3] = floor_lin
    albedo[:, [0, -1], :3] = floor_lin
    log(f"{size[0]}x{size[1]} px, {frames} frames, {z.shape[1]}x{z.shape[0]} cells of {grid['meta']['cell_m']:g} m")
    res = render.render_plate(z, albedo, cell_m=grid["meta"]["cell_m"] * WORLD, size_px=size, frames=frames,
                              camera_cfg=S["camera"], sun_cfg=S["sun"], exaggeration=1.0,
                              env_intensity=float(S["env_intensity"]), tile=int(S["tile_px"]), albedo_sampling="bilinear",
                              turbidity=float(S["turbidity"]), seed=int(S["seed"]), earth_model="flat",
                              refraction_model="none", camera=camera, log=log)
    # how much of a pixel is floor: 1 on the floor's own colour (the albedo AOV comes back within 0.001 of it),
    # fading out over the coast and the spikes' fringes
    off = np.abs(res["albedo"] - floor_lin[None, None, :]).max(axis=-1)
    floor = np.clip((0.03 - off) / (0.03 - 0.004), 0.0, 1.0)
    floor = np.where(np.isfinite(res["depth"]), floor, 0.0).astype(np.float16)
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache, rgba=res["rgba"], depth=res["depth"], floor=floor)
    cam_file.write_text(json.dumps({"camera": res["camera"], "grid": stamp}, indent=2))
    log(f"rendered in {res['seconds']:.0f} s")
    return {"rgba": res["rgba"], "depth": res["depth"], "floor": floor, "camera": res["camera"]}


def key_floor(rgba: np.ndarray, depth: np.ndarray, floor: np.ndarray, background: str) -> np.ndarray:
    """The page colour where the ray missed, and on the floor too (`floor`: the floor's share of each pixel),
    darkened by the shadows that fall on it: the land then stands on the page itself. Returns RGB uint8."""
    bg = hex_to_rgb(background) * 255.0
    out = rgba[..., :3].astype(np.float32)
    w = floor.astype(np.float32)
    if (w > 0.99).any():
        grey = out.mean(axis=-1)
        lit = max(float(np.percentile(grey[w > 0.99], 10)), 1.0)   # the floor in full light, less the render's noise
        keyed = bg[None, None, :] * np.clip(grey / lit, 0.0, 1.0)[..., None]
        out = out * (1.0 - w[..., None]) + keyed * w[..., None]
    # the plate's edge pixels are part floor, part the engine's grey backdrop: one pixel more goes to the page
    from scipy import ndimage
    out[ndimage.binary_dilation(~np.isfinite(depth), iterations=1)] = bg
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def plot_spikes(sites: pd.DataFrame, grid: dict, shot: dict, cfg: dict, metric: dict, out_png: Path,
                out_pdf: Path | None, log=print) -> None:
    """The page of the spike map: centred title, area names over the tallest spikes, the colour scale, credits."""
    import matplotlib.patheffects as pe

    S, P = cfg["spikes"], cfg["page"]
    rgb = key_floor(shot["rgba"], shot["depth"], shot["floor"], S["background"])
    page = compose.Page(rgb, dpi=300)
    W, H = page.w, page.h
    halo = [pe.withStroke(linewidth=page.pt(7), foreground=S["background"], alpha=0.85)]
    page.text(W / 2, page.px(120), metric["spike_note"][:1].upper() + metric["spike_note"][1:] + f"  ·  {len(sites)} TREC sites",
              size=44, color=P["text"], ha="center", va="top")
    page.text(W / 2, page.px(185), metric["spike_title"], size=104, color=P["text"], ha="center", va="top", weight="bold")

    # names: the tallest spike of each of the leading areas, the name over its tip
    meta, vmax = grid["meta"], grid["vmax"]
    top = sites.loc[sites.groupby("area")["total"].idxmax()].sort_values("total", ascending=False)
    top = top[top["total"] > 0].head(int(S["labels"]))
    row, col = site_cells(top, meta)                        # the apex: the centre of the site's cell, at the grid's height
    world = render.grid_to_world(meta["minx"] + (col + 0.5) * meta["cell_m"], meta["maxy"] - (row + 0.5) * meta["cell_m"],
                                 grid["z"][row, col], meta, 1.0)
    tip = render.world_to_pixel(world * WORLD, shot["camera"], W, H)
    renderer, taken, skipped = page.fig.canvas.get_renderer(), [], []
    for (px, py), (_, s) in zip(zip(tip["px"], tip["py"]), top.iterrows()):
        name = area_label(s["area"], cfg["table"].get("rename") or {})
        t = page.text(px, py, name, size=S["label_pt"], color=P["text"], ha="center", va="bottom", weight="bold",
                      path_effects=halo)
        for lift in S["label_lifts"]:                       # just over the tip, else higher on a hairline
            t.set_position((px, py - page.px(lift)))
            box = t.get_window_extent(renderer)
            if box.x0 >= 0 and box.x1 <= W and not any(box.overlaps(b) for b in taken):
                taken.append(box)
                if lift > S["label_lifts"][0]:
                    page.segment(px, py - page.px(6), px, py - page.px(lift - 6), color=P["text"], width=1.6, zorder=9)
                break
        else:
            t.remove()
            skipped.append(name)
    log(f"names on {len(taken)} areas" + (f"; no room for {', '.join(skipped)}" if skipped else ""))

    # the colour scale: the ramp over the values, centred under the map
    bar_w, bar_h = page.px(900), page.px(34)
    x, y = (W - bar_w) / 2, H - page.px(330)
    page.text(W / 2, y - page.px(26), f"{metric['spike_legend']}  ·  spike height and colour", size=34, color=P["text"],
              ha="center", va="bottom", weight="bold")
    page.gradient_bar(x, y, bar_w, bar_h, render.ramp_rgb(np.linspace(0, 1, 256), S["ramp"])[None, :, :], edge=P["muted"])
    ticks = nice_ticks(vmax, 5)
    for t in ticks + ([vmax] if vmax - ticks[-1] > 0.12 * vmax else []):
        page.segment(x + t / vmax * bar_w, y + bar_h, x + t / vmax * bar_w, y + bar_h + page.px(10), color=P["muted"], width=1.5)
        page.text(x + t / vmax * bar_w, y + bar_h + page.px(16), f"{t:.3g}", size=28, color=P["text"], ha="center", va="top")
    for i, line in enumerate([f"{cfg['basemap']['citation']}  ·  ETRS89-LAEA Europe ({cfg['map']['crs']})  ·  rendered with forge3d",
                              P["credits"]]):
        page.text(W / 2, H - page.px(150) + i * page.px(42), line, size=26, color=P["muted"], ha="center", va="top")
    page.save(out_png, out_pdf, title=metric["spike_title"])


# ----------------------------------------------------------------------------- the layer spike map

def text_px(strings: list[str], size_pt: float, weight: str = "normal", dpi: int = 300) -> list[tuple[float, float]]:
    """(width, height) in pixels of each string at `size_pt` on a page of `dpi`."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(2, 2), dpi=dpi)
    renderer = fig.canvas.get_renderer()
    sizes = []
    for text in strings:
        box = fig.text(0, 0, text, fontsize=size_pt, fontfamily=compose.SANS, fontweight=weight).get_window_extent(renderer)
        sizes.append((box.width, box.height))
    plt.close(fig)
    return sizes


def spike_solids(centres: np.ndarray, heights: np.ndarray, radius: float, power: float, rings: int, segments: int) -> np.ndarray:
    """Spikes of revolution on world points `centres` (n, 3): surface height h (1 - r/R)^power over the base.
    Returns vertices (n, rings + 1, segments, 3): ring 0 the base circle, the last ring the apex."""
    rf = 1.0 - np.arange(rings + 1) / rings                  # ring radius / R
    ang = 2.0 * np.pi * np.arange(segments) / segments
    v = np.empty((len(centres), rings + 1, segments, 3), np.float64)
    v[..., 0] = centres[:, None, None, 0] + radius * rf[None, :, None] * np.cos(ang)[None, None, :]
    v[..., 2] = centres[:, None, None, 2] + radius * rf[None, :, None] * np.sin(ang)[None, None, :]
    v[..., 1] = centres[:, None, None, 1] + heights[:, None, None] * ((1.0 - rf) ** power)[None, :, None]
    return v


def layer_scene(sites: pd.DataFrame, land: list, cfg: dict, metric: dict, quality: str, log=print) -> dict:
    """Everything of the layer spike map but the pixels: the camera, where each area's row of spikes stands (as on
    the bar map: the sites of an area side by side, here six spikes per site, moved off its neighbours), the grid
    with a tray under each row, and the spikes (ground position, height, layer)."""
    S, L, layers = cfg["spikes"], cfg["layer_spikes"], cfg["layers"]
    keys = [layer["key"] for layer in layers]
    q = S["quality"][quality]
    size = (int(q["size"][0]), int(q["size"][1]))
    grid = land_grid(land, cfg)
    meta, slab = grid["meta"], float(S["land_height_m"])
    x0, y1 = meta["minx"], meta["maxy"]
    x1, y0 = x0 + meta["width"] * meta["cell_m"], y1 - meta["height"] * meta["cell_m"]
    vmax = float(np.nanmax(sites[keys].to_numpy(float)))
    k = float(L["max_height_m"]) / vmax                      # metres of spike per unit of the metric
    camera = render.make_camera((meta["height"] + 2, meta["width"] + 2), meta["cell_m"] * WORLD, size, S["camera"], 1.0,
                                y_range=(slab + float(L["max_height_m"])) * WORLD, y_low=0.0)

    def to_px(x, y, z):
        return render.world_to_pixel(render.grid_to_world(x, y, z, meta, 1.0) * WORLD, camera, *size)

    # the page's scale on the ground at the far (north) edge, where a text takes most ground: pixels per metre
    # east, north (up the page) and up (also up the page): a spike h tall hides h * up / north of ground behind it
    xc = (x0 + x1) / 2.0
    p = to_px(np.array([xc, xc + 1e5, xc, xc]), np.array([y1 - 2e5, y1 - 2e5, y1 - 1e5, y1 - 2e5]), np.array([slab, slab, slab, slab + 1e5]))
    east, north, up = abs(p["px"][1] - p["px"][0]) / 1e5, abs(p["py"][2] - p["py"][0]) / 1e5, abs(p["py"][3] - p["py"][0]) / 1e5
    scale = size[0] / 3840.0
    pt = lambda ref: ref * scale * 72.0 / 300.0              # reference pixels at 3840 wide -> points at 300 dpi
    step, gap, margin, air = float(L["spacing_m"]), float(L["site_gap_m"]), float(L["tray_margin_m"]), float(L["air_px"]) * scale / north
    rename = cfg["table"].get("rename") or {}

    areas = []
    for name, g in sites.groupby("area", sort=True):
        g = g.sort_values("number")
        width = len(g) * len(keys) * step + (len(g) - 1) * gap
        values = g[keys].to_numpy(float)
        tallest = float(np.nanmax(values)) * k if np.isfinite(values).any() else 0.0
        (lab_w, lab_h), = text_px([area_label(name, rename)], pt(L["label_pt"]), "bold")
        num_h = max((h for _, h in text_px([str(n) for n in g["number"] if n], pt(L["number_pt"]))), default=0.0)
        label_top = margin + air + ((num_h / north + air) if num_h else 0.0)      # ground metres south of the row's axis
        below = label_top + lab_h / north
        areas.append({"name": name, "sites": g, "width": width, "label_top": label_top,
                      "anchor": (float(g["x"].mean()), float(g["y"].mean())),
                      "parts": [(width / 2.0 + margin, width / 2.0 + margin, margin,
                                 max(tallest * up / north, float(L["min_reach_m"])) + margin),
                                (lab_w / east / 2.0, lab_w / east / 2.0, below, -label_top)],
                      "targets": [(width / 2.0 + margin, width / 2.0 + margin, margin, margin),
                                  (lab_w / east / 2.0, lab_w / east / 2.0, below, -label_top)],
                      "pad": float(L["box_pad_m"]), "dot": 5.0 * scale / east})

    sx, sy = (float(v) for v in L["scale_at"])               # the height scale: an axis in the open sea, kept free
    ticks = nice_ticks(vmax, cover=True)
    reach = 150.0 * scale / east
    fixed = [(sx - reach, sy - 40.0 * scale / north, sx + reach, sy + ticks[-1] * k * up / north + 90.0 * scale / north)]
    edge = 15000.0
    spots = place_boxes(areas, (x0 + edge, y0 + edge, x1 - edge, y1 - edge), fixed, float(L["search_step_m"]),
                        int(L["search_rings"]), log)

    z = np.where(grid["land"], slab, 0.0).astype(np.float32)
    rgb = np.where(grid["land"][..., None], hex_to_rgb(S["land_color"]), hex_to_rgb(S["floor_color"])).astype(np.float32)
    spikes = []
    for a, spot in zip(areas, spots):
        cx, cy = a["anchor"][0] + spot["move"][0], a["anchor"][1] + spot["move"][1]
        left = cx - a["width"] / 2.0
        a.update(cx=cx, cy=cy, left=left, leader=spot["leader"])
        # the tray: the row stands at the slab's height everywhere, on land and at sea
        c0, c1 = int((left - margin - x0) / meta["cell_m"]), int(math.ceil((left + a["width"] + margin - x0) / meta["cell_m"]))
        r0, r1 = int((y1 - cy - margin) / meta["cell_m"]), int(math.ceil((y1 - cy + margin) / meta["cell_m"]))
        z[max(r0, 0):r1, max(c0, 0):c1] = slab
        rgb[max(r0, 0):r1, max(c0, 0):c1] = hex_to_rgb(L["tray_color"])
        for i, (_, site) in enumerate(a["sites"].iterrows()):
            for j, key in enumerate(keys):
                if np.isfinite(site[key]) and site[key] > 0:
                    spikes.append((left + i * (len(keys) * step + gap) + (j + 0.5) * step, cy, site[key] * k, j))
    albedo = np.ones(z.shape + (4,), np.float32)
    albedo[..., :3] = render.srgb_to_linear(rgb)
    grid.update(z=z, albedo=albedo, vmax=vmax)
    moved = sum(1 for a in areas if a["leader"])
    log(f"{len(spikes)} spikes of {len(sites)} sites in {len(areas)} areas, the tallest {vmax:g}; {moved} areas moved off their position")
    return {"grid": grid, "camera": camera, "size": size, "areas": areas, "spikes": np.array(spikes, float).reshape(-1, 4),
            "k": k, "ticks": ticks, "to_px": to_px, "air": air}


def plot_layer_spikes(sites: pd.DataFrame, scene: dict, shot: dict, cfg: dict, metric: dict, out_png: Path,
                      out_pdf: Path | None, log=print) -> None:
    """The page of the layer spike map. The tracer gives the land and the trays; the spikes are drawn here as
    shaded facets, far spikes first, with their shadows as flat shapes on the trays' plane, so they stay sharp at
    any print size (forge3d 1.52.0 traces a mesh but does not light it, and a thin spike is under one grid
    cell). Then site numbers, area names, leaders, the height scale, the layer key."""
    import matplotlib.patheffects as pe
    from matplotlib.collections import PolyCollection
    from matplotlib.patches import Rectangle

    S, L, P, layers = cfg["spikes"], cfg["layer_spikes"], cfg["page"], cfg["layers"]
    keys = [layer["key"] for layer in layers]
    slab, camera, meta, to_px = float(S["land_height_m"]), shot["camera"], scene["grid"]["meta"], scene["to_px"]
    page = compose.Page(key_floor(shot["rgba"], shot["depth"], shot["floor"], S["background"]), dpi=300)
    W, H = page.w, page.h
    halo = [pe.withStroke(linewidth=page.pt(6), foreground=S["background"], alpha=0.85)]

    sp, R, power = scene["spikes"], float(L["radius_m"]), float(L["power"])
    rings, seg = int(L["rings"]), int(L["segments"])
    centres = render.grid_to_world(sp[:, 0], sp[:, 1], np.full(len(sp), slab), meta, 1.0)
    sun = render.sun_vector(S["sun"]).astype(float)

    # the shadows: each ring of a spike thrown along the sun onto the trays' plane, the outline through the
    # rings' flanks, all of them merged into one flat shape
    import shapely
    from shapely.geometry import Polygon
    frac = np.arange(rings + 1) / rings
    throw = -sun[[0, 2]] / sun[1]                             # ground shift per unit of height, world (x, z)
    side = np.array([-throw[1], throw[0]]) / np.hypot(*throw)
    at = centres[:, None, [0, 2]] + (sp[:, 2, None] * frac[None, :] ** power)[..., None] * throw[None, None, :]
    half = (R * (1.0 - frac))[None, :, None] * side[None, None, :]
    outline = np.concatenate([at + half, (at - half)[:, ::-1]], axis=1)          # (n, 2 rings + 2, world x z)
    flat = np.column_stack([outline[..., 0].ravel(), np.full(outline[..., 0].size, slab), outline[..., 1].ravel()])
    pp = render.world_to_pixel(flat * WORLD, camera, W, H)
    shapes = [Polygon(xy) for xy in np.column_stack([pp["px"], pp["py"]]).reshape(len(sp), -1, 2)]
    merged = shapely.unary_union([shapely.make_valid(g) for g in shapes])
    page.ax.add_collection(PolyCollection([np.asarray(g.exterior.coords) for g in getattr(merged, "geoms", [merged])
                                           if g.geom_type == "Polygon"], facecolors=L["shadow_color"], edgecolors="none",
                                          alpha=float(L["shadow_alpha"]), zorder=3))

    # the spikes: facets of each solid, lit by the render's sun, the back faces dropped, painted far to near
    v = spike_solids(centres, sp[:, 2], R, power, rings, seg) * WORLD
    quads = np.stack([v[:, :-1], np.roll(v[:, :-1], -1, axis=2), np.roll(v[:, 1:], -1, axis=2), v[:, 1:]], axis=3)   # (n, rings, seg, 4, 3)
    mid = (np.arange(rings) + 0.5) / rings                    # 1 - r/R at a facet's middle
    slope = sp[:, 2][:, None] * power / R * mid[None, :] ** (power - 1.0)     # -dy/dr there
    theta = 2.0 * np.pi * (np.arange(seg) + 0.5) / seg
    normal = np.stack([slope[:, :, None] * np.cos(theta)[None, None, :], np.ones((len(sp), rings, seg)),
                       slope[:, :, None] * np.sin(theta)[None, None, :]], axis=-1)
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    centre = quads.mean(axis=3)
    facing = np.sum(normal * (np.asarray(camera["origin"], float)[None, None, None, :] - centre), axis=-1) > 0
    light = np.clip(np.sum(normal * sun[None, None, None, :], axis=-1), 0.0, 1.0)
    shade = float(L["ambient"]) + float(L["diffuse"]) * light
    colours = np.array([hex_to_rgb(layer["color"]) for layer in layers])[sp[:, 3].astype(int)]
    face = np.clip(colours[:, None, None, :] * shade[..., None], 0.0, 1.0)[facing]
    proj = render.world_to_pixel(quads[facing].reshape(-1, 3), camera, W, H)
    polys = np.column_stack([proj["px"], proj["py"]]).reshape(-1, 4, 2)
    # spike by spike, the far ones first, and within a spike its far facets first: neighbours overlap at the base,
    # and facets sorted across spikes interleave there into tiers
    away = np.linalg.norm(centres * WORLD - np.asarray(camera["origin"], float)[None, :], axis=1)
    rank = np.broadcast_to(np.argsort(np.argsort(-away))[:, None, None], facing.shape)[facing]
    order = np.lexsort((-proj["dist"].reshape(-1, 4).mean(axis=1), rank))
    page.ax.add_collection(PolyCollection(polys[order], facecolors=face[order], edgecolors=face[order],
                                          linewidths=page.pt(L["seam_px"]), zorder=4))

    # under each row: the site numbers and the area's name; a moved area is tied to its place
    cell_m = meta["cell_m"]
    for a in scene["areas"]:
        g, n = a["sites"], len(keys) * float(L["spacing_m"])
        xs = a["left"] + np.arange(len(g)) * (n + float(L["site_gap_m"])) + n / 2.0
        south = a["cy"] - float(L["tray_margin_m"])
        p = to_px(np.append(xs, a["cx"]), np.full(len(g) + 1, south), np.full(len(g) + 1, slab))
        numbers = [num for num in g["number"] if num]
        if numbers:
            for px, py, num in zip(p["px"], p["py"], g["number"]):
                page.text(px, py + page.px(L["air_px"]), str(num), size=L["number_pt"], color=P["muted"], ha="center", va="top",
                          path_effects=halo)
        q = to_px(np.array([a["cx"]]), np.array([a["cy"] - a["label_top"]]), np.array([slab]))
        page.text(q["px"][0], q["py"][0], area_label(a["name"], cfg["table"].get("rename") or {}), size=L["label_pt"],
                  color=P["text"], ha="center", va="top", weight="bold", path_effects=halo)
        if a["leader"]:
            (hx, hy), (tx, ty) = a["leader"]
            row, col = int((meta["maxy"] - hy) / cell_m), int((hx - meta["minx"]) / cell_m)
            home = to_px(np.array([hx]), np.array([hy]), np.array([float(scene["grid"]["z"][row, col])]))
            tip = to_px(np.array([tx]), np.array([ty]), np.array([slab]))
            page.segment(home["px"][0], home["py"][0], tip["px"][0], tip["py"][0], color=P["text"], width=1.6, zorder=6)
            page.marker(home["px"][0], home["py"][0], size=9, face=P["text"], edge="white", edge_width=1.5)

    # the height scale: an axis standing on the sea
    sx, sy = (float(c) for c in L["scale_at"])
    ticks = scene["ticks"]
    p = to_px(np.full(len(ticks), sx), np.full(len(ticks), sy), np.array(ticks) * scene["k"])
    page.segment(p["px"][0], p["py"][0], p["px"][-1], p["py"][-1], color=P["text"], width=2.4, zorder=6)
    for px, py, t in zip(p["px"], p["py"], ticks):
        page.segment(px - page.px(14), py, px, py, color=P["text"], width=2.4, zorder=6)
        page.text(px - page.px(22), py, f"{t:g}", size=L["number_pt"] + 4, color=P["muted"], ha="right", va="center")
    page.text(p["px"][-1], p["py"][-1] - page.px(18), metric["scale_title"], size=L["label_pt"], color=P["text"], ha="center",
              va="bottom", weight="bold")

    # title, the layer key, credits
    page.text(W / 2, page.px(120), f"{len(sites)} sites in {len(scene['areas'])} sampling areas  ·  one spike per layer and site, the "
              f"sites of an area side by side and numbered  ·  {metric['layer_value']}", size=40, color=P["text"], ha="center", va="top")
    page.text(W / 2, page.px(182), metric["title"], size=100, color=P["text"], ha="center", va="top", weight="bold")
    widths = [w for w, _ in text_px([layer["label"] for layer in layers], page.pt(36))]
    sw, pad, sep = page.px(66), page.px(18), page.px(64)
    x = (W - (sum(widths) + len(layers) * (sw + pad) + (len(layers) - 1) * sep)) / 2.0
    y = H - page.px(300)
    for layer, w in zip(layers, widths):
        page.ax.add_patch(Rectangle((x, y - page.px(15)), sw, page.px(30), facecolor=layer["color"], edgecolor="none", zorder=9))
        page.text(x + sw + pad, y, layer["label"], size=36, color=P["text"], va="center")
        x += sw + pad + w + sep
    page.text(W / 2, y + page.px(52), "In each site, left to right: " + cfg["layer_order_note"], size=28, color=P["muted"], ha="center", va="top")
    for i, line in enumerate([f"{cfg['basemap']['citation']}  ·  ETRS89-LAEA Europe ({cfg['map']['crs']})  ·  land rendered with forge3d",
                              P["credits"]]):
        page.text(W / 2, H - page.px(150) + i * page.px(42), line, size=26, color=P["muted"], ha="center", va="top")
    page.save(out_png, out_pdf, title=metric["title"])
