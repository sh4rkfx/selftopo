"""Logo and app icons

The logo is a fingerprint of contour lines with the pulse line running through it, ending in the
blue dot. All its files are generated from one geometry (tools/logo.py); these tests check that the
files match it, that the drawing stays clean at every size, and that every page, the manifest and
the README use it.
"""

# ruff: noqa: E501

import importlib.util
import json
import math
import re
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "dashboard" / "icons"

_spec = importlib.util.spec_from_file_location("logo", ROOT / "tools" / "logo.py")
logo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(logo)


def _png(path: Path) -> tuple[int, int, list[bytes]]:
    """Width, height and RGBA rows of an 8-bit RGB or RGBA PNG, decoded with the standard library."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width = 8, b"", 0
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            width, height, depth, colour = struct.unpack(">IIBB", chunk[:10])
            assert depth == 8 and colour in (2, 6)
            bpp = 4 if colour == 6 else 3
        elif kind == b"IDAT":
            idat += chunk
        pos += 12 + length
    raw, stride, rows, prev = zlib.decompress(idat), width * bpp, [], bytearray(width * bpp)
    for y in range(height):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
            if kind == 1:
                line[i] = (line[i] + a) & 255
            elif kind == 2:
                line[i] = (line[i] + b) & 255
            elif kind == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif kind == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        prev = line
        rows.append(bytes(line) if bpp == 4 else b"".join(bytes(line[i:i + 3]) + b"\xff" for i in range(0, stride, 3)))
    return width, height, rows


def _pixel(rows: list[bytes], x: int, y: int) -> tuple[int, ...]:
    return tuple(rows[y][x * 4:x * 4 + 4])


def _to_icon(x: float, y: float, edge: int, height: float) -> tuple[int, int]:
    """Where a point of the mark lands on an icon of the given edge length."""
    vx, vy, vw, vh = logo.VIEWBOX
    scale = height / vh
    return (round((256 + (x - vx - vw / 2) * scale) * edge / 512), round((256 + (y - vy - vh / 2) * scale) * edge / 512))


def _segments():
    ridges = [logo.ridge_points(*segment) for segment in logo.ridges()]
    pulse = []
    for (x0, y0), (x1, y1) in zip(logo.PULSE, logo.PULSE[1:], strict=False):
        pulse += [(x0 + (x1 - x0) * i / 60, y0 + (y1 - y0) * i / 60) for i in range(61)]
    return ridges, pulse


def _gap(a, b) -> float:
    """Free space between two stroked lines given as points along their centre lines."""
    return min(math.dist(p, q) for p in a for q in b) - logo.STROKE


def test_logo_files_match_the_geometry(given):
    """Every SVG file of the logo in dashboard/icons is exactly what tools/logo.py generates, so no file drifts from the others."""
    expected = logo.files()
    given(files=sorted(expected))
    for name, text in expected.items():
        assert (ICONS / name).read_text(encoding="utf-8") == text


def test_no_two_lines_of_the_mark_touch(given):
    """Between any two ridges, and between each ridge and the pulse line, there is at least one stroke width of free space; the dot keeps the same distance from the ridges."""
    ridges, pulse = _segments()
    given(stroke=logo.STROKE, ridges=len(ridges))
    for i, a in enumerate(ridges):
        assert _gap(a, pulse) >= logo.STROKE - 0.5
        for b in ridges[i + 1:]:
            assert _gap(a, b) >= logo.STROKE - 0.5
    x, y, r = logo.DOT
    nearest_ridge = min(math.dist((x, y), p) for a in ridges for p in a) - r - logo.STROKE / 2
    assert nearest_ridge >= logo.STROKE


def test_pulse_line_ends_in_the_blue_dot(given):
    """The pulse line runs in from the left, makes one peak up and one smaller dip down, and ends inside the blue dot that sits in the gap of the outer ridge."""
    ys = [y for _, y in logo.PULSE]
    baseline = logo.CY
    x, y, r = logo.DOT
    end = logo.PULSE[-1]
    given(pulse=logo.PULSE, dot=logo.DOT)
    assert ys[0] == ys[-1] == baseline
    assert baseline - min(ys) > max(ys) - baseline > 0
    assert math.dist(end, (x, y)) <= r
    assert x == logo.CX + logo.RX[0]
    assert logo.LIGHT["dot"] == "#2a78d6" and logo.DARK["dot"] == logo.APP["dot"] == "#3987e5"


def test_mark_fits_its_viewbox(given):
    """Every line and the dot lie inside the viewBox of logo.svg with their full stroke, so nothing is cut off."""
    ridges, pulse = _segments()
    vx, vy, vw, vh = logo.VIEWBOX
    half = logo.STROKE / 2
    points = [p for a in ridges for p in a] + pulse
    x, y, r = logo.DOT
    left, right = min(p[0] for p in points) - half, max(max(p[0] for p in points) + half, x + r)
    top, bottom = min(p[1] for p in points) - half, max(p[1] for p in points) + half
    given(viewbox=logo.VIEWBOX, drawn=[round(v, 1) for v in (left, top, right, bottom)])
    assert vx <= left and right <= vx + vw
    assert vy <= top and bottom <= vy + vh


def test_maskable_icon_keeps_the_mark_in_the_safe_zone(given):
    """On the maskable icon every part of the mark lies within 204 px (40 %) of the centre, the circle that every Android mask leaves visible."""
    ridges, pulse = _segments()
    half = logo.STROKE / 2
    x, y, r = logo.DOT
    scale = logo.MASKABLE_MARK_HEIGHT / logo.VIEWBOX[3]
    far = max(
        max(math.dist(_to_icon(px, py, 512, logo.MASKABLE_MARK_HEIGHT), (256, 256)) + half * scale for a in ridges + [pulse] for px, py in a),
        math.dist(_to_icon(x, y, 512, logo.MASKABLE_MARK_HEIGHT), (256, 256)) + r * scale,
    )
    given(farthest_px=round(far, 1))
    assert far <= 204


def test_png_icons_show_the_new_mark(given):
    """Each PNG icon has its size and shows the new mark: the blue dot at the end of the pulse line, the light outer ridge at the top, and the dark background between the ridges."""
    targets = {
        "icon-512.png": (512, logo.ICON_MARK_HEIGHT),
        "icon-192.png": (192, logo.ICON_MARK_HEIGHT),
        "maskable-512.png": (512, logo.MASKABLE_MARK_HEIGHT),
        "apple-touch-icon.png": (180, logo.MASKABLE_MARK_HEIGHT),
        "favicon-32.png": (32, logo.ICON_MARK_HEIGHT),
    }
    x, y, _ = logo.DOT
    for name, (edge, height) in targets.items():
        width, tall, rows = _png(ICONS / name)
        given(icon=name, size=f"{width}x{tall}")
        assert (width, tall) == (edge, edge)
        r, g, b, _a = _pixel(rows, *_to_icon(x, y, edge, height))
        assert b > 180 and r < 120
        if edge >= 180:
            top = _pixel(rows, *_to_icon(logo.CX, logo.CY - logo.RY_TOP[0], edge, height))
            between = _pixel(rows, *_to_icon(logo.CX, logo.CY - (logo.RY_TOP[0] + logo.RY_TOP[1]) / 2, edge, height))
            assert min(top[:3]) > 200
            assert max(between[:3]) < 40


def test_pages_and_manifest_use_the_logo(given):
    """The dashboard, the test page and the start page offer icon.svg as favicon, the manifest lists it, and the service worker keeps it for offline use."""
    link = '<link rel="icon" href="icons/icon.svg" type="image/svg+xml">'
    dashboard = (ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
    tests_page = (ROOT / "dashboard" / "tests.html").read_text(encoding="utf-8")
    start = (ROOT / "index.html").read_text(encoding="utf-8")
    manifest = json.loads((ROOT / "dashboard" / "manifest.webmanifest").read_text(encoding="utf-8"))
    worker = (ROOT / "dashboard" / "sw.js").read_text(encoding="utf-8")
    given(manifest_icons=[i["src"] for i in manifest["icons"]])
    assert link in dashboard and link in tests_page
    assert '<link rel="icon" href="dashboard/icons/icon.svg" type="image/svg+xml">' in start
    assert {"src": "icons/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"} in manifest["icons"]
    for icon in manifest["icons"]:
        assert (ROOT / "dashboard" / icon["src"]).is_file()
    cached = re.findall(r'"\./(icons/[^"]+)"', worker)
    assert "icons/icon.svg" in cached
    for path in cached:
        assert (ROOT / "dashboard" / path).is_file()


def test_readme_shows_the_logo_in_light_and_dark(given):
    """The README opens with the logo, in ink on light backgrounds and in paper white on dark ones."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    head = readme[:readme.index("# selftopo")]
    given(head=head.strip().splitlines()[:3])
    assert '<source media="(prefers-color-scheme: dark)" srcset="dashboard/icons/logo-dark.svg">' in head
    assert '<img src="dashboard/icons/logo.svg"' in head


def _css_rule(html: str, selector: str, within: str = "") -> str:
    """The declarations of a CSS rule, optionally inside the block that starts with `within`."""
    css = html[html.index("<style>", html.index("<style>") + 1):]
    if within:
        css = css[css.index(within):]
    start = css.index(selector + " {") + len(selector) + 2
    return css[start:css.index("}", start)].strip()


def test_bar_opens_with_the_logo(given):
    """The navigation bar starts with the logo, mark and name selftopo, before the areas; it leads to the overview and has the name as its accessible label. The mark is the dashboard's own symbol, generated from the same geometry as the icons."""
    html = (ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
    bar = html[html.index('<div class="bar-in">'):html.index("</nav>", html.index('<div class="bar-in">'))]
    brand = bar.split("\n")[1].strip()
    given(brand=brand)
    assert brand == '<a class="brand" href="#top" aria-label="selftopo" title="Zum Überblick (Taste 0)"><svg class="logo-mark" aria-hidden="true"><use href="#logo"/></svg><span class="logo-name">selftopo</span></a>'
    assert bar.index('class="brand"') < bar.index('<nav class="nav"')
    assert html.count('<symbol id="logo" ') == 1
    assert logo.symbol() in html
    assert '<div class="logo">' not in html


def test_bar_logo_is_shown_and_follows_the_theme(given):
    """The bar's logo is no longer hidden; its lines take the text colour and the dot the page's blue, so it reads in the light and the dark theme, and a thin line separates it from the areas."""
    html = (ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
    hidden = next(line for line in html.splitlines() if "display: none !important" in line and ".bar .seg-host" in line)
    rule = _css_rule(html, ".brand")
    given(hidden=hidden, brand=rule)
    assert ".brand" not in hidden
    assert "color: var(--ink);" in rule and "border-right: 1px solid var(--ring);" in rule
    assert 'stroke="currentColor"' in logo.symbol() and 'style="fill:var(--s1)"' in logo.symbol()


def test_bar_logo_has_text_on_desktop_and_only_the_mark_on_phones(given):
    """Wide screens show the mark (26 px, in its own proportions) next to the name; below 760 px the name is hidden and the mark stands alone, so the areas keep their room."""
    html = (ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
    mark = _css_rule(html, ".brand .logo-mark")
    name = _css_rule(html, ".brand .logo-name")
    phone = _css_rule(html, ".brand .logo-name", within="  .brand { gap: 0;")
    given(mark=mark, name=name, phone=phone)
    assert mark == "width: 23px; height: 26px;"
    assert abs(23 / 26 - logo.VIEWBOX[2] / logo.VIEWBOX[3]) < 0.03
    assert "font-family: var(--font-display);" in name and "font-weight: 700;" in name
    assert phone == "display: none;"
    media = html[html.index("@media (max-width: 759px) {\n  .brand { gap: 0;") - 40:html.index("  .brand { gap: 0;")]
    assert "@media (max-width: 759px)" in media


def test_header_logo_name_has_an_english_entry(given):
    """The name next to the mark is a text block of its own; the English dictionary has an entry for it, so the English page lists nothing as missing."""
    html = (ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
    block = html[html.index('<script type="application/json" id="i18n-en">'):]
    block = block[block.index(">") + 1:block.index("</script>")]
    english = json.loads(block)
    given(entry=english.get("selftopo"))
    assert english.get("selftopo") == "selftopo"
