#!/usr/bin/env python
"""Save the EUSeaMap 2025 seabed habitat polygons over a transect's grid (no network: cut from the product as downloaded, `paths.euseamap`)."""
import time

from _common import C, parser, setup
from trecmaps import sites, terrain


def main() -> None:
    ap = parser(__doc__)
    ap.add_argument("--dry-run", action="store_true", help="count the polygons without saving them")
    args = ap.parse_args()
    params, tcfg = setup(args)
    S = params["sources"]["seabed_habitats"]
    log = lambda m: C.log("seabed habitats", m)
    points, _, _ = sites.load_path(params, tcfg)
    _, lonlat = terrain.grid_box(params["grid"], points)
    dest = terrain.seabed_habitats_path(params, tcfg["name"])
    if dest.exists():
        if terrain.polygons_cover(dest, lonlat):
            log(f"have {dest.name} and it covers the grid, skipped")
            return
        log(f"{dest.name} does not cover the current grid box; cutting it again")
    source = params["paths"]["euseamap"]
    if not source.exists():
        raise SystemExit(f"{source} is missing: download and unpack {S['download']} (or point paths.euseamap in params.yml at the .gpkg)")
    features = terrain.gpkg_features(source, S["layer"], lonlat, [S["field"], *S.get("keep", [])])
    log(f"{len(features)} polygons touch the grid box" + ("" if features else " (outside the product's coverage)"))
    if args.dry_run:
        return
    clipped = terrain.clip_polygons(features, lonlat, S["field"], numeric=False, keep=S.get("keep", []), decimals=S.get("decimals"))
    C.write_json({"type": "FeatureCollection", "bbox": list(lonlat), "source": f"{source.name}, layer {S['layer']}", "field": S["field"],
                  "read": time.strftime("%Y-%m-%d %H:%M"), "features": clipped}, dest)
    unknown = sorted({f["properties"]["code"] for f in clipped} - set(S["classes"]))
    if unknown:
        log(f"WARNING: classes without an entry in sources.seabed_habitats.classes: {', '.join(unknown)}")
    log(f"saved {dest.name} ({len(clipped)} polygons inside the box, {len({f['properties']['code'] for f in clipped})} classes, "
        f"{dest.stat().st_size / 2**10:.0f} KiB)")


if __name__ == "__main__":
    main()
