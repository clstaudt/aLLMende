"""Trace the parrot artwork (scripts/parrot-source.png) into vector paths:
assets/parrot.svg, the master for every icon.

Two layers, read from the artwork's alpha channel and drawn flat:
  bird   the parrot; its parts (head, face patch, body, tail, foot) are separated
         by gaps, and the eye is cut out
  perch  the perch, separate so the tray icon can dim it on its own

The artwork shades its face patch; the trace keeps its shape, drops the specks
the shading leaves, and makes the eye round.

    uv run --with pillow --with numpy --with scipy --with potracer python scripts/trace_parrot.py
"""

from pathlib import Path

import numpy as np
import potrace
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "scripts" / "parrot-source.png"
TARGET = ROOT / "assets" / "parrot.svg"

UP = 4  # trace at 4× the artwork's size for smoother curves
SOLID = 60  # alpha above this is ink: the shaded face patch counts, the gaps do not
PERCH_FROM = (86, 232)  # x, y in the artwork: right of the foot, at perch height
FACE_BOX = (30, 10, 100, 90)  # x0, y0, x1, y1 in the artwork, around the face patch


def smooth(mask, radius):
    """Round off a mask: blur it and cut at half."""
    img = Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.GaussianBlur(radius))
    return np.asarray(img) > 127


def tidy(ink):
    """Clean the face: a round eye, no specks from the shading, smooth edges."""
    box = np.zeros_like(ink)
    x0, y0, x1, y1 = (v * UP for v in FACE_BOX)
    box[y0:y1, x0:x1] = True
    holes, count = ndimage.label(~ink & box)
    enclosed = [i for i in range(1, count + 1)
                if not np.any((holes == i) & ~ndimage.binary_erosion(box))]  # not touching the box edge
    eye = max(enclosed, key=lambda i: np.sum(holes == i))
    cy, cx = ndimage.center_of_mass(holes == eye)
    r = np.sqrt(np.sum(holes == eye) / np.pi)
    for i in enclosed:  # fill the eye and every speck, then cut a round eye
        ink[holes == i] = True
    ink = smooth(ink, 0.8 * UP)
    yy, xx = np.mgrid[:ink.shape[0], :ink.shape[1]]
    return ink & ((xx - cx) ** 2 + (yy - cy) ** 2 > r ** 2)


def trace(mask):
    """Closed Bézier paths around the True pixels of `mask`, in artwork pixels."""
    f = lambda p: f"{p.x / UP:.2f} {p.y / UP:.2f}".replace(".00", "")
    parts = []
    for curve in potrace.Bitmap(~mask).trace(turdsize=8 * UP * UP, alphamax=1.0, opttolerance=0.2):
        d = f"M{f(curve.start_point)}"
        for seg in curve.segments:
            d += f"L{f(seg.c)} {f(seg.end_point)}" if seg.is_corner \
                else f"C{f(seg.c1)} {f(seg.c2)} {f(seg.end_point)}"
        parts.append(d + "Z")
    return "".join(parts)


def main():
    art = Image.open(SOURCE)
    w, h = art.size
    alpha = art.getchannel("A").resize((w * UP, h * UP), Image.LANCZOS)
    a = np.asarray(alpha)

    solid = a > SOLID
    solid = tidy(solid)
    perch = np.zeros_like(solid)
    perch[PERCH_FROM[1] * UP:, PERCH_FROM[0] * UP:] = True
    perch &= solid
    bird = solid & ~perch

    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" fill="currentColor" '
           f'fill-rule="evenodd" aria-hidden="true">'
           f'<path id="bird" d="{trace(bird)}"/>'
           f'<path id="perch" d="{trace(perch)}"/></svg>\n')
    TARGET.write_text(svg)
    print(f"wrote {TARGET.relative_to(ROOT)}: {len(svg) // 1024} KB")


if __name__ == "__main__":
    main()
