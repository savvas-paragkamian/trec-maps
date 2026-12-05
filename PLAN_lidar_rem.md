# Plan: lidar terrain and a relative elevation model (REM) for the TREC transects, pilot on four sites

Status (2026-12-06): plan only, on the branch `lidar-rem`. Nothing is implemented, downloaded or committed;
waiting for the go-ahead.

## Context

Request: "make a plan to download this 3DEP lidar DEM and REM for improvemnt of the maps".

- **What "this" is (my reading, nothing was attached):** forge3d's own examples `examples/platte_rem_forge3d.py`
  and `colorado_rem_forge3d.py`. They take a 1 m USGS 3DEP lidar DEM from the 3DEP image service, build a REM
  (the DEM minus a water surface interpolated by inverse distance from elevations sampled along the river lines)
  and show it as a colour plate with shaded relief.
- **3DEP cannot be used:** it covers the United States only, so none of the 114 TREC sites. You chose national
  open lidar terrain models instead, with GLO-30 kept where none exists.
- **Your other choices:** the REM is the height of the land above the nearest water surface (sea, lagoon,
  estuary, river). It is used for two new products, a top-down REM plate per transect and a table for
  `trec-coastal-microbiome`. The existing grid and figures (profile, schematic, blocks) are **not** changed.
  Pilot: Texel 2, La Tremblade 1, St Abbs 1, Roscoff 2.
- **Why it helps:** GLO-30 is a 30 m surface model (trees, buildings). It puts St Abbs' sediment position on a
  31 m cliff top and cannot show a polder, a dune ridge or a marsh creek. Lidar at 0.5 to 1 m can.

## What was verified today (read-only test requests, no key needed)

| Pilot | Source | Access | Test window |
|---|---|---|---|
| Texel 2 | AHN `dtm_05m`, 0.5 m, EPSG:28992, CC0 | WCS 2.0.1 `service.pdok.nl/rws/ahn/wcs/v1_0`, server-side scaling | 2 km at 2 m: 94% valid, -2.2 to 13.1 m |
| La Tremblade 1, Roscoff 2 | IGN LiDAR HD terrain model, layer `IGNF_LIDAR-HD_MNT_ELEVATION.ELEVATIONGRIDCOVERAGE.LAMB93`; RGE ALTI (`ELEVATION.ELEVATIONGRIDCOVERAGE.HIGHRES`) as fill | WMS `data.geopf.fr/wms-r`, `image/geotiff` float32, at most 5010 px a request | both towns: 100% valid in both layers |
| St Abbs 1 | Scottish lidar phase 3, `NT96NW_50CM_DTM_PHASE3.tif`, 0.5 m, EPSG:27700 | 5 km GeoTIFF tiles on the open bucket `srsp-open-data`, internally tiled with overviews, so a window can be read like GLO-30 | 1 km at the village: 100% valid, 0 to 57.5 m |

Things the tests showed that the code must handle:
- The French answer carries no CRS tag: the georeferencing is written from the request.
- AHN has no data on water and under buildings (6% of the Texel window); nodata is 3.4e38.
- Each source has its own CRS, nodata value and height datum.

Not verified yet: the licence and citation wording of the French and Scottish products, and the height datums
(expected: NAP, NGF-IGN69, Ordnance Datum Newlyn). Both are read from the product metadata in step 1, before any
citation goes into the config (repository rule: no unverified source is named).

## State of this machine (needs your action or consent, step 0)

- `/mnt/data/projects/trec-maps` is a clean clone at `650b591` with an empty `data/` and no `trec-maps` conda
  environment. GPU: AMD Radeon RX 6400 class with Vulkan; forge3d has only been run on the Mac (Metal).
- The data are in the Dropbox copy `/mnt/data/cloud/Dropbox/10_projects/TREC-embl/trec-maps` (exports, 127 MB
  `data/raw`, 5.5 GB `data/derived`, 2.9 GB `output`).
- **That Dropbox copy has newer uncommitted work** in 7 files (`AGENTS.md` with three more log entries of
  2026-12-05, `README.md`, `config/params.yml`, `config/transects.yml`, `scripts/30_render_3d.py`,
  `trecmaps/compose.py`, `trecmaps/terrain.py`), changed at 23:08 to 23:17 today. I will not write there.
  The plan keeps out of those files' way: the new workflow has its own config, module and scripts.
  `AGENTS.md` and `README.md` are edited last, after that work is committed and pulled here.

## Steps

### 0. Prerequisites
1. `make env`, then `make check` (expect `forge3d 1.52.0 gpu True`). If the GPU is not usable here, steps 1 to 5
   still run (`--prepare-only`); only the plate render moves to the Mac.
2. Copy into the clone's `data/` (git-ignored): the two exports named in `params.yml` and `data/raw/`
   (Coastal Zones polygons and GLO-30 windows; 127 MB). `data/derived` and `output` are not needed.
3. `make list` prints 115 transects.

### 1. `config/rem.yml` (new, the only config of this workflow)
- `box`: `margin_m: 1250` around the land positions (inside every transect's grid box, so the saved Coastal
  Zones file covers it), `cell_m: 2`, `max_cells: 4000000`.
- `sources`: tried in order; the first whose `extent` holds the box and whose window has data wins, later ones
  fill empty cells. Per source: `kind` (`wcs`, `wms` or `tiles`), `url`, `coverage` / `layer` / tile pattern,
  `crs`, `res_m`, `nodata`, `max_px`, `datum`, `citation`. Pilot entries: `nl_ahn`, `fr_lidarhd`, `fr_rgealti`,
  `sct_phase3`.
- `water`: the Coastal Zones codes that count as water (81100 to 84200), which of them are tidal and take
  `sea_level_m` (0 = the datum's zero), `k_nearest: 8`, `idw_power: 2`.
- `plate`: colour ramp and its stretch (`low_scale_m: 0.35`, clip at the 99th percentile, as in the forge3d
  example; a separate colour below 0 for land under the water level), water colour, sun (from the north-west),
  exaggeration, camera field of view, `quality` sizes.
- `table`: `radius_m: 5`.

### 2. `trecmaps/fetch.py` (the only place that goes online)
Same conventions as today: `--dry-run`, `<file>.part` then rename, skip a file that exists, the existing
`USER_AGENT`.
- `get_coverage_window(...)`: WCS 2.0.1 GetCoverage with `subset` and `scalefactor`, GeoTIFF.
- `get_wms_window(...)`: WMS GetMap as float GeoTIFF, split into requests of at most `max_px`, CRS and transform
  written from the request.
- `read_cog_window(...)`: two optional arguments, `box_crs` (the window is given in the raster's CRS, not only
  lon/lat) and `res_m` (decimated read through the overviews). Existing callers are unchanged.

### 3. `scripts/05_get_lidar.py` (new)
- `--transect`, `--dry-run`: picks the source for the transect's REM box, saves
  `data/raw/lidar/<source>_<transect>[_<tile>].tif`, logs the share of valid cells.
- `--survey`: for every transect, which configured source covers its box (nothing downloaded). This becomes the
  coverage list for the rollout.

### 4. `trecmaps/rem.py` (new, no network)
- `rem_box(params, cfg, land)`: the box from the land positions, with `terrain.metric_bbox`.
- `source_for(cfg, lonlat)`, `osgb_tiles(box)`: which source, which Scottish 5 km tiles.
- `read_dtm(...)`: the windows onto the box with `terrain.read_dem(paths, bbox, "average")` (it already merges
  several files, later ones filling empty cells).
- `water_mask(...)`: `terrain.read_polygons(cz_path, bbox)` and the water codes. An empty lidar cell inside a
  water polygon is water; any other empty cell (a building) is filled from its neighbours
  (`terrain.nearest_fill`) and marked `filled`.
- `water_levels(...)`: per connected water body (`scipy.ndimage.label`): tidal classes take `sea_level_m`;
  an inland body takes the low percentile of the lidar heights on it, or on its bank where it is empty.
- `water_surface(...)`: at every land cell the inverse-distance mean of the levels of the `k_nearest` water-edge
  cells (`scipy.spatial.cKDTree`); also the distance to, and the class of, the nearest water.
- `build_rem(...)`: REM = terrain minus that surface; negative values are kept (land below the water level, the
  Texel polder). Saves `data/derived/<t>/rem.npz`, `rem.json`, `rem.tif` (terrain, REM).
- `sample_table(...)`: one row per land sample of the site, read at its event coordinates.
- `rem_albedo(...)`, `top_down_camera(...)`, `plot_plate(...)`: the figure.

### 5. `scripts/50_rem.py` (new)
`--transect`, `--quality preview|final`, `--prepare-only`, `--recompose`, `--set`.
1. Build the REM (no GPU), log: source, datum, terrain range, share filled, water bodies and their levels, REM
   percentiles, each land position's lidar height beside its GLO-30 height.
2. Write the table `output/<id>/<id>_rem_samples.csv` and add its rows to `output/rem/rem_samples.csv`.
   Columns: sample ID, site ID, transect, context, zone, shore distance, `elev_lidar_m`,
   `elev_lidar_r5_median_m`, `rem_m`, `water_level_m`, `water_dist_m`, `water_class`, `elev_glo30_m`, `source`,
   `source_res_m`, `datum`, `filled`. No coordinates.
3. Render the plate `output/<id>/<id>_rem_<quality>.png/.pdf`: `render.render_plate` with the REM colours as
   albedo and a camera passed in (straight above the centre, north up, narrow field of view). Page with
   `compose.Page` and `compose.draw_furniture`: title, credits (the source's citation), the REM colour bar,
   a scale bar (`render.nice_length`), the land positions as the three triangles of the blocks
   (`page.sample`, `page.sediment`, `page.shore_water`) placed with `render.grid_to_world` and
   `render.world_to_pixel`, a note with the datum, the cell size and the exaggeration.

### 6. Makefile and documents
- `make lidar T=`, `make rem T= Q=`. Not part of `make maps` or `make all`.
- `README.md`, `data/README.md`, `AGENTS.md` (layout, a "REM" block under Decisions, the rule that this workflow
  stays apart like the Europe maps, gotchas found, a dated log entry with the request quoted). Done last, once
  the Dropbox work is committed and pulled.

### 7. Pilot run and review
The four transects at preview, then final. I look at each plate at full size and on 1:1 crops, and at the four
tables, and report what I see before anything else is run.

### 8. After the pilot (only on your go-ahead)
- `--survey` for all 115, then one source entry per country, each verified first. Answered without a key today:
  Flanders (1 m), England (1 m), Spain (5 m), Poland (1 m), Mecklenburg-Vorpommern, Finland (2 m).
  Still to check: Norway, Estonia, Schleswig-Holstein (their services did not list a coverage), Ireland,
  Portugal, Italy, Latvia, Lithuania. Denmark and Sweden need a free account or token: your decision.
- No open lidar that I know of: Greece (Athens and Thrace, 12 transects with the nearshore zoom), Croatia,
  Montenegro. Those transects get no plate and no table rows unless you want a GLO-30 stand-in.

## Files

| File | Change |
|---|---|
| `config/rem.yml` | new |
| `trecmaps/rem.py` | new |
| `scripts/05_get_lidar.py`, `scripts/50_rem.py` | new |
| `trecmaps/fetch.py` | two helpers, two optional arguments on `read_cog_window` |
| `Makefile` | targets `lidar`, `rem` |
| `README.md`, `data/README.md`, `AGENTS.md` | last, after the pull |

Not touched: `params.yml`, `transects.yml`, `terrain.py`, `render.py`, `compose.py`, `30_render_3d.py`,
`environment.yml` (no new package: rasterio, scipy, shapely and pyproj are there).

## Verification

```bash
python scripts/05_get_lidar.py --transect texel_lsi_2 --dry-run   # source nl_ahn, the box, the request; no file
python scripts/05_get_lidar.py --transect texel_lsi_2             # "saved nl_ahn_texel_lsi_2.tif", valid share
python scripts/05_get_lidar.py --transect texel_lsi_2             # "have ..., skipped"
python scripts/50_rem.py --transect texel_lsi_2 --prepare-only    # terrain about -2..13 m, polder REM near or under 0
python scripts/50_rem.py --transect st_abbs_lsi_1 --prepare-only  # the sediment position near sea level, not at 31 m
python scripts/50_rem.py --transect roscoff_lsi_2 --quality final # the plate; "median rendered/projected = 1.000x"
python scripts/05_get_lidar.py --survey                           # 115 lines, the 4 pilots covered
make list && python scripts/20_profile_2d.py --transect texel_lsi_2   # the old workflow still runs unchanged
```
- Table: as many rows as the site has land samples; no empty `elev_lidar_m` inside the coverage.
- Plate: the markers stand on their positions (projection check as in `30_render_3d.py`), the colour bar's
  ticks sit at their values, water bodies are flat and in the water colour.
- `git status`: only the files listed above; nothing under `data/` or `output/`.

## Open points, to settle on the pilot figures

- **Sea level.** The REM's sea is the zero of each country's datum, stated on the plate. Mean sea level differs
  from it by decimetres, and at Roscoff the tide moves 8 m. Tidal flats (11% of Roscoff 2's land) are land in
  Coastal Zones, so they will show as land below the water level.
- **Water bodies come from Coastal Zones 2018** (polygons of 0.5 ha and more, 10 m wide and more). Narrow
  ditches and creeks are not in it, so the Texel polder is measured against its mapped canals only.
- **Inland water levels are modelled** where the lidar is empty on water (AHN): the bank's low heights, a few
  decimetres too high.
- **Cell size.** 2 m cells for a 2.75 km box (1.7 M cells). 1 m is possible with a smaller box
  (`--set box.margin_m=750 box.cell_m=1`), limited by forge3d's 512 MiB.
- **Top-down camera.** The path tracer has only been used with oblique cameras; if a vertical view misbehaves,
  the fallback is an elevation of 89.5 degrees.
- **Table rows** are per sample, keyed by the export's sample ID. Per position would be shorter; say if you
  prefer it.
- Colours, the stretch of the ramp and the exaggeration are mine to propose on the pilot and yours to choose.
