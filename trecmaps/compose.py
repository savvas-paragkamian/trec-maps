"""From the raw plate render to a finished page: keyed background, vignette, overlays, PNG and vector PDF.

Everything is drawn with matplotlib in pixel coordinates of the render, so the PNG is
pixel-exact and the PDF embeds the raster once with all lines and text as vectors.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from scipy import ndimage

from .config import hex_to_rgb

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
# the Mac's faces first; then their free likenesses on a Linux machine, so that figures made there read like those made on the Mac:
# Liberation Sans and Serif (Arial's and Times' widths; TrueType, which a PDF embeds as it is), then the OpenType ones (Nimbus Sans
# and TeX Gyre Heros after Helvetica, TeX Gyre Pagella after Palatino: matplotlib embeds them in a PDF under a TrueType label and
# poppler warns of the mismatch); DejaVu, which is a fifth wider, last
SANS = ["Helvetica Neue", "Helvetica", "Arial", "Liberation Sans", "Nimbus Sans", "TeX Gyre Heros", "DejaVu Sans"]
SERIF = ["Palatino", "Georgia", "Times New Roman", "Liberation Serif", "TeX Gyre Pagella", "DejaVu Serif"]


# ----------------------------------------------------------------------------- raster layer

def key_background(rgba: np.ndarray, depth: np.ndarray, background: str, shadow: float = 0.45) -> np.ndarray:
    """Replace ray misses (depth NaN, grown by 1 px against the engine's grey backdrop) with the page
    colour and lay a soft shadow under the plate (`shadow`: its strength, 0 = none). Returns RGB uint8."""
    bg = hex_to_rgb(background) * 255.0
    out = rgba[..., :3].astype(np.float32)
    miss = ndimage.binary_dilation(~np.isfinite(depth), iterations=1)
    h, w = miss.shape
    soft = ndimage.gaussian_filter((~miss).astype(np.float32), sigma=max(3.0, w / 320))
    soft = np.roll(soft, max(2, h // 90), axis=0) * float(shadow)
    page = bg[None, None, :] * (1.0 - soft[..., None])
    out[miss] = page[miss]
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def vignette(rgb: np.ndarray, strength: float = 0.12) -> np.ndarray:
    if strength <= 0:
        return rgb
    h, w = rgb.shape[:2]
    x = ((np.arange(w, dtype=np.float32) - w / 2) / (w / 2)) ** 2
    y = ((np.arange(h, dtype=np.float32) - h / 2) / (h / 2)) ** 2
    r = np.sqrt(x[None, :] + y[:, None])
    mask = np.clip(1.0 - strength * np.clip(r - 0.55, 0, None) ** 1.5 * 2.2, 0, 1).astype(np.float32)
    return np.clip(rgb.astype(np.float32) * mask[..., None], 0, 255).astype(np.uint8)


# ----------------------------------------------------------------------------- page

class Page:
    """A matplotlib figure the size of the render; sizes are given in reference pixels of a 3840 px wide frame.
    `zoom` enlarges every size given that way (texts, lines, markers, offsets): a panel that is printed small."""

    def __init__(self, rgb: np.ndarray, dpi: int = 200, zoom: float = 1.0):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        matplotlib.rcParams["pdf.fonttype"] = 42
        self.plt = plt
        self.h, self.w = rgb.shape[:2]
        self.dpi = dpi
        self.scale = self.w / 3840.0 * float(zoom)
        self.box = None                                    # pixel extent of what was drawn: x0, y0, x1, y1
        self.fig = plt.figure(figsize=(self.w / dpi, self.h / dpi), dpi=dpi)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.imshow(rgb, extent=(-0.5, self.w - 0.5, self.h - 0.5, -0.5), interpolation="none", zorder=0)
        self.ax.set_xlim(-0.5, self.w - 0.5)
        self.ax.set_ylim(self.h - 0.5, -0.5)
        self.ax.axis("off")

    def pt(self, ref_px: float) -> float:
        """Reference pixels (at 3840 wide) -> points at this figure's dpi."""
        return ref_px * self.scale * 72.0 / self.dpi

    def px(self, ref_px: float) -> float:
        return ref_px * self.scale

    def mark(self, xs, ys) -> None:
        """Count these pixel positions into the extent of the drawing (`save(crop=...)`)."""
        xs, ys = np.atleast_1d(np.asarray(xs, float)), np.atleast_1d(np.asarray(ys, float))
        ok = np.isfinite(xs) & np.isfinite(ys)
        if ok.any():
            b = (xs[ok].min(), ys[ok].min(), xs[ok].max(), ys[ok].max())
            self.box = b if self.box is None else (min(self.box[0], b[0]), min(self.box[1], b[1]),
                                                   max(self.box[2], b[2]), max(self.box[3], b[3]))

    def state(self) -> tuple:
        """What is on the page now, for `undo`."""
        return self.box, {k: len(getattr(self.ax, k)) for k in ("texts", "patches", "lines", "images", "collections")}

    def undo(self, state: tuple) -> None:
        """Take off the page whatever was drawn since `state()`."""
        self.box = state[0]
        for k, n in state[1].items():
            for artist in list(getattr(self.ax, k))[n:]:
                artist.remove()

    def extent(self) -> tuple:
        """Pixel extent (x0, y0, x1, y1) of everything marked and every text drawn so far."""
        renderer = self.fig.canvas.get_renderer()
        for t in self.ax.texts:                            # display space: y runs upwards
            b = t.get_window_extent(renderer)
            self.mark([b.x0, b.x1], [self.h - b.y1, self.h - b.y0])
        return self.box

    def text(self, x, y, s, *, size, color, ha="left", va="top", serif=False, weight="normal", **kw):
        return self.ax.text(x, y, s, fontsize=self.pt(size), color=color, ha=ha, va=va, zorder=10,
                            fontfamily=SERIF if serif else SANS, fontweight=weight, **kw)

    def soundings(self, x, y, depths, *, size, color, halo="white", italic=False, align="left") -> float:
        """Depths written as soundings of a nautical chart (IHO INT 1): whole metres, the decimetres as a
        smaller digit set lower ("18" with a small "5" for 18.5 m; none when it is 0), no unit. Several
        depths stand in a row with commas, more than three as their range. From `x` to the right (`align`: left;
        center and right place the row about or before `x`), centred on `y`. `italic`: sloping figures, the
        chart's sounding in its true position. `halo`: None for none. The same notation serves any figure in
        metres (a distance, an altitude). Returns the row's right end."""
        from matplotlib import patheffects as pe
        ds = sorted({round(float(d), 1) for d in depths})
        parts = []                                         # (text, small)
        for k, d in enumerate(ds if len(ds) <= 3 else [ds[0], ds[-1]]):
            if k:
                parts.append((", " if len(ds) <= 3 else "\u2013", False))
            whole, tenth = divmod(int(round(abs(d) * 10)), 10)   # (a figure under zero: a recorded altitude can be)
            parts.append((("-" if d < 0 and (whole or tenth) else "") + str(whole), False))
            if tenth:
                parts.append((str(tenth), True))
        renderer = self.fig.canvas.get_renderer()
        fx = [pe.withStroke(linewidth=self.pt(5), foreground=halo, alpha=0.85)] if halo else []
        base = y + self.px(size) * 0.36                    # the baseline of digits centred on y
        x0, drawn = x, []
        for text, small in parts:
            t = self.ax.text(x - (self.px(size) * 0.06 if small else 0.0), base + (self.px(size) * 0.22 if small else 0.0), text,   # the small digit close to its metres
                             fontsize=self.pt(size * (0.68 if small else 1.0)),
                             color=color, ha="left", va="baseline", zorder=10, fontfamily=SANS, path_effects=fx,
                             fontstyle="italic" if italic else "normal")
            x = t.get_window_extent(renderer).x1 + self.px(1)
            drawn.append(t)
        back = {"left": 0.0, "center": (x - x0) / 2, "right": x - x0}[align]
        for t in drawn:
            t.set_x(t.get_position()[0] - back)
        return x - back

    def polyline(self, px, py, vis, *, color, width, occluded_alpha=0.35):
        """Visible runs solid, hidden runs dotted and faded."""
        px, py, vis = np.asarray(px), np.asarray(py), np.asarray(vis, bool)
        if len(px) < 2:
            return
        self.mark(px[vis], py[vis])
        change = np.flatnonzero(vis[1:] != vis[:-1]) + 1
        starts = np.concatenate([[0], change])
        ends = np.concatenate([change, [len(px)]])
        for a, b in zip(starts, ends):
            b = min(b + 1, len(px))   # share the joint with the next run
            if vis[a]:
                self.ax.plot(px[a:b], py[a:b], color=color, lw=self.pt(width), solid_capstyle="round", zorder=5)
            else:
                self.ax.plot(px[a:b], py[a:b], color=color, lw=self.pt(width * 0.8), ls=(0, (1.5, 2.5)),
                             alpha=occluded_alpha, zorder=5)

    def marker(self, x, y, *, size, face, edge="white", edge_width=1.2, shape="o", alpha=1.0, zorder=7):
        self.mark([x - self.px(size) / 2, x + self.px(size) / 2], [y - self.px(size) / 2, y + self.px(size) / 2])
        self.ax.plot([x], [y], marker=shape, ms=self.pt(size), mfc=face, mec=edge, mew=self.pt(edge_width),
                     ls="none", alpha=alpha, zorder=zorder)

    def segment(self, x0, y0, x1, y1, *, color, width, ls="-", alpha=1.0, zorder=6):
        self.mark([x0, x1], [y0, y1])
        self.ax.plot([x0, x1], [y0, y1], color=color, lw=self.pt(width), ls=ls, alpha=alpha, zorder=zorder,
                     solid_capstyle="round")

    def swatch(self, x, y, w, h, colour) -> None:
        from matplotlib.patches import Rectangle
        self.mark([x, x + w], [y, y + h])
        self.ax.add_patch(Rectangle((x, y), w, h, facecolor=colour, edgecolor="none", zorder=9))

    def gradient_bar(self, x, y, w, h, strip_rgb: np.ndarray, *, edge):
        """A horizontal colour bar: `strip_rgb` is (1, n, 3) sRGB floats, left = first value."""
        self.mark([x, x + w], [y, y + h])
        self.ax.imshow(strip_rgb, extent=(x, x + w, y + h, y), aspect="auto", interpolation="bilinear", zorder=8)
        from matplotlib.patches import Rectangle
        self.ax.add_patch(Rectangle((x, y), w, h, facecolor="none", edgecolor=edge, lw=self.pt(1.5), zorder=9))

    def save(self, out_png: Path, out_pdf: Path | None, *, title: str = "", crop: float | None = None,
             png_scale: float = 1.0) -> None:
        """`crop`: cut the page down to what was drawn (the marked extent and every text) plus that many
        reference pixels all round: a panel for another figure. `png_scale`: the PNG has this many pixels to a pixel
        of the page (texts, lines and markers are drawn at that size; the render is resampled, bicubic)."""
        out_png = Path(out_png)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        kw = {}
        if crop is not None:
            from matplotlib.transforms import Bbox
            x0, y0, x1, y1 = self.extent()
            pad = self.px(crop)
            x0, y0, x1, y1 = max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad, self.w), min(y1 + pad, self.h)
            kw["bbox_inches"] = Bbox([[x0 / self.dpi, (self.h - y1) / self.dpi], [x1 / self.dpi, (self.h - y0) / self.dpi]])
        base = self.ax.images[0]                           # the render: pixel for pixel, unless the PNG is enlarged
        if png_scale != 1.0:
            base.set_interpolation("bicubic")
        self.fig.savefig(out_png, dpi=self.dpi * float(png_scale), facecolor="white", **kw)
        base.set_interpolation("none")
        if out_pdf:
            self.fig.savefig(out_pdf, dpi=self.dpi, metadata={"Title": title, "Creator": "trec-maps / forge3d"}, **kw)
        self.plt.close(self.fig)

    def callouts(self, items: list, occupied: np.ndarray, *, top: float, under=(), size: float = 34, gap: float = 36) -> list:
        """Labels on the page above the block, each joined to its point by a leader line: no text on the
        render. items = [(x, y, text, colour)] with the point in pixels; `occupied` (H, W) is true where
        the block, or anything else a label may not cover, is; `top` is the highest a label may reach,
        and it stays below the texts of `under` that stand over it (the title, the credits, the key).
        Labels stand over their points, are pushed apart where they would touch and come as low as the
        block under them allows. Returns the first lines of the labels that found no room above the
        block and cover it."""
        if not items:
            return []
        renderer, margin, pad = self.fig.canvas.get_renderer(), self.px(60), self.px(40)
        ceiling = np.full(self.w, float(top))
        for b in (t.get_window_extent(renderer) for t in under):
            c = slice(max(int(b.x0), 0), int(b.x1) + 1)
            ceiling[c] = np.maximum(ceiling[c], self.h - b.y0 + self.px(12))
        labels = []
        for x, y, text, colour in sorted(items, key=lambda it: it[0]):
            t = self.text(x, y, text, size=size, color=colour, ha="center", va="bottom", linespacing=1.15, weight="bold")
            b = t.get_window_extent(renderer)
            labels.append({"t": t, "ax": x, "ay": y, "w": b.width, "h": b.height, "colour": colour,
                           "x": float(np.clip(x, margin + b.width / 2, self.w - margin - b.width / 2))})
        for _ in range(50):                                # push neighbours apart, then back inside the frame
            moved = False
            for a, b in zip(labels[:-1], labels[1:]):
                over = (a["x"] + a["w"] / 2 + pad) - (b["x"] - b["w"] / 2)
                if over > 0.5:
                    a["x"], b["x"], moved = a["x"] - over / 2, b["x"] + over / 2, True
            for lab in labels:
                lab["x"] = float(np.clip(lab["x"], margin + lab["w"] / 2, self.w - margin - lab["w"] / 2))
            if not moved:
                break
        rows, blocked = np.arange(self.h), []
        for lab in labels:
            c0 = int(max(lab["x"] - lab["w"] / 2 - pad, 0))
            c1 = int(min(lab["x"] + lab["w"] / 2 + pad, self.w - 1))
            col = occupied[:, c0:c1 + 1].any(axis=1)
            roof = float(rows[col].min()) if col.any() else lab["ay"]
            bottom = min(roof, lab["ay"]) - self.px(gap)
            if bottom < ceiling[c0:c1 + 1].max() + lab["h"]:      # no room for the gap: nearer to the block, or on it
                bottom = float(ceiling[c0:c1 + 1].max()) + lab["h"]
                if bottom > min(roof, lab["ay"]):
                    blocked.append(lab["t"].get_text().splitlines()[0])
            lab["t"].set_position((lab["x"], bottom))
            for colour, width, alpha in (("white", 6.0, 0.75), (lab["colour"], 2.4, 1.0)):   # cased: it crosses the block
                self.segment(lab["x"], bottom + self.px(10), lab["ax"], lab["ay"], color=colour, width=width, alpha=alpha, zorder=6)
        return blocked


# ----------------------------------------------------------------------------- furniture

def draw_furniture(page: Page, *, title: str, subtitle: str, credits: list[str], legend: dict, style: dict) -> list:
    """Title block top-left, the land and sea legends bottom-left, credits and the symbol key top-right.
    Returns the texts at the head of the page (title, credits, key), which labels above the block stay under.

    legend = {"land": (strip, lo, hi), "sea": (strip, lo, hi), "note": str}
    """
    W, H, n_before = page.w, page.h, len(page.ax.texts)
    text, muted, accent = style["text"], style["muted"], style["accent"]
    margin = page.px(110)
    head = page.text(margin, margin, title, size=104, color=text, serif=True, weight="bold", va="top")
    renderer = page.fig.canvas.get_renderer()
    clear = head.get_window_extent(renderer).x1 + page.px(60)         # the credits keep to the right of the title
    page.segment(margin, margin + page.px(135), margin + page.px(150), margin + page.px(135), color=accent, width=4)
    page.text(margin, margin + page.px(160), subtitle, size=40, color=muted, va="top")
    y = margin + page.px(10)
    for line in credits:
        t = page.text(W - margin, y, line, size=24, color=muted, ha="right", va="top")
        if t.get_window_extent(renderer).x0 < clear and ". " in line:  # a long line beside a long title: its last sentence
            first, last = line.rsplit(". ", 1)                         # (the doi) goes on a line of its own
            t.set_text(first + ".")
            y += page.px(34)
            page.text(W - margin, y, last, size=24, color=muted, ha="right", va="top")
        y += page.px(34)
    for i, (label, kind, colour) in enumerate(legend.get("symbols", [])):
        # under the credits, top right: the sky is free there
        sx, sy = W - margin - page.px(1050), y + page.px(34) + i * page.px(46)
        draw_symbol(page, sx, sy, kind, colour)
        page.text(sx + page.px(34), sy, label, size=26, color=text, va="center")
    head = list(page.ax.texts)[n_before:]
    draw_legend(page, legend, style, margin, H - margin - page.px(150))
    if legend.get("note"):
        page.text(margin, H - margin - page.px(50), legend["note"], size=26, color=muted, va="top")
    return head


FIGURE_SIGNS = {"dot_figure": 12.5, "floor_figure": 12.5, "figure": 12.5}   # signs of a key that show a figure: the sample value (m)
FIGURE_END = 88                                            # where such a sign ends, reference pixels from the key's left (its label starts at 100)


def draw_symbol(page: Page, x: float, y: float, kind: str, colour) -> None:
    """A sign of the symbol key: a station's pin (sea level, sampling depth, sea floor), one of its three marks
    (`ring`, `dot`, `square`), a sample figure as the block writes it (`FIGURE_SIGNS`: beside a pin's dot, under
    a pin, or plain) or a sample's marker."""
    if kind == "pin":
        page.segment(x, y - page.px(16), x, y + page.px(16), color=colour, width=3, ls=(0, (2, 2)))
        page.marker(x, y - page.px(16), size=12, face="white", edge=colour, edge_width=2)
        page.marker(x, y, size=14, face=colour, edge="white")
        page.marker(x, y + page.px(16), size=10, face="white", edge=colour, edge_width=2, shape="s")
    elif kind == "ring":
        page.marker(x, y, size=15, face="white", edge=colour, edge_width=2.5)
    elif kind == "dot":
        page.marker(x, y, size=18, face=colour, edge="white")
    elif kind == "square":
        page.marker(x, y, size=13, face="white", edge=colour, edge_width=2.5, shape="s")
    elif kind in FIGURE_SIGNS:                             # a sample figure in the soundings' notation, ending before the label
        value, end = FIGURE_SIGNS[kind], x + page.px(FIGURE_END - 14)
        if kind == "dot_figure":                           # a pin's dot with its sampling depth beside it
            page.marker(x, y, size=18, face=colour, edge="white")
            page.soundings(end, y, [value], size=26, color=colour, align="right")
        elif kind == "floor_figure":                       # the sea floor's depth under a pin: sloping, (colour, halo) as on the block
            page.soundings(end, y, [value], size=26, color=colour[0], halo=colour[1], italic=True, align="right")
        else:                                              # the notation itself: "12" with a small "5"
            page.soundings(end, y, [value], size=26, color=colour, halo=None, align="right")
    else:
        page.marker(x, y, size=16, face=colour, edge="white", shape=kind)


def draw_locator(page: Page, x: float, y: float, size: float, loc: dict, style: dict) -> float:
    """A small map with a dot, `size` pixels high from (x, y) down: the polygons `loc["land"]` [(name, shapely
    Polygon)] inside `loc["extent"]` (xmin, ymin, xmax, ymax), the country nearest the dot in the `home`
    colour, the dot at `loc["dot"]` (same coordinates). Returns the map's width."""
    from matplotlib.collections import PolyCollection
    from matplotlib.patches import Rectangle
    from shapely.geometry import Point

    xmin, ymin, xmax, ymax = (float(v) for v in loc["extent"])
    k = size / (ymax - ymin)                               # pixels per map unit
    w, col = (xmax - xmin) * k, loc["colors"]
    home = min(loc["land"], key=lambda ng: ng[1].distance(Point(*loc["dot"])))[0]
    page.mark([x, x + w], [y, y + size])
    page.ax.add_patch(Rectangle((x, y), w, size, facecolor=col["sea"], edgecolor="none", zorder=8))
    for is_home in (False, True):                          # the site's country over its neighbours
        rings = [np.asarray(g.simplify(0.5 / k).exterior.coords) for name, g in loc["land"]
                 if (name == home) == is_home and g.area * k * k >= 2.0]
        page.ax.add_collection(PolyCollection(
            [np.column_stack([x + (r[:, 0] - xmin) * k, y + (ymax - r[:, 1]) * k]) for r in rings if len(r) >= 4],
            facecolors=col["home" if is_home else "land"], edgecolors=col["border"], linewidths=page.pt(1.0), zorder=9), autolim=False)
    page.ax.add_patch(Rectangle((x, y), w, size, facecolor="none", edgecolor=style["text"], lw=page.pt(1.5), zorder=10))
    page.marker(x + (loc["dot"][0] - xmin) * k, y + (ymax - loc["dot"][1]) * k, size=16, face=col["dot"], edge="white",
                edge_width=2.0, zorder=11)
    return w


def draw_compass(page: Page, x: float, y: float, east, north, style: dict, radius: float = 44.0) -> None:
    """A north arrow for a tilted view, the same shape on every page: the two-tone arrow of
    trec-coastal-microbiome (its west half dark) in a ring of `radius` reference pixels, "N" beyond its tip,
    turned to where north lies for the viewer, straight up being the way the view looks. `east` and `north`
    are the page vectors (pixels) of the same ground step either way at the middle of the block; only their
    horizontal parts are used (an arrow laid on the ground, through the camera, was squat when it pointed
    into the scene and long and thin when it pointed sideways). The sign keeps to a square of twice
    `radius` + 42 about the ring's centre `x`, `y`, whatever its bearing."""
    from matplotlib.patches import Circle, Polygon

    r, reach = page.px(radius), page.px(radius + 42)       # the ring; the ring with the "N" beyond it
    t = np.array([north[0], east[0]], float)               # north for the viewer: (to the right, away)
    t /= np.linalg.norm(t)
    at = lambda pts: np.array([[x + r * (a * t[1] + b * t[0]), y - r * (b * t[1] - a * t[0])] for a, b in pts])
    page.mark([x - reach, x + reach], [y - reach, y + reach])
    page.ax.add_patch(Circle((x, y), r, facecolor="none", edgecolor=style["muted"], lw=page.pt(2.0), zorder=6))
    for side, face in ((-1.0, style["text"]), (1.0, "white")):
        page.ax.add_patch(Polygon(at([(0.0, 1.0), (side * 0.42, -0.85), (0.0, -0.4)]), closed=True, facecolor=face,
                                  edgecolor=style["text"], lw=page.pt(1.5), joinstyle="miter", zorder=7))
    n = at([(0.0, 1.0 + page.px(26) / r)])[0]
    page.text(n[0], n[1], "N", size=30, color=style["text"], ha="center", va="center", weight="bold")


def draw_compass_flat(page: Page, right: float, y: float, east, north, style: dict, radius: float = 60.0) -> float:
    """The same north arrow without its ring, lying on the ground of the view (the plane of the water): its
    outline goes through the camera, so it is foreshortened like the sea surface and shows how the view
    stands to north. `east` and `north` are the page vectors (pixels, both parts used) of the same ground
    step either way at the middle of the block; `radius` (reference pixels) is the arrow's half length where
    it lies across the view. The sign, with its "N", ends at `right` and is centred on `y`. Returns its left end."""
    from matplotlib.patches import Polygon

    M = np.column_stack([np.asarray(east, float), np.asarray(north, float)])   # ground (east, north) -> page
    M *= page.px(radius) / np.linalg.svd(M, compute_uv=False)[0]
    at = lambda pts: np.asarray(pts, float) @ M.T
    halves = [at([(0.0, 1.0), (side * 0.42, -0.85), (0.0, -0.4)]) for side in (-1.0, 1.0)]
    tip = halves[0][0]
    n = tip + tip / np.linalg.norm(tip) * page.px(24)      # "N" beyond the tip, a fixed step on the page
    box = np.vstack(halves + [n + [-page.px(13), -page.px(15)], n + [page.px(13), page.px(15)]])
    shift = np.array([right - box[:, 0].max(), y - (box[:, 1].min() + box[:, 1].max()) / 2])
    page.mark(box[:, 0] + shift[0], box[:, 1] + shift[1])
    for pts, face in zip(halves, (style["text"], "white")):   # the west half dark
        page.ax.add_patch(Polygon(pts + shift, closed=True, facecolor=face, edgecolor=style["text"], lw=page.pt(1.5),
                                  joinstyle="miter", zorder=7))
    page.text(n[0] + shift[0], n[1] + shift[1], "N", size=24, color=style["text"], ha="center", va="center", weight="bold")
    return float(box[:, 0].min() + shift[0])


def draw_depth_strip(page: Page, x0: float, x1: float, y: float, sea: tuple, style: dict) -> None:
    """The sea-depth bar on one line, for the band under a block: its title, then the bar centred on `y` with
    its ticks under it, from `x0` on and no further than `x1` (the bar is 620 reference pixels wide where
    that fits, 200 at least)."""
    strip, lo, hi = sea
    title = page.text(x0, y, "Sea floor depth (m)", size=26, color=style["text"], va="center")
    x = title.get_window_extent(page.fig.canvas.get_renderer()).x1 + page.px(20)
    w, h = float(np.clip(x1 - x, page.px(200), page.px(620))), page.px(24)
    page.gradient_bar(x, y - h / 2, w, h, strip, edge=style["muted"])
    for frac, value in ((0.0, lo), (0.5, (lo + hi) / 2), (1.0, hi)):
        page.text(x + frac * w, y + page.px(16), f"{abs(value):.0f}", size=26, color=style["muted"],
                  ha="center" if 0 < frac < 1 else ("left" if frac == 0 else "right"), va="top")


def draw_legend(page: Page, legend: dict, style: dict, x: float, y0: float, sea_bar: float | None = None,
                rows: int = 4) -> float:
    """The land classes (or the elevation bar), the sea floor's classes where it is painted by class
    (`legend["sea_classes"]`, with `sea_classes_title` and a line under it, `sea_classes_sub`; a class's colour
    may be a pair, drawn as a swatch in two halves) and the sea-depth bar in one row; `y0` is the top of the bars,
    the class rows (`rows` to a column) end level with their foot and the titles stand above (about 220
    reference pixels in all with four rows). Before them, on the paper panel: `legend["locator"]`, a small
    map with the site (`draw_locator`), as high as the legend, and `legend["keys"] = [(title, [(label, kind,
    colour)])]`, keys of signs in one column on the same rows (the site's name over its samples; under
    them the station, its title on a row of its own, over the marks of its pin), with `legend["key_sub"]`
    as a line under the first title (the country); with `legend["keys_across"]` the keys stand side by side,
    each title on the title line (a lower, wider row). `legend["table"]` = {kind, colour, name, head: [..],
    rows: [(figures)], after: [signs]} stands under the first key: a sign with its name and the columns'
    headings on one row, the figures under the headings in the soundings' notation, then the signs of
    `after`. A key with a figure among its signs (`FIGURE_SIGNS`) has its labels further right. Without
    classes and without `legend["land"]` the row is the locator and the keys alone. `legend["compass"]` (`east`, `north`, `radius`, see
    `draw_compass`) stands over the depth bar, in the room a row of five or more leaves above its title.
    `sea_bar`: the width of the depth bar in pixels, when the row has to be shorter. Without `legend["sea"]`
    the row ends with the classes (the depth bar stands elsewhere). Returns the row's right end."""
    text, muted = style["text"], style["muted"]
    bar_w, bar_h = page.px(620), page.px(30)
    sw, row_h = page.px(40), page.px(44)
    top = y0 + bar_h - rows * row_h + page.px(8)
    renderer = page.fig.canvas.get_renderer()
    if legend.get("locator"):                              # from the titles down to the ticks of the bar
        x += draw_locator(page, x, top - page.px(74), page.px(100) + rows * row_h, legend["locator"], style) + page.px(70)
    if legend.get("keys"):
        widest, r = 0.0, 0
        across = bool(legend.get("keys_across"))            # every key a column of its own, its title on the title line
        for k, (title, signs) in enumerate(legend["keys"]):
            if across and k > 0:
                x, widest, r = x + widest + page.px(70), 0.0, 0
            if k == 0 or across:
                t = page.text(x, top - page.px(44), title, size=30, color=text, va="bottom", weight="bold")
                if k == 0 and legend.get("key_sub"):       # between the title and the first row
                    sub = page.text(x, top - page.px(22), legend["key_sub"], size=26, color=muted, va="center")
                    widest = max(widest, sub.get_window_extent(renderer).width)
            else:                                          # a later key's title takes a row
                t = page.text(x, top + r * row_h + sw * 0.35, title, size=30, color=text, va="center", weight="bold")
                r += 1
            widest = max(widest, t.get_window_extent(renderer).width)
            table = legend.get("table") if k == 0 else None
            if table:                                      # under the first key: a sign and its name, then a column of figures under each heading
                cy = top + r * row_h + sw * 0.35
                draw_symbol(page, x + page.px(14), cy, table["kind"], table["colour"])
                end, ends = page.text(x + page.px(44), cy, table["name"], size=26, color=text, va="center").get_window_extent(renderer).x1, []
                for head in table["head"]:
                    end = page.text(end + page.px(26), cy, head, size=22, color=muted, va="center").get_window_extent(renderer).x1
                    ends.append(end)
                for values in table["rows"]:
                    r += 1
                    for end, value in zip(ends, values):
                        page.soundings(end, top + r * row_h + sw * 0.35, [value], size=26, color=text, halo=None, align="right")
                widest, r = max(widest, ends[-1] - x), r + 1
                signs = list(signs) + list(table.get("after") or [])
            left = page.px(FIGURE_END + 12 if any(kind in FIGURE_SIGNS for _, kind, _ in signs) else 44)   # where the labels start
            for label, kind, colour in signs:
                cy = top + r * row_h + sw * 0.35
                draw_symbol(page, x + page.px(14), cy, kind, colour)
                t = page.text(x + left, cy, label, size=26, color=text, va="center")
                widest, r = max(widest, left + t.get_window_extent(renderer).width), r + 1
        x += widest + page.px(90)

    def class_group(x: float, title: str, classes: list, sub: str | None = None) -> float:   # columns of `rows`, each as wide as its longest label
        title = page.text(x, top - page.px(44), title, size=30, color=text, va="bottom")
        x_title = title.get_window_extent(renderer).x1
        if sub:                                            # a line under the title, between it and the first row
            x_title = max(x_title, page.text(x, top - page.px(22), sub, size=22, color=muted, va="center").get_window_extent(renderer).x1)
        for c in range(0, len(classes), rows):
            widest = 0.0
            for r, (label, colour) in enumerate(classes[c:c + rows]):
                cy = top + r * row_h
                if np.ndim(colour) == 2:                     # two colours of one class: a swatch in two halves
                    page.swatch(x, cy, sw / 2, sw * 0.7, colour[0])
                    page.swatch(x + sw / 2, cy, sw / 2, sw * 0.7, colour[1])
                else:
                    page.swatch(x, cy, sw, sw * 0.7, colour)
                t = page.text(x + sw + page.px(14), cy + sw * 0.35, label, size=26, color=text, va="center")
                widest = max(widest, t.get_window_extent(renderer).width)
            x += sw + page.px(14) + widest + page.px(60)
        return max(x, x_title + page.px(60)) + page.px(20)

    gap = page.px(80)                                      # what the row's last part leaves after it
    if legend.get("classes"):
        x = class_group(x, legend.get("classes_title", "Land cover"), legend["classes"])
    elif not legend.get("land"):                           # a row of the locator and the keys alone
        gap = page.px(90)
    else:
        strip, lo, hi = legend["land"]
        page.text(x, y0 - page.px(44), legend.get("land_title", "Land elevation (m)"), size=30, color=text, va="bottom")
        page.gradient_bar(x, y0, bar_w, bar_h, strip, edge=muted)
        ticks = legend.get("land_ticks") or [(0.0, f"{lo:.0f}"), (0.5, f"{(lo + hi) / 2:.0f}"), (1.0, f"{hi:.0f}")]
        for frac, label in ticks:                          # `land_ticks`: [(fraction of the bar, label)]
            page.text(x + frac * bar_w, y0 + bar_h + page.px(10), label, size=26, color=muted,
                      ha="center" if 0 < frac < 1 else ("left" if frac == 0 else "right"), va="top")
        x, gap = x + bar_w + page.px(120), page.px(120)
    if legend.get("sea_classes"):                          # the sea floor's classes, where it is painted by class
        x, gap = class_group(x, legend.get("sea_classes_title", "Seabed habitat"), legend["sea_classes"],
                             legend.get("sea_classes_sub")), page.px(80)
    if not legend.get("sea"):
        return x - gap
    strip, lo, hi = legend["sea"]
    bar_w = bar_w if sea_bar is None else float(sea_bar)
    page.text(x, y0 - page.px(44), "Sea floor depth (m)", size=30, color=text, va="bottom")
    page.gradient_bar(x, y0, bar_w, bar_h, strip, edge=muted)
    for frac, value in ((0.0, lo), (0.5, (lo + hi) / 2), (1.0, hi)):
        page.text(x + frac * bar_w, y0 + bar_h + page.px(10), f"{abs(value):.0f}", size=26, color=muted,
                  ha="center" if 0 < frac < 1 else ("left" if frac == 0 else "right"), va="top")
    if legend.get("compass"):                              # between the row's top (and a little of the gap over it)
        c = legend["compass"]                              # and the title of the depth bar
        draw_compass(page, x + bar_w / 2, (top - page.px(90) + y0 - page.px(76)) / 2, c["east"], c["north"], style,
                     radius=c["radius"])
    return x + bar_w
