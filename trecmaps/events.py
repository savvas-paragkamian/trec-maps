"""The events of the TREC exports as places of the maps: the event level and the composites (since 2026-12-28).

An event is one row of the event export that has a site ID. A map of the event level shows the events of one type
at one site, all of them, in the block of that site (the nine soil events of a land site on one map, the nets of a
station on another); a composite shows every event of a block's sites together: a land site's own and those of the
Tara station its cut runs to. An event stands at its own start position, not at its site's.

The block of a site (`homes`): an LSI site has its transect's; a Tara station the block of the transect whose cut
runs to it (the nearest land site's where several do); every other site (the other stations, SMS, AML, Paleocore)
a block of its own, cut through the middle of its events from the land towards the sea (`site_transects`,
`site_frame`). Nothing here draws: scripts/30_render_3d.py --events and scripts/60_web_3d.py do.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy import ndimage

from . import config as C
from . import sites, terrain

_MEMO: dict = {}
COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def slug(text) -> str:
    """A name as part of a file's name: letters, digits, dots and hyphens stay, anything else is an underscore."""
    return re.sub(r"[^A-Za-z0-9.-]+", "_", str(text)).strip("_")


def table(params: dict) -> pd.DataFrame:
    """Every event with a site ID, one row each: event_id, site_id, alias, site_type, country, kind (the event type),
    sdl, lon, lat (its start; the site's where it has none), n (its samples), date, time, depths (the cable paid out,
    where the event has one, in metres) and what (what its own name says after the SDL: the gear of a net)."""
    if "table" in _MEMO:
        return _MEMO["table"]
    ev, S = sites.read_all_events(params), sites.load_sites(params)
    of = lambda column: ev["Site ID"].map(S[column])
    num = lambda column: pd.to_numeric(ev[column], errors="coerce")
    attrs = ev["Specific attributes"].map(sites.parse_attributes)

    def depths(a: dict) -> list:
        d = sites.to_float(a.get("cable_out"))
        return [round(d, 1)] if not math.isnan(d) and d >= 0 else []

    t = pd.DataFrame({
        "event_id": ev["Event ID"].astype(str), "site_id": ev["Site ID"], "alias": of("alias"), "site_type": of("site_type"),
        "country": of("country"), "kind": ev["kind"],
        "sdl": ev["SDL"].where(ev["SDL"].notna(), ev["Site ID"] + "-00-00").astype(str).str.strip(),
        "lon": num("Longitude start (DD)").fillna(of("lon")), "lat": num("Latitude start (DD)").fillna(of("lat")),
        "n": ev["n"], "date": ev["Date start"].fillna(""), "time": ev["Time start (UTC)"].fillna(""),
        "depths": attrs.map(depths),
    })
    t["what"] = [re.sub(r"^.*?_TREC_[0-9-]+_", "", e).replace("offshore_", "").replace("_", " ") for e in t.event_id]
    t = t[np.isfinite(t.lon) & np.isfinite(t.lat)].sort_values(["site_id", "kind", "sdl", "date", "time"]).reset_index(drop=True)
    _MEMO["table"] = t
    return t


def style(params: dict, kind: str) -> dict:
    """How an event type is drawn: label, color and mark (`v`: a triangle at its place, `pin`: a ring at the sea
    surface with a line to the floor and a dot at each depth). `events.types`; a type that is not there takes its
    family's (the part before the hyphen), else `default`."""
    types = params["events"]["types"]
    base = types.get(kind) or types.get(kind.split("-")[0] + "-*") or types["default"]
    name = kind.replace("-", " ")
    return {"label": name[0].upper() + name[1:], **types["default"], **base, "kind": kind}


def order(params: dict, kinds) -> list:
    """Event types in the order of `events.types` (the order they are drawn and listed in), the rest after them."""
    known = list(params["events"]["types"])
    return sorted(set(kinds), key=lambda k: (known.index(k) if k in known else len(known), k))


# ----------------------------------------------------------------------------- the block of a site

def homes(params: dict) -> tuple[dict, dict]:
    """(site ID -> the name of the transect whose block is the site's, the site transects by name).
    A site transect is the block of a site that no land-sea transect holds: {name, title, subtitle, site, land_site
    (the same ID: the name of its figures starts with it), marine_sites: []}. Its name is the site's alias in lower
    case (TE_003 -> te_003), with the site ID after it where two sites share an alias."""
    if "homes" in _MEMO:
        return _MEMO["homes"]
    T, S = C.all_transects(params), sites.load_sites(params)
    by_alias = {alias: sid for sid, alias in S.alias.items()}
    home: dict = {}
    for name, t in T.items():                                # an LSI site: its own transect (of two entries the first: Athens 3, not its zoom)
        home.setdefault(t["land_site"], name)
    nearest: dict = {}
    for name, t in T.items():                                # a station: the transect whose cut runs to it
        through = ((t.get("render") or {}).get("section") or {}).get("through")
        mine = [by_alias[a] for a in through if a in by_alias] if isinstance(through, list) else list(t.get("marine_sites") or [])[:1]
        for sid in mine:
            if sid in (params["events"].get("own_block") or []):   # its events lie outside that block: a block of its own
                continue
            d = sites.GEOD.inv(S.lon[t["land_site"]], S.lat[t["land_site"]], S.lon[sid], S.lat[sid])[2]
            if sid not in nearest or d < nearest[sid][0]:
                nearest[sid] = (d, name)
    for sid, (_, name) in nearest.items():
        home.setdefault(sid, name)
    extra, taken = {}, set(T)
    shared = set(S.alias[S.alias.duplicated(keep=False)])
    for sid in sorted(S.index):
        if sid in home or not (np.isfinite(S.lat[sid]) and np.isfinite(S.lon[sid])):
            continue
        alias = str(S.alias[sid])
        name = re.sub(r"[^a-z0-9]+", "_", alias.lower()).strip("_")
        if alias in shared or name in taken:
            name += "_" + sid.replace("-", "_")
        taken.add(name)
        where = f"{str(S.locality[sid]).replace('_', ' ')}, {S.country[sid]}"
        extra[name] = {"name": name, "title": alias.replace("_", " "), "site": sid, "land_site": sid, "marine_sites": [],
                       "subtitle": f"TREC site {sid} ({alias}, {S.site_type[sid]}; {where})", "kind": "site"}
        home[sid] = name
    _MEMO["homes"] = (home, extra)
    return home, extra


def site_transects(params: dict) -> dict:
    return homes(params)[1]


def at_home(params: dict, name: str) -> list:
    """The sites whose block is the transect `name`'s, the transect's own first."""
    home = homes(params)[0]
    return [sid for sid, t in home.items() if t == name]


def site_centre(params: dict, site_id: str) -> tuple[float, float]:
    """(lon, lat) of the middle of a site's events: the event nearest to their median place (the events under way
    lie along the ship's track and do not count, unless the site has no other)."""
    t = table(params)
    mine = t[t.site_id == site_id]
    still = mine[~mine.kind.str.endswith("underway")]
    mine = still if len(still) else mine
    if mine.empty:
        s = sites.load_sites(params).loc[site_id]
        return float(s.lon), float(s.lat)
    d = sites.GEOD.inv(mine.lon.to_numpy(), mine.lat.to_numpy(), np.full(len(mine), mine.lon.median()), np.full(len(mine), mine.lat.median()))[2]
    row = mine.iloc[int(np.argmin(d))]
    return float(row.lon), float(row.lat)


def site_points(params: dict, tcfg: dict) -> list[dict]:
    """The points a site transect's grid box is drawn round: the middle of the site's events and four points
    `events.site_block.half_m` north, east, south and west of it (the grid's margins come on top)."""
    lon, lat = site_centre(params, tcfg["site"])
    half = float(params["events"]["site_block"]["half_m"])
    points = [{"name": tcfg["title"], "lon": lon, "lat": lat, "kind": "site", "site_id": tcfg["site"]}]
    for name, az in (("north", 0.0), ("east", 90.0), ("south", 180.0), ("west", 270.0)):
        lo, la, _ = sites.GEOD.fwd(lon, lat, az, half)
        points.append({"name": name, "lon": float(lo), "lat": float(la), "kind": "box"})
    return points


def site_frame(params: dict, tcfg: dict, grid: dict) -> dict:
    """The cut of a site's own block, for `terrain.section_grid`: a line through the middle of the site's events,
    from the land towards the sea (down the land's share of the ground round it, smoothed over
    `site_block.smooth_m`; where the grid is all land or all sea there, from west to east), `half_m` either way;
    `keep`: the site's events within `reach_m` of the middle, which the block holds behind its cut; `prof`: the
    line sampled on the grid (x, y, z, s; s = 0 at the middle), for the overlay's calibration."""
    B, meta = params["events"]["site_block"], grid["meta"]
    cell = float(meta["cell_m"])
    to_grid = Transformer.from_crs("EPSG:4326", meta["crs"], always_xy=True)
    lon, lat = site_centre(params, tcfg["site"])
    centre = np.array(to_grid.transform(lon, lat))
    soft = ndimage.gaussian_filter(grid["land"].astype(np.float32), float(B["smooth_m"]) / cell, mode="nearest")
    row, col = (int(np.clip(round(float(v)), 0, n - 1)) for v, n in zip(terrain.xy_to_rowcol(*centre, meta), soft.shape))
    d_row, d_col = np.gradient(soft)
    seaward = np.array([-d_col[row, col], d_row[row, col]])    # x runs with the columns, y against the rows
    norm = float(np.hypot(*seaward))
    u = seaward / norm if norm > 1e-5 else np.array([1.0, 0.0])
    half = float(B["half_m"])
    a, b = centre - u * half, centre + u * half
    t = table(params)
    mine = t[t.site_id == tcfg["site"]]
    xy = np.column_stack(to_grid.transform(mine.lon.to_numpy(), mine.lat.to_numpy())) if len(mine) else np.empty((0, 2))
    keep = xy[np.hypot(*(xy - centre).T) <= float(B["reach_m"])] if len(xy) else xy
    s = np.arange(-half, half + 1e-6, 5.0)
    x, y = centre[0] + u[0] * s, centre[1] + u[1] * s
    prof = pd.DataFrame({"s": s, "x": x, "y": y, "z": terrain.height_at(grid, x, y)})
    return {"named": {"a": tuple(a), "b": tuple(b)}, "through": ["a", "b"], "keep": keep, "pivots": [centre], "about": [tcfg["title"]],
            "anchor": (lon, lat), "prof": prof, "found_shore": norm > 1e-5}


# ----------------------------------------------------------------------------- events in a block

def place(x, y, meta: dict, front_reach_m: float) -> pd.DataFrame:
    """Where map points stand in a cut block (a grid with `axes`): x, y (the place they are drawn at), inside,
    moved_m (an event up to `front_reach_m` in front of the cut is drawn in the cut face: how far it was moved),
    off_m and towards (outside the block: its distance from the block's edge and the compass direction there; x, y
    are then the nearest place on the edge)."""
    ax, cell, H, W = meta["axes"], float(meta["cell_m"]), int(meta["height"]), int(meta["width"])
    row, col = (np.asarray(v, float) for v in terrain.xy_to_rowcol(np.asarray(x, float), np.asarray(y, float), meta))
    ahead = np.maximum(row - (H - 0.5), 0.0) * cell             # in front of the cut (its last row)
    beside = (col < -0.5) | (col > W - 0.5) | (row < -0.5)
    moved = (ahead > 0) & (ahead <= float(front_reach_m)) & ~beside
    inside = ~beside & ((ahead == 0) | moved)
    r, c = np.clip(row, 0, H - 1), np.clip(col, 0, W - 1)
    r = np.where(moved, H - 1.0, r)
    px = ax["origin"][0] + ax["col"][0] * (c + 0.5) * cell + ax["row"][0] * (r + 0.5) * cell
    py = ax["origin"][1] + ax["col"][1] * (c + 0.5) * cell + ax["row"][1] * (r + 0.5) * cell
    dx, dy = np.asarray(x, float) - px, np.asarray(y, float) - py
    off = np.where(inside, 0.0, np.hypot(dx, dy))
    towards = [COMPASS[int(round((math.degrees(math.atan2(a, b)) % 360) / 22.5)) % 16] if o > 0 else "" for a, b, o in zip(dx, dy, off)]
    return pd.DataFrame({"x": px, "y": py, "inside": inside, "moved_m": np.where(moved, ahead, 0.0), "off_m": off, "towards": towards,
                         "row": r, "col": c})


def file_name(params: dict, what: str, **parts) -> str:
    """The name of a figure of the event level, a composite or a site report (`events.names`), without its suffix."""
    return str(params["events"]["names"][what]).format(**{k: slug(v) for k, v in parts.items()})


def specs(params: dict, name: str) -> list[dict]:
    """The maps drawn from the block of transect `name`: for every site at home there one map per event type, with
    all the site's events of that type (`<events_dir>/<type>/<alias>_<type>_<site>.png`), and one composite of
    every event of those sites together, named after the block's own site (`<composite_dir>/<alias>_composite_<site>.png`:
    a land site's events and its Tara station's on one map). Each: {out, events (rows of `table`), whole (the
    composite), site_id, alias, kind, sites}."""
    t, out = table(params), []
    P = params["paths"]
    here = [sid for sid in at_home(params, name) if (t.site_id == sid).any()]
    for sid in here:
        mine = t[t.site_id == sid]
        alias = str(mine.alias.iloc[0])
        for kind, rows in mine.groupby("kind", sort=True):
            out.append({"out": Path(P["events_dir"]) / kind / (file_name(params, "event", alias=alias, type=kind, site=sid) + ".png"),
                        "events": rows, "whole": False, "site_id": sid, "alias": alias, "kind": kind, "sites": [sid]})
    if here:                                                 # the block's own site first: a land site, or the site of a block of its own
        both = t[t.site_id.isin(here)]
        alias = str(both.alias[both.site_id == here[0]].iloc[0])
        out.append({"out": Path(P["composite_dir"]) / (file_name(params, "composite", alias=alias, site=here[0]) + ".png"),
                    "events": both, "whole": True, "site_id": here[0], "alias": alias, "kind": "composite", "sites": here})
    return out


# ----------------------------------------------------------------------------- the site reports, handed on

def collect_site_reports(params: dict, only: str | None = None, log=print) -> int:
    """Copies of the site reports in their final design (the habitat version of the section view, PNG and PDF) under
    the names of `events.names.site_report` in `paths.site_reports_dir`: one per land site, and `_multiple` for a cut
    with two stations. `only`: one transect's. The figures of output/<id>/ stay where they are; a copy is made again
    when its figure is newer. Returns the number of site reports there."""
    import shutil
    S, out = sites.load_sites(params), Path(params["paths"]["site_reports_dir"])
    out.mkdir(parents=True, exist_ok=True)
    n, seen = 0, set()
    for name, t in C.all_transects(params).items():
        if (only and name != only) or t["land_site"] in seen:   # of two entries with one land site the first (Athens 3, not its zoom)
            continue
        seen.add(t["land_site"])
        stem = C.output_stem(t)
        for part, tail in (("", ""), ("_multiple", "_multiple")):
            for suffix in (".png", ".pdf"):
                src = Path(params["paths"]["output_dir"]) / stem / f"{stem}_block_final_section{part}_habitats_site-reports{suffix}"
                if not src.exists():
                    continue
                dst = out / (file_name(params, "site_report", alias=S.alias[t["land_site"]], site=t["land_site"]) + tail + suffix)
                if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime:
                    shutil.copy2(src, dst)
                n += suffix == ".png"
    log(f"{n} site report{'s' if n != 1 else ''} of {only or 'all the transects'} in {out.name}/ (PNG and PDF)")
    return n
