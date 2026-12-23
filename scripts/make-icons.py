#!/usr/bin/env python3
"""Regenerate every logo image from the one source drawing, web/favicon.svg.

Run after editing the logo:  python3 scripts/make-icons.py
Needs Playwright and Pillow (developer tools only; the app itself needs neither).

Writes   web/favicon.ico            16/32/48 px browser tab icon
         web/apple-touch-icon.png   180 px iOS home-screen icon
         web/icon-192.png, web/icon-512.png   Android / install icons (see manifest.json)
and copies the same two paths into the header logo and the front-page logo in web/index.html.
"""
import re
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parent.parent / "web"
BG = "#09090b"


def main():
    svg = (WEB / "favicon.svg").read_text(encoding="utf-8").strip()
    inner = re.search(r"<svg[^>]*>(.*)</svg>", svg, re.S).group(1)
    lid = re.search(r'data-logo="lid"[^>]*? d="([^"]+)"', svg).group(1)
    body = re.search(r'data-logo="body"[^>]*? d="([^"]+)"', svg).group(1)
    # Home-screen icons: same mark with breathing room on a full dark square.
    padded = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-8 -8 80 80"><rect x="-8" y="-8" width="80" height="80" fill="%s"/>%s</svg>' % (BG, inner)

    def render(browser, markup, size, path):
        page = browser.new_page(viewport={"width": size, "height": size})
        page.set_content('<body style="margin:0;background:%s">' % BG + markup.replace("<svg ", '<svg width="%d" height="%d" style="display:block" ' % (size, size), 1))
        page.wait_for_timeout(150)
        page.screenshot(path=str(path))
        page.close()

    tmp = WEB / ".icon-tmp"
    tmp.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name, size in (("apple-touch-icon.png", 180), ("icon-192.png", 192), ("icon-512.png", 512)):
            render(browser, padded, size, WEB / name)
        for size in (16, 32, 48):
            render(browser, svg, size, tmp / ("%d.png" % size))
        browser.close()
    frames = [Image.open(tmp / ("%d.png" % s)).convert("RGBA") for s in (48, 32, 16)]
    frames[0].save(WEB / "favicon.ico", format="ICO", sizes=[(48, 48), (32, 32), (16, 16)], append_images=frames[1:])
    for f in tmp.iterdir():
        f.unlink()
    tmp.rmdir()

    index = WEB / "index.html"
    html = index.read_text(encoding="utf-8")
    html, n1 = re.subn(r'(data-logo="lid"[^>]*? d=")[^"]+"', lambda m: m.group(1) + lid + '"', html)
    html, n2 = re.subn(r'(data-logo="body"[^>]*? d=")[^"]+"', lambda m: m.group(1) + body + '"', html)
    index.write_text(html, encoding="utf-8")
    print("icons written; %d lid and %d body paths synced in index.html" % (n1, n2))
    verify(lid)


def c_points(lid):
    """Sample points (64-unit logo space) read off the C's own outline: two arms, the spine, and the open counter."""
    p = [tuple(float(x) for x in pt.split()) for pt in lid.split(" Z M")[1].rstrip(" Z").split(" L")]
    mid = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    return {"dark": [mid(p[0], p[2]), mid(p[5], p[7]), mid(p[0], p[4])], "light": [mid(p[3], p[5])]}


SMALL_C = {"dark": [(34, 14), (34, 22), (26, 18)], "light": [(34, 18)]}   # the 16 px drawing


def has_c(im, lid, pad=0):
    """True when the C is visible in this image: its strokes are dark and its counter is light."""
    im = im.convert("L")
    k = im.width / (64 + 2 * pad)
    pts = SMALL_C if im.width <= 24 else c_points(lid)
    lum = lambda x, y: im.getpixel((min(im.width - 1, int((x + pad) * k)), min(im.height - 1, int((y + pad) * k))))
    return all(lum(*q) < 110 for q in pts["dark"]) and all(lum(*q) > 150 for q in pts["light"])


def verify(lid):
    """Every logo image file, and every size inside favicon.ico, must show the C."""
    results = []
    sizes = sorted(Image.open(WEB / "favicon.ico").info["sizes"])
    for size in sizes:
        frame = Image.open(WEB / "favicon.ico")
        frame.size = size
        frame.load()
        results.append(("favicon.ico %dpx" % size[0], has_c(frame, lid)))
    for name in ("apple-touch-icon.png", "icon-192.png", "icon-512.png"):
        results.append((name, has_c(Image.open(WEB / name), lid, pad=8)))
    for name, ok in results:
        print("  %-24s C %s" % (name, "present" if ok else "MISSING"))
    if not all(ok for _, ok in results):
        raise SystemExit("logo check failed: the C is missing from at least one image")


if __name__ == "__main__":
    main()
