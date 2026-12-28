# data/

Nothing in this folder is committed except this file (TREC data are shared only with
the consortium's consent; the downloads are rebuilt by the scripts).

- `TREC_event_data_export.csv` (`paths.events_csv`) and `TREC_sample_data_export.csv` (`paths.samples_csv`): the
  two exports of the TREC data portal, since 2026-12-28 the only sources of sites, events and samples. Header in
  row 1. The event export has one row per event (5 541; the 5 163 with a `Site ID` are read): type, SDL, place,
  associated samples, attributes (shore distance, `cable_out`, sounder). The sample export has one row per sample
  (91 921, 265 MB; 21 of its 63 columns are read) with its event's ID, its name and accession and the columns of
  its site, from which the site table is derived (424 sites: positions, type, elevation, bathymetry, station names,
  related sites). The xlsx exports and `TREC_event_data_export-events-old.csv` are no longer read.
- `Archaea_SingleM_abundance - Trec_Sample_info.tsv` (a sheet export, one row per sample: site name,
  biome, position along the transect, archaeal MAG count, 16S and SingleM shares): the table of the
  Europe maps (`config/europe.yml`, `scripts/40_europe_maps.py`). Its columns from the 22nd on are a
  side table of the sheet and are not read.
- `raw/naturalearth/`: Natural Earth country polygons (GeoJSON), `scripts/04_get_basemap.py`.
- `derived/europe/`: the per-site tables behind the Europe maps (`<metric>_sites.csv`) and the
  render caches of the spike maps.
- `raw/dem/`: Copernicus GLO-30 windows per transect and tile, `scripts/00_get_dem.py`
  (the four full Athens tiles from the first runs can be deleted).
- `raw/bathy/`: EMODnet Bathymetry WCS extracts, `scripts/01_get_bathymetry.py`.
- `raw/landcover/`: ESA WorldCover windows, `scripts/02_get_landcover.py`.
- `raw/coastal_zones/`: Copernicus Coastal Zones 2018 polygons cut to each transect's grid box
  (`cz_2018_<transect>.geojson.gz`), `scripts/03_get_coastal_zones.py`; `_big/` keeps the
  basin-wide sea polygons, fetched once and shared by the transects of a sea.
- `raw/seabed_habitats/`: EUSeaMap 2025 seabed habitat polygons (EMODnet Seabed Habitats) cut to each
  transect's grid box (`euseamap_2025_<transect>.geojson.gz`: the MSFD benthic broad habitat type as
  `code`, with the biological zone, the substrate and the EUNIS 2019 class), `scripts/06_get_seabed_habitats.py`.
  Nothing is downloaded: the script reads the product as downloaded and unpacked from
  `https://files.emodnet-seabedhabitats.eu/data/EUSeaMap_2025.zip`, the 4.3 GB GeoPackage that
  `paths.euseamap` in `config/params.yml` points at (`~/Downloads/EUSeaMap_2025/EUSeaMap_2025.gpkg`;
  it stays outside this folder and Dropbox). 115 files, 3.4 MB.
- `raw/lidar`: a link to the folder of the lidar terrain windows, which lies outside this repository
  (`ln -s ../../../../datasets/spatial_data/lidar data/raw/lidar`; `paths.lidar_dir` of `config/rem.yml`).
  `<source>/<source>_<transect>_grid.tif` is the window over a transect's grid (`scripts/05_get_lidar.py --grid`,
  `make lidar-all`: 70 windows, 2.0 GB), with a note beside a window cut from terrain tiles (`.json`: its sources,
  their producers and licences, the zoom, the date); `<source>_<transect>.tif` is the 1 m window of the REM.
- `raw/web_vendor/`: three.js and IBM Plex Sans, the libraries of the interactive 3D blocks, at the versions of
  `config/web.yml` (`scripts/07_get_web_vendor.py`, `make web-vendor`; 2.5 MB). `scripts/60_web_3d.py` copies
  them into `output/web/vendor/`, so the site asks nothing of another host.
- `derived/_cache/`: pickles of the xlsx exports of before 2026-12-28; nothing reads them any more.
- `derived/<transect>/`: merged land-sea grid (`z.tif`, `grid.npz`, `grid.json`),
  profile tables (`profile.csv`, `land_samples.csv`, `stations.csv`) and render caches; `event_maps.csv`: the maps
  of the event level drawn from the block (no coordinates). A site's own block (`te_002`, `sms_roscoff_1`) has a
  folder of the same kind, without profile tables.
- `raw/dem/glo30_<name>.all_sea.txt`: a note that no GLO-30 tile is published over a grid box (a station far out).
