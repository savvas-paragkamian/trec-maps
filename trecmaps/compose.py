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
SANS = ["Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"]
SERIF = ["Palatino", "Georgia", "Times New Roman", "DejaVu Serif"]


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

    def save(self, out_png: Path, out_pdf: Path | None, *, title: str = "", crop: float | None = None) -> None:
        """`crop`: cut the page down to what was drawn (the marked extent and every text) plus that many
        reference pixels all round: a panel for another figure."""
        out_png = Path(out_png)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        kw = {}
        if crop is not None:
            from matplotlib.transforms import Bbox
            x0, y0, x1, y1 = self.extent()
            pad = self.px(crop)
            x0, y0, x1, y1 = max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad, self.w), min(y1 + pad, self.h)
            kw["bbox_inches"] = Bbox([[x0 / self.dpi, (self.h - y1) / self.dpi], [x1 / self.dpi, (self.h - y0) / self.dpi]])
        self.fig.savefig(out_png, dpi=self.dpi, facecolor="white", **kw)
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


def draw_symbol(page: Page, x: float, y: float, kind: str, colour) -> None:
    """A sign of the symbol key: a station's pin (sea level, sampling depth, sea floor) or a sample's marker."""
    if kind == "pin":
        page.segment(x, y - page.px(16), x, y + page.px(16), color=colour, width=3, ls=(0, (2, 2)))
        page.marker(x, y - page.px(16), size=12, face="white", edge=colour, edge_width=2)
        page.marker(x, y, size=14, face=colour, edge="white")
        page.marker(x, y + page.px(16), size=10, face="white", edge=colour, edge_width=2, shape="s")
    else:
        page.marker(x, y, size=16, face=colour, edge="white", shape=kind)


def draw_legend(page: Page, legend: dict, style: dict, x: float, y0: float, sea_bar: float | None = None) -> float:
    """The land classes (or the elevation bar) and the sea-depth bar in one row; `y0` is the top of the bars,
    the class rows end level with their foot and the titles stand above (about 220 reference pixels in all).
    `legend["key"] = (title, [(label, kind, colour)])` puts a key of up to four signs before them, on the
    same rows (the paper panel: the site's name over its samples). `sea_bar`: the width of the depth bar in
    pixels, when the row has to be shorter. Returns the row's right end."""
    text, muted = style["text"], style["muted"]
    bar_w, bar_h = page.px(620), page.px(30)
    margin = x
    rows, sw, row_h = 4, page.px(40), page.px(44)
    top = y0 + bar_h - rows * row_h + page.px(8)
    renderer = page.fig.canvas.get_renderer()
    if legend.get("key"):
        title, signs = legend["key"]
        widest = page.text(x, top - page.px(44), title, size=30, color=text, va="bottom", weight="bold").get_window_extent(renderer).width
        for r, (label, kind, colour) in enumerate(signs[:rows]):
            cy = top + r * row_h + sw * 0.35
            draw_symbol(page, x + page.px(14), cy, kind, colour)
            t = page.text(x + page.px(44), cy, label, size=26, color=text, va="center")
            widest = max(widest, page.px(44) + t.get_window_extent(renderer).width)
        x += widest + page.px(90)
    if legend.get("classes"):
        title = page.text(x, top - page.px(44), legend.get("classes_title", "Land cover"), size=30, color=text, va="bottom")
        x_title = title.get_window_extent(renderer).x1
        for c in range(0, len(legend["classes"]), rows):          # columns of four, each as wide as its longest label
            widest = 0.0
            for r, (label, colour) in enumerate(legend["classes"][c:c + rows]):
                cy = top + r * row_h
                page.swatch(x, cy, sw, sw * 0.7, colour)
                t = page.text(x + sw + page.px(14), cy + sw * 0.35, label, size=26, color=text, va="center")
                widest = max(widest, t.get_window_extent(renderer).width)
            x += sw + page.px(14) + widest + page.px(60)
        x = max(x, x_title + page.px(60)) + page.px(20)
    else:
        strip, lo, hi = legend["land"]
        page.text(x, y0 - page.px(44), "Land elevation (m)", size=30, color=text, va="bottom")
        page.gradient_bar(x, y0, bar_w, bar_h, strip, edge=muted)
        for frac, value in ((0.0, lo), (0.5, (lo + hi) / 2), (1.0, hi)):
            page.text(x + frac * bar_w, y0 + bar_h + page.px(10), f"{value:.0f}", size=26, color=muted,
                      ha="center" if 0 < frac < 1 else ("left" if frac == 0 else "right"), va="top")
        x += bar_w + page.px(120)
    strip, lo, hi = legend["sea"]
    bar_w = bar_w if sea_bar is None else float(sea_bar)
    page.text(x, y0 - page.px(44), "Sea floor depth (m)", size=30, color=text, va="bottom")
    page.gradient_bar(x, y0, bar_w, bar_h, strip, edge=muted)
    for frac, value in ((0.0, lo), (0.5, (lo + hi) / 2), (1.0, hi)):
        page.text(x + frac * bar_w, y0 + bar_h + page.px(10), f"{abs(value):.0f}", size=26, color=muted,
                  ha="center" if 0 < frac < 1 else ("left" if frac == 0 else "right"), va="top")
    return x + bar_w
