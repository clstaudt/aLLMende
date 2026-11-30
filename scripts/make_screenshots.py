"""Take the README screenshots: the app window in light and dark, framed like a
macOS popover (rounded corners, hairline edge, soft shadow) on a transparent
background, so they sit well on GitHub's light and dark pages.

    uv run --with pillow python scripts/make_screenshots.py
"""

import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
NPX = "npx.cmd" if sys.platform == "win32" else "npx"

# theme: (window background, hairline edge RGBA, shadow strength)
THEMES = {"light": ((245, 245, 244), (0, 0, 0, 34), 70), "dark": ((28, 28, 30), (255, 255, 255, 30), 140)}
RADIUS, PAD, SS = 24, 48, 4  # pixels of the 2× capture


def rounded(size, radius, width=0):
    w, h = size
    mask = Image.new("L", (w * SS, h * SS), 0)
    box = (0, 0, w * SS - 1, h * SS - 1)
    if width:
        ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius * SS, outline=255, width=width * SS)
    else:
        ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius * SS, fill=255)
    return mask.resize(size, Image.LANCZOS)


def frame(shot, bg, edge, shadow):
    w, h = shot.size
    window = Image.new("RGBA", (w, h), (*bg, 255))
    window.alpha_composite(shot)  # the macOS capture is translucent; make it solid
    shape = rounded((w, h), RADIUS)
    window.putalpha(shape)
    line = Image.new("RGBA", (w, h), edge[:3] + (0,))
    line.putalpha(rounded((w, h), RADIUS, width=2).point(lambda v: v * edge[3] // 255))
    window.alpha_composite(line)

    canvas = Image.new("RGBA", (w + 2 * PAD, h + 2 * PAD), (0, 0, 0, 0))
    shade = Image.new("L", canvas.size, 0)
    shade.paste(shape, (PAD, PAD + 10))
    blur = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    blur.putalpha(shade.filter(ImageFilter.GaussianBlur(18)).point(lambda v: v * shadow // 255))
    canvas.alpha_composite(blur)
    canvas.alpha_composite(window, (PAD, PAD))
    return canvas


def main():
    DOCS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for theme, (bg, edge, shadow) in THEMES.items():
            raw = Path(tmp) / f"{theme}.png"
            subprocess.run([NPX, "electron", ".", f"--snapshot={raw}", "--view=main", "--tab=pool",
                            f"--theme={theme}"], cwd=ROOT, check=True, capture_output=True)
            out = DOCS / f"screenshot-{theme}.webp"
            frame(Image.open(raw).convert("RGBA"), bg, edge, shadow).save(out, quality=90, method=6)
            print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
