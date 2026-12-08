"""The selftopo logo: a fingerprint of contour lines with the pulse line running through it.

Three egg-shaped ridges are each split by the pulse line into an upper arch and a lower bowl; the
pulse line runs in through a gap on the left, peaks, dips and ends in the blue dot that sits in a
gap of the outer ridge on the right. Every SVG file of the logo is generated from the geometry
here, so the files never drift apart:

    python tools/logo.py            # writes the SVG files into dashboard/icons/ and the
                                    # logo symbol into dashboard/index.html
    node tools/render_icons.mjs     # renders the PNG icons from them (needs Playwright)
"""

from __future__ import annotations

import math
from pathlib import Path

ICONS = Path(__file__).resolve().parents[1] / "dashboard" / "icons"

# Geometry in the mark's own units; the pulse line runs along y = CY.
STROKE = 10
CX, CY = 100, 128
RX = (80, 60, 40)          # half width of the outer, middle and inner ridge
RY_TOP = (100, 80, 60)     # height of each upper arch above the pulse line
RY_BOTTOM = (90, 70, 50)   # depth of each lower bowl below it
BAND = 20                  # ridges end this far above and below the pulse line
DOT_BAND = 26              # the outer ridge leaves more room next to the dot
DOT = (180, 128, 11)       # centre x, centre y, radius
PULSE = ((20, 128), (80, 128), (92, 92), (106, 148), (113, 128), (172, 128))

# Bounding box of everything drawn, strokes included, with a little air around it.
VIEWBOX = (8, 16, 190, 214)

LIGHT = {"ink": "#1f1a17", "dot": "#2a78d6"}
DARK = {"ink": "#fbf8f3", "dot": "#3987e5"}
APP = {"ink": "#f0efec", "dot": "#3987e5", "background": "#0b0b0b"}


def _point(ridge: int, degrees: float) -> tuple[float, float]:
    """A point on a ridge; 0° is to the right, 90° straight up."""
    rad = math.radians(degrees)
    ry = RY_TOP[ridge] if math.sin(rad) >= 0 else RY_BOTTOM[ridge]
    return CX + RX[ridge] * math.cos(rad), CY - ry * math.sin(rad)


def _angle(ridge: int, dy: float) -> float:
    """Angle of the point on the right half of a ridge that lies dy above the pulse line."""
    ry = RY_TOP[ridge] if dy >= 0 else RY_BOTTOM[ridge]
    return math.degrees(math.asin(dy / ry))


def ridges() -> list[tuple[int, float, float]]:
    """Every ridge segment as (ridge, start angle, end angle), each less than half an ellipse.

    Upper arches run clockwise from left to right, lower bowls the other way round. The outer
    ridge stays open at the lower left and the middle arch has a break at the upper right, so the
    print reads as a fingerprint, not a target.
    """
    return [
        (0, 180 - _angle(0, BAND), _angle(0, DOT_BAND)),
        (0, 222, 360 + _angle(0, -DOT_BAND)),
        (1, 180 - _angle(1, BAND), 72),
        (1, 46, _angle(1, BAND)),
        (1, 180 - _angle(1, -BAND), 360 + _angle(1, -BAND)),
        (2, 180 - _angle(2, BAND), _angle(2, BAND)),
        (2, 180 - _angle(2, -BAND), 360 + _angle(2, -BAND)),
    ]


def ridge_points(ridge: int, start: float, end: float, steps: int = 120) -> list[tuple[float, float]]:
    """Points along a ridge segment, for the tests that check the spacing."""
    return [_point(ridge, start + (end - start) * i / steps) for i in range(steps + 1)]


def _arc(ridge: int, start: float, end: float) -> str:
    (x0, y0), (x1, y1) = _point(ridge, start), _point(ridge, end)
    upper = math.sin(math.radians((start + end) / 2)) >= 0
    ry = RY_TOP[ridge] if upper else RY_BOTTOM[ridge]
    return f"M{x0:.1f} {y0:.1f}A{RX[ridge]} {ry} 0 0 {1 if upper else 0} {x1:.1f} {y1:.1f}"


def mark(colours: dict[str, str]) -> str:
    """The mark as SVG elements in its own units."""
    pulse = "M" + "L".join(f"{x} {y}" for x, y in PULSE)
    paths = "".join(f'<path d="{_arc(*segment)}"/>' for segment in ridges())
    x, y, r = DOT
    dot = colours["dot"]
    # A CSS variable only works as a style, not as a presentation attribute
    fill = f'style="fill:{dot}"' if dot.startswith("var(") else f'fill="{dot}"'
    return (
        f'<g fill="none" stroke="{colours["ink"]}" stroke-width="{STROKE}" stroke-linecap="round" '
        f'stroke-linejoin="round">{paths}<path d="{pulse}"/></g>'
        f'<circle cx="{x}" cy="{y}" r="{r}" {fill}/>'
    )


def _svg(view_box: str, body: str, size: str = "") -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view_box}"{size}>'
        f"<title>selftopo</title>{body}</svg>\n"
    )


def logo(colours: dict[str, str]) -> str:
    """The mark alone on a transparent background, cropped to its bounding box."""
    return _svg(" ".join(map(str, VIEWBOX)), mark(colours))


def app_icon(height: float, rounded: bool) -> str:
    """The mark centred on the dark app background, on a 512 × 512 canvas.

    rounded: a rounded square with transparent corners (icon, favicon); without it the square is
    filled to the edges, for masks that the system cuts itself (maskable, Apple touch icon).
    """
    vx, vy, vw, vh = VIEWBOX
    scale = height / vh
    tx, ty = 256 - (vx + vw / 2) * scale, 256 - (vy + vh / 2) * scale
    radius = ' rx="112"' if rounded else ""
    body = (
        f'<rect width="512" height="512"{radius} fill="{APP["background"]}"/>'
        f'<g transform="translate({tx:.2f} {ty:.2f}) scale({scale:.4f})">{mark(APP)}</g>'
    )
    return _svg("0 0 512 512", body)


def symbol() -> str:
    """The mark as a symbol for the dashboard's icon sprite: lines in the text colour, the dot in
    the page's blue (--s1), so it follows the light and the dark theme."""
    view_box = " ".join(map(str, VIEWBOX))
    return f'<symbol id="logo" viewBox="{view_box}">{mark({"ink": "currentColor", "dot": "var(--s1)"})}</symbol>'


def update_dashboard(html: str) -> str:
    """The dashboard's HTML with its logo symbol replaced by the current one."""
    start = html.index('<symbol id="logo" ')
    end = html.index("</symbol>", start) + len("</symbol>")
    return html[:start] + symbol() + html[end:]


# Height of the mark on the 512 canvas. The maskable one keeps the whole mark inside the safe
# zone, the circle of radius 204 px (40 %) around the centre that every mask leaves visible.
ICON_MARK_HEIGHT = 312
MASKABLE_MARK_HEIGHT = 280


def files() -> dict[str, str]:
    """Every generated SVG file, by name in dashboard/icons/."""
    return {
        "logo.svg": logo(LIGHT),
        "logo-dark.svg": logo(DARK),
        "icon.svg": app_icon(ICON_MARK_HEIGHT, rounded=True),
        "maskable.svg": app_icon(MASKABLE_MARK_HEIGHT, rounded=False),
    }


if __name__ == "__main__":
    for name, text in files().items():
        (ICONS / name).write_text(text, encoding="utf-8")
        print(f"wrote dashboard/icons/{name}")
    page = ICONS.parent / "index.html"
    page.write_text(update_dashboard(page.read_text(encoding="utf-8")), encoding="utf-8")
    print("updated the logo symbol in dashboard/index.html")
