"""Draw the TWISTCLIP logo mark into transparent PNGs.

The mark is a white circle, a play triangle, and a wave, taken from the
supplied logo file. The app shows the mark alone. Videos carry the mark with
the website's address under it. Run once: python tools/make_logo_png.py
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 4  # supersample factor
SIZE = 512
C = SIZE // 2 * S
UNIT = SIZE / 64 * S  # one logo unit (viewBox is 64)

INK = (10, 10, 10, 255)
PAPER = (255, 255, 255, 255)

SITE = "twistclip.site"
WIDE = 1.6  # the address is this much wider than the mark; twistclip/media/branding.py uses it too
EDGE = 9  # dark outline, so the address also reads on a white picture


def with_site(mark: Image.Image, font_file: Path) -> Image.Image:
    """The mark with the website's address centred under it."""
    width = round(SIZE * WIDE)
    size = 40
    while ImageFont.truetype(str(font_file), size + 1).getlength(SITE) + 2 * EDGE <= width:
        size += 1
    font = ImageFont.truetype(str(font_file), size)
    top = round(SIZE * 0.97)
    left, up, right, down = font.getbbox(SITE, stroke_width=EDGE)
    img = Image.new("RGBA", (width, top + down - up), (0, 0, 0, 0))
    img.alpha_composite(mark, ((width - SIZE) // 2, 0))
    ImageDraw.Draw(img).text(
        ((width - (right - left)) / 2 - left, top - up), SITE, font=font, fill=PAPER, stroke_width=EDGE, stroke_fill=INK
    )
    return img


def point(x: float, y: float) -> tuple[float, float]:
    return (x * UNIT, y * UNIT)


def cubic(p0, p1, p2, p3, steps: int = 160):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        pts.append(point(x, y))
    return pts


def main() -> None:
    img = Image.new("RGBA", (SIZE * S, SIZE * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    r = 28 * UNIT
    d.ellipse([C - r, C - r, C + r, C + r], fill=PAPER)

    tri = [point(25, 23), point(43, 32), point(25, 41)]
    d.polygon(tri, fill=INK)
    d.line([*tri, tri[0]], fill=INK, width=int(round(3 * UNIT)), joint="curve")

    wave = cubic((2, 41), (22, 58), (40, 6), (62, 23))
    cap = 2 * UNIT
    for x, y in wave:
        d.ellipse([x - cap, y - cap, x + cap, y + cap], fill=INK)

    out = img.resize((SIZE, SIZE), Image.LANCZOS)
    root = Path(__file__).resolve().parents[1]
    static = root / "apps" / "api" / "static"
    stamp = with_site(out, static / "fonts" / "jakarta-700.ttf")
    for target, picture in ((root / "twistclip" / "assets" / "logo-site.png", stamp), (static / "logo.png", out)):
        target.parent.mkdir(parents=True, exist_ok=True)
        picture.save(target, "PNG", optimize=True)
        print(f"wrote {target} ({target.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
