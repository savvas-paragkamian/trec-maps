#!/usr/bin/env python
"""Sample the grid along the transect path, place the samples and stations, draw the 2D profile."""
import json

from _common import C, parser, setup
from trecmaps import profile as P, sites, terrain


def main() -> None:
    ap = parser(__doc__)
    ap.add_argument("--tables-only", action="store_true", help="write path.json and the tables, draw no figure (new events, the same figures)")
    args = ap.parse_args()
    params, tcfg = setup(args)
    log = lambda m: C.log("profile", m)
    derived, out, stem = C.transect_dirs(params, tcfg)
    points, land, stations = sites.load_path(params, tcfg)
    grid = terrain.load_grid(derived)
    if params["profile"].get("route_around_land"):
        points = P.route_around_land(points, grid, params["profile"].get("route") or {}, log)
    (derived / "path.json").write_text(json.dumps(points, indent=1))
    crs = grid["meta"]["crs"]
    line, _, s0 = P.build_line(points, crs)
    prof = P.sample_line(line, grid, s0, params["profile"]["step_m"])
    land_samples = P.place_land_samples(land, prof, line, s0, crs)
    placed = P.place_stations(stations, prof, line, s0, crs)
    log(f"path {line.length / 1000:.2f} km, {len(prof)} samples every {params['profile']['step_m']:g} m; "
        f"s from {prof.s.min():.0f} to {prof.s.max():.0f} m")
    for m in P.check_profile(prof, placed):
        log(m)
    prof.to_csv(derived / "profile.csv", index=False)
    land_samples.to_csv(derived / "land_samples.csv", index=False)
    placed.to_csv(derived / "stations.csv", index=False)
    if args.tables_only:
        return log(f"wrote the tables in {derived.name}/ (no figure)")
    png = out / f"{stem}_profile.png"
    P.plot_profile(prof, land_samples, placed, params, tcfg, png, png.with_suffix(".pdf"))
    log(f"wrote {png} and .pdf")


if __name__ == "__main__":
    main()
