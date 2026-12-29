# trec-maps

Map scripts for the TREC expedition (EMBL, *Traversing European Coastlines*): land-sea
**profile maps** of the sampling transects, built from a DEM on land and EMODnet bathymetry
at sea, as 2D profiles (matplotlib) and 3D path-traced blocks (forge3d). Python only.

Every TREC land-sea transect is a map: the five Athens transects are configured by hand
(`config/transects.yml`), the other 109 LSI sites of the data exports become transects
automatically, paired with their Tara stations (`make list` prints all 115). The Athens entries:

| transect | land site | Tara station(s) |
|---|---|---|
| `anavyssos` (+ `anavyssos_nearshore`, a 5 m zoom) | 041-03, HCMR supersite | TE_176 (1.2 km, 9 m), TE_177 (10 km, 131 m) |
| `psatha` | 041-01, Gulf of Corinth | TE_172 (1.6 km, 77 m) |
| `salamina` | 041-02, Saronic Gulf | TE_173 (0.6 km, 18 m) |
| `thoriko` | 041-04, Thoriko marina | TE_178 (6 km; 22 m recorded, 76 m in EMODnet at that position) |
| `schinias` | 041-05, Marathon | none nearby; the profile continues 2 km offshore along the transect bearing |

The figures of a transect carry the land site's ID first, as does their folder: `<id>` below is
`<site ID>_<transect name without _lsi_<n>>`, for example `output/042-01_thrace/042-01_thrace_profile.png`
for `thrace_lsi_1` and `output/041-03_athens/` for `anavyssos` (the ID carries the site's number; the five Athens entries keep their local names as keys and give `output_name: athens`, their titles are `Athens LSI 1` ... `5`).
`T=` and `--transect` take either name.

| output | what |
|---|---|
| `output/<id>/<id>_profile.png`, `.pdf` | elevation / depth along the transect path in three panels: the land transect in detail (own vertical scale, widened to the inland-most sample), the nearshore in metres and the offshore in kilometres, with TREC zones, soil positions and the stations' sampling depths; water in blue, the ground under the sea floor in brown, some room after the last station. A strip at the foot of every panel shows the Copernicus Coastal Zones 2018 class along the path (beach, dunes, salt marsh, intertidal flats, estuary, coastal waters, ...), with a legend in the order the path meets the classes |
| `output/<id>/<id>_schematic.png`, `.pdf` | the TREC sampling-concept figure with real data: symmetric-log distance axis around the shoreline, ESA WorldCover along the land surface, soil and sediment tubes, water samples at their sampling depths, a band of the Coastal Zones 2018 classes along the path (named in the band where a segment is wide enough, all of them in the legend at the top right), the inland / coastal transition / offshore band |
| `output/<id>/<id>_block_<quality>.png`, `.pdf` | path-traced solid block seen from the south at a low angle (a section through the coast rather than a map): land coloured by its Coastal Zones 2018 class (the legend lists the largest twelve; a strip of land that the layer calls sea takes the nearest other class within `sources.coastal_zones.shore_fill_m`) and sea floor under a semi-transparent, wavy sea surface (the floor fades to the water colour with depth and shows through the waves), brown cut walls (the ground under the sea floor) down to a base depth with the water column in cross-section above them, a sea-level line and a vertical axis in metres at the front corner, the path, the land team's positions as triangles (soil dark, the shoreline sediment orange, the shallow water sampled at the shoreline blue, drawn at the nearest spot where the whole triangle stands on open water) and a pin per Tara station (sea level, sampling depth, sea floor); vector overlay in the PDF. Depths are exaggerated twice as much as land (stated in the legend) |
| `output/<id>/<id>_block_<quality>_section.png`, `.pdf` | the section view: the block is cut along a line from the land transect to the nearest Tara station (`render.section.through`; Anavyssos: through both stations) and seen at right angles to that cut, land on the left. The cut passes 75 m in front of the station and 500 m in front of every land position and the shallow water samples recorded by them (`render.section.station_clearance_m`, `clearance_m`): it is turned about the station by the angle that takes (of two stations about the one that asks for the smaller turn), so the view is not quite square to that line. The land team's positions so stand 500 m into the block, on the ground behind the cut; the station's pin stands just behind the cut face, its part under the surface drawn over the water of the cut (a depth read from a dot across to the axis comes out some metres too shallow, the pin being 75 m further back: the numbers are in the label, and beside the dots on a paper panel). The labels stand on the page above the block, each on a leader line; a scale bar runs along the foot of the cut. The cut is a few hundred metres to some kilometres long, so its grid is resampled from the transect's (heights bilinear, classes nearest) |
| `output/<id>/<id>_block_<quality>[_side\|_section]_paper.png`, `.pdf` | `--paper`: the same view as a panel for a figure: white ground, no title, credits or notes, no line along the path, the axis in metres, texts enlarged (`render.paper.zoom`), cropped to the drawing. Short labels off the block: `soil`, `sediment`, `shoreline water` and the station's id (`TE_067`). A station's pin has no square at its foot: the recorded depth of the sea floor stands under it as a chart sounding (IHO INT 1: sloping figures, whole metres, the decimetre a smaller digit set lower, no unit), and the sampling depths, without the 0 m values, beside their dots in the same notation, upright and in the station's colour. Under the block, on one line: the depth bar, a north arrow lying on the plane of the water (drawn through the camera) and the scale bar. Then the legend in two rows. First a small map of Europe with the site as a red dot (Natural Earth; `make basemap` once) and two keys: the site's name with its LSI id and its country over a table of its soil positions (distance from the shore and altitude in metres, in the soundings' notation; the altitude is the samples' recorded elevation, `render.paper.soil_table`), and the Tara Europa station with its id over the marks of its pin (sea surface, sampling depth, sea floor depth, each as the block draws it) and what the notation means (`12` with a small `5` = 12.5 m). Under them the classes. The PNG has twice the pixels of the page (`png_scale: 2`: sharp texts and lines; the render is enlarged, not finer). The script prints the vertical exaggeration and the sources for the caption. `make paper T=... V=section Q=final` from the saved render, `make papers Q=final J=4` for every section (`F=--habitats` for the version with the seabed habitats, `..._section_habitats_paper`) |
| `output/<id>/<id>_block_<quality>[_side\|_section]_site-reports.png`, `.pdf` | `--site-report`: a more compact paper panel for the site reports (`render.site_report` merged over `render.paper`): the same drawing with fewer words and figures. The land team's labels have a capital (`Soil`, `Sediment`, `Shoreline water`) and a station is labelled with its id (`TE_067`), there are no depth figures (none beside the dots of the sampling depths, which are small, none under the pin, whose foot is bare), no map of Europe, no site name, no table of the soil positions and no station key: the legend is the classes alone, two to a column. `make site-report T=... V=section Q=final` from the saved render, `make site-reports Q=final J=4` for every transect. `--multiple` (`make site-reports-multiple Q=final J=4`) renders, for a transect with two Tara stations, a section whose cut runs to the farther station with both in the block: `..._section_multiple_site-reports`. `--lidar` (`make site-reports-lidar Q=final J=2`, with `F=--habitats` as ever) draws the land of a transect that has a lidar window from it (see Lidar terrain below): the same cut and the same file name, a render of its own |
| `output/<id>/<id>_block_<quality>[_side\|_section][_multiple]_habitats[_paper\|_site-reports].png`, `.pdf` | `--habitats`: a version of any block figure in which the sea, drawn as in every block (floor, water by depth, waves), takes a little of the colour of the seabed habitat under it (EUSeaMap 2025 of EMODnet Seabed Habitats, the MSFD benthic broad habitat types; the product's legend colours). The class is that of the floor under each point of the surface; the sea keeps its lightness and shifts its hue (`render.habitats.strength`, `fade`), so the classes show as patches of tinted water. The water column of a cut and sea the product does not cover (`not mapped`) are as in the other blocks. The ground of the cut faces is one solid light brown in every block (`render.habitats.ground`) and takes, just under the sea floor, the colour of the floor's class along the cut: a thin band that eases into the brown below it and from one class into the next along the cut (`render.habitats.band`). Under a shallow sea the block is drawn with less ground than its render has: down to the deepest floor and half that depth again, at least 30 reference pixels (`render.habitats.underground`; the axis, the scale bar and the depth bar move up with the base). The line of the sea floor in the cut, between the water and the ground, is smooth (`render.habitats.floor_line`: each pixel on it takes ground and water by its share under the line, where the render's wall mask gave whole pixels, a stair). The coastline is drawn as on a nautical chart, a fine solid grey line along the land's edge against the sea proper (IHO INT 1, C1; `render.habitats.coastline`). The classes over 1% of the block's sea stand in the legend beside the land's (`Seabed habitat`), each as a swatch in two halves: the band's colour and the colour the sea over the class has in the picture. Composed from the view's saved render (no new render); needs the transect's extract (`make seabed T=...`, `make seabed-all`). `make site-reports Q=final J=4 F=--habitats` and `make site-reports-multiple ... F=--habitats` for every transect |
| `output/<id>/<id>_block_<quality>[_side]_worldcover.png`, `.pdf` | the blocks of the batches before 2026-11-20, with ESA WorldCover on land. To make one again: `python scripts/30_render_3d.py --transect <t> --quality final --set albedo.land_mode=landcover --tag _worldcover` (add `--recompose` to reuse the saved render) |

## The four levels of output

Since 2026-12-28 every sampling event of the two exports is on a map, and what is handed on lies in four folders:

| level | folder | what |
|---|---|---|
| a) site reports | `output/site_reports/` | the site report of every land site in its final design (the section block with the seabed habitats, lidar terrain where there is some): `<site name>_site-report_<site ID>.png`, `.pdf`, and `..._multiple` for a cut with two stations. Copies of the figures in `output/<id>/`, made whenever one is composed; `make site-reports-collect` copies all again |
| b) interactive | `output/web/` | the web site: every site in its 3D block with every event at its place, the event types as switches, the samples' names as links, four map types (see Interactive 3D blocks) |
| c) event level | `output/events/<event type>/` | `<site name>_<event type>_<site ID>.png`: all the events of one type at one site on the site's block (the nine soil events of a land site on one map, the nets of a station on another). PNG at twice the page's pixels |
| d) composites | `output/composite/` | `<site name>_composite_<site ID>.png`: every event of a block's sites together: a land site's own with those of the Tara station its cut runs to |

An event stands at its own start position. Every row of the event export with a site ID is drawn (5 163 events at
424 sites: 114 LSI, 188 Tara, 75 SMS, 32 AML, 15 Paleocore), with or without samples. The block of a site
(`trecmaps/events.py`): an LSI site has its transect's; a Tara station the block of the transect whose cut runs to
it; every other site (the other stations, SMS, AML, Paleocore: 219) a block of its own, 2.4 km of front cut through
the middle of its events from the land towards the sea (`events.site_block` in `params.yml`; `make list-sites`,
`make site-grids J=3` for their downloads and grids). A triangle marks an event on the ground or on the sea
surface; an offshore event is a pin (a ring at the surface, a line to the floor, a dot at the cable's length where
it has one). An event up to 1.5 km in front of the cut is drawn in the cut face; one outside the block is a hollow
triangle on the block's nearest edge with its distance and direction on a map of the event level, and is left out
of a composite. Over deep water a site's block is drawn flatter (the sea's vertical scale shrinks until the block is
no taller than 0.3 of its front: x0.4 over 2 350 m). Types, labels, colours and marks: `events.types`; the files'
names: `events.names`.

```bash
make event-maps T=st_abbs_lsi_1          # the event-level maps and the composite of the block's sites, from its saved render
make event-maps-all J=3                  # every block (334); a job takes about 5 GB of memory: J=3 on a machine of 32 GB
make web-all J=3                         # then the web site (its notes show the composites)
```

## Site-report maps with seabed habitats: a description

The figures of `make site-reports Q=final J=4 F=--habitats` (and `make site-reports-multiple ... F=--habitats`),
described for a reader outside this repository. The text below stands alone, so it can be pasted as the
description of a deposit of the figures.

3D land-sea section maps of the sampling transects of the TREC expedition (EMBL, Traversing European
Coastlines), with seabed habitats. There is one figure for each of the 115 land-sea transects: the 114 land-sea
interface (LSI) sites in 20 European countries, and a nearshore zoom of Athens LSI 3. A figure is a 3D block of
the coast, cut along a line from the land transect to the nearest Tara Europa station (at the 17 sites without
a station nearby, to a point about 2 km offshore) and seen side-on. It shows the land sampling, the sea surface
and the water column down to the sea floor in one picture.

How to read a figure:

- Land: the terrain, coloured by its land cover / land use class (Copernicus Coastal Zones 2018).
- Sea: the water is coloured by the depth of the sea floor (the bar under the block) and tinted by the seabed
  habitat under it (EUSeaMap 2025, MSFD benthic broad habitat types). The same classes colour a band along the
  sea floor in the cut face. Each swatch of the legend shows both colours: the band, and the sea over the class.
- Samples: triangles mark the land team's soil positions (dark), shoreline sediment (brown) and shoreline water
  (blue). A Tara Europa station is a pin labelled with its id (TE_067): a ring at the sea surface, a dashed line
  down to the sea floor and, where recorded, dots at its sampling depths.
- The axis at the front corner is in metres above and below sea level, the scale bar runs along the cut, the
  north arrow lies on the plane of the sea, and the grey line is the coastline.

Heights are exaggerated, below sea level twice as much as on land: x3 / x6 in 80 of the 115 figures, less in
those with high relief or deep water (down to x1 / x2). The factors are not printed on the figures. For 70
transects (France, Spain, Portugal, Belgium, the Netherlands, Germany, Denmark, Sweden, Norway, Finland, Estonia,
the United Kingdom and one of the two in Poland) the land is an open terrain model from airborne lidar of the
national mapping agencies (0.4 to 2 m), drawn at cells of 1 to 5 m; for the other 45 (Greece, Italy, Croatia,
Montenegro, Ireland, Latvia, Lithuania, one in Poland), where no such model is open, it is Copernicus DEM GLO-30
(30 m) on a 10 m grid (5 m for the zoom). The sea floor is EMODnet Bathymetry (about 115 m) everywhere; between the
shoreline and the first bathymetry cells the floor is interpolated, not measured. The seabed habitats are a
predictive model on cells of about 100 m, and sea that it does not cover keeps the plain sea colour ("not
mapped" in the legend). A station stands at its site position, and the shoreline water marker stands on the open
water nearest its recorded place. The figures carry no coordinates.

Files: one PNG (about 6 600 x 2 600 px) and one PDF (labels, markers and legend as vectors) per transect, named
by the site's ID, for example 018-01_st_abbs_block_final_section_habitats_site-reports.png. 22 transects with
two stations have a second figure (..._section_multiple_habitats_site-reports), cut to the farther station with
both stations in the block. The figures were made with the scripts of the trec-maps repository (Python; path
traced with forge3d 1.52.0).

Sources: Copernicus DEM GLO-30 (ESA; produced by Airbus/DLR). The lidar terrain models, read as terrain tiles of
Mapterhorn (mapterhorn.com) but for the last two: MNT LiDAR HD and RGE ALTI 1 m (IGN, France, Licence Ouverte 2.0);
MDT50 and MDT02 (CC-BY 4.0 scne.es, Spain); Digital Elevation Models of mainland Portugal (Direção-Geral do
Território, CC BY 4.0); Digitaal Hoogtemodel Vlaanderen II (agentschap Digitaal Vlaanderen, model licence for free
reuse); DGM 1 Schleswig-Holstein (GeoBasis-DE/LVermGeo SH, CC BY 4.0) and DGM1 Mecklenburg-Vorpommern
(GeoBasis-DE/M-V, CC BY 4.0); Danmarks Højdemodel (Klimadatastyrelsen, CC BY 4.0); Markhöjdmodell (Lantmäteriet,
CC0); Terrengmodellar (Kartverket, CC BY 4.0); Elevation model 2 m (National Land Survey of Finland, CC BY 4.0);
Elevation Data Estonia 1 m (Land and Spatial Development Board, its open data licence); LIDAR Composite DTM 1 m
(Environment Agency, Open Government Licence) and LiDAR for Scotland (Scottish Government, Open Government
Licence); Numeryczny Model Terenu 1 m (GUGiK, Poland, open government data); Actueel Hoogtebestand Nederland
(AHN, CC0); MDT LiDAR 1 m (Gobierno Vasco / geoEuskadi, CC BY 4.0). EMODnet Bathymetry Consortium (2024), EMODnet
Digital Bathymetry (DTM 2024), doi:10.12770/cf51df64-56f9-4a99-b1aa-36b8d7b743a1. Copernicus Land Monitoring
Service, Coastal Zones Land Cover/Land Use 2018 (vector), European Environment Agency,
doi:10.2909/205e2db2-4e35-4b1b-bf84-271c4a82248c. EUSeaMap 2025 Broad-Scale Predictive Habitat Map for Europe,
licensed under CC-BY 4.0 from the European Marine Observation and Data Network (EMODnet) Seabed Habitats
initiative (https://emodnet.ec.europa.eu/en/seabed-habitats), funded by the European Commission. ESA WorldCover
2021 v200 (Zanaga et al. 2022, doi:10.5281/zenodo.7254221), used for the land mask. Sampling positions and
depths: TREC data portal (EMBL).

## Setup

A conda environment from free community channels only (`conda-forge`, `bioconda`,
`nodefaults`), the convention of the TREC repositories, so it works with Miniforge or with a
Miniconda whose `.condarc` avoids the Anaconda `defaults` channel. The environment lives in
conda's envs directory, never inside this Dropbox folder.

```bash
CONDA_CHANNEL_PRIORITY=strict conda env create -f environment.yml   # or: make env
conda activate trec-maps
make check          # forge3d 1.52.0 gpu True
```

forge3d renders on the local GPU (Metal on Apple silicon); the 2D profile does not need it.

## Data

Put the two exports of the TREC data portal in `data/` (they are not committed, see `data/README.md`):
`TREC_event_data_export.csv` (`paths.events_csv`: one row per event) and `TREC_sample_data_export.csv`
(`paths.samples_csv`: one row per sample, with the columns of its site). Since 2026-12-28 they are the only
sources of sites, events and samples for the whole pipeline; only rows with a site ID are read. The transects'
positions and stations take the events with at least one sample (`events` in `config/params.yml`); the site
table, the site-to-station relations, a soil position's elevation and the samples' names come from the sample
export. `python scripts/20_profile_2d.py --transect <t> --tables-only` writes a transect's tables without
drawing the profile. Coastal Zones 2018 is cut from the product on disk where it lies
(`paths.coastal_zones_gpkg`), else read from the EEA's map service. Everything else is downloaded by
the get-scripts (the first four per transect; `04_get_basemap.py` belongs to the Europe maps below, and its file is also the locator map of the paper panels):

- **Land:** Copernicus DEM GLO-30; only the window over the grid is read from the 1° AWS
  cloud-optimised tiles (`scripts/00_get_dem.py`).
- **Sea floor:** EMODnet Bathymetry DTM (2024 release, 1/16 arc minute, about 115 m) through
  the WCS service, requested on its native grid for the transect's box (`scripts/01_get_bathymetry.py`).
- **Land cover:** ESA WorldCover 2021 v200, 10 m; only the window over the grid is read from the
  3-degree AWS tiles through GDAL range requests (`scripts/02_get_landcover.py`).
- **Coastal land cover / land use:** Copernicus Coastal Zones 2018 (vector, 71 classes, a strip
  10 km inland of the coastline and the sea in front of it), the layer `trec-coastal-microbiome`
  reads at the sample positions. The polygons that touch the grid box come from the EEA's public
  map service of the layer, no key needed, and are cut to the box
  (`scripts/03_get_coastal_zones.py`, 10 to 500 KiB per transect). The sea is a few basin-wide
  polygons of several MiB; each is fetched once and kept in `data/raw/coastal_zones/_big/`.
- **Seabed habitats** (for the `--habitats` version of the blocks only; nothing is downloaded): EUSeaMap 2025,
  the broad-scale predictive habitat map of EMODnet Seabed Habitats (CC-BY 4.0; polygons from a model on
  cells of about 100 m, the sublittoral only), classified here by the MSFD benthic broad habitat types
  (biological zone x substrate, 27 classes). Download `EUSeaMap_2025.zip` from
  `files.emodnet-seabedhabitats.eu/data/`, unpack it and point `paths.euseamap` in `config/params.yml` at
  the GeoPackage (4.3 GB; default `~/Downloads/EUSeaMap_2025/EUSeaMap_2025.gpkg`). The polygons that
  touch a transect's grid box are cut to the box (`scripts/06_get_seabed_habitats.py`, `make seabed`,
  `make seabed-all`; up to 370 KiB per transect, read with sqlite3 through the layer's R-tree).

## Run

```bash
make list                  # every transect: name, land site, stations, subtitle
make pilot                 # dem, bathy, landcover, coastal, grid, profile, schematic, render (preview) for T=anavyssos
make pilot T=roscoff_lsi_2 # or T=001-02_roscoff, the name of its figures
make maps T=bergen_lsi_1 Q=final   # everything for one transect, both 3D views
make all Q=preview         # every transect one after the other (one render at a time); failures in output/failed.txt
make final                 # 3840 x 2160 block, 64 frames
make final V=side          # the side view: the transect running left to right, land left where possible (block_final_side)
make final V=section       # the section view: the block cut through the land transect and the station (block_final_section)
make paper V=section Q=final   # its panel for a figure, from the saved render (block_final_section_paper)
make sections Q=final J=4  # the section view and its panel for every transect, four at a time; logs in output/logs, failures in output/failed_sections.txt
make papers Q=final J=4    # the paper panel of every section again, from the saved renders (F=--habitats: with the seabed habitats, ..._section_habitats_paper)
make site-reports Q=final J=4          # the compact site-report panel of every section, from the saved renders
make seabed-all J=4                    # the seabed habitat extract of every transect (EUSeaMap 2025; see Data)
make site-reports Q=final J=4 F=--habitats   # the site-report panels with the sea tinted by the seabed habitat under it (..._habitats_site-reports)
make render Q=draft        # 2560 x 1440
python scripts/30_render_3d.py --quality preview --tag _try --set camera.azimuth_deg=200 exaggeration=4
python scripts/30_render_3d.py --quality final --recompose    # reuse the render, redo the page
```

Steps, each a thin script over `trecmaps/`:

| step | script | writes |
|---|---|---|
| 0 | `00_get_dem.py` | `data/raw/dem/glo30_<transect>_<tile>.tif` (the only DEM network code; `--dry-run`, `.part` then rename, skips existing files) |
| 1 | `01_get_bathymetry.py` | `data/raw/bathy/emodnet_mean_<transect>.tif` + `.json` (re-fetched when the grid box grows) |
| 2 | `02_get_landcover.py` | `data/raw/landcover/worldcover_2021_<transect>_<tile>.tif` |
| 3 | `03_get_coastal_zones.py` | `data/raw/coastal_zones/cz_2018_<transect>.geojson.gz`: the Coastal Zones polygons cut to the grid box (`--dry-run` counts them; re-fetched when the grid box grows) |
| 6 | `06_get_seabed_habitats.py` | `data/raw/seabed_habitats/euseamap_2025_<transect>.geojson.gz`: the EUSeaMap 2025 polygons cut to the grid box, from the product on disk (`paths.euseamap`; no network; `--dry-run` counts them; cut again when the grid box grows). Not part of `make pilot` / `maps` / `all`; read by `30_render_3d.py --habitats` |
| 7 | `07_get_web_vendor.py` | `data/raw/web_vendor/`: three.js and IBM Plex Sans for the interactive blocks, at the versions of `config/web.yml` (`--dry-run`; once; `make web-vendor`) |
| 10 | `10_build_grid.py` | `data/derived/<transect>/grid.npz`, `z.tif`, `grid.json`: DEM, bathymetry, land cover and Coastal Zones on one metric grid, merged with a land mask (rebuilt when the box changed or the Coastal Zones file is new) |
| 20 | `20_profile_2d.py` | `path.json` (the path, marine legs routed around land), `profile.csv`, `land_samples.csv`, `stations.csv`, `output/<id>/<id>_profile.png/.pdf` |
| 21 | `21_profile_schematic.py` | `output/<id>/<id>_schematic.png/.pdf` (from the step-20 tables) |
| 30 | `30_render_3d.py` | `output/<id>/<id>_block_<quality>[_side\|_section].png/.pdf` and a render cache for `--recompose`; `--view front` (from the sea), `side` (transect left to right) or `section` (cut through the land transect and the station); `--paper` for the figure panel; `--set page.callouts=true camera.min_top_frac=0.32` puts the labels of a front or side view on the page above the block |

## Configuration

- `config/params.yml`: paths, sources (with the WorldCover and Coastal Zones legends), grid
  (CRS, cell size, margins, land/sea merge), profile and schematic (step, zones, figures; the
  Coastal Zones strip is `profile.coastal_zones_strip_frac`, the schematic's band
  `schematic.coastal_zones_band`, 0 turns either off), render (camera, sun,
  exaggeration, quality presets, colours; `albedo.land_mode` is `coastal_zones`, `landcover` or
  `hypsometric`).
- `config/transects.yml`: explicit entries by TREC site IDs only (`land_site`, `marine_sites`
  in path order, optional `waypoints` to keep a marine leg off the beach), plus optional
  `grid`, `profile`, `schematic` and `render` overrides merged over `params.yml`; and the
  `auto` rule that turns every other LSI site of the samples export into a transect named
  after its alias (`roscoff_lsi_2`): its related Tara stations within `max_station_km`
  (nearest first, at most `max_stations`), else the nearest station within
  `max_unrelated_km`, else none and the profile continues `profile.sea_extension_m`
  offshore. `auto.overrides` holds per-transect tweaks (wider `grid.margin_m` where the sea
  route needs room). Coordinates come from the exports at run time.

To tune a generated transect further (waypoints, camera), add it to `auto.overrides` or copy
it as an explicit entry with the same `land_site`. A marine leg that would cross land follows the
shortest sea route instead (`profile.route_around_land`: Dijkstra over the land mask on a 50 m
grid, 100 m off the shore, retried along the shore when a channel is narrower); the routed
path is saved as `data/derived/<transect>/path.json`. `20_profile_2d.py` warns when a leg still
crosses land, which happens when the route would leave the grid box (a station behind a
peninsula): add a waypoint or wider `grid.margin_m` in an explicit entry and rerun from
`01_get_bathymetry.py`. The 3D camera
sits over the sea on the transect's seaward bearing by default (`camera.azimuth_deg: auto`,
snapped to a plate edge), with the sun tied to it; a transect can override camera, exaggeration
and water settings, as `psatha` does for its mountain-walled bay.

## Europe maps of the archaea table

A workflow of its own, apart from the transects: it reads one per-sample table
(`data/Archaea_SingleM_abundance - Trec_Sample_info.tsv`: site name, biome, position along the
transect, archaeal MAG count, archaeal share of the 16S reads and of the metagenome by SingleM)
and draws, per metric, all 116
sites on a map of Europe in ETRS89-LAEA (EPSG:3035). Everything is set in `config/europe.yml`.

```bash
make europe Q=final                                # the basemap (once), then every metric in the three styles
make europe Q=print                                # the 3D maps at print size: 7680 x 5760 px, 65 x 49 cm at 300 dpi
make europe Q=web                                  # every map at web size, PNG only: 3D maps 1920 x 1440 px, bar maps 1872 x 2066 px (..._web.png, under 0.75 MB each)
python scripts/40_europe_maps.py --style bars      # the plain maps only (3 s, no GPU)
python scripts/40_europe_maps.py --style spikes --metric mag_count --quality preview
python scripts/40_europe_maps.py --style layers --quality print       # the layer spike maps, about 90 s each
python scripts/40_europe_maps.py --style layers --quality print --recompose   # reuse the render, redo the page
python scripts/40_europe_maps.py --style bars --set bars.max_height_m=400000
```

| output | what |
|---|---|
| `output/europe/europe_<metric>_bars.png`, `.pdf` | the plain map, north up: one stacked bar per site, the sites of a sampling area side by side on one baseline, numbered, with the area's name under them. The stack follows the transect: soil 3 (inland), soil 2, soil 1 (nearest the shore), sediment, seawater 1 (shoreline water), seawater 0 (offshore Tara stations). An area whose bars would cover a neighbour is moved to the nearest free spot and tied to its place by a line. A scale for the bar heights stands in the Atlantic |
| `output/europe/europe_<metric>_spikes_<quality>.png`, `.pdf` | a spike map after the population-density spike maps: the land as a slab on the page, one spike per site, height and colour by the site's total, the names of the 16 leading areas, path-traced with forge3d from the south at 44° |
| `output/europe/europe_<metric>_layer_spikes_<quality>.png`, `.pdf` | the bar map in the spike map's view: every layer of every site its own spike in the layer's colour, six side by side per site (soil 3 on the left to seawater 0 on the right), the sites of an area in one row on a tray, numbered and named, moved and tied to their place like the bars; a height scale stands in the Atlantic. The land and the trays are path-traced; the spikes and their shadows are drawn as vectors, so they stay sharp in the PDF at any size |
| `data/derived/europe/<metric>_sites.csv` | the numbers behind all three: one row per site, the value and the number of samples per layer |

Metrics (`metrics` in `europe.yml`; a new one is a column name and `sum` or `mean`):

- `mag_count`: `Archaeal Mag Count`, **summed** over a layer's samples. The soil sums equal the
  sheet's own side table for the 114 sites it lists (bar Helsingor 2's soil 3: 12 there, 18 here
  with the pooled fourth position). A site's sum grows with its number of samples:
  the soil layers have three samples each, seawater 0 between 1 and 18 (stations and size fractions).
- `archaea_16s`: `Archaea 16 abundance` (% of the 16S reads), the **mean** of a layer's samples.
  The bar stacks the six layer means, so its height is a sum of percentages, not a percentage; the
  spike is the mean of the site's layers. On the layer spike map each spike is one layer's value
  (the sum for the MAG counts, the mean for the 16S share), so nothing is added up there.
- `archaea_singlem`: `Archaea SingleM Relative Abundance` (% of archaea + bacteria; the table's
  archaea and bacteria columns add up to 100 in every row), the **mean** of a layer's samples,
  drawn like the 16S share. 23 of the 2 249 samples have no value.

Two sites have more positions than the six layers: Helsingor 2's fourth soil position (3 km
inland) is pooled with soil 3, Tallinn 1's second sediment position with the sediment. The names
`Civitavechia` and `North Scotland` in the table are Tara stations without an LSI site (seawater 0 only).

## Interactive 3D blocks of the transects

A workflow of its own, apart from the figures (`config/web.yml`, `trecmaps/web.py`, `scripts/60_web_3d.py`, the
pages in `web/`): a static web page on which the block of a transect's section view is a solid that can be
turned, cut and read by elevation, and a notes view with the transect's figure. Since 2026-12-28 a block shows
every sampling event that falls in it at its own place (the nine soil events of a land site, each cast and net of a
station): the event types are switches under the block, the list gives each event, and an event chosen opens the
names of its samples, each a link to the sample's record (`events.sample_url` in `web.yml`: BioSamples by the
accession for now; a page that holds the element can give another with its `sample-url` attribute). "Map type"
changes what colours the land: the blocks' land cover / land use, CORINE Land Cover 2018 level 3, HILDA+ land use
of 2020, 2018, 2012 or 2006 (a map type a year: `years` of the layer in `web.yml`, any year of the release) or
anthropogenic impact (Global Human Modification v3, 2022), read from the rasters where they lie on the
machine (`paths` and `layers` in `web.yml`). The list has a row per block, with the sites joined in it: 262 rows
for the 424 sites. The join is a rule (`web.join`, made when the list is written): a site is listed under a block
that shows every event its own block would show (events under way aside); a land site stays in its transect's
block, any other site joins the transect's block with the most of its events, and the sites left are covered by
the fewest of their own blocks. So "St abbs LSI 1" is listed "with TE 067, SMS St abbs 2 ...", and the filter
finds a joined site by its name, ID or type. A block opens with every event in it; a type under the block
switches its events off and on (double click: that type alone), the select beside the list narrows to one site.
`?site=<site ID>` opens the block a site is listed under with its events alone. The block's column fills the first
screen; the classes and the events are in a pane beside it that scrolls in itself. The pages follow Brian Busch's
[Scent Strata](https://buschbrian.github.io/projects/scent-strata/) and its
[notes](https://buschbrian.github.io/notes/grand-staircase-scent-strata/). Made for all 115 transects. A transect with a lidar window (70 have one, see Lidar terrain) gets its block from it
when the block is built; the site in `output/web` has 70 blocks from lidar and 45 from the grid (121 MB).

The viewer is one custom element, `<trec-block>`, and the site one folder that asks nothing of another host, so
that another site's page can hold it: [`web/README.md`](web/README.md) has the steps for the TREC Data Hub
(trec.embl.de), where it is to be "3D Maps" in the "Browse" menu, below "Map search", and `hub.html` shows that in a
mock-up.

```bash
make web-vendor                  # three.js and the typeface into data/raw/web_vendor (once; the workflow's only network step)
make lidar-grid T=bilbao_lsi_1   # the lidar window over the transect's grid (config/rem.yml; once; make lidar-all for every transect)
make web T=bilbao_lsi_1          # one block's files and the pages in output/web (3 to 10 s; no GPU)
make web-all J=6                 # every transect, six at a time (1 min), then the list of the sites, the pages, vendor/ and the menu's item; logs in output/logs/web_<t>.log
make web-serve                   # http://localhost:8000/block.html (the list), ...?id=024-01_bilbao, .../hub.html (the mock-up)   (Ctrl-C stops it)
```

- **The block** is the one of the section figures: cut along the line from the land transect to the nearest
  Tara station (`render.section` in `params.yml`), its front face that section. Land is coloured by its Coastal
  Zones 2018 class, the sea floor by its seabed habitat (EUSeaMap 2025) under a sea surface that darkens with
  depth, and the cut faces show the ground and the water of the cut. Triangles mark the land team's positions;
  a station is a ring at the sea surface with a line down to the floor and dots at its sampling depths.
- **Turning and views:** drag to turn, scroll to zoom, right-drag to move; buttons for an overview, an overhead
  view, the cut face side-on and the land transect close up; a vertical scale of 1, 2, 4 or 8 times.
- **The elevation band:** a slider, or the climb played from the deepest sea floor to the highest ground, colours
  one band of heights and greys the rest; the page says which classes share the band.
- **The cut:** a second slider moves the front face back through the block. The profile under it follows the
  exposed face; tracing it, or selecting a patch or the face, gives the class there.
- **The chart:** every land cover class and seabed habitat of the block has a bar for the heights or depths it
  occupies (the middle 80% of its samples, a dot at their mean) and its share of the block or of the band; a
  class can be isolated. A list of the samples gives each one's distance from the shore, its number of samples
  and the height of the block at its place.
- **The notes** (`block.html?id=...&view=notes`; `notes.html?id=...` still answers) show the transect's
  site-report figure with its vertical exaggeration, how to read it, what the interactive block adds, and the
  sources.
- **Type and colour** are TREC's: IBM Plex Sans, the typeface of EMBL's and TREC's materials, and the two greens
  of the TREC visual tag (`#009f4d` for the titles, `#007b53` for buttons and chosen things) with EMBL's
  darkest green for the text; the colours are set at the head of `web/block.css`, the typeface by the page
  (`web/fonts.css`, from the copy in `vendor/plex/`; in another site the element takes that site's typeface
  unless its page asks for this one).
- **The list** (`block.html` without an id) names every transect with its country, station, the length of its
  cut and its terrain, and filters them by a word; `?country=France` lists a country's.
- **In another site** (`web/README.md`): `<script type="module" src=".../block.js"></script>` and
  `<trec-block></trec-block>` on a page of that site. The element keeps its markup and styles in a shadow tree
  (the site's Bootstrap and its own styles do not meet), follows its own width instead of the window's, finds
  its files beside `block.js` (or under its `base` attribute) and makes its links to the page it is on.
  `menu.html` is the item for that site's menu: one `dropdown-item`, "3D Maps", written like the entries of the
  TREC Data Hub's "Browse" menu, where it goes below "Map search" (`hub` in `config/web.yml`: the page's address,
  the label, the icon). It opens the list.
- **Vertical scale:** a block opens at the largest of 1, 2, 4 and 8 times that keeps it under a fifth of its
  front's length: 8 times for 72 of the 115, 4 for 27, 2 for 9, 1 for 7 (high relief or deep water).
- **Files:** `output/web/block.js` and `block.css` (the element), `block.html`, `notes.html`, `hub.html`,
  `fonts.css`, `README.md` (copied from `web/`), `vendor/` (three.js and the typeface), `menu.html`,
  `sites/<id>.json` (a site's classes, samples, scales and texts), `sites/index.json` (the list),
  `blocks/<id>.bin` (the block: heights of the mesh, class and light of every cell, gzipped),
  `figures/<id>.jpg`. The block is drawn with
  [three.js](https://threejs.org), kept with the site at the version pinned in `config/web.yml`
  (`scripts/07_get_web_vendor.py` fetches it once), so looking at the pages needs no network; only the
  mock-up `hub.html` does, which loads the hub's own styles from trec.embl.de.
- **With a lidar window** the cut's cells are split (to 1 m at the finest, 4 M cells at most) and the land's heights
  and coastline are the lidar's, as in the figures drawn with `--lidar`. **Without one** the block is cut from the
  transect's grid (GLO-30 and EMODnet, 10 m cells); without the seabed extract (`make seabed T=...`) the sea floor
  has one colour. Where the lidar windows lie elsewhere than `paths.lidar_dir` of `config/rem.yml`
  (`data/raw/lidar`): `make web T=... F="--lidar-dir <folder>"` (also for `web-all`).
- **What a block leaves out:** of two stations only the one the cut runs to is in the block (23 transects), as
  in the section figures; the shallow water's place lies outside the block at Cadiz 1, Lorient 3 and Pisa 3.

To know before using it further:

- The site's files hold no coordinates: a sample is a place on the block (a column and a row of its cells).
  The block still shows where the samples were taken; putting the site online is a publication of TREC data
  and needs the consortium's consent.
- A page opened as a file cannot read the block's files: use `make web-serve`.
- One factor exaggerates heights and depths alike (the figures use twice the land's factor at sea).
- Land heights and sea-floor depths are joined as in the figures' grid. Their zeros differ (the lidar's geoid on
  land, the lowest astronomical tide for EMODnet) by about half the range of the largest tides, which is not
  small on the Atlantic coast.

## Lidar terrain

A workflow of its own (`config/rem.yml`, `trecmaps/rem.py`, `scripts/05_get_lidar.py`), apart from the grid: where a
country publishes a terrain model from airborne lidar, a block can take its land from it. 70 of the 115 transects
have one; Greece, Italy, Croatia, Montenegro, Ireland, Latvia, Lithuania and Sopot 2 have none that is open at
2.5 m or finer, and stay on GLO-30.

```bash
make lidar-all J=3                             # the lidar window over the grid of every transect (2.0 GB, half an hour; a place without lidar terrain gets no file)
make lidar-grid T=st_abbs_lsi_1                # ... of one
python scripts/05_get_lidar.py --survey        # every transect: its source and the window it has
make site-reports-lidar Q=final J=2 F=--habitats   # the site-report panels of the transects with a window, their land from it (35 min the first time: a render each)
make site-reports-lidar Q=final J=4            # ... the plain panels, from the same renders
python scripts/30_render_3d.py --transect st_abbs_lsi_1 --view section --quality final --lidar   # any view of a block with --lidar
make rem T=bilbao_lsi_1 Q=final                # the relative elevation model: the land's height above the nearest water, a table of the samples and a top-down plate
```

- **Sources** (`sources` in `rem.yml`, the first that holds a transect): the Basque Government's 1 m model for
  Bilbao 1-3 and AHN's 0.5 m model for Texel 1-2, each through its own coverage service, and for the other 65
  [Mapterhorn](https://mapterhorn.com): the open terrain models of the national mapping agencies as one set of
  terrain tiles (lossless, heights to 3 cm at the zoom read), with a catalogue of its sources and a map of where
  each lies. It holds the models whose own services ask for an account (Denmark, Sweden, Portugal). The script
  looks up which sources lie under a transect, takes the place as having lidar terrain when one of 2.5 m or finer
  covers the land positions, and reads the tiles of zoom 16 (0.6 to 0.95 m) over the land of the transect's grid
  and 250 m round it. Beside the window it writes what it is (`<file>.json`: the sources as the catalogue names
  them, with producer and licence): that is what a figure's caption cites.
- **Where the windows are:** `paths.lidar_dir` is `data/raw/lidar`, in this repository a link to a folder outside
  it (`ln -s ../../../../datasets/spatial_data/lidar data/raw/lidar`); files are
  `<source>/<source>_<transect>_grid.tif` (and `<source>_<transect>.tif`, the 1 m window of the REM, for a
  coverage service).
- **A block from lidar** (`--lidar`; `rem.lidar_grid`): the block is cut as ever from the transect's grid, so it
  keeps its place and size; then every cell is split into k x k (`block.cell_m` 1 m at the finest,
  `block.max_cells` 4 M: 1 m for a cut of 2 km, 1.4 m for one of 4 km, 10 m for one of 20 km) and the land takes
  the lidar's heights. The sea floor stays the grid's (EMODnet).
- **The coast** of such a block is not read off the lidar: a terrain model carries the water's surface of the
  day of its flight (1 to 2 m above its zero on a tidal coast) and a tile set fills the open sea from a coarser
  model. Water is: the sea classes of Coastal Zones and its intertidal flats, burnt at the fine cells, less what
  the lidar raises more than 0.5 m above its zero where WorldCover has land too (rocks, skerries, breakwaters);
  and on the other classes what WorldCover has as water and the lidar no higher than 2.5 m above its zero (a
  foreshore, a harbour, a tidal river, salt pans). That is the grid's own rule with finer heights, and it puts
  the coast where the land team had it: the soil position nearest the shore stands, in the median, 12 m from
  its recorded distance to the block's water (16 m in the GLO-30 blocks).
- **A bridge** that a terrain model kept (the Pont de Normandie at Baie de Veys 2: a wall 50 m high across the
  Seine) is brought down to the ground round it (`block.spike_*`).
- **Light:** a block from lidar is lit from behind on the viewer's left, as the saved section renders are
  (`block.render` in `rem.yml`), so the figures of one set have one light; the sun of `params.yml` lights the
  lidar's land flat and pale.
- **Names:** the figure keeps the name of its view (`..._section_habitats_site-reports`), the render cache is
  its own (`render_<quality>_section_lidar.npz`), so the same command without `--lidar` draws the GLO-30 figure
  again. A transect without a window is drawn from its grid as ever. `--rem` (with a window) colours the land
  by its relative elevation instead of the land cover (`..._section_rem...`).
- **To keep in mind:** the lidar's heights are in the height system of its country (close to mean sea level),
  the sea floor's depths below the lowest astronomical tide, joined as they are. Heights of several sources
  meet at a border (Faro 1) with the seam Mapterhorn blends. The models are terrain, not surface: no trees or
  buildings, which GLO-30 has.

## How the grid is built

The path (inland end, shoreline, waypoints, stations) is boxed with margins in the path's
UTM zone (`grid.crs: auto`; the Athens figures were first made in EPSG:2100) at 10 m cells,
coarsened when the box would exceed `grid.max_cells`. GLO-30 is resampled bilinearly, EMODnet
cubically after its land cells are set to nodata, WorldCover by nearest neighbour; the Coastal
Zones polygons are burnt in by cell centre, the largest first. Land is
DEM > 0.5 m (speckle removed) or any WorldCover class but water, which keeps polders and
flats below the threshold on land. Sea cells take the EMODnet floor where it exists; where the
115 m grid stops short of the coastline the floor slopes from −0.5 m at the shoreline down to
the nearest known depth (distance-weighted), and a 40 m Gaussian keeps the coarse source
cells from reading as terraces. That nearshore floor is modelled, not measured. GLO-30
heights are above EGM2008, EMODnet depths below LAT; the Saronic tidal range is about
0.1 m, so the offset is ignored. In the 3D block the exaggerations (x3 land, x6 sea) shrink
when the block would be taller than `render.max_block_height_frac` (a quarter) of the plate's
shorter side: 26 transects with hills or deep water, e.g. Anavyssos x2.1 / x4.2, Kotor 1
x1.6 / x3.2, the Bergen fjords x1 / x2. The camera keeps the block's base above the legend
row (`render.camera.max_bottom_frac`).

## Sources and citations

- Copernicus DEM GLO-30, ESA (produced by Airbus/DLR), https://spacedata.copernicus.eu/collections/copernicus-digital-elevation-model
- EMODnet Bathymetry Consortium (2024). *EMODnet Digital Bathymetry (DTM 2024)*. https://doi.org/10.12770/cf51df64-56f9-4a99-b1aa-36b8d7b743a1 (CC BY)
- Zanaga, D. et al. (2022). *ESA WorldCover 10 m 2021 v200*. https://doi.org/10.5281/zenodo.7254221 (CC BY 4.0)
- Copernicus Land Monitoring Service, *Coastal Zones Land Cover/Land Use 2018 (vector)*, European Environment Agency. https://doi.org/10.2909/205e2db2-4e35-4b1b-bf84-271c4a82248c. Class colours are the product's legend, as the EEA map service of the layer draws it.
- EMODnet Seabed Habitats (2025). *EUSeaMap 2025 Broad-Scale Predictive Habitat Map for Europe*. Licensed under CC-BY 4.0 from the European Marine Observation and Data Network (EMODnet) Seabed Habitats initiative (https://emodnet.ec.europa.eu/en/seabed-habitats), funded by the European Commission. Metadata: https://gis.ices.dk/geonetwork/srv/eng/catalog.search#/metadata/cec07b5e-3a9c-4492-b115-126a17c08697. Class colours are the product's legend, the style of its WMS layer `eusm2025_msfd_full` (the `--habitats` blocks).
- Natural Earth 5.1.2, 1:50m countries (public domain), https://www.naturalearthdata.com, read as GeoJSON from https://github.com/nvkelso/natural-earth-vector at the tag `v5.1.2` (the Europe maps).
- Lidar terrain (`config/rem.yml`; each window's sources are in the note beside it): Gobierno Vasco / geoEuskadi, *MDT LiDAR 1 m* (WCS_KARTOGRAFIA), CC BY 4.0 (Bilbao 1-3); *Actueel Hoogtebestand Nederland (AHN)*, DTM 0.5 m, PDOK WCS, CC0 (Texel 1-2); and, as terrain tiles of Mapterhorn (https://mapterhorn.com, whose catalogue https://mapterhorn.com/attribution gives each source's licence): MNT LiDAR HD and RGE ALTI 1 m (IGN, Licence Ouverte 2.0), MDT50 and MDT02 (CC-BY 4.0 scne.es), Digital Elevation Models of mainland Portugal (Direção-Geral do Território, CC BY 4.0), Digitaal Hoogtemodel Vlaanderen II (agentschap Digitaal Vlaanderen), DGM 1 Schleswig-Holstein (GeoBasis-DE/LVermGeo SH, CC BY 4.0), DGM1 Mecklenburg-Vorpommern (GeoBasis-DE/M-V, CC BY 4.0), Danmarks Højdemodel (Klimadatastyrelsen, CC BY 4.0), Markhöjdmodell (Lantmäteriet, CC0), Terrengmodellar (Kartverket, CC BY 4.0), Elevation model 2 m (National Land Survey of Finland, CC BY 4.0), Elevation Data Estonia 1 m (Republic of Estonia Land and Spatial Development Board), LIDAR Composite DTM 1 m (Environment Agency, OGL), LiDAR for Scotland DTM (Scottish Government, OGL), Numeryczny Model Terenu 1 m (GUGiK).
- three.js 0.188.0 (MIT), the library of the interactive block. The pages follow Brian Busch's Scent Strata (https://buschbrian.github.io/projects/scent-strata/).
- IBM Plex Sans 2.0.0 (IBM, SIL Open Font License 1.1), the typeface of the web pages; their greens are those of the TREC visual tag (EMBL's TREC media kit).
- Sample and site metadata: TREC data portal (EMBL). Publication of TREC data needs the consortium's consent.
- Rendering: forge3d (https://github.com/milos-agathon/forge3d).
