"""Downloads: the only code in trecmaps that touches the network (used by scripts/0*_get_*.py)."""
from __future__ import annotations

import gzip
import json
import math
import shutil
import socket
import time
import urllib.parse
import urllib.request
from pathlib import Path

USER_AGENT = "trec-maps/0.1 (https://github.com/savvas-paragkamian; TREC transect maps)"

# urllib tries a host's addresses one after the other, each for the whole timeout: on a machine whose IPv6 route is
# dead a host that also answers on IPv6 (every Cloudflare one) hangs for minutes. IPv4 addresses first.
_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = lambda *a, **k: sorted(_getaddrinfo(*a, **k), key=lambda r: r[0] != socket.AF_INET)


def head_size(url: str) -> int | None:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            size = resp.headers.get("Content-Length")
            return int(size) if size else None
    except Exception:
        return None


def download(url: str, dest: Path, *, dry_run: bool = False, log=print) -> bool:
    """Stream `url` to `dest` via `dest.part`; skip when `dest` exists. Returns True when the file is present."""
    dest = Path(dest)
    if dest.exists():
        log(f"have {dest.name} ({dest.stat().st_size / 2**20:.1f} MiB), skipped")
        return True
    if dry_run:
        size = head_size(url)
        log(f"would download {url}" + (f" ({size / 2**20:.1f} MiB)" if size else ""))
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp, open(part, "wb") as f:
            shutil.copyfileobj(resp, f, length=1 << 20)
    except urllib.error.HTTPError as exc:
        part.unlink(missing_ok=True)
        if exc.code == 404:
            log(f"404 for {url} (an all-ocean DEM tile is not published), skipped")
            return False
        raise
    part.rename(dest)
    log(f"saved {dest.name} ({dest.stat().st_size / 2**20:.1f} MiB)")
    return True


def get_json(url: str, params: dict, *, tries: int = 3, timeout: float = 600) -> dict:
    """GET `url?params` and parse the JSON answer (gzip accepted). An ArcGIS map service reports a failed
    query as an `error` member of a 200 answer; that and network errors are tried again after a pause."""
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            answer = json.loads(body)
            if not (isinstance(answer, dict) and "error" in answer):
                return answer
            problem = f"the service answered {answer['error']}"
        except (OSError, ValueError) as exc:               # URLError and timeouts are OSErrors
            problem = repr(exc)
        if attempt < tries:
            time.sleep(10 * attempt)
    raise SystemExit(f"{url}: {problem} ({tries} tries)")


def get_coverage(url: str, query: dict, dest: Path, *, dry_run: bool = False, timeout: float = 600, log=print) -> bool:
    """Save the answer of a coverage request (WCS GetCoverage, WMS GetMap) as `dest` via `dest.part`; skip when
    `dest` exists. A service reports an error as XML in a 200 answer: anything but a TIFF stops the script."""
    dest = Path(dest)
    if dest.exists():
        log(f"have {dest.name} ({dest.stat().st_size / 2**20:.1f} MiB), skipped")
        return True
    full = url + "?" + urllib.parse.urlencode(query, doseq=True, safe=",:()")
    if dry_run:
        log(f"would request {full}")
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(full, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(part, "wb") as f:
        shutil.copyfileobj(resp, f, length=1 << 20)
    with open(part, "rb") as f:
        magic = f.read(4)
    if magic not in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        head = part.read_bytes()[:400].decode("utf-8", "replace")
        part.unlink()
        raise SystemExit(f"{url}: the answer is not a GeoTIFF: {head}")
    part.rename(dest)
    log(f"saved {dest.name} ({dest.stat().st_size / 2**20:.1f} MiB)")
    return True


def _tms(url: str, zoom: int, tile_px: int, connections: int = 6) -> str:
    """GDAL's description of an XYZ tile service (`url` with {z}, {x}, {y}) at one zoom level, Web Mercator: opened
    like a raster, GDAL fetches the tiles under a window. A tile the service does not have (404) reads as zeros."""
    half = 20037508.342789244
    return (f'<GDAL_WMS><Service name="TMS"><ServerUrl>{url.replace("{", "${")}</ServerUrl></Service>'
            f"<DataWindow><UpperLeftX>{-half}</UpperLeftX><UpperLeftY>{half}</UpperLeftY><LowerRightX>{half}</LowerRightX>"
            f"<LowerRightY>{-half}</LowerRightY><TileLevel>{zoom}</TileLevel><TileCountX>1</TileCountX><TileCountY>1</TileCountY>"
            f"<YOrigin>top</YOrigin></DataWindow><Projection>EPSG:3857</Projection><BlockSizeX>{tile_px}</BlockSizeX>"
            f"<BlockSizeY>{tile_px}</BlockSizeY><BandsCount>4</BandsCount><ZeroBlockHttpCodes>204,404</ZeroBlockHttpCodes>"
            f"<MaxConnections>{connections}</MaxConnections><Timeout>120</Timeout><UserAgent>{USER_AGENT}</UserAgent></GDAL_WMS>")


def _terrarium(rgba):
    """Terrarium tiles (heights as red * 256 + green + blue / 256 - 32768) -> metres, NaN where a tile is missing."""
    import numpy as np
    h = rgba[0].astype(np.float32) * 256.0 + rgba[1].astype(np.float32) + rgba[2].astype(np.float32) / 256.0 - 32768.0
    h[(rgba[0] == 0) & (rgba[1] == 0) & (rgba[2] == 0)] = np.nan
    return h


def tile_zoom(url: str, points: list, zoom: int, min_zoom: int, tile_px: int = 512) -> int | None:
    """The highest zoom from `zoom` down to `min_zoom` at which the service has the tile of at least half of the
    lon/lat `points`: a terrain tile set is as deep as its best source at a place. None: not even at `min_zoom`."""
    import rasterio
    from rasterio.windows import Window
    for z in range(int(zoom), int(min_zoom) - 1, -1):
        have = 0
        with rasterio.open(_tms(url, z, tile_px)) as ds:
            for lon, lat in points:
                x = int((lon + 180.0) / 360.0 * ds.width)
                y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * ds.height)
                have += bool(ds.read(window=Window(x - 1, y - 1, 3, 3)).any())
        if 2 * have >= len(points):
            return z
    return None


def read_tile_window(url: str, zoom: int, lonlat: tuple, dest: Path, *, tile_px: int = 512, tries: int = 3, dry_run: bool = False,
                     log=print) -> dict | None:
    """Save the lon/lat window of a Terrarium terrain tile service at `zoom` as a GeoTIFF of heights (float32,
    Web Mercator, whole tiles, NaN where the service has none) via `dest.part`; skip when `dest` exists. The window
    is read in strips of eight tiles. Returns what was saved (tiles, megabytes, the share with data), or None."""
    import numpy as np
    import rasterio
    from rasterio.windows import Window

    dest = Path(dest)
    if dest.exists():
        log(f"have {dest.name} ({dest.stat().st_size / 2**20:.1f} MiB), skipped")
        return None
    n = 2 ** int(zoom)
    col = lambda lon: int((lon + 180.0) / 360.0 * n)
    row = lambda lat: int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    c0, c1, r0, r1 = col(lonlat[0]), col(lonlat[2]) + 1, row(lonlat[3]), row(lonlat[1]) + 1
    tiles = (c1 - c0) * (r1 - r0)
    if dry_run:
        log(f"would read {tiles} tiles of zoom {zoom} ({(c1 - c0) * tile_px} x {(r1 - r0) * tile_px} px) from {url}")
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    valid = 0
    with rasterio.open(_tms(url, zoom, tile_px)) as ds:
        profile = {"driver": "GTiff", "width": (c1 - c0) * tile_px, "height": (r1 - r0) * tile_px, "count": 1, "dtype": "float32",
                   "crs": "EPSG:3857", "transform": ds.window_transform(Window(c0 * tile_px, r0 * tile_px, 1, 1)), "nodata": float("nan"),
                   "compress": "deflate", "predictor": 3, "tiled": True, "blockxsize": tile_px, "blockysize": tile_px, "BIGTIFF": "IF_SAFER"}
        with rasterio.open(part, "w", **profile) as out:
            for r in range(r0, r1, 8):
                rows = min(8, r1 - r) * tile_px
                window = Window(c0 * tile_px, r * tile_px, (c1 - c0) * tile_px, rows)
                for attempt in range(1, tries + 1):          # a tile that fails for another reason than 404 stops the read
                    try:
                        h = _terrarium(ds.read(window=window))
                        break
                    except rasterio.errors.RasterioIOError as exc:
                        if attempt == tries:
                            part.unlink(missing_ok=True)
                            raise SystemExit(f"{url}: {exc} ({tries} tries)")
                        time.sleep(10 * attempt)
                out.write(h, 1, window=Window(0, (r - r0) * tile_px, (c1 - c0) * tile_px, rows))
                valid += int(np.isfinite(h).sum())
    share = valid / float(profile["width"] * profile["height"])
    if share == 0:
        part.unlink()
        log(f"no tile of zoom {zoom} under the window: nothing saved")
        return None
    part.rename(dest)
    log(f"saved {dest.name} ({tiles} tiles of zoom {zoom}, {profile['width']} x {profile['height']} px, {share:.0%} with data, "
        f"{dest.stat().st_size / 2**20:.1f} MiB)")
    return {"zoom": int(zoom), "tiles": tiles, "mib": round(dest.stat().st_size / 2**20, 1), "valid": round(share, 4)}


def _mvt(data: bytes) -> dict:
    """A Mapbox vector tile -> {layer: (extent, [(properties, [rings in tile units])])}: enough of the format for a
    layer of polygons with text properties (the environment has no reader)."""
    def varint(b, i):
        value = shift = 0
        while True:
            c = b[i]
            i += 1
            value |= (c & 0x7F) << shift
            if not c & 0x80:
                return value, i
            shift += 7

    def fields(b):
        i = 0
        while i < len(b):
            key, i = varint(b, i)
            if key & 7 == 0:
                v, i = varint(b, i)
            elif key & 7 == 2:
                size, i = varint(b, i)
                v, i = b[i:i + size], i + size
            else:
                size = 4 if key & 7 == 5 else 8
                v, i = b[i:i + size], i + size
            yield key >> 3, v

    def packed(b):
        i, out = 0, []
        while i < len(b):
            v, i = varint(b, i)
            out.append(v)
        return out

    layers = {}
    for f, layer in fields(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data):
        if f != 3:
            continue
        name, keys, values, features, extent = "", [], [], [], 4096
        for f2, v in fields(layer):
            if f2 == 1:
                name = v.decode()
            elif f2 == 2:
                features.append(v)
            elif f2 == 3:
                keys.append(v.decode())
            elif f2 == 4:
                values.append(next((x.decode() for f3, x in fields(v) if f3 == 1), None))
            elif f2 == 5:
                extent = v
        out = []
        for feature in features:
            tags, geometry = [], []
            for f3, v in fields(feature):
                if f3 == 2:
                    tags = packed(v)
                elif f3 == 4:
                    geometry = packed(v)
            rings, ring, x, y, i = [], [], 0, 0, 0
            while i < len(geometry):
                command, count = geometry[i] & 7, geometry[i] >> 3
                i += 1
                if command == 7:                             # close the ring
                    rings.append(ring)
                    ring = []
                    continue
                for _ in range(count):                       # move to (a new ring) or line to: zigzag deltas
                    x += (geometry[i] >> 1) ^ -(geometry[i] & 1)
                    y += (geometry[i + 1] >> 1) ^ -(geometry[i + 1] & 1)
                    i += 2
                    ring.append((x, y))
            out.append(({keys[tags[k]]: values[tags[k + 1]] for k in range(0, len(tags), 2)}, [r for r in rings if len(r) >= 3]))
        layers[name] = (extent, out)
    return layers


def tile_sources(url: str, points: list, zoom: int = 12, layer: str = "coverage", field: str = "source") -> list:
    """For each lon/lat point the set of values of `field` of the polygons that hold it, read from a vector tile
    service (`url` with {z}, {x}, {y}): the coverage layer of a terrain tile set says which sources lie where."""
    from shapely.geometry import Point, Polygon

    cache, out = {}, []
    for lon, lat in points:
        fx = (lon + 180.0) / 360.0 * 2 ** zoom
        fy = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * 2 ** zoom
        key = (int(fx), int(fy))
        if key not in cache:
            req = urllib.request.Request(url.format(z=zoom, x=key[0], y=key[1]), headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    cache[key] = _mvt(resp.read()).get(layer, (4096, []))
            except urllib.error.HTTPError as exc:
                if exc.code not in (204, 404):
                    raise
                cache[key] = (4096, [])                      # no tile: nothing mapped there
        extent, features = cache[key]
        p = Point((fx % 1) * extent, (fy % 1) * extent)
        out.append({props.get(field) for props, rings in features if any(Polygon(r).contains(p) for r in rings)})
    return out


def read_cog_window(url: str, lonlat: tuple, dest: Path, *, refresh: bool = False, dry_run: bool = False, log=print) -> bool:
    """Save the lon/lat window of a cloud-optimised GeoTIFF: GDAL fetches only the blocks it needs.
    `refresh` reads a window that exists again; the old file stays until the new one is saved."""
    import rasterio
    from rasterio.windows import Window, from_bounds, intersection

    dest = Path(dest)
    if dest.exists() and not refresh:
        log(f"have {dest.name} ({dest.stat().st_size / 2**20:.1f} MiB), skipped")
        return True
    if dry_run:
        size = head_size(url)
        log(f"would read the window {', '.join(f'{v:.4f}' for v in lonlat)} of {url}"
            + (f" ({size / 2**20:.0f} MiB tile; only the blocks under the window travel)" if size else ""))
        return False
    from rasterio.errors import RasterioIOError, WindowError

    env = rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
                       GDAL_HTTP_USERAGENT=USER_AGENT)
    try:
        with env, rasterio.open("/vsicurl/" + url) as src:
            # whole pixels, rounded outward: rounded to the nearest pixel the saved window fell up to half a
            # pixel short of the box, so `terrain.window_is_short` had it fetched again on every run
            w = from_bounds(*lonlat, transform=src.transform)
            col, row = math.floor(w.col_off), math.floor(w.row_off)
            window = Window(col, row, math.ceil(w.col_off + w.width) - col, math.ceil(w.row_off + w.height) - row)
            window = intersection(window, Window(0, 0, src.width, src.height))
            if window.width <= 0 or window.height <= 0:
                log(f"the window lies outside {Path(url).name}, skipped")
                return False
            data = src.read(1, window=window)
            profile = {"driver": "GTiff", "width": data.shape[1], "height": data.shape[0], "count": 1, "dtype": data.dtype,
                       "crs": src.crs, "transform": src.window_transform(window), "nodata": src.nodata, "compress": "deflate"}
    except RasterioIOError as exc:
        if "404" not in str(exc):                          # a network problem is not a missing tile
            raise SystemExit(f"{Path(url).name}: {exc}")
        log(f"no tile {Path(url).name} (an all-ocean tile is not published), skipped")
        return False
    except WindowError:
        log(f"the window lies outside {Path(url).name}, skipped")
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with rasterio.open(part, "w", **profile) as dst:
        dst.write(data, 1)
    part.rename(dest)
    log(f"saved {dest.name} ({data.shape[1]} x {data.shape[0]} cells)")
    return True
