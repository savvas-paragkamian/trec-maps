# Run inside the conda environment:  conda activate trec-maps
T  ?= anavyssos
Q  ?= preview
V  ?= front
PY ?= python
export PYTHONDONTWRITEBYTECODE = 1   # no __pycache__ churn inside Dropbox

help:
	@echo "make env | check | list | dem | bathy | landcover | coastal | grid | profile | schematic | render | final | paper | pilot | maps | all   (T=$(T) Q=$(Q) V=$(V): front, side or section)"
	@echo "make basemap | europe   (the Europe maps of config/europe.yml, apart from the transects; Q=preview, final, print or web)"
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
	$(PY) scripts/30_render_3d.py --transect $(T) --quality $(Q) --view $(V) --recompose --paper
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
basemap:                                                   # Natural Earth countries for the Europe maps (once)
	$(PY) scripts/04_get_basemap.py
europe: basemap                                            # the archaea table on Europe: stacked bars per site, spike maps, layer spike maps
	$(PY) scripts/40_europe_maps.py --quality $(Q)
.PHONY: help env env-update check dem bathy landcover coastal grid profile schematic render final paper pilot list maps all basemap europe
