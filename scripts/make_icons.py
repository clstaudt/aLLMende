"""Draw the aLLMende icons from the vector parrot in assets/parrot.svg: the tray
icon in each state, the app icon, and the logo in the window.

In the menu bar the parrot is monochrome like any other item. Its strength
says whether the pool can serve you (full) or not (dimmed); the perch is your
machine: solid while shared, faint on standby, gone when paused. An outline
means the node core is offline.

assets/parrot.svg itself is traced from the artwork by scripts/trace_parrot.py.

    uv run --with pillow python scripts/make_icons.py
"""

import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
PARROT = ROOT / "assets" / "parrot.svg"
TRAY = ROOT / "assets" / "tray"
APP_ICON = ROOT / "build" / "icon.png"
WINDOW_ICON = ROOT / "assets" / "app-icon.png"  # window and taskbar icon on Windows and Linux
INDEX_HTML = ROOT / "ui" / "index.html"

TRAY_PT = 18  # menu bar items are drawn on an 18 pt canvas
FIT = 0.98  # the parrot's height as a share of the tray canvas
OUTLINE = 1.0  # line width of the offline outline, in points
SS = 8  # supersampling for smooth edges
CLEAR = (0, 0, 0, 0)


# --- the vector parrot -----------------------------------------------------------

def load_parrot():
    """viewBox size and the outline of each layer as subpaths of points."""
    svg = PARROT.read_text()
    w, h = (float(v) for v in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups())
    layers = {pid: subpaths(d) for pid, d in re.findall(r'<path id="(\w+)"[^>]* d="([^"]+)"', svg)}
    return (w, h), layers


def subpaths(d, steps=24):
    """Absolute M, L, C, Z path data as closed polygons (cubic curves flattened)."""
    tokens = re.findall(r"[MLCZ]|-?\d*\.?\d+", d)
    shapes, points, i, cmd = [], [], 0, None
    while i < len(tokens):
        if tokens[i] in "MLCZ":
            cmd = tokens[i]
            i += 1
            if cmd == "Z":
                shapes.append(points)
                points = []
            continue
        nums = [float(t) for t in tokens[i:i + (6 if cmd == "C" else 2)]]
        i += len(nums)
        if cmd in "ML":
            points.append((nums[0], nums[1]))
        else:
            p0, (c1, c2, p3) = points[-1], (nums[0:2], nums[2:4], nums[4:6])
            for k in range(1, steps + 1):
                t = k / steps
                points.append(tuple((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t ** 2 * c
                                    + t ** 3 * e for a, b, c, e in zip(p0, c1, c2, p3)))
    return shapes


def render(layer, size, height, centre=None):
    """A layer as a supersampled mask: the parrot `height` px tall, centred on `centre`."""
    (w, h), layers = PARROT_DATA
    k = height * SS / h
    cx, cy = centre or (size / 2, size / 2)
    ox, oy = cx * SS - w * k / 2, cy * SS - h * k / 2
    mask = Image.new("L", (size * SS, size * SS), 0)
    for shape in layers[layer]:  # even-odd fill: every subpath flips what lies under it
        sub = Image.new("L", mask.size, 0)
        ImageDraw.Draw(sub).polygon([(ox + x * k, oy + y * k) for x, y in shape], fill=255)
        mask = ImageChops.difference(mask, sub)
    return mask


def scaled(mask, alpha):
    return mask.point(lambda v: v * alpha // 255)


def tint(mask, color, size):
    """Colour a supersampled mask and scale it down."""
    img = Image.new("RGBA", mask.size, (*color[:3], 0))
    img.putalpha(mask.point(lambda v: v * color[3] // 255))
    return img.resize((size, size), Image.LANCZOS)


# --- tray --------------------------------------------------------------------------

POOL = {"available": 255, "unavailable": 105}  # the parrot: can the pool serve you?
PERCH = {"sharing": 1.0, "standby": 0.4, "paused": None}  # your machine, relative to the parrot


def tray_icons():
    TRAY.mkdir(parents=True, exist_ok=True)
    for scale, suffix in ((1, ""), (2, "@2x")):
        size = TRAY_PT * scale
        bird, perch = (render(layer, size, size * FIT) for layer in ("bird", "perch"))
        hollow = bird
        for _ in range(round(OUTLINE * scale * SS / 2)):  # erode by OUTLINE, 2 px per pass
            hollow = hollow.filter(ImageFilter.MinFilter(5))
        variants = {"offline": scaled(ImageChops.subtract(bird, hollow), 150)}
        for pool, alpha in POOL.items():
            for sharing, strength in PERCH.items():
                mask = scaled(bird, alpha)
                if strength is not None:
                    mask = ImageChops.lighter(mask, scaled(perch, round(alpha * strength)))
                variants[f"{pool}-{sharing}"] = mask
        for name, mask in variants.items():
            # Black template images: macOS tints them for its menu bar; Windows
            # and Linux use them on light taskbars, the white ones on dark taskbars.
            tint(mask, (0, 0, 0, 255), size).save(TRAY / f"{name}Template{suffix}.png")
            tint(mask, (255, 255, 255, 255), size).save(TRAY / f"{name}Light{suffix}.png")


# --- app icon -------------------------------------------------------------------------

PAPER = ((248, 247, 244), (232, 230, 225))  # neutral, flat
INK = (24, 24, 26)


def gradient(size, top, bottom, y0, y1):
    img = Image.new("RGBA", (size, size))
    d = ImageDraw.Draw(img)
    for y in range(size):
        t = min(1, max(0, (y - y0) / max(1, y1 - y0)))
        d.line([(0, y), (size, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return img


def app_icon():
    size = 1024
    tile = (100, 100, 924, 924)  # macOS icon grid: 824 px tile with a margin
    height = 620  # the parrot's height in the icon
    centre = (size / 2 + 6, size / 2)

    art = gradient(size, *PAPER, tile[1], tile[3])
    parrot = ImageChops.lighter(render("bird", size, height, centre), render("perch", size, height, centre))
    art.alpha_composite(tint(parrot, (*INK, 255), size))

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
    img.resize((256, 256), Image.LANCZOS).save(WINDOW_ICON)


# --- logo ---------------------------------------------------------------------------------

def logo():
    """Inline assets/parrot.svg into the window, between the logo markers."""
    markup = PARROT.read_text().strip()
    html = INDEX_HTML.read_text()
    html, found = re.subn(r"(<!-- logo -->).*?(<!-- /logo -->)",
                          lambda m: m.group(1) + markup + m.group(2), html, flags=re.S)
    if found:
        INDEX_HTML.write_text(html)


PARROT_DATA = load_parrot()

if __name__ == "__main__":
    tray_icons()
    app_icon()
    logo()
    print("wrote assets/tray/*.png, build/icon.png, assets/app-icon.png and the logo in ui/index.html")
