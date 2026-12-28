# Run inside the conda environment:  conda activate trec-maps
T  ?= anavyssos
F  ?=#                                                     # more flags for the paper and site-report targets: F=--habitats (the sea floor by seabed habitat), F="--habitats --lidar" (and the land from the lidar, where a transect has it)
Q  ?= preview
V  ?= front
J  ?= 1
TS ?= $(shell $(PY) scripts/_common.py | cut -d' ' -f1)
GIVEN = $(filter command% environment%,$(origin TS))#      TS="a b" on the command line names the blocks; else every one
SITE_BLOCKS = $(if $(GIVEN),$(TS),$(shell $(PY) scripts/_common.py --sites | cut -d' ' -f1))#   the sites' own blocks (trecmaps/events.py)
BLOCKS = $(if $(GIVEN),$(TS),$(TS) $(SITE_BLOCKS))#        the transects, then the sites' own blocks
PY ?= python
empty :=
FTAG = $(subst $(empty) $(empty),,$(subst --,_,$(F)))#     F as part of a log's name: "--habitats --lidar" -> _habitats_lidar
export PYTHONDONTWRITEBYTECODE = 1   # no __pycache__ churn inside Dropbox

help:
	@echo "make env | check | list | dem | bathy | landcover | coastal | grid | profile | schematic | render | final | paper | papers | site-report | site-reports | site-reports-multiple | seabed | seabed-all | pilot | maps | all | sections   (T=$(T) Q=$(Q) V=$(V): front, side or section; sections J=$(J): renders at a time)"
	@echo "make basemap | europe   (the Europe maps of config/europe.yml, apart from the transects; Q=preview, final, print or web)"
	@echo "make lidar | lidar-grid | lidar-all | rem | site-reports-lidar   (lidar terrain of config/rem.yml, apart from the transects: the windows, the relative elevation model, the site reports from lidar; T=, J=, Q=)"
	@echo "make list-sites | site-grids | event-maps | event-maps-all | site-reports-collect   (every event of the exports on a map: output/events, output/composite, output/site_reports; trecmaps/events.py; T=, TS=, J=)"
	@echo "make web-vendor | web | web-all | web-serve    (the interactive 3D block of a transect in output/web, config/web.yml, apart from the transects; T=, J=; web/README.md: the viewer in another site)"
env:
	CONDA_CHANNEL_PRIORITY=strict conda env create -f environment.yml
env-update:
	CONDA_CHANNEL_PRIORITY=strict conda env update -n trec-maps -f environment.yml --prune
check:
	$(PY) -c "import forge3d as f3d, rasterio, shapely, pyproj; print('forge3d', f3d.__version__, 'gpu', f3d.has_gpu())"
dem:
	$(PY) scripts/00_get_dem.py --transect $(T)
bathy:
	$(PY) scripts/01_get_bathymetry.py --transect $(T)
landcover:
	$(PY) scripts/02_get_landcover.py --transect $(T)
coastal:
	$(PY) scripts/03_get_coastal_zones.py --transect $(T)
grid:
	$(PY) scripts/10_build_grid.py --transect $(T)
profile:
	$(PY) scripts/20_profile_2d.py --transect $(T)
schematic:
	$(PY) scripts/21_profile_schematic.py --transect $(T)
render:
	$(PY) scripts/30_render_3d.py --transect $(T) --quality $(Q) --view $(V)
final:
	$(PY) scripts/30_render_3d.py --transect $(T) --quality final --view $(V)
paper:                                                     # the panel for a figure of a view, from its saved render
	$(PY) scripts/30_render_3d.py --transect $(T) --quality $(Q) --view $(V) --recompose --paper $(F)
papers:                                                    # ... of the section view of every transect (or TS="a b"), J at a time
	@mkdir -p output/logs; : > output/failed_papers.txt
	@printf '%s\n' $(TS) | xargs -P $(J) -n 1 sh -c '\
	  $(PY) scripts/30_render_3d.py --transect $$0 --quality $(Q) --view section --recompose --paper $(F) \
	  > output/logs/section_$(Q)_paper$(FTAG)_$$0.log 2>&1 && echo "done $$0" || { echo "FAILED $$0"; echo $$0 >> output/failed_papers.txt; }'
	@echo "failed: $$(cat output/failed_papers.txt | tr '\n' ' ')"
site-report:                                               # the compact panel for the site reports, from the saved render
	$(PY) scripts/30_render_3d.py --transect $(T) --quality $(Q) --view $(V) --recompose --site-report $(F)
site-reports:                                              # ... of the section view of every transect (or TS="a b"), J at a time
	@mkdir -p output/logs; : > output/failed_site_reports.txt
	@printf '%s\n' $(TS) | xargs -P $(J) -n 1 sh -c '\
	  $(PY) scripts/30_render_3d.py --transect $$0 --quality $(Q) --view section --recompose --site-report $(F) \
	  > output/logs/section_$(Q)_site-reports$(FTAG)_$$0.log 2>&1 && echo "done $$0" || { echo "FAILED $$0"; echo $$0 >> output/failed_site_reports.txt; }'
	@echo "failed: $$(cat output/failed_site_reports.txt | tr '\n' ' ')"
site-reports-multiple:                                     # ... of the transects with two stations: the cut runs to the far station, both in the block (`_multiple`; rendered where there is no saved render)
	@mkdir -p output/logs; : > output/failed_site_reports.txt
	@$(PY) scripts/_common.py | awk '$$4 ~ /^[0-9]+-[0-9]+$$/ {print $$1}' | xargs -P $(J) -n 1 sh -c '\
	  $(PY) scripts/30_render_3d.py --transect $$0 --quality $(Q) --view section --multiple --recompose --site-report $(F) \
	  > output/logs/section_$(Q)_multiple_site-reports$(FTAG)_$$0.log 2>&1 && echo "done $$0" || { echo "FAILED $$0"; echo $$0 >> output/failed_site_reports.txt; }'
	@echo "failed: $$(cat output/failed_site_reports.txt | tr '\n' ' ')"
seabed:                                                    # the EUSeaMap 2025 habitat polygons over a transect's grid, cut from the product as downloaded (paths.euseamap; no network)
	$(PY) scripts/06_get_seabed_habitats.py --transect $(T)
seabed-all:                                                # ... for every transect (or TS="a b"), J at a time
	@mkdir -p output/logs
	@printf '%s\n' $(TS) | xargs -P $(J) -n 1 sh -c '$(PY) scripts/06_get_seabed_habitats.py --transect $$0 > output/logs/seabed_habitats_$$0.log 2>&1 && echo "done $$0" || echo "FAILED $$0"'
site-reports-collect:                                      # a) the site reports in their final design (the habitat version) under their names in output/site_reports (copies; no render)
	$(PY) -c "import sys; sys.path.insert(0, '.'); from trecmaps import config as C, events; events.collect_site_reports(C.load_params())"
list-sites:                                                # the sites that no land-sea transect holds, each with a block of its own (trecmaps/events.py)
	$(PY) scripts/_common.py --sites
site-grids:                                                # ... their downloads and grids (or TS="a b"), J at a time (network); logs in output/logs/site_grid_<t>.log
	@mkdir -p output/logs
	@printf '%s\n' $(SITE_BLOCKS) | xargs -P $(J) -n 1 sh -c '\
	  for s in 00_get_dem 01_get_bathymetry 02_get_landcover 03_get_coastal_zones 06_get_seabed_habitats 10_build_grid; do \
	    $(PY) scripts/$$s.py --transect $$0 || exit 1; done > output/logs/site_grid_$$0.log 2>&1 && echo "done $$0" || echo "FAILED $$0"'
event-maps:                                                # c) + d) the maps of the event level and the composite of the sites whose block is T's (rendered where no render is saved)
	$(PY) scripts/30_render_3d.py --transect $(T) --quality final --view section --recompose --site-report --habitats --lidar --events
event-maps-all:                                            # ... of every block: the transects, then the sites' own (or TS="a b"), J at a time; each takes about 5 GB of memory, so J=3 on 32 GB
	@mkdir -p output/logs
	@printf '%s\n' $(BLOCKS) | xargs -P $(J) -n 1 sh -c '\
	  $(PY) scripts/30_render_3d.py --transect $$0 --quality final --view section --recompose --site-report --habitats --lidar --events \
	  > output/logs/events_final_$$0.log 2>&1 && echo "done $$0" || echo "FAILED $$0"'
pilot: dem bathy landcover coastal grid profile schematic render
list:
	$(PY) scripts/_common.py
maps: dem bathy landcover coastal grid profile schematic  # everything for one transect, both 3D views at Q
	$(PY) scripts/30_render_3d.py --transect $(T) --quality $(Q) --view front
	$(PY) scripts/30_render_3d.py --transect $(T) --quality $(Q) --view side
all:                                                       # every transect one after the other (one render at a time)
	@mkdir -p output; : > output/failed.txt
	@for t in $$($(PY) scripts/_common.py | cut -d' ' -f1); do echo "=== $$t"; \
	  $(MAKE) --no-print-directory maps T=$$t Q=$(Q) || echo "$$t" >> output/failed.txt; done
	@echo "failed: $$(cat output/failed.txt | tr '\n' ' ')"
sections:                                                  # the section view and its paper panel for every transect (or TS="a b"), J at a time
	@mkdir -p output/logs; : > output/failed_sections.txt
	@printf '%s\n' $(TS) | xargs -P $(J) -n 1 sh -c '\
	  { $(PY) scripts/30_render_3d.py --transect $$0 --quality $(Q) --view section && \
	    $(PY) scripts/30_render_3d.py --transect $$0 --quality $(Q) --view section --recompose --paper; } \
	  > output/logs/section_$(Q)_$$0.log 2>&1 && echo "done $$0" || { echo "FAILED $$0"; echo $$0 >> output/failed_sections.txt; }'
	@echo "failed: $$(cat output/failed_sections.txt | tr '\n' ' ')"
basemap:                                                   # Natural Earth countries for the Europe maps and the paper panels' locator (once)
	$(PY) scripts/04_get_basemap.py
europe: basemap                                            # the archaea table on Europe: stacked bars per site, spike maps, layer spike maps
	$(PY) scripts/40_europe_maps.py --quality $(Q)
lidar:                                                     # the lidar terrain window over a transect's land positions, for the REM (config/rem.yml; apart from make maps / all)
	$(PY) scripts/05_get_lidar.py --transect $(T)
lidar-grid:                                                # ... over its grid, for a block from lidar (30_render_3d.py --lidar, make web)
	$(PY) scripts/05_get_lidar.py --transect $(T) --grid
lidar-all:                                                 # ... of every transect (or TS="a b"), J at a time; a transect whose place has no lidar terrain gets no file. Logs in output/logs/lidar_<t>.log
	@mkdir -p output/logs
	@printf '%s\n' $(TS) | xargs -P $(J) -n 1 sh -c '$(PY) scripts/05_get_lidar.py --transect $$0 --grid > output/logs/lidar_$$0.log 2>&1 && echo "done $$0" || echo "FAILED $$0"'
site-reports-lidar:                                        # the site-report panels of the transects that have a lidar window, their land from it (--lidar; F=--habitats as ever); rendered where there is no saved lidar render, so keep J low
	@$(MAKE) --no-print-directory site-reports Q=$(Q) J=$(J) F="$(F) --lidar" TS="$$($(PY) scripts/05_get_lidar.py --survey | awk '$$4 != "-" {printf "%s ", $$1}')"
rem: lidar                                                 # its relative elevation model: the samples' table and the top-down plate
	$(PY) scripts/50_rem.py --transect $(T) --quality $(Q)
web-vendor:                                                # three.js and the typeface of the interactive block into data/raw/web_vendor (network; once; versions in config/web.yml)
	$(PY) scripts/07_get_web_vendor.py
web:                                                       # the interactive 3D block of a transect and its notes page in output/web (config/web.yml; apart from make maps / all); F="--lidar-dir <dir>" where the lidar windows are elsewhere
	$(PY) scripts/60_web_3d.py --transect $(T) $(F)
web-all:                                                   # ... of every block: the transects, then the sites' own (or TS="a b"), J at a time (no GPU); logs in output/logs, then the list of the sites once more.
	@mkdir -p output/logs                                  # After event-maps-all: the notes' figure is the block's composite
	@printf '%s\n' $(BLOCKS) | xargs -P $(J) -n 1 sh -c '$(PY) scripts/60_web_3d.py --transect $$0 $(F) > output/logs/web_$$0.log 2>&1 && echo "done $$0" || echo "FAILED $$0"'
	$(PY) scripts/60_web_3d.py --index
web-serve:                                                 # ... served on http://localhost:8000/block.html (a page opened as a file cannot read the block's files)
	$(PY) scripts/60_web_3d.py --serve
.PHONY: help env env-update check dem bathy landcover coastal grid profile schematic render final paper papers site-report site-reports site-reports-multiple site-reports-collect list-sites site-grids event-maps event-maps-all seabed seabed-all pilot list maps all sections basemap europe lidar lidar-grid lidar-all site-reports-lidar rem web-vendor web web-all web-serve
