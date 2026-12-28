"""Sites, events, land sample positions, marine stations and auto-generated transects from the TREC data exports.

Two files, since 2026-12-28 the only ones (`paths.events_csv`, `paths.samples_csv`; the header in row 1):
- the event export: one row per event (type, SDL, start and end place, the number of associated samples, the event's
  attributes). Only its rows with a site ID are read;
- the sample export: one row per sample, with its event's ID and the columns of its site ("Site alias", "Site type",
  "Site latitude (DD)", "Site related sites", "Site specific attributes", ...), so the site table is derived from it, and
  a soil position's recorded elevation and the shoreline water's depth range are its samples' own.
The attribute columns ("Specific attributes", "Site specific attributes") hold JSON lists of
{"attribute", "value", "unit"} records.
Until then the site table and the samples' fields came from two xlsx exports (a marine and a MetaBGT sample table).
"""
from __future__ import annotations

import json
import math
import re

import numpy as np
import pandas as pd
from pyproj import Geod

GEOD = Geod(ellps="WGS84")
_MEMO: dict[str, pd.DataFrame] = {}
# the columns of the sample export that the maps read (it has 63, 265 MB)
SAMPLE_COLUMNS = ["Sample ID", "Sample name", "Protocol name", "Depth (m)", "Depth range min (m)", "Depth range max (m)",
                  "Elevation (m)", "Environmental medium", "Local environmental context", "Sample type", "Site ID", "Event ID",
                  "Event type", "Event country", "Site alias", "Site locality", "Site latitude (DD)", "Site longitude (DD)",
                  "Site type", "Site related sites", "Site specific attributes"]


def _read_csv(params: dict, key: str, **kw) -> pd.DataFrame:
    path = params["paths"][key]
    if not path.exists():
        raise SystemExit(f"missing {path} (see data/README.md)")
    df = pd.read_csv(path, dtype=str, low_memory=False, **kw)
    df.columns = [str(c).strip() for c in df.columns]
    df["Site ID"] = df["Site ID"].str.strip()
    return df


def read_samples(params: dict) -> pd.DataFrame:
    """The sample export (`paths.samples_csv`): `SAMPLE_COLUMNS` of every sample, as text."""
    path = params["paths"]["samples_csv"]
    if str(path) not in _MEMO:
        _MEMO[str(path)] = _read_csv(params, "samples_csv", usecols=SAMPLE_COLUMNS)
    return _MEMO[str(path)]


def read_all_events(params: dict) -> pd.DataFrame:
    """The event export (`paths.events_csv`): every event that has a site ID; `kind` is the event type, `n` the number
    of its associated samples."""
    path = params["paths"]["events_csv"]
    if str(path) not in _MEMO:
        df = _read_csv(params, "events_csv")
        df = df[df["Site ID"].notna() & (df["Site ID"] != "")].copy()
        df["kind"] = df["Event type"].astype(str).str.strip()
        df["n"] = pd.to_numeric(df["Associated samples"], errors="coerce").fillna(0).astype(int)
        _MEMO[str(path)] = df
    return _MEMO[str(path)]


def read_events(params: dict) -> pd.DataFrame:
    """The events that place a transect's positions and stations: those with a site ID and `events.min_samples` samples."""
    df = read_all_events(params)
    return df[df["n"] >= float(params["events"].get("min_samples", 0))]   # an event without a sample marks no sampling place


def parse_attributes(cell) -> dict:
    """JSON list of {attribute, value, unit} -> {attribute: value}; {} when empty or invalid."""
    if not isinstance(cell, str) or not cell.strip():
        return {}
    try:
        obj = json.loads(cell)
    except ValueError:
        return {}
    if isinstance(obj, dict):
        return obj
    out = {}
    if isinstance(obj, list):
        for rec in obj:
            if isinstance(rec, dict) and "attribute" in rec:
                out[str(rec["attribute"])] = rec.get("value")
    return out


def to_float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan


def _numeric(df: pd.DataFrame, column: str) -> pd.Series:
    if column not in df.columns:
        return pd.Series(math.nan, index=df.index, dtype=float)
    return pd.to_numeric(df[column], errors="coerce")


def _split_ids(value) -> list[str]:
    return [x.strip() for x in str(value).split(",") if x.strip()] if isinstance(value, str) else []


def load_sites(params: dict) -> pd.DataFrame:
    """One row per TREC site (LSI, TARA, SMS, AML, Paleocore), indexed by site ID, from the site columns of the sample
    export: alias, locality, site type, country, lat, lon, elevation, bathymetry, station name, related site IDs."""
    if "sites" in _MEMO:
        return _MEMO["sites"]
    df = read_samples(params)
    df = df[df["Site ID"].notna() & (df["Site ID"] != "")]
    first = df.groupby("Site ID").first()            # first non-null value per column
    attrs = first["Site specific attributes"].map(parse_attributes)
    related = df.groupby("Site ID")["Site related sites"].agg(
        lambda s: sorted({x for v in s.dropna() for x in _split_ids(v)}))
    sites = pd.DataFrame({
        "site_id": first.index,
        "alias": first["Site alias"].astype(str).str.strip(),
        "locality": first["Site locality"].astype(str).str.strip(),
        "site_type": first["Site type"].astype(str).str.strip(),
        "country": first["Event country"].astype(str).str.strip(),
        "lat": pd.to_numeric(first["Site latitude (DD)"], errors="coerce"),
        "lon": pd.to_numeric(first["Site longitude (DD)"], errors="coerce"),
        "elevation_m": attrs.map(lambda a: to_float(a.get("elevation"))),
        "bathymetry_m": attrs.map(lambda a: to_float(a.get("bathymetry"))),
        "station_name": attrs.map(lambda a: a.get("station_name")),
        "related": related,
    }, index=first.index)
    _MEMO["sites"] = sites
    return sites


def load_land_positions(params: dict, site_id: str) -> pd.DataFrame:
    """Distinct sampling positions of a land transect, sorted by distance from the shoreline.

    From the soil and sediment events of the event export. Columns: context (the zone: `events.land` by
    event type and transect number), zone, shore_distance_m, lat, lon, n_samples (the events' associated
    samples), medium (the event type), elevation_m. Event coordinates are used when present, else the site's. A missing
    shore distance is replaced by the zone's nominal one (`profile.nominal_shore_distance_m`).
    `elevation_m` is the median of the samples' own `Elevation (m)` (whole metres as recorded; NaN
    where a position has none).
    """
    zones = params["events"]["land"]                         # event type -> the zone of each transect number
    ev = read_events(params)
    rows = ev[(ev["Site ID"] == site_id) & ev["kind"].isin(list(zones))].copy()
    if rows.empty:
        raise SystemExit(f"no soil/sediment events for site {site_id} in {params['paths']['events_csv'].name}")
    attrs = rows["Specific attributes"].map(parse_attributes)
    rows["shore_distance_m"] = attrs.map(lambda a: to_float(a.get("shore_distance")))
    number = _numeric(rows, "Transect number").fillna(1).astype(int)
    rows["context"] = [zones[k][min(max(n, 1), len(zones[k])) - 1] for k, n in zip(rows["kind"], number)]
    nominal = params["profile"].get("nominal_shore_distance_m") or {}
    by_zone = rows["context"].map(lambda c: to_float(nominal.get(c, math.nan))).astype(float)
    rows["shore_distance_m"] = rows["shore_distance_m"].fillna(by_zone)
    site = load_sites(params).loc[site_id] if site_id in load_sites(params).index else None
    rows["lat"] = _numeric(rows, "Latitude start (DD)").fillna(math.nan if site is None else float(site.lat))
    rows["lon"] = _numeric(rows, "Longitude start (DD)").fillna(math.nan if site is None else float(site.lon))
    rows["n"] = _numeric(rows, "Associated samples").fillna(0)
    samples = read_samples(params)                           # the samples' own elevation, by event
    samples = samples[samples["Event ID"].isin(set(rows["Event ID"]))]
    rows["elevation"] = rows["Event ID"].map(
        lambda e, by=samples.assign(h=_numeric(samples, "Elevation (m)")).groupby("Event ID")["h"].apply(list): by.get(e, []))
    grouped = (rows.groupby(["context", "shore_distance_m"], dropna=False)
               .agg(lat=("lat", "median"), lon=("lon", "median"), n_samples=("n", "sum"),
                    medium=("kind", lambda s: ", ".join(sorted(set(map(str, s))))),
                    elevation_m=("elevation", lambda s: pd.Series([h for hs in s for h in hs], dtype=float).median()))
               .reset_index())
    grouped["n_samples"] = grouped["n_samples"].astype(int)
    grouped["zone"] = grouped["context"].str.split().str[0]
    grouped = grouped.sort_values("shore_distance_m", na_position="last").reset_index(drop=True)
    return grouped


def load_marine_stations(params: dict, site_ids: list[str]) -> pd.DataFrame:
    """Tara stations in the given order: position (the site's), bathymetry, and from the station's offshore events
    of the event export the sampled depths (cable_out), the sounder depths and the number of samples."""
    sites = load_sites(params)
    df = read_samples(params)
    ev = read_events(params)
    ev = ev[ev["kind"].str.startswith(str(params["events"]["offshore_prefix"]))]
    records = []
    for sid in site_ids:
        if sid not in sites.index:
            raise SystemExit(f"site {sid} is not in the sample export ({params['paths']['samples_csv'].name})")
        site = sites.loc[sid]
        rows = df[df["Site ID"] == sid]
        mine = ev[ev["Site ID"] == sid]
        events = mine["Specific attributes"].map(parse_attributes)
        casts, sounder = set(), []
        for a in events:
            cable = to_float(a.get("cable_out"))
            if not math.isnan(cable) and cable >= 0:
                casts.add(round(cable, 1))
            for key in ("sounder_in", "sounder_out"):
                v = to_float(a.get(key))
                if not math.isnan(v) and v > 0:
                    sounder.append(v)
        if not casts:
            casts = {round(float(v), 1) for v in _numeric(rows, "Depth (m)").dropna() if v >= 0}
        bathy = to_float(site["bathymetry_m"])
        if math.isnan(bathy) and sounder:
            bathy = float(pd.Series(sounder).median())
        records.append({
            "site_id": sid, "alias": site["alias"],
            "station_name": site["station_name"] if isinstance(site["station_name"], str) else site["alias"],
            "lat": float(site["lat"]), "lon": float(site["lon"]), "bathymetry_m": bathy,
            "cast_depths_m": sorted(casts),
            "sounder_min_m": min(sounder) if sounder else math.nan,
            "sounder_max_m": max(sounder) if sounder else math.nan,
            "n_samples": int(_numeric(mine, "Associated samples").sum()),
        })
    return pd.DataFrame(records, columns=STATION_COLUMNS)


LAND_COLUMNS = ["context", "shore_distance_m", "lat", "lon", "n_samples", "medium", "elevation_m", "zone"]
STATION_COLUMNS = ["site_id", "alias", "station_name", "lat", "lon", "bathymetry_m", "cast_depths_m", "sounder_min_m", "sounder_max_m", "n_samples"]


def auto_transects(params: dict, rules: dict, taken: set[str] = frozenset()) -> dict[str, dict]:
    """A transect per LSI site of the sample export that no explicit entry covers (`taken` land sites).

    Stations: the site's related Tara stations within `max_station_km` of it, nearest first, at most
    `max_stations`; when none is that close, the nearest Tara station within `max_unrelated_km`; else
    none (the profile continues `profile.sea_extension_m` offshore). Names are the site aliases in
    lower case (Roscoff_LSI_1 -> roscoff_lsi_1); `overrides` in the auto section are merged on top.
    """
    sites = load_sites(params)
    tara = sites[sites.site_type == "TARA"].dropna(subset=["lat", "lon"])
    max_km = float(rules.get("max_station_km", 20))
    near_km = float(rules.get("max_unrelated_km", max_km))
    max_n = int(rules.get("max_stations", 2))
    offshore_km = float(params["profile"].get("sea_extension_m", 0) or 0) / 1000
    out = {}
    for sid in sorted(sites.index[sites.site_type == "LSI"]):
        if sid in taken:
            continue
        site = sites.loc[sid]
        if not (np.isfinite(site.lat) and np.isfinite(site.lon)):
            continue
        n = len(tara)
        _, _, dist = GEOD.inv(np.full(n, site.lon), np.full(n, site.lat), tara.lon.to_numpy(), tara.lat.to_numpy())
        within = sorted((d / 1000, t) for d, t in zip(dist, tara.index) if d / 1000 <= max_km)
        related = [(d, t) for d, t in within if t in set(site.related)]
        chosen = (related or [(d, t) for d, t in within if d <= near_km][:1])[:max_n]
        name = re.sub(r"[^a-z0-9]+", "_", str(site.alias).lower()).strip("_")
        where = f"{str(site.locality).replace('_', ' ')}, {site.country}"
        if chosen:
            what = " and ".join(f"{tara.loc[t, 'alias']} ({d:.1f} km)" for d, t in chosen)
            subtitle = f"TREC land-sea transect {sid} ({where}) with Tara station{'s' if len(chosen) > 1 else ''} {what}"
        else:
            subtitle = (f"TREC land-sea transect {sid} ({where}); no Tara station nearby, "
                        f"the profile continues {offshore_km:g} km offshore")
        out[name] = {"title": str(site.alias).replace("_", " "), "subtitle": subtitle, "land_site": sid,
                     "marine_sites": [t for _, t in chosen], "waypoints": [], "land_path": "from_samples",
                     "auto": True}
    return out


def extend_point(from_lonlat, to_lonlat, distance_m: float) -> tuple[float, float]:
    """The point `distance_m` beyond `to` on the geodesic from `from` through `to`."""
    az, _, _ = GEOD.inv(from_lonlat[0], from_lonlat[1], to_lonlat[0], to_lonlat[1])
    lon, lat, _ = GEOD.fwd(to_lonlat[0], to_lonlat[1], az, distance_m)
    return float(lon), float(lat)


def path_points(tcfg: dict, land: pd.DataFrame, stations: pd.DataFrame, land_extension_m: float,
                sea_extension_m: float = 0.0) -> list[dict]:
    """Ordered path: inland end -> shoreline -> [waypoints] -> stations, each {name, lon, lat, kind}.
    Without stations the path continues `sea_extension_m` offshore along the transect's bearing."""
    land_path = tcfg.get("land_path", "from_samples")
    if land_path == "from_samples":
        shore, inland = land.iloc[0], land.iloc[-1]
        shore_ll, inland_ll = (float(shore.lon), float(shore.lat)), (float(inland.lon), float(inland.lat))
        if abs(shore_ll[0] - inland_ll[0]) < 1e-7 and abs(shore_ll[1] - inland_ll[1]) < 1e-7:
            raise SystemExit("the land events share one position; set land_path: [[lon, lat], [lon, lat]] "
                             "(shoreline, inland) in config/transects.yml")
    else:
        shore_ll, inland_ll = tuple(map(float, land_path[0])), tuple(map(float, land_path[1]))
    inland_end = extend_point(shore_ll, inland_ll, land_extension_m)
    points = [
        {"name": "inland end", "lon": inland_end[0], "lat": inland_end[1], "kind": "inland"},
        {"name": "shoreline", "lon": shore_ll[0], "lat": shore_ll[1], "kind": "shoreline"},
    ]
    waypoints = {w["after"]: w["points"] for w in tcfg.get("waypoints") or []}
    for lon, lat in waypoints.get("shoreline", []):
        points.append({"name": "waypoint", "lon": float(lon), "lat": float(lat), "kind": "waypoint"})
    for _, st in stations.iterrows():
        points.append({"name": st.alias, "lon": float(st.lon), "lat": float(st.lat), "kind": "station",
                       "site_id": st.site_id})
        for lon, lat in waypoints.get(st.site_id, []):
            points.append({"name": "waypoint", "lon": float(lon), "lat": float(lat), "kind": "waypoint"})
    if len(stations) == 0 and sea_extension_m > 0:
        sea_end = extend_point(inland_ll, shore_ll, sea_extension_m)
        points.append({"name": "offshore end", "lon": sea_end[0], "lat": sea_end[1], "kind": "sea"})
    return points


def load_path(params: dict, tcfg: dict) -> tuple[list[dict], pd.DataFrame, pd.DataFrame]:
    """(path points, land positions, stations) for a transect. A site's own block (`tcfg["site"]`, see events.py) has no
    path: the points its grid box is drawn round, and no land positions or stations."""
    if tcfg.get("site"):
        from . import events
        return events.site_points(params, tcfg), pd.DataFrame(columns=LAND_COLUMNS), pd.DataFrame(columns=STATION_COLUMNS)
    land = load_land_positions(params, tcfg["land_site"])
    stations = load_marine_stations(params, list(tcfg.get("marine_sites") or []))
    points = path_points(tcfg, land, stations, params["profile"]["land_extension_m"],
                         float(params["profile"].get("sea_extension_m", 0) or 0))
    return points, land, stations


def load_shoreline_water(params: dict, site_id: str) -> dict | None:
    """The land site's own shoreline water (the `events.shoreline_water` events of the event export): samples, position;
    the depth range is its samples' own in the sample export (0-3 m without one)."""
    ev = read_events(params)
    rows = ev[(ev["Site ID"] == site_id) & (ev["kind"] == params["events"]["shoreline_water"])]
    if rows.empty:
        return None
    df = read_samples(params)
    old = df[df["Event ID"].isin(set(rows["Event ID"]))]
    dmin = _numeric(old, "Depth range min (m)").median()
    dmax = _numeric(old, "Depth range max (m)").median()
    site = load_sites(params).loc[site_id]
    lat = _numeric(rows, "Latitude start (DD)").fillna(float(site.lat)).median()
    lon = _numeric(rows, "Longitude start (DD)").fillna(float(site.lon)).median()
    return {"n_samples": int(_numeric(rows, "Associated samples").sum()), "depth_min_m": 0.0 if math.isnan(dmin) else float(dmin),
            "depth_max_m": 3.0 if math.isnan(dmax) else float(dmax), "lat": float(lat), "lon": float(lon)}
