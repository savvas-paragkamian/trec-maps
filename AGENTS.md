# AGENTS.md — project memory for trec-maps

Read this first. README.md is the user guide; this file holds the rules, decisions and
gotchas, and a dated log of the work (requests quoted verbatim).

## Purpose

Python map scripts for TREC transects: land-sea profile maps from Copernicus GLO-30 (land)
and EMODnet Bathymetry (sea), with ESA WorldCover and Copernicus Coastal Zones 2018 as land
cover, as 2D profiles and forge3d 3D blocks, for all 114 LSI sites of
the data exports (115 transects with the Anavyssos zoom). Pilot: Anavyssos (041-03)
with Tara stations TE_176 and TE_177. Owner: Savvas Paragkamian (EMBL CPP fellow, TREC soil
metagenomes); the sibling repository `trec-coastal-microbiome` (R, targets) holds the
analysis pipeline and the per-transect 2D maps.

Since 2026-11-30 the repository also holds a second, separate workflow: Europe overview maps of a
per-sample archaea table (MAG counts, 16S share), see "Europe maps" under Decisions.

## Hard rules

- **TREC data never go to git**: `data/*` is ignored except `data/README.md`; no coordinates or
  sample tables in `config/` (transects are defined by site IDs, read from the xlsx at run time).
  Publication of TREC data needs the consortium's consent.
- **Network only in `scripts/0*_get_*.py`** (through `trecmaps/fetch.py`): `--dry-run`, write
  `<file>.part` then rename, skip files that exist. `trecmaps/` never downloads anything.
- **Conda from free channels only**: `conda-forge`, `bioconda`, `nodefaults`, strict priority,
  as in `trec-coastal-microbiome`. The environment lives in conda's envs dir, never inside
  this Dropbox folder. forge3d comes from PyPI (pip section), 1.52.0 is the verified version
  (updated from 1.44.0 on 2026-11-30 at the user's request; the Anavyssos final render is identical).
- **No `Co-Authored-By: Claude` lines** in commits or PRs. The user commits and merges.
- Keep it small ("less is more"): eight modules, eight scripts, two YAML files for the transects,
  plus one module, two scripts and one YAML file for the Europe maps. Nothing hard-coded in
  `trecmaps/` that belongs in `config/params.yml` (or `config/europe.yml`).
- The Europe maps stay apart from the transect workflow (the user: "make this separate from the rest
  of the workflow"): their own config, scripts and output folder, not part of `make maps` / `make all`.
  `europe.py` may use `render`, `compose`, `fetch` and `config`; nothing of the transects imports it.
- Do not name a data source that was not verified; the citations in `params.yml` are the ones to use.

## Layout

```
config/params.yml, transects.yml     every tunable; transects by site ID
trecmaps/config.py                   YAML loading, --set overrides, hex colours, the ID-first output names, JSON read/write (.gz)
trecmaps/sites.py                    exports (pickle-cached) -> sites, land positions (shore_distance), stations (cable_out), auto transects, path points
trecmaps/fetch.py                    the download helper (HEAD size, .part, 404 = ocean tile), the COG window reader, the JSON GET for the map service
trecmaps/schematic.py                the sampling-concept figure (symlog distance axis, two vertical scales, tubes, cones, boats)
trecmaps/terrain.py                  grid box (UTM auto, cell cap), tile names, DEM/WorldCover windows, WCS request, Coastal Zones polygons (cut, burnt onto the grid), land/sea merge, build_grid
trecmaps/profile.py                  polyline, sea routing of marine legs, sampling, sample/station placement, checks, the 2D figure
trecmaps/render.py                   forge3d tiled render (from crete3d), albedo ramps, camera -> pixel projection
trecmaps/compose.py                  keyed background, vignette, Page (matplotlib in pixel space), furniture
scripts/00..30                       thin CLIs (00-03 download); scripts/_common.py adds the repo root to sys.path, applies transect overrides, lists transects
config/europe.yml                    the Europe maps: table columns, layers, metrics, extent, bar and spike settings
trecmaps/europe.py                   the table -> per-site layers, Natural Earth land, the bar map (box placement, leaders), the spike grid, render and page, the layer spike map (rows on trays, vector spikes)
scripts/04_get_basemap.py, 40_europe_maps.py   the basemap download; the maps (--metric, --style bars|spikes|layers, --quality preview|final|print, --recompose, --set)
data/raw, data/derived/<t>, output/<id>   <t> = the transect name (thrace_lsi_1), <id> = the name of its figures (042-01_thrace)
data/raw/naturalearth, data/derived/europe, output/europe   the Europe maps
```

## Decisions

- **Transect path** = inland end (inland-most sample + 50 m) -> shoreline sample -> stations in
  the order of `marine_sites`, with optional waypoints. For Anavyssos the TE_176 -> TE_177 leg
  would cross the HCMR cape and the cape west of it, hence two waypoints south of them; the
  path is a V (TE_176 lies east of the shoreline, TE_177 10 km west). `s` is the distance along
  that path, 0 at the shoreline, negative inland; land samples sit at `s = -shore_distance`.
- **Sampling depths** of the Tara stations come from `cable_out` in the event attributes; the
  sheet's `Depth range (m)` is "0-3" for nearly every marine sample and is not used. Water depth
  per station: the site's `bathymetry` attribute (sounder values as fallback).
- **Grid**: first EPSG:2100 (the user's default for Greek maps; EPSG:3035 is what the R pipeline
  uses), 10 m cells, margins 2.5 km north / 1.5 km elsewhere around the path's box. Anavyssos:
  1337 x 638 cells, 0.85 M, far under forge3d's limit (about 7 M cells). Since the all-transects
  round the CRS is the path's UTM zone (`grid.crs: auto`, Athens = EPSG:32634/32635) and
  `grid.max_cells` (6 M) coarsens the cell for very wide boxes (none needed it so far).
- **Land/sea merge**: land = GLO-30 > 0.5 m minus components < 8 cells; sea floor = EMODnet
  (cubic, land set to nodata first) capped at -0.5 m, ramped to the cap over 6 cells from the
  shoreline. The grid agrees with the recorded station depths within 1.5 m (TE_176 -9.2 vs
  -8.6, TE_177 -129.6 vs -131).
- **3D style**: one block seen from the south at a low angle (camera azimuth 180°, elevation
  20°, fov 21°; the zoom 175°/22°), so it reads as a section through the coast rather than a
  map: the cut front wall shows the sea floor profile, the exaggerated depth is seen side-on.
  The first version at 170°/38° looked like a 2D map, which the user rejected. Sun 125°/35°,
  exaggeration 3 on land. Path and stations are drawn after the render by projecting world
  points with the camera (vector overlay in the PDF). The land started hypsometric and is
  WorldCover now; the sea started as a flat depth tint and is a post-processed water surface.
- **2D figure**: three panels on one distance line: the land transect in detail with its own
  vertical scale (the inset it replaced overlapped the sea floor), then the nearshore (metres)
  and the offshore (kilometres) sharing one elevation/depth axis; zone labels only where they fit.
  The ground under the sea floor is brown (`colors.sea_floor`, it was blue-grey and the section
  read as all water) and is filled under the whole line with the land drawn on top: a land/sea
  mask alone leaves a white wedge in every step where land turns to sea (wide in the schematic's
  linear zone). The water stops one sample into the land, so land below sea level stays dry
  (Texel 2's polder, Split 4; it was painted as water). The last panel ends `end_padding_frac`
  after the last station; the land panel widens to the inland-most sample (it hid Asko 2's 805 m,
  Barcelona 4's 400 m, Helsingor 2's 3 km) and then labels only the zones that take 5% of it.
  Sample labels are measured once drawn: one that overlaps a sample marker or an earlier label
  moves up (Ancona 2, Lesina 1/3, St Andrews 2 had "inland"/"transition" printed over each other,
  Thrace 1, Naples 2, Bilbao 1 a marker on a label).
- **3D block as a solid**: the grid is rimmed with two cells (`render.block.pad_cells`): one at
  the edge heights, then the base depth, so the heightfield drops into cut walls of one colour
  (with a single ring the wall blended the edge cells' land cover from top to bottom: vertical
  streaks). The walls are brown ground (`cut_face_color` #7d6450). Below sea level the floor is
  tinted by its true depth in post-processing (`render.water`, from the depth AOV and the
  camera); rays that enter under sea level through the front and hit the floor behind make the
  water column in cross-section, and the wall pixels (the `cut` mask: albedo within 0.005 of the
  wall colour, so no other albedo may come that close) keep their brown. Until 2026-11-11 the
  walls were tinted too, and the whole front read as water. A sea-level line runs along the front
  wall and a vertical axis in metres stands outside the front-left corner (steps coarsen above
  `axis.max_ticks`). Depths are exaggerated `exaggeration * sea_exaggeration_factor` (3 x 2 = 6),
  land x3, both stated in the legend; without the factor the shelf break read as flat. Both
  shrink when the block is taller than `max_block_height_frac` (0.25 since 2026-11-11, it was
  0.45) x the plate's shorter side, floored to one decimal: 26 transects (Anavyssos x2.1, Kotor 1
  x1.6, Calabria 1 x1.1, Bergen and Psatha x1). The nearshore zoom uses a shorter water
  depth scale (8 m) because its bay is under 10 m deep.
- **Sea colours**: the floor albedo is a sand-to-dark-brown ramp (like sea-floor relief models), the
  water body a depth ramp from turquoise (0-5 m) to deep blue (160 m+, `render.water.color_stops`),
  and the surface veil a pale blue; the floor shows through the shallows and fades under the blue
  offshore (`max_alpha` 0.78 keeps some relief visible). Waves are long gentle swells (520-90 m,
  slopes 0.03-0.01) with a soft ripple field; the first, shorter and steeper set was called harsh.
- **Water surface** (`render.water_surface`, `render.water.surface`): per pixel, the ray's crossing
  of sea level inside the block is the surface point and the hit below it the floor; the floor is
  displaced a little by the wave slope (refraction), faded to the water colour by its true depth,
  then veiled by a semi-transparent surface (`base_alpha` plus Fresnel) whose brightness follows
  the wave tilt towards the sun, amplified (`wave_shading`, a mirror reflects a sky gradient, so
  a few degrees of tilt are a lot) with white added on crests. Waves: four directional swells
  (260-40 m, slopes 0.05-0.02, from about 200°) plus a smoothed random ripple field; the nearshore
  zoom scales the wavelengths by 0.3. Sun glints were tried and dropped: with the sun and the
  camera both near 35° elevation the mirror direction never meets the sun.
- **Schematic** (`schematic.py`, after the TREC "sampling concept" figure in the design PDF): one
  section on a symmetric-log distance axis (linear within 20 m of the shoreline), so the
  20-255 m soil positions and the 1.2 / 12 km stations sit side by side; two stacked axes with
  their own vertical scales (elevation above, depth below); WorldCover classes as a ribbon on
  the land surface; soil tubes (green) and sediment tubes (orange) on the ground; water samples
  as cones at `cable_out` depth plus the land site's 0-3 m shoreline water samples; a boat per
  Tara station; the Inland / Coastal transition zone / Offshore band. Labels are measured once
  drawn (`_clear_of`): a land label over another moves up, one over the y axis opens to the right
  (Roscoff 2's "shoreline 168 m" covered a tick label); a station label over another tries the
  other side of its boat, then moves up (Naples 2, Pisa 1/4, Villefranche 1 were unreadable); the
  legend is `loc="best"`, which keeps the upper right unless labels are there (it avoids texts).
  A band beyond the axis is skipped (no "Offshore" when the last station is under 1 km: Bergen 1,
  Salamina had the word cut at the figure edge), a band too narrow for its name is unlabelled.
- **Land cover**: ESA WorldCover 2021 (the layer of the R repository), read as a window of the
  3-degree AWS COG, nearest-neighbour onto the grid, legend colours softened in HSV (0.72/0.96
  for 2D as in R, 0.55/0.92 under the path tracer), water class in the sea colour. The 3D block
  uses it by default (`render.albedo.land_mode: landcover`); `hypsometric` is the fallback.
- **The other Athens transects** (2026-11-02): `psatha` (041-01 + TE_172), `salamina` (041-02 +
  TE_173), `thoriko` (041-04 + TE_178, one waypoint south of the headland east of the marina),
  `schinias` (041-05, no station within 40 km: the path continues `profile.sea_extension_m` =
  2 km offshore along the transect bearing). The camera azimuth is `auto`: the seaward bearing of
  the land transect (inland -> shoreline), snapped to 90° so the front wall is a plate edge
  (Anavyssos, Thoriko, Schinias 180°; Salamina 0°; Psatha 270° by snapping, overridden to 295°
  with exaggeration 1.5 and a higher camera because 576 m peaks wall the bay). The sun follows
  the camera (`offset_from_camera_deg` -55). The camera distance also fits the plate's depth and
  the block's height (`fill_vertical`), which deep plates like Salamina's needed.
- **Side view** (`--view side`, `block_<quality>_side`): the plate-edge bearing that lays the path
  (first point -> last point) out along the viewer's right, chosen by `render.side_view_azimuth`:
  score = |left-to-right fraction| + 0.5 if it runs land -> sea + a penalty for a camera on the
  land side of the coast (its front wall would cut the land, not the sea floor). A plain "turn
  90° from the seaward bearing" sent the long axis of the east-west plates (Anavyssos, Thoriko)
  into the depth, a tall narrow strip. Result: Psatha 0°, Salamina 90°, Schinias 270° (turned,
  land left / sea right); Anavyssos and Thoriko 180°, their front view, which already runs
  TE_177 -> shore and shore -> TE_178 left to right, so `block_final_side` repeats it there.
  `render.side_overrides` and the beside-the-pin labels apply only when the view is turned.
  `camera.side_azimuth_deg` in a transect's `render` overrides the choice. The soil label tries
  beside the markers (turned or crowded views), above them, then below them, and takes the first
  spot inside the frame that covers no label drawn before it (station labels, the axis and its
  title), else above, shifted inside the frame. Riga 1 side ran off the left edge, Galway 2 side
  covered TE_076, Anavyssos touched TE_176. A station label that would leave the right edge goes
  to the left of its pin (Pisa 4 side). A label still off the frame is logged as a WARNING.
- **TE_178 depth**: the site export says 22 m (sounder 22-35 m) but EMODnet has 76 m at the site
  position; the labels show both (`profile.floor_label`) whenever they differ by more than 25%.
  `check_profile` ignores the first 50 m off the shoreline (beach cells in a 30 m DEM).
- **Nearshore zoom** (`anavyssos_nearshore`): 041-03 + TE_176 only, 5 m cells, smaller margins,
  camera 175°/22°, exaggeration 3, as per-transect overrides in `transects.yml`.
- **Sea floor where EMODnet is silent** (the shallow bay, about 12 000 cells in the zoom):
  a distance-weighted slope from the shoreline cap to the nearest known depth, then a 40 m
  Gaussian over the sea floor (`grid.bathy_smooth_sigma_m`). Before that the nearest-neighbour
  fill produced flat terraces that the 3D render showed as shelves. This floor is modelled.

- **All transects** (2026-11-02): the two exports the user named hold every LSI site (114, 20
  countries) and every Tara station (188); the site table is derived from their `Site ...`
  columns (no separate site export any more). `transects.yml` keeps the hand-made Athens
  entries and an `auto` rule: every other LSI site becomes `<alias lower-cased>`, with its
  *related* Tara stations (`Site related sites`) within 20 km, nearest first, at most two; if
  none is that close, the nearest station within 10 km (`max_unrelated_km`; 20 km pulled
  La Tremblade 1 to a station behind a peninsula); else no station and the 2 km offshore
  extension (13 sites: Baie de Veys 2, Texel 2, Sylt 1, Klaipeda 1-2, Tallinn 2, Southampton
  1-2, Ferrol 2, Porto 1, Cadiz 3, Malaga 1, Barcelona 3, La Tremblade 1). Distance beats the
  relation because the relation is wrong in places (Barcelona 1/2 and Banyuls 1/2 list each
  other's stations, 100 km away). `auto.overrides` tweaks a generated transect in place (wider
  margins for 12 whose sea route left the box); an explicit entry with the same `land_site`
  replaces it. `build_grid` rebuilds when the box changed and the get-scripts re-fetch a
  window that falls short of it. The grid CRS is the path's UTM zone (`grid.crs: auto`); the DEM is read as a
  window of the GLO-30 COG like WorldCover (full tiles would be gigabytes in Dropbox); the
  WorldCover classes other than water count as land (`grid.landcover_as_land`, for polders and
  flats under the 0.5 m threshold); samples without `shore_distance` (Galway 1 shoreline,
  Faro 1 inland) take the zone's nominal distance; the block's exaggerations shrink when it
  would be too tall for its plate (`render.max_block_height_frac`, see the 3D block above:
  Bergen's fjord at x6 was a tower); a station without a `station_name` is titled by its
  alias only (`profile.station_title`); the soil label moves beside its markers when a
  station pin is close (Bergen, Roscoff 2). `make all Q=<quality>` runs every transect in
  sequence (one GPU render at a time), `make maps T=<name>` one of them with both views.
- **Sea routing** (`profile.route_around_land`, `profile.route_around_land` in `profile.py`): the
  first batch had 55 transects whose straight marine legs crossed land (peninsulas, islands,
  flats). A leg with land cells on it (ignoring the first 50 m off the shoreline) is replaced by
  the shortest route through sea cells: Dijkstra (scipy csgraph) on the land mask reduced to
  50 m cells and dilated by 100 m, retried without the dilation when a channel is too narrow
  ("hugging the shore"), endpoints snapped to the nearest sea cell within 1.5 km, the route
  simplified to a few waypoints, given up when it is longer than 5 x the straight leg or
  leaves the grid box (then the straight leg stays and `check_profile` warns; the fix is a
  waypoint or wider margins in `auto.overrides`). A route that follows the grid edge is
  logged as such (Tallinn 1 got 5 km margins for it). A station-less transect whose 2 km
  offshore leg hits land turns its bearing by up to 45°, or, with land all round (an estuary,
  a ria: La Tremblade 1, Ferrol 1), ends on the nearest sea cell. `s` along the profile is
  then the sailed distance; the subtitle keeps the straight distance to the station. The
  routed path is `derived/<t>/path.json`, read by the schematic for the shoreline-water
  position. Outcome of the batch: 45 legs routed in the default boxes, 7 more with 5 km
  margins; still crossing land (no sea route in the box, or a channel the land masks close):
  Baie de Veys 1 (TE_007 behind the Carentan flats), Banyuls 2, Bilbao 2 (TE_086 in the
  Abra), Helsingor 1, Thrace 4 (a lagoon site), La Tremblade 1 (the Seudre estuary, under
  100 m wide). Their profiles show land on the marine leg; they need hand-set waypoints.

- **Output names** (2026-11-20, the user: "rename all output with the id first. like 042-1_thrace",
  "make the plots name also start with this id prefix and then the profile.png"): the figures and
  their folder start with the land site's ID, `output/042-01_thrace/042-01_thrace_profile.png`
  (`config.output_stem`: site ID + the transect name without `_lsi_<n>`; the ID carries that number,
  checked for all 109 generated transects; the real IDs have two digits, 042-01). The Athens
  entries: `041-03_anavyssos`, `041-03_anavyssos_nearshore`, `041-01_psatha`, ... The transect names
  (`thrace_lsi_1`) stay the keys of `transects.yml`, `auto.overrides`, `data/raw` and `data/derived`;
  `--transect` and `T=` take either name (`config.load_transect`).
- **Coastal Zones** (2026-11-20, the user: "add the coastal zones in both profile and 3d maps"): in the
  user's vocabulary "coastal zones" is the Copernicus Coastal Zones 2018 land cover / land use layer
  of `trec-coastal-microbiome` (71 classes, `CODE_5_18`, 10 km inland plus the sea); the TREC sampling
  zones (shoreline, coastal, transition, inland) are "steps" there and were in the profile already.
  - Source: the EEA's public map service of the layer, no key (the CLMS download needs one), as
    `scripts/get_coastal_zones_windows.R` does in the R repository. `03_get_coastal_zones.py` asks for
    the ids of the polygons touching the grid's lon/lat box, reads them 300 per request as GeoJSON
    with `maxAllowableOffset` 0.00002 degrees (2 m), cuts them to the box with shapely and saves
    `data/raw/coastal_zones/cz_2018_<t>.geojson.gz` with the box as `bbox` (re-fetched when the grid
    box grows). Polygons over 50 000 ha (the sea: one or two basin-wide polygons per transect) are
    fetched one at a time and kept in `_big/`, so a sea is downloaded once for all its transects.
  - Grid: `terrain.read_polygons` burns the codes onto the grid by cell centre, the largest polygon
    first, and gives cells within two cells of a polygon the nearest class (slivers of the
    generalised outlines; 76 cells of 827 000 at Anavyssos). `grid.npz` holds `coastal_zones` (int32
    codes, 0 = none), `grid.json` the file name and the classes' shares of the land; `build_grid`
    rebuilds a grid whose recorded Coastal Zones file differs from the one on disk. The other layers
    of a rebuilt grid are identical (checked on Anavyssos).
  - Profile: `profile.csv` has `coastal_zone`; a strip at the foot of every panel
    (`profile.coastal_zones_strip_frac`) is coloured by the class along the path, with a legend at the
    top right in the order the path meets the classes (read row by row; fewer columns when it would
    reach the subtitle). Without the layer the figure is as before.
  - 3D block: `render.albedo.land_mode: coastal_zones` colours the land by class (`render.land_layer`:
    Coastal Zones, else WorldCover, else the hypsometric ramp); the legend lists the classes over 1% of
    the land, at most `legend_max_classes` (12), in columns as wide as their labels. The sea is the
    rendered water as before.
  - Schematic (the user, the same day: "add coastal zones also on the schematic"): a band of the classes
    along the path between the section and the Inland / Coastal transition zone / Offshore band
    (`schematic.coastal_zones_band`, a height ratio), each segment named where the name fits (the
    symlog axis gives the land segments room) and the same legend as the profile at the top right
    (`profile.class_legend`, `profile.draw_class_strip`). The WorldCover ribbon on the land surface stays.
  - Colours are the product's legend, read from the map service's renderer (`sources.coastal_zones.classes`),
    softened in HSV like WorldCover; the labels are the product's, shortened by hand to fit a legend.
    Several legend colours are nearly the same (beaches, dunes, sparse vegetation; open sea and coastal
    waters; natural forest and plantations share one), hence the hairlines between the runs of the strip.
  - The grid's land (DEM, WorldCover) and the Coastal Zones coastline differ by a cell or two, so a strip
    of the block's land carried a sea class (coastal waters, lagoons, estuaries, inlets, open sea): over
    1% of the land in 37 of the first 73 transects, which put "coastal waters" in half of the land
    legends and a cyan outline round the lagoon shores (Klaipeda 1, Porto 1). `render.land_layer` now
    gives a land cell of the `sea_classes` the nearest other class within `shore_fill_m` (50 m). Land
    that the layer calls sea further out keeps the sea class (flats and bars: 6.8% of the land at
    Cadiz 3, 2.4% at Thrace 1; 5 of the 73 still list a sea class). The grid's `coastal_zones`, the
    profile strip and the schematic band keep the layer as it is. The block legend's shares are
    counted on the painted classes, no longer read from `grid.json`.
  - The blocks of the earlier batches (WorldCover on land) are kept as `<id>_block_<quality>[_side]_worldcover`
    with their render caches (`render_*_worldcover.npz`), so `--tag _worldcover --set
    albedo.land_mode=landcover --recompose` redoes their pages.

- **Europe maps** (2026-11-30, the user: "a reproducible script for Archaea MAGS count, 16s rel abundance
  european maps (basic map LAEA, whole europe) for all transects (site name) for stacked for biomes ... a plain
  map first, no tilt, with labels. and then try a map like the turkiye.webp population density. make this
  separate from the rest of the workflow and use the newly added data tsv"). The references are loose files in
  the repository root, ignored by git: `image.png` (tilted stacked bars for 38 areas, the layer legend) and
  `turkiye.webp` (a population-density spike map by Milos Popovic, the author of forge3d).
  - Table: `data/Archaea_SingleM_abundance - Trec_Sample_info.tsv`, 2 249 samples. `Site name` is the LSI site
    a sample belongs to, also for the Tara stations (`Site ID` TE_xxx); 116 names = 114 LSI sites plus
    `Civitavechia` and `North Scotland`, two Tara stations without an LSI site. `transect number` is the
    position: 0 = Tara station, 1 = nearest the shore, 3 = inland (median 69 / 139 / 272 m from the shoreline
    water sample, checked). Columns 22 on are a side table of the sheet (soil sums per site) and are not read;
    the duplicate `Site name` header there becomes `Site name.1` in pandas. `#N/A` and `no data` are missing.
  - Layers, base to top (the order of `image.png`): soil 3, soil 2, soil 1, sediment, seawater 1 (LSI
    shoreline water), seawater 0 (Tara). Helsingor 2's soil 4 is pooled with soil 3 and Tallinn 1's sediment 2
    with the sediment (logged at each run); the agent's choice, not the user's.
  - `archaea_singlem` (the user, the same day: "add the SingleM relative abundance maps too"): the column
    `Archaea SingleM Relative Abundance`, the mean per layer like `archaea_16s`. It is the archaeal share of
    archaea + bacteria (the two SingleM columns add up to 100 in every row, checked); 23 samples have none.
  - Metrics: `mag_count` sums a layer's samples (as the sheet's own table does: the soil sums agree for all
    114 sites, bar Helsingor 2's soil 3: 12 there, 18 here with the pooled fourth position), `archaea_16s` takes the mean. The bar stacks the layers; the spike is the sum of the layers for
    a sum and the mean of the layers for a mean (a sum of percentages is not a percentage). Both choices are
    the agent's and are stated on the figures.
  - Plain map (`bars`): the sites of an area (site name without `_LSI_<n>`, 43 areas) stand side by side on
    one baseline at the area's centroid, numbered, the name below. `europe.place_boxes` puts the largest
    first and moves a box that would cover another, the scale or another area's place out in rings (25 km
    steps, 24 directions) to the nearest free spot; a moved area gets a dot at its place and a leader line to
    its bars or its name, which may not cross another area's bars or texts, as no box may sit on a leader.
    About 8 areas move. Bars at the true site positions overlap hopelessly (sites of an area lie 2 to
    260 km apart, a bar is 26 km wide on the page).
  - Colours: the hue families of `image.png`, stepped apart with the dataviz skill's validator until the
    neighbours in the stack pass (colour-blind separation 13, normal vision 15.9). The original soil 2 / soil 1
    pair was under the normal-vision floor. The pale layers are under 3:1 against the sea, hence the hairline
    round each bar; white hairlines separate the segments (0.25 pt: a count of 1 is 3 px tall).
  - Spike map (`spikes`): a 2 km grid of the extent, floor 0, land a 14 km slab, a spike `(1 - r/R)^1.7` per
    site with its apex on the centre of the site's cell (the exact height), neighbours merged by maximum,
    coloured by the height through a ramp that is linear in the value. The tracer works in kilometres
    (`europe.WORLD`). The sea is rendered as a floor for the shadows and then replaced by the page colour
    times the shading (`europe.key_floor`), so the land stands on the page. Camera from the south at 44°,
    sun high (60°) for short soft shadows; the first try at 42° threw shadows longer than the spikes.
  - Layer spike map (`layers`, the user the same day: "create another one with spikes, now each layer has each own
    color and spike for all transects. also increase the resolution for print level"): the bar map in the spike
    map's view. Per site six spikes side by side, soil 3 on the left to seawater 0 on the right, in the layers'
    colours; the sites of an area in one row on a tray (a pale pad at the slab's height, so a row stands level on
    land and at sea), numbered and named below. A spike is one layer's value (max 98 MAGs, 18.4%), nothing is
    stacked. `europe.layer_scene` reuses `place_boxes` on the ground: a row keeps free the ground its tallest
    spike hides behind it (height x cos / sin of the camera's elevation) and the ground its texts take (page
    pixels through the camera's scale). forge3d renders the land and the trays only; the spikes are drawn in the
    page as shaded facets (`spike_solids`, the far spikes first, each spike whole) and their shadows as one flat
    shape on the trays' plane along the render's sun. Reasons: a 7.5 km spike is under four 2 km grid cells, and
    a mesh comes out unlit (see Gotchas). The spikes are vectors in the PDF.
  - Placement order (`place_boxes`): six orders are tried (the largest first, sweeps from each side, the smallest
    first), a box that finds no spot goes first in another round, and the order with the smallest sum of squared
    moves wins. One fixed order left Roscoff or Lorient without any spot, or sent Roscoff to northern Spain.
    The layout can differ a little between quality presets (text sizes round differently), so a render cache is
    stamped with its grid and `--recompose` renders again when the trays moved.
  - Print size: `spikes.quality.print` is 7680 x 5760 px (65 x 49 cm at 300 dpi), 64 tiles, 65 to 80 s per map.
    The 2 km cells are 0.25 mm on such a print.
  - Web size (the user, the same day: "make the equivalent for web res"): `spikes.quality.web` is 1920 x 1440 px
    for the 3D maps, PNG only (`pdf: false`), and with `bars_dpi: 144` the bar map is drawn again on the same
    page at 144 dpi (1872 x 2066 px) as `europe_<metric>_bars_web.png`; the other presets leave the bar map's
    name and its 300 dpi alone. 0.46 to 0.71 MB per file. Texts scale with the frame, so the site numbers of
    the layer spike map are about 8 px tall there: readable, no larger.
  - Basemap: Natural Earth 5.1.2 countries, 1:50m, as GeoJSON from the project's GitHub repository at the tag
    `v5.1.2` (verified 2026-11-30, 2.9 MiB); no shapefile reader in the environment. Greenland is left out
    (`basemap.exclude`): its coast only touched the north-west corner as specks.

## Gotchas

- forge3d (1.52.0, Metal; the same held in 1.44.0): `sun_azimuth_deg` is counter-clockwise (pass 360 - bearing); hard
  512 MiB per call; tile sizes must be frame / 2^k; `min_frames >= 2`; `earth_model="flat"`
  needs `refraction_model="none"`. The depth AOV is the **ray distance** (verified: median
  rendered / projected = 1.0003 with `render.world_to_pixel`), NaN on misses.
- forge3d's 512 MiB budget counts the grid and the tile: 5.5 M cells (1 750 m over Europe) pass with
  800 x 600 tiles and fail with 960 x 720 ("terrain PT exceeds the memory budget", 560 MB), hence 2 km cells
  for the spike map. The albedo AOV comes back within 0.001 of the albedo given, not equal to it: a mask on
  a colour needs a tolerance (the spike map's floor weight is 1 up to 0.004 and fades to 0 at 0.03).
- A triangle mesh (`mesh_vertices`, `mesh_indices` of `hybrid_render_terrain_reference`, 1.52.0) is traced, with
  the right depth AOV and shadows on the terrain, but not lit: it comes out black with the albedo AOV (0.7, 0.7,
  0.8), whatever the winding. It is slow as well: 40 000 triangles cost 24 s per tile call. The SDF builder has
  spheres, boxes, cylinders, capsules, tori and planes, no cone. Tried for the layer spike map and dropped.
- The plate is centred on the origin, column -> +X, row -> +Z, height -> +Y, in metres
  (`spacing = cell`); `render.grid_to_world` relies on this.
- EMODnet `emodnet:mean` holds elevations: negative at sea, positive on land (up to 469 m in
  the Anavyssos box). `terrain.read_bathy` drops `>= 0` and flips the sign only when a grid has
  no negative value at all. The WCS answers EPSG:4326 only; request on the native 1/960° grid.
- The bathymetry extract is cut to the grid box, so a changed path (waypoints) can leave it too
  small: `01_get_bathymetry.py` re-fetches when the saved file does not cover the box and
  `build_grid` refuses to run with a short one.
- DEM and WorldCover windows were fetched again on every run (242 "does not cover" lines in the
  2026-11-11 batch log), for two reasons: `fetch.read_cog_window` rounded the window to the nearest
  pixel, up to half a pixel short of the box (now rounded outward), and GLO-30 tiles start half a
  cell off the whole degree, so a window at a tile edge is always that much short of the nominal
  extent (`terrain.window_is_short` now allows one cell). Most windows saved before the fix pass the
  test; one more than a cell short is read again once.
- A window that falls short used to be deleted before the new one was read, and every read error
  was logged as "no tile ... (an all-ocean tile is not published)": on 2026-11-20 a network error
  at Calabria 1 removed its DEM window and the grid step failed. Now the old file stays until the
  new one is saved (`fetch.read_cog_window(refresh=True)`) and only a 404 counts as a missing
  tile; any other read error stops the script.
- GLO-30 is a surface model (buildings, trees); `grid.land_smooth_sigma_cells` can soften it.
  The DEM at the 041-03 site is 1.9 m where the site export says 7 m (the site point is on the beach).
- xlsx exports: title in row 1, header in row 2 (`pd.read_excel(header=1)`); attribute columns
  are JSON lists of `{attribute, value, unit}`. The marine export (29 118 rows) takes 11 s to
  parse, so `sites.read_export` caches each export as a pickle in `data/derived/_cache`
  (invalidated by the xlsx mtime). `Site type` is `LSI` or `TARA`; the marine export's "site"
  name is misleading, it is a sample export too. Helsingor 2 has a terrestrial sample 3 km
  inland, so its land path is 3 km long.
- pandas refuses `rows.loc[mask, float_col] = <empty string series>`: fill a float column with
  `fillna(series.astype(float))`, never with a masked assignment of a mapped series.
- `stations.csv` stores the cast depths as `d1;d2`; a one-cast station comes back from pandas as a
  float, so `profile.casts_of` accepts numbers too (the first renders had no depth markers).
- The shoreline water samples (0-3 m) sit where the filled floor is only 0.5 m deep; the schematic
  draws that marker no deeper than half the local floor depth.
- Symlog axes: label positions near the panel edges are decided in display space after
  `fig.canvas.draw()`; zone-band labels sit at the visual midpoint, not the arithmetic one.
- Water tint: a first version scaled by the ray's path length through water was invisible at these
  exaggerations; depth under the hit point is what reads. `render.pixel_rays` is the inverse of
  `world_to_pixel`, so hit points come from `origin + dir * depth`.
- Wave shading: a Lambert term on 3° wave slopes changes brightness by under 1% (invisible), a
  gain of 8 was a blotchy mess with blown crests; 3.5 with `base_alpha` 0.22 reads as water. The
  ripple field is sampled with cubic splines on a grid of a quarter of its scale; linear sampling
  on a coarser grid showed as a dotted moiré. Check the sea on 1:1 crops of `block_final.png`,
  the 1600 px preview hides all of this.
- Symmetric padding keeps the real cells' world X/Z unchanged (plate centred on the origin), so the
  overlay projection needs no offset; only Y changes with the sea factor (`render.world_y`).
- Page furniture: credits and the symbol key sit top right (sky); the legend row at the bottom left
  must clear the front wall, hence `fill` 0.84 and `target_shift_north_frac` -0.10 for the main
  block (negative lifts the block in the frame). That was not enough for about 20 transects (the
  axis labels ran into the land-cover title, Calabria 1's wall covered the sea legend), so
  `make_camera` now lowers the camera until the base corners project above
  `camera.max_bottom_frac` (0.74 of the frame height), stepping back when the block's top would
  rise above `min_top_frac` (the top estimate is the bounding box, so it is conservative).
- `make_camera` target shifts are camera-relative ("north" = away from the camera, "east" = to its
  right); a sign slip here dropped the block onto the legend once. The vertical axis stands at the
  block corner nearest the camera, moved towards it and to the viewer's left (`front_left_corner`),
  so its labels stay on the background for diagonal views too; the sea-level line follows the edge
  nearest the camera (`front_edge`).
- The cut walls of the raw path-traced render show faint horizontal striations and, on long walls
  seen side-on, a faint lens-shaped shading just under sea level (Faro 3 side). Both are in forge3d's
  raw output (`render_final*.npz`), not from the water post-processing; not fixed.
- Shallow sandy floors mixed with turquoise read grey-beige until the water tint was made stronger
  in the first metres (`depth_scale_m` 8, `max_alpha` 0.85).
- EEA map service of Coastal Zones (ArcGIS Server 12.1, a MapServer layer): 2 000 features per answer,
  an id list (`returnIdsOnly`) has no limit; `quantizationParameters` and `resultType=tile` do not cut
  a polygon to the extent (tried: the whole 1.45 M vertices came back); `maxAllowableOffset` 0.00002
  leaves 800 000 vertices of the Mediterranean coastal-waters polygon (15 MiB of GeoJSON, 4 MiB
  gzipped on the wire, 12 s); a failed query is a 200 answer with an `error` member (`fetch.get_json`
  tries again). Cutting such a polygon to the box with shapely takes 0.02 s.
- zsh does not split an unquoted `$var` into words: a test loop with `set -- $spec` ran nothing and
  said nothing. Write the commands out, or loop over one word.
- Dropbox: `PYTHONDONTWRITEBYTECODE=1` in the Makefile, `*conflicted copy*` ignored, no venv here.
- Timings (M1 Max): preview 1600x900 x 6 frames about 1 s; final 3840x2160 x 64 frames about 12 s (plus a few seconds for the page).

## Verify

```bash
make check                                   # forge3d 1.52.0 gpu True
make list                                    # 115 transects (6 explicit + 109 generated); 15 s the first time (xlsx -> pickle cache)
python scripts/10_build_grid.py --force      # prints z range, land fraction, station depths vs recorded
python scripts/20_profile_2d.py              # "leg ... routed through N waypoints", "marine legs stay at sea", station depth checks
python scripts/30_render_3d.py               # "median rendered/projected = 1.000x" and "path: 100% visible"
make all Q=preview                           # every transect, about 40 min; failures land in output/failed.txt
make europe Q=final                          # "116 bars in 43 areas", "names on 16 areas", "474 spikes ... in 43 areas", no "no free spot" WARNING; 90 s (Q=print: 6 min, Q=web: 30 s)
```

## Status and next steps (2026-11-30)

- Europe maps (2026-11-30): 24 figures in `output/europe/`, eight for each of `mag_count`, `archaea_16s` and
  `archaea_singlem`: bars (and `_web`), spikes (`_final`, `_print`, `_web`) and layer spikes (`_print`, `_web`),
  reviewed by eye. Open points, none asked for yet:
  - The user has not seen the figures; the layout, the pooled positions and the two totals are the
    agent's choices (see Europe maps under Decisions).
  - The spike map names 16 areas; the land is cut straight at the frame in Russia and North Africa.
  - Every map places its areas independently, so an area can stand in a slightly different spot on each.
  - Layer spike map: 12 (MAG counts) and 9 (16S) areas stand off their place on a leader line; neighbouring
    spikes of a site overlap at the base, the nearer drawn over the farther; a spike's shadow is drawn on the
    trays' plane also where it falls on the sea.
- forge3d is 1.52.0 in the conda environment and in `environment.yml`. Only Anavyssos was rendered
  again with it (identical); the other transects keep their 1.44.0 figures.
- Nothing of 2026-11-30 is committed (7 files changed, 4 new). `render.render_plate` gained an optional
  `camera` argument; the Anavyssos final render is still identical.
- The transect maps are as they were on 2026-11-20:

- Every transect has final figures from the 2026-11-20 runs: ID-first names, Coastal Zones in the
  profile, the schematic and both block views. All 115 transects have the layer (none fell back
  to WorldCover) and `output/failed.txt` is empty.
- Nothing of 2026-11-20 is committed: the changes are in the working tree (17 files and the new
  `scripts/03_get_coastal_zones.py`); the figures and data are ignored.
- All 115 transects were reviewed on contact sheets on 2026-11-20 (profiles, schematics, blocks,
  side views). New with the Coastal Zones layer, left as they are:
  - Blocks whose land legend still lists a sea class (land that the layer calls sea further than
    `shore_fill_m` from another class): Cadiz 3 (coastal waters, 6.8% of the land), Thrace 1 (2.2%),
    Galway 3 (1.7%), Split 2 (1.5%), Asko 2 (1.3%), Ferrol 2 (lagoons, 1.3%).
  - The legend of the profile and the schematic is not checked against the panels. The largest has
    12 classes in four rows (Baie de Veys 1, Kristineberg 3) and fits.
  - The WorldCover blocks of the earlier batches (`..._worldcover`) take 1.2 GB in `output/` and
    their render caches 2.0 GB in `data/derived/`; delete them when they are no longer wanted.
- Left as they were on 2026-11-11:
  - Marine legs over land, need hand-set waypoints in `auto.overrides` (see Sea routing):
    Baie de Veys 1, Banyuls 2, Helsingor 1, Rostock 1, Sylt 2, Roscoff 3, Thrace 4,
    Kristineberg 3, Bilbao 2, La Tremblade 1, and Asko 3 (land at 150-250 m off the shoreline).
    After a waypoint: `make maps T=<name> Q=final` (the windows re-fetch if the box grew).
    `check_profile` warned for 38 transects on 2026-11-20: these 11, and 27 with a few points
    on land within 170 m of the shoreline (beach cells).
  - Flats and filled floors near 0 m (EMODnet near 0 or tidal flats): Sylt 1/2, Klaipeda 1,
    Lorient 3, Roscoff 1/3, Porto 1, La Tremblade 1, Southampton 1, Baie de Veys 2, St Andrews 1;
    possibly Porto 2, Lorient 1, Villefranche 1 (seen on the sheets only).
  - Schematic: the "shoreline water 0-3 m" cone sits in the land body where the DEM is land at
    its position (Bergen 1/2, Texel 1/2, Pisa 2, Malaga 2, Sylt 1, Roscoff 2, Kristineberg 1,
    Calabria 2, Thrace 2, Turku 1, Split 2); Lorient 3's shoreline water lies 1 km out, at the
    station. Close cast depths print over each other (Pisa 4: 99.8, 100, 101, 102.3 m).
  - Data quirks: Ancona 2's inland position is 2.3 km from the shore with a shore distance of
    205 m; TE_178 recorded 22 m vs 76 m in EMODnet (labelled).
  - Kotor 1 station labels over the mountains; Psatha's soil and TE_172 labels touch; in the
    Sylt 2 and Banyuls 2 schematics land spikes on the marine leg cross the station label.
  - Whether the 2 km offshore extension is wanted for the 13 station-less transects.
- Candidates for deletion in `data/`: the two older exports (`TREC_sample_data_export.xlsx`,
  `TREC_sample_data_athens_marine_metagenome.xlsx`) and the four full GLO-30 tiles in
  `data/raw/dem` (57 MB); nothing reads them.
- Possible follow-ups the user has not asked for: a contact-sheet of all 115 blocks, an index
  page listing transects with their stations, EPSG:3035 for a pan-European overview map.

## Log

### 2026-11-02 — repository created, Anavyssos pilot

Request: "based on ~/projects/crete3d, trec-coastal-microbiome/, /Users/talos/Dropbox/10_projects/BIAS-II/spilaio-angiti/map-angitis.
I want this repo to be a map scripts repository with conda (miniforge4, only with channels like the
trec-coastal-microbiome) for 3d maps with forge3d. This will be a python based repo. I want profile
maps of athens along of DEM and then bathymetry data of EMODNET. Do a pilot first with one transect
for 3d. check the other repos and read their memory and agent and readme."

Choices confirmed with the user: pilot Anavyssos + TE_176 + TE_177; 3D as a terrain block with the
transect overlaid (not a ribbon); the environment created with the existing miniconda3 from the
Miniforge-style `environment.yml` (no Miniforge installed; the current release is still named
Miniforge3, there is no Miniforge4); Copernicus GLO-30 from AWS as the DEM.

Done: environment, config, the six modules and five scripts, downloads for Anavyssos (one GLO-30
tile, a 161 x 70 EMODnet extract), the merged grid, `profile.png/.pdf`, `block_preview` and
`block_final` with the overlay. Not done: the other four Athens transects (041-01, -02, -04, -05;
add entries to `transects.yml`), a ribbon/section 3D style, GitHub remote and first commit (the user's).

### 2026-11-02 — schematic figure, land cover, sample depths in 3D, nearshore zoom

Request: "now take a look at screenshot. Create a similar one with real data. you can crop/log
transform the x axis of the distance in order to move closer the LSI with the ocean samples. Also
add the land cover data as in trec-coastal repo. And the 3d also show the depth of the sea samples
all in one map. Recap: make another 2-3 figures based on instuctions"

The screenshot is the TREC "sampling concept" figure (Box 2 of the design document). Done:
`scripts/02_get_landcover.py` (WorldCover window), land cover in the grid, the profile tables and
the 3D albedo with a class legend; `scripts/21_profile_schematic.py` and `trecmaps/schematic.py`;
pins with sea level, sampling depth and sea floor per Tara station in the 3D block; the
`anavyssos_nearshore` transect with per-transect overrides; the nearshore sea-floor blend and
smoothing. Figures: `output/anavyssos/schematic`, `output/anavyssos/block_final` (land cover +
pins), `output/anavyssos_nearshore/block_final` and `schematic`. Final renders take about 12 s.

### 2026-11-02 — profile overlap, depth in the 3D block

Request: "fix the profile.png ovelapping maps. Again the 3d doesnt have a z axis for depth fo the sea
like the terrain with dem in the block_preview."

Done: the land-transect zoom became the first panel of `profile.png` (own vertical scale, no
overlap); the 3D block became a solid with cut walls, a depth-tinted water body (also on the walls),
a sea-level line, a vertical axis in metres and twice the vertical exaggeration below sea level;
credits and the symbol key moved to the top right. Both transects re-rendered (`block_final`).

### 2026-11-02 — water surface

Request: "the water is not visible. Can you add something like atransparency and wavy texture to
visualise depth beter?" then "is it ready?"

Done: `render.water_surface` (semi-transparent wavy surface at sea level with depth attenuation,
refraction and amplified wave shading; settings under `render.water.surface`, nearshore override
`wave_scale: 0.3`), the sea legend bar shows the veiled colour, both `block_final` recomposed from
the cached renders. Tuned on 1:1 crops: the first two settings were invisible and then far too harsh.

### 2026-11-02 — section view

Request: "the angle and azimuth is also an issue: make the block view closer to profile view because
now it is more like a 2d map."

Done: camera from the south at 20° (zoom 22°) instead of 38°, fill and target shift retuned so the
axis and the legend clear the taller front wall, the soil-transect label moved above the inland-most
position. Both `block_final` re-rendered.

### 2026-11-02 — sea colours

Request: "the waves are harch, make them a lot more smouth and add a slight blueish color to the sea.
make the seacolor from tirquaz to deep blue based on depth and the seaflor dark brown like the 3d
models of seafloor."

Done: brown sea-floor albedo, depth-ramped water colour (`color_stops`), bluish surface veil, long
smooth swells with a softer ripple field; both `block_final` re-rendered (the floor colour is baked
into the render).

### 2026-11-02 — the other Athens transects

Request: "move to the other Athens transects like anavyssos"

Done: `psatha`, `salamina`, `thoriko`, `schinias` in `transects.yml`; `sea_extension_m` for a
transect without a station; auto camera azimuth from the land transect with a tied sun and a
distance that fits the plate's depth; the axis and the sea-level line placed by azimuth; the
recorded-vs-EMODnet depth note in the labels; the Thoriko waypoint; stronger shallow-water tint.
Downloads: GLO-30 tiles N38E023, N37E024, N38E024; EMODnet and WorldCover windows per transect.
All six transects have profile, schematic and block figures.

### 2026-11-02 — side view

Request: "make also a version of each 3d map that has the transect from left to right in all transects."

Done: `--view side` in `30_render_3d.py` (Makefile `V=side`), `render.side_view_azimuth`,
`render.side_overrides`, label placement beside the pin for turned views; `block_final_side`
rendered for all six transects (Anavyssos and Thoriko: the front view, see Decisions).

### 2026-11-02 — all transects

Request: "based on TREC_sample_data_export-all-MetaBGT and
TREC_site_data_export_all-sites_marine_matagenome . do the maps for all transects. one by one to
limit gpu usage"

Done: the two exports replace the three old ones (`paths`), sites derived from them, the `auto`
transect rule (109 generated + 6 explicit), UTM grids, DEM windows, WorldCover in the land
mask, nominal shore distances, the block-height cap, station titles, the soil-label rule,
`make list | maps | all`. Checked by eye on Roscoff 2 (Atlantic, two stations, 90° camera) and
Bergen 1 (fjord, 250 m deep at 600 m). Batches (2026-11-02/03): `make all Q=preview` for every
transect (115, none failed; 55 had marine legs over land, which led to the sea routing, the
wider-margin overrides and the 10 km rule for unrelated stations), then `make all Q=final`:
230 final renders at 9 s each, every transect has profile, schematic, `block_final` and
`block_final_side` (PNG + PDF). Still crossing land (see Sea routing): Baie de Veys 1,
Banyuls 2, Helsingor 1, Rostock 1 (its offshore end), Sylt 2 and Roscoff 3 (tidal flats
counted as land on the last stretch), Thrace 4, Kristineberg 3, Bilbao 2, La Tremblade 1.
Not reviewed: most of the 109 generated figures were only spot-checked (Roscoff 1-2, Bergen 1,
Tallinn 1, Texel 2, Naples 2, Barcelona 2, Kotor 1, Aarhus 1, Sylt 2, Helsingor 2); label
collisions near short legs (Naples 2) are left for per-transect overrides.

### 2026-11-11 — review of all maps, lower exaggeration, brown ground, room after the last station

Request: "check the repo rigorously, 3 times. And review the maps for mistakes. reduce the
exaggeration of vertical in cases. also in vertical profile leave some space on the right after
the sample point. change the color of the bottom of the see to brownish because it looks like it
is all sea. make it simple edits" then "show me a few of the new maps"

Done:
- Exaggeration: the block-height cap went from 0.45 to 0.25 of the plate's shorter side.
  26 transects are now below x3, for example Anavyssos x2.1, Kotor 1 x1.6, Bergen and Psatha x1.
- Brown ground under the sea floor: the 2D figures use `colors.sea_floor` #a98b68, filled under
  the whole line. The 3D walls use `cut_face_color` #7d6450 and are no longer tinted as water.
- Room after the last station: `end_padding_frac` 0.04 in the profile, 0.05 in the schematic.
- Fixed in the three checks:
  - The white wedges at land/sea steps.
  - The land panel hiding samples beyond the path.
  - The vertical streaks on the block walls (now a two-cell rim).
  - Blocks over the legend row (`max_bottom_frac`).
  - Axis steps not in the coarsening list.
  - Dead code (`waterline`, `water_tint`, `tick_dx`).
- Fixed after the full batch:
  - Labels off the frame in the side views: Riga 1's soil label and Pisa 4's TE_132 label.
  - Soil labels over station labels: Galway 2 side (TE_076), Anavyssos (TE_176).
  - Water painted over polders in the profile.
  - Overlapping labels in the profile land panel and the schematic, with the legend moved off them.
  - "Offshore" printed at the figure edge.
  - Lorient 3's shoreline-water label cut off.
- Batch: `make all Q=final`, 115 transects, none failed. Then all 230 blocks were recomposed
  from the cached renders and all 2D figures redrawn. Logs:
  - `output/batch_final_2026-11-11.log`
  - `output/recompose_2026-11-11.log`
  - `output/redraw2d_2026-11-11.log`
- Every figure was reviewed on contact sheets. What is left is under Status.

### 2026-11-15 — two slides: tools and data

Request: "check this repo for the maps. make two slides in odp for the tools used and the data summaries" then
"change the style to use Liberation Sans, and make style simple like standford" then "take a look at my
presentation ~/Downloads/2026-11-16-lab-meeting-bork-savvas_final and change the style accordingly.
not fancy staff, simple"

Done: `output/slides/trec-maps_tools_data.odp` (ignored, like all of `output/`), two slides in the
style of the lab-meeting deck (an ODP without extension in ~/Downloads, 62 slides; slides 50-51
after "Maps" were empty): `output/slides/make_slides.py <deck> <out.odp>` clones the deck's "Maps"
slide (master "Default", two outline columns, Liberation Sans, black on white), fills the bullets,
keeps only the deck's styles and the pictures they use, then `soffice --convert-to odp` normalises
it. "Maps: tools": libraries per step, the Anavyssos block and profile on the right. "Maps: data":
land 114 LSI sites (3,680 soil, 1,248 sediment, 7,179 shoreline water samples), sea 188 Tara
stations (21,939 water samples), open data (GLO-30 30 m, EMODnet 115 m, WorldCover 10 m),
115 transects (20 countries, 98 with stations). Numbers from the exports and
`data/derived/*/grid.json|stations.csv`. Two earlier versions (python-pptx, then a Stanford-like
style with charts) were replaced; the pooled land-cover chart was dropped with them.

### 2026-11-20 — ID-first output names, Coastal Zones in the profile, the block and the schematic

Request: "1. rename all output with the id first. like 042-1_thrace. 2. make the plots name also
start with this id prefix and then the profile.png. 3. major: add the coastal zones in both profile
and 3d maps. Before acting check all the repo and memory etc" then "add coastal zones also on the
schematic". During the first batch: "kill", then "stop", then "continue".

"Coastal zones" was read as the Copernicus Coastal Zones 2018 layer of `trec-coastal-microbiome`,
not the TREC sampling zones. The reading is the agent's; it was stated to the user, who went on
with the schematic request.

Done:
- Output names: `config.output_stem`, `output/<id>/<id>_<figure>`. The existing folders and
  figures were renamed, the WorldCover blocks to `..._worldcover`. `--transect` and `T=` take
  either name.
- Data: `scripts/03_get_coastal_zones.py` (the EEA map service, no key), `terrain.read_polygons`,
  `coastal_zones` in `grid.npz` and `coastal_zone` in `profile.csv`. 115 files, 30 MB in
  `data/raw/coastal_zones`, 23 MB of it the 15 basin-wide sea polygons in `_big/`.
- Figures: a class strip and legend in the profile, a class band and the same legend in the
  schematic, the block's land coloured by class with a legend of the classes over 1% (at most 12).
- Found in the review and fixed: a strip of the block's land along the shore carried a sea class
  (the shore fill of 50 m, see Coastal Zones under Decisions).
- Fixed on the way: the DEM and WorldCover windows fetched again on every run, and a short window
  deleted before its replacement was read (both under Gotchas).
- Runs, one render at a time, in the order of `make all`:
  - `output/batch_final_2026-11-20.log`: 68 transects (Anavyssos to Faro 3), stopped by "kill".
  - `output/redraw_schematic_2026-11-20.log`: the 71 schematics drawn again with the band.
  - `output/batch_final_2026-11-20b.log`: Cadiz 1 and 2, stopped by the agent to add the shore fill.
  - `output/batch_final_2026-11-20c.log`: the other 45 transects (Cadiz 3 to Thrace 6), then the
    blocks of the first 70 again with the shore fill. Calabria 1 failed on the deleted DEM
    window and was run again at the end.
- Every figure was reviewed on contact sheets. What is left is under Status.

On "kill" the agent stopped the batch but went on with other work, and the user had to type "stop".
Both words mean: halt every job and all follow-up work, report the state, wait for "continue".

### 2026-11-30 — forge3d 1.52.0, Europe maps of the archaea table

Request: "check the repo, agents, claude etc. First update the the forge3d to the latest version in the conda
env. The I wnat a reproducible script for Archaea MAGS count, 16s rel abundance european maps (basic map LAEA,
whole europe) for all transects (site name) for stacked for biomes. check the image.png. I want a plain map
first, no tilt, with labels. and then try a map like the turkiye.webp population density. make this separate
from the rest of the workflow and use the newly added data tsv"

Done:
- forge3d 1.44.0 -> 1.52.0 (`pip install` in the `trec-maps` environment, pin in `environment.yml`). The
  Anavyssos final render is identical to the cached 1.44.0 one (every pixel and depth value), the
  calibration line still reads 1.0004.
- The Europe workflow: `config/europe.yml`, `trecmaps/europe.py`, `scripts/04_get_basemap.py`,
  `scripts/40_europe_maps.py`, `make basemap | europe`. Figures: `output/europe/europe_<metric>_bars` and
  `europe_<metric>_spikes_final` (PNG + PDF) for `mag_count` and `archaea_16s`; tables in
  `data/derived/europe/<metric>_sites.csv`.
- `/*.webp` joined the ignored loose files of the repository root (`turkiye.webp` is a third party's image).

"Stacked for biomes" was read as the six layers of `image.png`'s legend (biome x position), "all transects
(site name)" as one bar per value of the table's `Site name` column. Both readings are the agent's.

Found on the way: 1 750 m cells exceeded forge3d's memory budget at final size (2 km now); a mask on the
exact floor albedo missed every pixel by 0.0004 (both under Gotchas); with the first placement rule a moved
area's leader line ran through its neighbour's bars and one area found no free spot at all.

### 2026-11-30 — layer spike map, print size

Request: "create another one with spikes, now each layer has each own color and spike for all transects. also
increase the resolution for print level"

Done: `--style layers` (`europe.layer_scene`, `plot_layer_spikes`, `layer_spikes` in `europe.yml`) and the
`print` quality preset (7680 x 5760 px). Figures: `europe_<metric>_layer_spikes_print` and, at the same size,
`europe_<metric>_spikes_print` (PNG + PDF). "Each layer its own colour and spike" was read as six spikes per site,
side by side; "print level" as 300 dpi at about A2. Both readings are the agent's.

Tried and dropped: the spikes as a forge3d mesh (unlit, 24 s per tile). Changed on the way: `place_boxes` tries
several orders (the bar maps were drawn again: 10 and 1 areas on leader lines instead of 9 and 7), leader lines
end on a row's tray or name, the render cache is stamped with its grid.

### 2026-11-30 — web size

Request: "make the equivalent for web res"

Done: the `web` preset (`make europe Q=web`, 30 s): `europe_<metric>_spikes_web.png` and
`europe_<metric>_layer_spikes_web.png` at 1920 x 1440 px, `europe_<metric>_bars_web.png` at 1872 x 2066 px, no
PDFs. "Web res" was read as about 1920 px wide, and "the equivalent" as all three map styles; both are the
agent's readings. Found on the way: a one-pixel line, a shade darker than the page, along the plate's edge in
the 3D maps (edge pixels are part floor, part the engine's grey backdrop); `europe.key_floor` now gives one
more pixel round the plate to the page, and the print and final maps were composed again with it.

### 2026-11-30 — SingleM

Request: "add the SingleM relative abundance maps too"

Done: the metric `archaea_singlem` in `europe.yml` and its eight figures (`europe_archaea_singlem_*`: bars,
bars_web, spikes final / print / web, layer spikes print / web). The titles and the unit ("% of archaea +
bacteria") are the agent's wording. No code changed.
