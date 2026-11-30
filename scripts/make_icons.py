"""Draw the aLLMende icons: the tray icon in each state, the app icon, and the
logo in the window.

The mark is a parrot on its perch, redrawn as vectors from the two reference
icons: "perched" (face patch, wing line, two tail feathers) and "geometric"
(dome head, flat back, tail strips). Thin details are a little bolder than in
the references so that they survive at 16 pt.

In the menu bar the parrot is monochrome like any other item. Its strength
says whether the pool can serve you (full) or not (dimmed); the perch is your
machine: solid while shared, faint on standby, gone when paused. An outline
means the node core is offline.

    uv run --with pillow python scripts/make_icons.py [perched|geometric]
"""

import math
import re
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
TRAY = ROOT / "assets" / "tray"
APP_ICON = ROOT / "build" / "icon.png"
LOGO_SVG = ROOT / "assets" / "logo.svg"
INDEX_HTML = ROOT / "ui" / "index.html"

GRID = 32  # everything is drawn on a 32 × 32 grid
FIT = 29.0  # the icon's longer side on that grid
TRAY_PT = 18  # menu bar items are drawn on an 18 pt canvas
OUTLINE = 1.9  # line width of the offline outline: about 1 pt
CLEAR = (0, 0, 0, 0)

# Icons as drawing operations in the pixel coordinates of the reference image.
# ("ink" | "clear", shape, data[, "perch"]), painted in order: "clear" erases.
#   path:    closed cubic path: start, [(control 1, control 2, end), ...]
#   stroke:  open cubic path with round caps: start, segments, width
#   ellipse: centre, rx, ry, angle in degrees
#   line:    straight stroke with round caps: start, end, width

PERCHED = {
    "halo": (930, 305),  # where the app icon puts its sun: behind the head
    "ops": [
        ("ink", "path", ((986, 346), [
            ((998, 334), (1002, 305), (985, 285)),  # beak
            ((968, 266), (940, 260), (915, 266)),  # top of the head
            ((885, 274), (866, 300), (860, 342)),  # back of the head
            ((825, 360), (790, 395), (775, 440)),  # wing
            ((766, 465), (765, 490), (769, 506)),
            ((790, 492), (820, 486), (850, 486)),
            ((880, 487), (905, 490), (912, 492)),
            ((940, 478), (958, 450), (962, 410)),  # chest
            ((965, 380), (960, 360), (958, 350)),
            ((962, 338), (970, 333), (976, 334)),  # lower beak
            ((981, 336), (985, 341), (986, 346)),
        ])),
        ("ink", "path", ((796, 492), [  # short tail feather
            ((786, 530), (776, 572), (779, 600)),
            ((781, 608), (789, 607), (791, 600)),
            ((796, 565), (803, 525), (814, 492)),
        ])),
        ("ink", "path", ((828, 492), [  # long tail feather
            ((818, 545), (806, 600), (807, 634)),
            ((808, 642), (816, 642), (818, 634)),
            ((826, 590), (837, 540), (851, 492)),
        ])),
        ("clear", "line", ((884, 507), (990, 507), 40), "perch"),  # space around the perch
        ("ink", "line", ((884, 507), (990, 507), 24), "perch"),
        ("ink", "ellipse", ((918, 500), 15, 15, 0)),  # foot
        ("clear", "ellipse", ((930, 310), 24, 38, -10)),  # face patch
        ("ink", "ellipse", ((940, 298), 10, 10, 0)),  # eye
        ("clear", "stroke", ((896, 352), [  # wing line
            ((916, 380), (914, 425), (884, 450)),
            ((855, 470), (820, 482), (790, 506)),
        ], 13)),
    ],
}

GEOMETRIC = {
    "halo": (886, 320),
    "ops": [
        ("ink", "path", ((828, 322), [
            ((828, 288), (854, 262), (886, 262)),  # dome of the head
            ((918, 262), (944, 288), (944, 320)),
            ((944, 332), (940, 340), (933, 345)),  # beak
            ((930, 337), (926, 333), (916, 334)),
            ((924, 352), (926, 440), (878, 490)),  # belly
            ((862, 503), (842, 505), (828, 505)),
        ])),  # the left edge closes the path: a straight back
        ("ink", "line", ((835, 524), (835, 590), 17)),  # short tail strip
        ("ink", "line", ((859, 518), (859, 614), 18)),  # long tail strip
        ("ink", "ellipse", ((890, 505), 11, 11, 0)),  # foot
        ("ink", "line", ((918, 505), (950, 505), 16), "perch"),
    ],
}

ICONS = {"perched": PERCHED, "geometric": GEOMETRIC}


# --- geometry --------------------------------------------------------------------

def cubic(p0, p1, p2, p3, n=40):
    return [tuple((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t ** 2 * c + t ** 3 * d
                  for a, b, c, d in zip(p0, p1, p2, p3))
            for t in (i / n for i in range(1, n + 1))]


def flatten(start, segments):
    points, here = [start], start
    for c1, c2, end in segments:
        points += cubic(here, c1, c2, end)
        here = end
    return points


def ellipse_points(c, rx, ry, angle, n=96):
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return [(c[0] + rx * math.cos(a) * cos - ry * math.sin(a) * sin,
             c[1] + rx * math.cos(a) * sin + ry * math.sin(a) * cos)
            for a in (2 * math.pi * i / n for i in range(n))]


def fit(icon):
    """Scale and move the icon's ink into the middle of the grid."""
    xs, ys = [], []
    for op, shape, data, *_ in icon["ops"]:
        if op != "ink":
            continue
        if shape == "path":
            points, pad = flatten(*data), 0
        elif shape == "stroke":
            points, pad = flatten(data[0], data[1]), data[2] / 2
        elif shape == "line":
            points, pad = [data[0], data[1]], data[2] / 2
        else:
            points, pad = ellipse_points(*data), 0
        xs += [x - pad for x, _ in points] + [x + pad for x, _ in points]
        ys += [y - pad for _, y in points] + [y + pad for _, y in points]
    scale = FIT / max(max(xs) - min(xs), max(ys) - min(ys))
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return lambda p: (GRID / 2 + (p[0] - cx) * scale, GRID / 2 + (p[1] - cy) * scale), scale


class Canvas:
    """Grid coordinates to supersampled pixels."""

    def __init__(self, size, scale, offset=(0, 0), ss=16):
        self.k, self.offset = scale * ss, offset
        self.px = size * ss

    def pt(self, p):
        return ((self.offset[0] + p[0]) * self.k, (self.offset[1] + p[1]) * self.k)

    def pts(self, points):
        return [self.pt(p) for p in points]

    def box(self, center, r):
        x, y = self.pt(center)
        return [x - r * self.k, y - r * self.k, x + r * self.k, y + r * self.k]

    def mask(self):
        return Image.new("L", (self.px, self.px), 0)


def tint(mask, color, size):
    """Colour a supersampled mask and scale it down."""
    img = Image.new("RGBA", mask.size, (*color[:3], 0))
    img.putalpha(mask.point(lambda v: v * color[3] // 255))
    return img.resize((size, size), Image.LANCZOS)


def draw_icon(icon, c, *, hollow=False, part="all"):
    """Paint the icon's operations into a mask on canvas `c`.

    part: "all"; "bird" without the perch; "bird+gap" without the perch but with
    the space around it; "perch" only the perch.
    """
    to_grid, scale = fit(icon)
    m = c.mask()
    d = ImageDraw.Draw(m)

    def stroke(points, width, fill):
        d.line(c.pts(points), fill=fill, width=max(1, round(width * c.k)), joint="curve")
        for end in (points[0], points[-1]):
            d.ellipse(c.box(end, width / 2), fill=fill)

    for op, shape, data, *tag in icon["ops"]:
        perch = tag == ["perch"]
        if (part == "perch" and not (perch and op == "ink")) or (part == "bird" and perch) \
                or (part == "bird+gap" and perch and op == "ink"):
            continue
        fill = 255 if op == "ink" else 0
        if shape == "path":
            d.polygon(c.pts([to_grid(p) for p in flatten(*data)]), fill=fill)
        elif shape == "stroke":
            start, segments, width = data
            stroke([to_grid(p) for p in flatten(start, segments)], width * scale, fill)
        elif shape == "line":
            start, end, width = data
            stroke([to_grid(start), to_grid(end)], width * scale, fill)
        elif shape == "ellipse":
            centre, rx, ry, angle = data
            points = [to_grid(p) for p in ellipse_points(centre, rx, ry, angle)]
            d.polygon(c.pts(points), fill=fill)
    if not hollow:
        return m
    inner = m
    for _ in range(round(OUTLINE * c.k / 2)):  # erode by OUTLINE, 2 px per pass
        inner = inner.filter(ImageFilter.MinFilter(5))
    return ImageChops.subtract(m, inner)


# --- tray --------------------------------------------------------------------------

POOL = {"available": 255, "unavailable": 105}  # the parrot: can the pool serve you?
PERCH = {"sharing": 1.0, "standby": 0.4, "paused": None}  # your machine, relative to the parrot


def scaled(mask, alpha):
    return mask.point(lambda v: v * alpha // 255)


def tray_icons(icon):
    TRAY.mkdir(parents=True, exist_ok=True)
    for scale, suffix in ((1, ""), (2, "@2x")):
        size = TRAY_PT * scale
        c = Canvas(size, size / GRID)
        masks = {part: draw_icon(icon, c, part=part) for part in ("bird", "bird+gap", "perch")}
        variants = {"offline": scaled(draw_icon(icon, c, hollow=True, part="bird"), 150)}
        for pool, alpha in POOL.items():
            for sharing, strength in PERCH.items():
                if strength is None:
                    variants[f"{pool}-{sharing}"] = scaled(masks["bird"], alpha)
                else:
                    variants[f"{pool}-{sharing}"] = ImageChops.lighter(
                        scaled(masks["bird+gap"], alpha), scaled(masks["perch"], round(alpha * strength)))
        for name, mask in variants.items():
            # Black template images: macOS tints them for its menu bar; Windows
            # and Linux use them on light taskbars, the white ones on dark taskbars.
            tint(mask, (0, 0, 0, 255), size).save(TRAY / f"{name}Template{suffix}.png")
            tint(mask, (255, 255, 255, 255), size).save(TRAY / f"{name}Light{suffix}.png")


# --- app icon -------------------------------------------------------------------------

PAPER = ((248, 247, 244), (232, 230, 225))  # neutral, flat
DISC = (222, 219, 212)
INK = (24, 24, 26)


def gradient(size, top, bottom, y0, y1):
    img = Image.new("RGBA", (size, size))
    d = ImageDraw.Draw(img)
    for y in range(size):
        t = min(1, max(0, (y - y0) / max(1, y1 - y0)))
        d.line([(0, y), (size, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return img


def app_icon(icon):
    size, ss = 1024, 4
    tile = (100, 100, 924, 924)  # macOS icon grid: 824 px tile with a margin
    k = (tile[2] - tile[0]) / GRID * 0.7
    bird = Canvas(size, k, offset=(size / 2 / k - 16, size / 2 / k - 16), ss=ss)
    to_grid, _ = fit(icon)

    art = gradient(size, *PAPER, tile[1], tile[3])
    disc = bird.mask()
    ImageDraw.Draw(disc).ellipse(bird.box(to_grid(icon["halo"]), 7.5), fill=255)
    art.alpha_composite(tint(disc, (*DISC, 255), size))
    art.alpha_composite(tint(draw_icon(icon, bird), (*INK, 255), size))

    img = Image.new("RGBA", (size, size), CLEAR)
    shadow = Image.new("RGBA", (size, size), CLEAR)
    ImageDraw.Draw(shadow).rounded_rectangle(
        (tile[0], tile[1] + 12, tile[2], tile[3] + 12), radius=185, fill=(0, 0, 0, 60))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)))
    tile_mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(tile_mask).rounded_rectangle(tile, radius=185, fill=255)
    img.paste(art, (0, 0), tile_mask)
    APP_ICON.parent.mkdir(parents=True, exist_ok=True)
    img.save(APP_ICON)


# --- logo (SVG) ------------------------------------------------------------------------

def logo_svg(icon, color="currentColor"):
    """The icon as SVG: a mask where white draws and black erases."""
    to_grid, scale = fit(icon)
    f = lambda *p: " ".join(f"{v:.2f}".rstrip("0").rstrip(".") for v in p)
    g = lambda p: f(*to_grid(p))

    def path(start, segments):
        return f"M{g(start)}" + "".join(f"C{g(a)} {g(b)} {g(e)}" for a, b, e in segments)

    parts = []
    for op, shape, data, *_ in icon["ops"]:
        paint = "#fff" if op == "ink" else "#000"
        if shape == "path":
            parts.append(f'<path d="{path(*data)}Z" fill="{paint}"/>')
        elif shape in ("stroke", "line"):
            d = path(data[0], data[1]) if shape == "stroke" else f"M{g(data[0])}L{g(data[1])}"
            parts.append(f'<path d="{d}" fill="none" stroke="{paint}" stroke-width="{f(data[2] * scale)}" '
                         'stroke-linecap="round"/>')
        else:
            centre, rx, ry, angle = data
            (x, y) = to_grid(centre)
            parts.append(f'<ellipse cx="{f(x)}" cy="{f(y)}" rx="{f(rx * scale)}" ry="{f(ry * scale)}" '
                         f'transform="rotate({f(angle)} {f(x)} {f(y)})" fill="{paint}"/>')
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" aria-hidden="true">'
            '<mask id="parrot" maskUnits="userSpaceOnUse" x="0" y="0" width="32" height="32">'
            '<rect width="32" height="32" fill="#000"/>' + "".join(parts) + '</mask>'
            f'<rect width="32" height="32" fill="{color}" mask="url(#parrot)"/></svg>')


def logo(icon):
    """assets/logo.svg, also inlined into the window between the logo markers."""
    markup = logo_svg(icon)
    LOGO_SVG.write_text(markup + "\n")
    html = INDEX_HTML.read_text()
    html, found = re.subn(r"(<!-- logo -->).*?(<!-- /logo -->)",
                          lambda m: m.group(1) + markup + m.group(2), html, flags=re.S)
    if found:
        INDEX_HTML.write_text(html)


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "perched"
    if name not in ICONS:
        sys.exit(f"unknown icon {name!r}; choose one of: {', '.join(ICONS)}")
    tray_icons(ICONS[name])
    app_icon(ICONS[name])
    logo(ICONS[name])
    print(f"wrote the {name} parrot: assets/tray/*.png, build/icon.png and assets/logo.svg")
