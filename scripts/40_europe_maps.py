#!/usr/bin/env python
"""Europe maps of the archaea table (config/europe.yml), apart from the transect workflow: per metric a flat
LAEA map with one stacked bar per site (`bars`), a spike map rendered with forge3d (`spikes`) and the bar map
in that 3D view, one spike per layer and site (`layers`)."""
import argparse

from _common import C
from trecmaps import europe


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=None, help="alternative europe.yml")
    ap.add_argument("--metric", default="all", help="a key of `metrics` in europe.yml, or all")
    ap.add_argument("--style", default="all", choices=["bars", "spikes", "layers", "all"])
    ap.add_argument("--quality", default="final", help="key of spikes.quality: preview, final, print or web (the size of the 3D "
                    "maps; web also draws the bar map small and writes no PDF)")
    ap.add_argument("--recompose", action="store_true", help="3D maps: reuse the cached render, redo the page only")
    ap.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE", help="override europe.yml, e.g. bars.max_height_m=400000")
    args = ap.parse_args()
    cfg = C.apply_overrides(europe.load_config(args.config), args.set)
    log = lambda m: C.log("europe", m)
    metrics = cfg["metrics"] if args.metric == "all" else {args.metric: cfg["metrics"][args.metric]}
    out, derived = cfg["paths"]["output_dir"], cfg["paths"]["derived_dir"]
    derived.mkdir(parents=True, exist_ok=True)
    preset = cfg["spikes"]["quality"][args.quality]
    pdf = lambda png: png.with_suffix(".pdf") if preset.get("pdf", True) else None
    wrote = lambda png: log(f"wrote {png}" + (" and .pdf" if preset.get("pdf", True) else ""))

    samples = europe.read_samples(cfg, log)
    log(f"{len(samples)} samples, {samples['site'].nunique()} sites, {samples['area'].nunique()} areas "
        f"from {cfg['paths']['table'].name}")
    land = europe.read_land(cfg)
    for key, metric in metrics.items():
        sites = europe.site_table(samples, cfg, metric, log)
        sites.drop(columns=["lon", "lat", "x", "y"]).to_csv(derived / f"{key}_sites.csv", index=False)
        log(f"{key}: {len(sites)} sites, total {sites['total'].min():g} to {sites['total'].max():g} "
            f"({sites.loc[sites['total'].idxmax(), 'site']}); table in {derived.name}/{key}_sites.csv")
        if args.style in ("bars", "all"):
            small = preset.get("bars_dpi")                   # a preset with its own bar map (web) names it after itself
            png = out / (f"europe_{key}_bars_{args.quality}.png" if small else f"europe_{key}_bars.png")
            europe.plot_bars(sites, land, cfg, metric, png, pdf(png), log, dpi=small)
            wrote(png)
        if args.style in ("spikes", "all"):
            grid = europe.spike_grid(sites, land, cfg)
            shot = europe.render_spikes(grid, cfg, args.quality, derived / f"render_{key}_{args.quality}.npz", args.recompose, log)
            png = out / f"europe_{key}_spikes_{args.quality}.png"
            europe.plot_spikes(sites, grid, shot, cfg, metric, png, pdf(png), log)
            wrote(png)
        if args.style in ("layers", "all"):
            scene = europe.layer_scene(sites, land, cfg, metric, args.quality, log)
            shot = europe.render_spikes(scene["grid"], cfg, args.quality, derived / f"render_{key}_layers_{args.quality}.npz",
                                        args.recompose, log, camera=scene["camera"])
            png = out / f"europe_{key}_layer_spikes_{args.quality}.png"
            europe.plot_layer_spikes(sites, scene, shot, cfg, metric, png, pdf(png), log)
            wrote(png)


if __name__ == "__main__":
    main()
