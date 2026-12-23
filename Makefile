# Run inside the conda environment:  conda activate trec-maps
T  ?= anavyssos
F  ?=#                                                     # more flags for the paper and site-report targets: F=--habitats (the sea floor by seabed habitat)
Q  ?= preview
V  ?= front
J  ?= 1
TS ?= $(shell $(PY) scripts/_common.py | cut -d' ' -f1)
PY ?= python
export PYTHONDONTWRITEBYTECODE = 1   # no __pycache__ churn inside Dropbox

help:
	@echo "make env | check | list | dem | bathy | landcover | coastal | grid | profile | schematic | render | final | paper | papers | site-report | site-reports | site-reports-multiple | seabed | seabed-all | pilot | maps | all | sections   (T=$(T) Q=$(Q) V=$(V): front, side or section; sections J=$(J): renders at a time)"
	@echo "make basemap | europe   (the Europe maps of config/europe.yml, apart from the transects; Q=preview, final, print or web)"
	@echo "make lidar | rem        (lidar terrain and relative elevation model of config/rem.yml, apart from the transects; T=, Q=preview or final)"
	@echo "make web | web-all | web-serve    (the interactive 3D block of a transect in output/web, config/web.yml, apart from the transects; T=, J=)"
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
	  > output/logs/section_$(Q)_paper$(subst --,_,$(F))_$$0.log 2>&1 && echo "done $$0" || { echo "FAILED $$0"; echo $$0 >> output/failed_papers.txt; }'
	@echo "failed: $$(cat output/failed_papers.txt | tr '\n' ' ')"
site-report:                                               # the compact panel for the site reports, from the saved render
	$(PY) scripts/30_render_3d.py --transect $(T) --quality $(Q) --view $(V) --recompose --site-report $(F)
site-reports:                                              # ... of the section view of every transect (or TS="a b"), J at a time
	@mkdir -p output/logs; : > output/failed_site_reports.txt
	@printf '%s\n' $(TS) | xargs -P $(J) -n 1 sh -c '\
	  $(PY) scripts/30_render_3d.py --transect $$0 --quality $(Q) --view section --recompose --site-report $(F) \
	  > output/logs/section_$(Q)_site-reports$(subst --,_,$(F))_$$0.log 2>&1 && echo "done $$0" || { echo "FAILED $$0"; echo $$0 >> output/failed_site_reports.txt; }'
	@echo "failed: $$(cat output/failed_site_reports.txt | tr '\n' ' ')"
site-reports-multiple:                                     # ... of the transects with two stations: the cut runs to the far station, both in the block (`_multiple`; rendered where there is no saved render)
	@mkdir -p output/logs; : > output/failed_site_reports.txt
	@$(PY) scripts/_common.py | awk '$$4 ~ /^[0-9]+-[0-9]+$$/ {print $$1}' | xargs -P $(J) -n 1 sh -c '\
	  $(PY) scripts/30_render_3d.py --transect $$0 --quality $(Q) --view section --multiple --recompose --site-report $(F) \
	  > output/logs/section_$(Q)_multiple_site-reports$(subst --,_,$(F))_$$0.log 2>&1 && echo "done $$0" || { echo "FAILED $$0"; echo $$0 >> output/failed_site_reports.txt; }'
	@echo "failed: $$(cat output/failed_site_reports.txt | tr '\n' ' ')"
seabed:                                                    # the EUSeaMap 2025 habitat polygons over a transect's grid, cut from the product as downloaded (paths.euseamap; no network)
	$(PY) scripts/06_get_seabed_habitats.py --transect $(T)
seabed-all:                                                # ... for every transect (or TS="a b"), J at a time
	@mkdir -p output/logs
	@printf '%s\n' $(TS) | xargs -P $(J) -n 1 sh -c '$(PY) scripts/06_get_seabed_habitats.py --transect $$0 > output/logs/seabed_habitats_$$0.log 2>&1 && echo "done $$0" || echo "FAILED $$0"'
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
lidar:                                                     # the lidar terrain window over a transect (config/rem.yml; apart from make maps / all)
	$(PY) scripts/05_get_lidar.py --transect $(T)
rem: lidar                                                 # its relative elevation model: the samples' table and the top-down plate
	$(PY) scripts/50_rem.py --transect $(T) --quality $(Q)
web:                                                       # the interactive 3D block of a transect and its notes page in output/web (config/web.yml; apart from make maps / all); F="--lidar-dir <dir>" where the lidar windows are elsewhere
	$(PY) scripts/60_web_3d.py --transect $(T) $(F)
web-all:                                                   # ... of every transect (or TS="a b"), J at a time (no GPU); logs in output/logs, then the list of the sites once more
	@mkdir -p output/logs
	@printf '%s\n' $(TS) | xargs -P $(J) -n 1 sh -c '$(PY) scripts/60_web_3d.py --transect $$0 $(F) > output/logs/web_$$0.log 2>&1 && echo "done $$0" || echo "FAILED $$0"'
	$(PY) scripts/60_web_3d.py --index
web-serve:                                                 # ... served on http://localhost:8000/block.html (a page opened as a file cannot read the block's files)
	$(PY) scripts/60_web_3d.py --serve
.PHONY: help env env-update check dem bathy landcover coastal grid profile schematic render final paper papers site-report site-reports site-reports-multiple seabed seabed-all pilot list maps all sections basemap europe lidar rem web web-all web-serve
