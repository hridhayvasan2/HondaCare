"""Live headless-browser check for HondaCare 3D.

Usage:  python3 tests/e2e_browser.py [base_url]
Set E2E_PART=themes, modes, location or langs to run one part; E2E_LANGS=de,fr picks languages.
Without a base_url it starts its own server on a free port with a temporary database.
Requires Playwright for Python (pip install playwright && playwright install chromium).
"""
import io
import json
import os
import re
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.sync_api import sync_playwright  # noqa: E402

try:  # Pillow is optional: it only adds the per-size tab-icon pixel checks
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

SHOTS = os.environ.get("E2E_SHOTS")
WARNING = "Replace once ONLY with matching amps. If it blows again, stop and see a mechanic."
results = []


# Records one mode change: how opaque the covering layer was at the instant the page was re-coloured, and every animation that ran on it.
DIP_WATCH = """() => { window.__dip = { covered: [], anims: [], other: [] }; window.__dipStop = false;
    if (!window.__dipObs) (window.__dipObs = new MutationObserver(() => { const c = document.querySelector('#modeCurtain'); window.__dip.covered.push(c ? getComputedStyle(c).opacity : 'no cover'); })).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    const tick = () => { const c = document.querySelector('#modeCurtain');
        if (c) for (const a of c.getAnimations()) { const k = a.effect.getKeyframes(), props = Object.keys(k[0]).filter(p => !['offset', 'easing', 'composite', 'computedOffset'].includes(p)).join('+');
            const sig = props + ' ' + k[0].opacity + '>' + k[k.length - 1].opacity + ' ' + a.effect.getTiming().duration + 'ms'; if (!window.__dip.anims.includes(sig)) window.__dip.anims.push(sig); }
        for (const a of document.getAnimations()) { const e = a.effect, ps = e && e.pseudoElement; if (ps && String(ps).includes('view-transition') && !window.__dip.other.includes(ps)) window.__dip.other.push(ps); }
        if (!window.__dipStop) requestAnimationFrame(tick); }; tick(); }"""
DIP = {"covered": ["1"], "anims": ["opacity 0>1 130ms", "opacity 1>0 240ms"], "other": []}     # the one animation every mode change must use


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("  ok   " if cond else "  FAIL ") + name + (("  -> " + str(detail)) if detail and not cond else ""))


def shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=os.path.join(SHOTS, name + ".png"))


def dbg(page, which="viewer"):
    return page.evaluate("w => window.__hondacare[w].debug()", which)


def options(page, sel):
    return page.eval_on_selector_all(sel + " option", "els => els.map(e => e.textContent)")


def pick_vehicle(page, year, slug):
    page.select_option("#yearSelect", str(year))
    page.wait_for_selector("#modelField:not([hidden])")
    page.select_option("#modelSelect", slug)
    page.wait_for_selector("#pathCards:not([hidden])")


def run_theme(browser, base, theme):
    print("\n== %s ==" % theme)
    T = theme + ": "
    ctx = browser.new_context(viewport={"width": 1360, "height": 900})
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror: %s" % e))
    page.on("requestfailed", lambda r: errors.append("requestfailed: %s" % r.url))
    page.on("response", lambda r: errors.append("http %s %s" % (r.status, r.url)) if r.status >= 400 else None)
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")

    # ---- theme switching + persistence
    check(T + "default theme is Mono Carbon", page.get_attribute("html", "data-theme") == "carbon")
    if theme == "paper":
        page.click("#menuBtn")
        page.click('[data-theme-set="paper"]')
        page.wait_for_function("document.documentElement.dataset.theme === 'paper' && !document.documentElement.classList.contains('theme-anim')")
        page.reload()
        page.wait_for_function("window.__hondacare")
    bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
    check(T + "theme persisted + canvas colour", page.get_attribute("html", "data-theme") == theme and bg == ("rgb(9, 9, 11)" if theme == "carbon" else "rgb(244, 244, 245)"), bg)
    check(T + "theme button pressed", page.get_attribute('[data-theme-set="%s"]' % theme, "aria-pressed") == "true")

    # ---- front page, logo and tab icon
    check(T + "front page is the first screen", page.is_visible("#homePage") and page.is_hidden("#page1") and page.is_visible("#homeStart"))
    check(T + "no wizard step marked current on the front page", page.locator('#wizard [aria-current="step"]').count() == 0)
    # one logo everywhere: header, front page and every icon file are the same drawing
    src = page.evaluate("fetch('favicon.svg').then(r => r.text())")
    lid = re.search(r'data-logo="lid"[^>]*? d="([^"]+)"', src).group(1)
    body = re.search(r'data-logo="body"[^>]*? d="([^"]+)"', src).group(1)
    marks = page.evaluate("""() => ['#brandHome .brand-mark', '.home-mark'].map(sel => ['lid', 'body'].map(k => document.querySelector(sel + ' [data-logo="' + k + '"]').getAttribute('d')))""")
    check(T + "header logo and front-page logo are the same artwork as the tab icon", marks == [[lid, body], [lid, body]], marks)
    check(T + "C is drawn in the H's letterform (straight strokes only, no curves)", not re.search(r"[AaCcQqSsTt]", lid + body) and lid.count(" Z") == 2)
    # sample points read off the C's own outline: both arms and the spine must be dark, the open counter light
    cp = [tuple(float(x) for x in pt.split()) for pt in lid.split(" Z M")[1].rstrip(" Z").split(" L")]
    mid = lambda p, q: [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]
    probes = {"dark": [mid(cp[0], cp[2]), mid(cp[5], cp[7]), mid(cp[0], cp[4]), [16, 38], [32, 47]], "light": [mid(cp[3], cp[5]), [32, 38]]}
    c_px = page.evaluate("""probes => Promise.all([['favicon.svg', 0], ['favicon.ico', 0], ['apple-touch-icon.png', 8], ['icon-192.png', 8], ['icon-512.png', 8]].map(([file, pad]) => new Promise(done => {
        const img = new Image(); img.onerror = () => done([file, 'did not decode']); img.onload = () => {
        const c = document.createElement('canvas'); c.width = c.height = 256; const x = c.getContext('2d'); x.drawImage(img, 0, 0, 256, 256);
        const k = 256 / (64 + 2 * pad), lum = ([px, py]) => { const d = x.getImageData(Math.round((px + pad) * k), Math.round((py + pad) * k), 1, 1).data; return d[0] + d[1] + d[2]; };
        done([file, probes.dark.map(lum), probes.light.map(lum), lum([-pad + 1, -pad + 1])]); };
        img.src = file + '?t=' + Date.now(); })))""", probes)
    check(T + "every icon file shows the same C + H cube (tab, iOS, Android)", len(c_px) == 5 and all(len(r) == 4 and max(r[1]) < 200 and min(r[2]) > 560 and r[3] < 60 for r in c_px), c_px)
    if Image is not None:
        ico = Image.open(io.BytesIO(page.request.get(base + "/favicon.ico").body()))
        seen = []
        for size in sorted(ico.info["sizes"]):
            frame = Image.open(io.BytesIO(page.request.get(base + "/favicon.ico").body()))
            frame.size = size
            frame.load()
            g, k = frame.convert("L"), size[0] / 64
            pts = {"dark": [[34, 14], [34, 22], [26, 18]], "light": [[34, 18]]} if size[0] <= 24 else {"dark": probes["dark"][:3], "light": probes["light"][:1]}
            lum = lambda q: g.getpixel((int(q[0] * k), int(q[1] * k)))
            seen.append((size[0], all(lum(q) < 110 for q in pts["dark"]) and all(lum(q) > 150 for q in pts["light"])))
        check(T + "the C is visible at every tab-icon size, including 16 px", [x[0] for x in seen] == [16, 32, 48] and all(x[1] for x in seen), seen)
        page.evaluate("""() => { const d = document.createElement('div'); d.id = 'icoProbe'; d.style.cssText = 'position:fixed;left:0;top:0;width:16px;height:16px;z-index:99999;background:#09090b';
            d.innerHTML = '<img src="favicon.svg?probe=' + Date.now() + '" width="16" height="16" style="display:block">'; document.body.append(d); return d.querySelector('img').decode(); }""")
        tiny = Image.open(io.BytesIO(page.locator("#icoProbe").screenshot())).convert("L")
        page.evaluate("document.querySelector('#icoProbe').remove()")
        check(T + "the SVG tab icon switches to its 16 px drawing, C still visible", tiny.size == (16, 16) and tiny.getpixel((8, 3)) < 110 and tiny.getpixel((8, 5)) < 110 and tiny.getpixel((6, 4)) < 110 and tiny.getpixel((8, 4)) > 150,
              [tiny.getpixel(q) for q in ((8, 3), (8, 5), (6, 4), (8, 4))])
    manifest = page.evaluate("fetch(document.querySelector('link[rel=manifest]').href).then(r => r.json())")
    check(T + "web manifest lists the 192 and 512 px logo icons", [i["sizes"] for i in manifest["icons"]] == ["192x192", "512x512", "512x512"] and manifest["name"] == "HondaCare 3D")
    check(T + "header logo large enough to read the C", page.evaluate("document.querySelector('#brandHome .brand-mark').getBoundingClientRect().width") >= 34)
    check(T + "logo in header and hero", page.is_visible("#brandHome .brand-mark") and page.is_visible(".home-mark") and "HONDACARE" in page.inner_text("#brandHome").upper())
    icons = page.evaluate("""async () => Promise.all([...document.querySelectorAll('link[rel~="icon"], link[rel="apple-touch-icon"]')].map(async l => {
        const r = await fetch(l.href); return [l.getAttribute('href'), r.status, r.headers.get('content-type') || '', (await r.arrayBuffer()).byteLength]; }))""")
    check(T + "tab icons linked and served", [i[0] for i in icons] == ["favicon.ico?v=6", "favicon.svg?v=6", "apple-touch-icon.png?v=6"] and all(i[1] == 200 and i[2].startswith("image/") and i[3] > 300 for i in icons), icons)
    pixels = page.evaluate("""async () => Promise.all([...document.querySelectorAll('link[rel~="icon"], link[rel="apple-touch-icon"]')].map(l => new Promise(done => {
        const img = new Image();
        img.onerror = () => done([l.getAttribute('href'), 'did not decode']);
        img.onload = () => { const c = document.createElement('canvas'); c.width = c.height = 64; const x = c.getContext('2d'); x.drawImage(img, 0, 0, 64, 64);
            const d = x.getImageData(0, 0, 64, 64).data; let light = 0;
            for (let i = 0; i < d.length; i += 4) if (d[i] + d[i + 1] + d[i + 2] > 600) light++;
            done([l.getAttribute('href'), d[0] + d[1] + d[2], Math.round(light / 4096 * 100)]); };
        img.src = l.href; })))""")
    check(T + "tab icons are the light mark on a dark square, not a blank tile", all(len(i) == 3 and i[1] < 60 and 12 <= i[2] <= 55 for i in pixels), pixels)
    page.wait_for_function("!document.querySelector('#homeStat').hidden")
    stat = page.inner_text("#homeStat")
    check(T + "coverage line comes from the live catalogue", "12" in stat and "1996–2026" in stat and "5" in stat, stat)
    check(T + "three tiers previewed with their border styles", page.eval_on_selector_all(".home-tier-row .tier", "t => t.map(x => getComputedStyle(x).borderTopStyle)") == ["solid", "dashed", "double"])
    page.wait_for_timeout(2200)
    shot(page, theme + "-00-front-page")
    page.click("#homeStart")
    check(T + "start button opens page 1", page.is_visible("#page1") and page.is_hidden("#homePage") and page.get_attribute('#wizard [data-page="1"]', "aria-current") == "step")
    page.click("#brandHome")
    check(T + "logo returns to the front page", page.is_visible("#homePage") and page.is_hidden("#page1"))
    page.click('#wizard [data-page="1"]')
    check(T + "wizard step 1 also leaves the front page", page.is_visible("#page1") and page.is_hidden("#homePage"))

    # ---- credits: reachable from the footer on every page, even before a car is chosen
    check(T + "credits link in the footer, usable before a car is chosen", page.is_visible("#creditsBtn") and page.is_enabled("#creditsBtn") and page.is_disabled("#guideBtn"))
    page.click("#creditsBtn")
    cr = page.inner_text("#creditsDialog")
    check(T + "credits dialog opens: the maker first, then what it was made with", page.evaluate("document.querySelector('#creditsDialog').open")
          and page.eval_on_selector_all("#creditsDialog .cr-row", "r => r.map(x => x.dataset.credit)") == ["made", "about", "exp", "proj", "skills", "cert", "contact", "ai", "data", "map", "fonts", "tech", "honda"])
    for needle in ("Made by", "Hridhay S Vasan", "portfolio project", "Vellore Institute of Technology, Bhopal", "ADRIN, Department of Space", "RecognizeLIVE", "StockPilot", "Pillars of the Economy",
                   "Google Data Analytics Professional Certificate", "PostgreSQL", "AI coding assistant", "not been reviewed by native speakers", "not been checked against Honda", "OpenStreetMap contributors", "Jeremy Tribby", "SIL Open Font License",
                   "http.server and sqlite3", "not affiliated with or endorsed by Honda", "not a Honda logo"):
        check(T + "credits say: " + needle, needle.lower() in cr.lower())
    check(T + "credits link to the OpenStreetMap copyright page", page.get_attribute('#creditsDialog [data-credit="map"] .cr-link', "href") == "https://www.openstreetmap.org/copyright" and page.get_attribute('#creditsDialog [data-credit="map"] .cr-link', "target") == "_blank")
    check(T + "credits contact links: email, phone, LinkedIn, GitHub", page.eval_on_selector_all('#creditsDialog [data-credit="contact"] a', "a => a.map(x => x.getAttribute('href'))")
          == ["mailto:vhridhay23@gmail.com", "tel:+916266638242", "https://www.linkedin.com/in/hridhayv-senthil-7bb31428a", "https://github.com/hridhayvasan2"])
    check(T + "phone number shown as on the résumé and tappable", page.inner_text('#creditsDialog [data-credit="contact"] a[href^="tel:"]') == "+91-6266638242")
    check(T + "CGPA is not shown anywhere on the page", "CGPA" not in page.content() and "7.7" not in page.inner_text("#creditsDialog") and "7,7" not in page.inner_text("#creditsDialog"))
    page.locator('#creditsDialog [data-credit="honda"]').scroll_into_view_if_needed()
    check(T + "the long credits list scrolls inside the dialog", page.evaluate("(() => { const d = document.querySelector('#creditsDialog').getBoundingClientRect(), r = document.querySelector('#creditsDialog [data-credit=honda]').getBoundingClientRect(); return d.bottom <= window.innerHeight && r.bottom <= d.bottom + 1 && r.top >= d.top; })()"))
    page.locator("#creditName").scroll_into_view_if_needed()
    lay = page.evaluate("""() => { const d = document.querySelector('#creditsDialog'), rows = [...d.querySelectorAll('.cr-row')], px = (el, p) => parseFloat(getComputedStyle(el)[p]);
        const left = sel => [...new Set([...d.querySelectorAll(sel)].map(el => Math.round(el.getBoundingClientRect().left)))];
        return { rows: rows.length, lists: rows.filter(r => r.querySelectorAll('.cr-list > li').length >= 1).length, bullets: d.querySelectorAll('.cr-list > li').length,
                 marker: [...new Set([...d.querySelectorAll('.cr-list')].map(u => getComputedStyle(u).listStyleType))], body: Math.min(...[...d.querySelectorAll('.cr-row dd')].map(el => px(el, 'fontSize'))),
                 label: Math.min(...[...d.querySelectorAll('.cr-row dt')].map(el => px(el, 'fontSize'))), name: px(d.querySelector('#creditName'), 'fontSize'), group: px(d.querySelector('.cr-group'), 'fontSize'),
                 dtLeft: left('.cr-row dt'), liLeft: left('.cr-list > li'), align: [...new Set([...d.querySelectorAll('.cr-row dd, .cr-list li')].map(el => getComputedStyle(el).textAlign))], width: Math.round(d.getBoundingClientRect().width) }; }""")
    check(T + "credits: every entry is a bullet list with square bullets", lay["rows"] == 13 and lay["lists"] == 13 and lay["bullets"] == 34 and lay["marker"] == ["square"], lay)
    check(T + "credits: large type (text 17 px, labels 16 px, name 30 px)", lay["body"] >= 17 and lay["label"] >= 16 and lay["name"] >= 30 and lay["group"] >= 26, lay)
    check(T + "credits: labels share one left edge and bullets another, text left-aligned", len(lay["dtLeft"]) == 1 and len(lay["liLeft"]) == 1 and lay["liLeft"][0] > lay["dtLeft"][0] + 150 and lay["align"] in (["left"], ["start"]), lay)
    check(T + "credits text readable on the dialog background", page.evaluate("""() => { const lum = c => { const v = c.match(/[\\d.]+/g).slice(0, 3).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
        const d = document.querySelector('#creditsDialog'), bg = lum(getComputedStyle(d).backgroundColor);
        return [...d.querySelectorAll('dt, dd')].every(el => { const f = lum(getComputedStyle(el).color); return (Math.max(f, bg) + 0.05) / (Math.min(f, bg) + 0.05) >= 4.5; }); }"""))
    shot(page, theme + "-00b-credits")
    page.keyboard.press("Escape")
    check(T + "Esc closes credits", not page.evaluate("document.querySelector('#creditsDialog').open"))

    # ---- menu: slim header, one slide-in menu holding every destination and setting (locked state)
    is_open = lambda: page.evaluate("document.querySelector('#menuDialog').open")
    check(T + "menu button on the sticky bar, closed at load", page.is_visible("#menuBtn") and page.get_attribute("#menuBtn", "aria-expanded") == "false" and not is_open()
          and page.evaluate("getComputedStyle(document.querySelector('.rail')).position") == "sticky")
    check(T + "theme switch lives in the menu, not the header", page.locator(".top [data-theme-set]").count() == 0 and page.locator("#menuDialog [data-theme-set]").count() == 4)
    page.click("#menuBtn")
    page.wait_for_timeout(350)
    check(T + "menu opens as a full-height panel on the right", is_open() and page.get_attribute("#menuBtn", "aria-expanded") == "true"
          and page.evaluate("(() => { const r = document.querySelector('#menuDialog').getBoundingClientRect(); return Math.abs(r.right - innerWidth) < 1 && Math.abs(r.height - innerHeight) < 1 && r.top === 0 && r.width <= 380; })()"))
    items = page.eval_on_selector_all("#menuNav .menu-item", "b => b.map(x => [x.dataset.menu + (x.dataset.goto ? ':' + x.dataset.goto : ''), x.disabled, x.getAttribute('aria-current')])")
    check(T + "menu lists every destination", [i[0] for i in items] == ["home", "page:1", "page:2", "page:3", "page:4", "page:5", "guide:lights", "guide:stops", "guide:hood", "guide:minder", "search", "handoff", "credits", "download"], items)
    check(T + "before a car is chosen: only Home, Your Honda, Credits and Download are open, with the reason shown", [i[0] for i in items if not i[1]] == ["home", "page:1", "credits", "download"]
          and page.is_visible("#menuLock") and "Choose your Honda first" in page.inner_text("#menuLock") and page.inner_text("#menuCarName") == "Not selected yet" and page.inner_text("#menuCarBtn") == "Select my Honda →")
    check(T + "menu marks where you are", [i[0] for i in items if i[2] == "page"] == ["page:1"])
    check(T + "menu text readable on its background", page.evaluate("""() => { const lum = c => { const v = c.match(/[\\d.]+/g).slice(0, 3).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
        const bgOf = el => { let e = el, bg = 'rgba(0, 0, 0, 0)'; while (e && (bg === 'rgba(0, 0, 0, 0)' || bg === 'transparent')) { bg = getComputedStyle(e).backgroundColor; e = e.parentElement; } return lum(bg); };
        return [...document.querySelectorAll('#menuNav .menu-item:not(:disabled) > span:last-child, .menu-kicker, #menuLock, #menuTitle')].every(el => { const f = lum(getComputedStyle(el).color), b = bgOf(el); return (Math.max(f, b) + 0.05) / (Math.min(f, b) + 0.05) >= 4.5; }); }"""))
    shot(page, theme + "-00c-menu-locked")
    page.click('#menuNav [data-menu="home"]')
    check(T + "menu item navigates and closes the menu", page.is_visible("#homePage") and not is_open() and page.get_attribute("#menuBtn", "aria-expanded") == "false")
    page.click("#menuBtn")
    check(T + "menu now marks Home", page.get_attribute('#menuNav [data-menu="home"]', "aria-current") == "page" and page.get_attribute('#menuNav [data-goto="1"]', "aria-current") is None)
    page.keyboard.press("Escape")
    check(T + "Esc closes the menu and returns focus to its button", not is_open() and page.evaluate("document.activeElement.id") == "menuBtn")
    page.click("#menuBtn")
    page.click("#menuCarBtn")
    check(T + "menu's Select my Honda opens page 1", page.is_visible("#page1") and not is_open())

    # ---- initial locks
    check(T + "year placeholder", page.input_value("#yearSelect") == "" and options(page, "#yearSelect")[0] == "-- Select Model Year --")
    for sel in ("#modelField", "#variantField", "#driveSideField", "#genSummary", "#pathCards"):
        check(T + "hidden at load " + sel, page.is_hidden(sel))
    check(T + "badge Not selected yet", page.inner_text("#vehicleBadgeText") == "Not selected yet")
    for sel in ("#guideBtn", "#handoffBtn", "#searchBtn"):
        check(T + "disabled at load " + sel, page.is_disabled(sel))
    check(T + "wizard 2-5 disabled", page.eval_on_selector_all("#wizard button", "b => b.map(x => x.disabled)") == [False, True, True, True, True])
    check(T + "persistent footer", "hazard lights" in page.inner_text("#safetyFooter") and "Unofficial" in page.inner_text("#safetyFooter"))
    shot(page, theme + "-01-locked")

    # ---- year filtering
    page.select_option("#yearSelect", "2000")
    page.wait_for_selector("#modelField:not([hidden])")
    check(T + "2000 models", options(page, "#modelSelect")[1:] == ["Civic", "Accord", "CR-V", "Odyssey"], options(page, "#modelSelect"))
    check(T + "paths still hidden after year only", page.is_hidden("#pathCards") and page.is_disabled("#guideBtn"))
    page.select_option("#yearSelect", "2025")
    page.wait_for_function("[...document.querySelectorAll('#modelSelect option')].some(o => o.textContent === 'Prologue EV')")
    names = options(page, "#modelSelect")
    check(T + "2025 models", "Prologue EV" in names and "Insight" not in names and "Clarity" not in names and len(names) == 11, names)

    # ---- Prologue EV lock + HV protections
    page.select_option("#modelSelect", "prologue")
    page.wait_for_selector("#pathCards:not([hidden])")
    check(T + "path question", page.inner_text("#pathQuestion").upper() == "WHAT WOULD YOU LIKE TO DO WITH YOUR 2025 PROLOGUE EV?", page.inner_text("#pathQuestion"))
    check(T + "badge shows vehicle", "2025 Prologue EV" in page.inner_text("#vehicleBadgeText") and "LHD" in page.inner_text("#vehicleBadgeText"))
    check(T + "HV guard badge", page.is_visible("#hvGuard") and "HIGH-VOLTAGE GUARD" in page.inner_text("#hvGuard") and page.is_visible("#hvChip"))
    check(T + "orange warning text", "ORANGE" in page.inner_text("#hvGuard"))
    hidden = page.inner_text("#hiddenItems")
    check(T + "ICE items listed as hidden", "Gas cap" in hidden and "Oil dipstick" in hidden, hidden)
    for sel in ("#variantField", "#driveSideField", "#genSummary"):
        check(T + "revealed " + sel, page.is_visible(sel))
    check(T + "model select keeps the chosen model", page.input_value("#modelSelect") == "prologue" and len(options(page, "#modelSelect")) == 11)
    for sel in ("#guideBtn", "#handoffBtn", "#searchBtn"):
        check(T + "unlocked " + sel, page.is_enabled(sel))
    check(T + "wizard unlocked", not any(page.eval_on_selector_all("#wizard button", "b => b.map(x => x.disabled)")))
    check(T + "preview wireframe loaded", dbg(page, "preview")["bodyLength"] > 4 and page.is_hidden("#previewEmpty"))
    page.wait_for_timeout(700)
    shot(page, theme + "-02-prologue")

    # ---- menu with a car chosen: everything unlocks, guide sections are one tap away
    page.click("#menuBtn")
    check(T + "menu unlocks with the car and shows it", page.locator("#menuNav .menu-item:disabled").count() == 0 and page.is_hidden("#menuLock")
          and page.inner_text("#menuCarName") == page.inner_text("#vehicleBadgeText") and page.inner_text("#menuCarBtn") == "Change vehicle")
    page.click('#menuNav [data-menu="guide"][data-goto="minder"]')
    check(T + "menu opens a guide section directly", page.is_visible("#guidePage") and page.get_attribute("#tabbtn-minder", "aria-selected") == "true" and page.is_visible("#tab-minder") and not is_open())
    page.click("#menuBtn")
    check(T + "menu marks the guide section you are in", page.eval_on_selector_all('#menuNav [aria-current="page"]', "b => b.map(x => x.dataset.goto)") == ["minder"])
    page.click('#menuNav [data-menu="search"]')
    check(T + "menu opens Quick Search", page.evaluate("document.querySelector('#searchDialog').open") and not is_open())
    page.keyboard.press("Escape")
    page.click("#menuBtn")
    page.click('#menuNav [data-menu="handoff"]')
    check(T + "menu opens Mechanic Handoff", page.evaluate("document.querySelector('#handoffDialog').open") and not is_open())
    page.keyboard.press("Escape")
    page.click("#menuBtn")
    page.click('#menuNav [data-menu="credits"]')
    check(T + "menu opens Credits", page.evaluate("document.querySelector('#creditsDialog').open") and not is_open())
    page.keyboard.press("Escape")
    page.click("#menuBtn")
    other = "carbon" if theme == "paper" else "paper"
    check(T + "the two modes are named Dark mode and Light mode", page.eval_on_selector_all("#menuDialog [data-theme-set]", "b => b.map(x => [x.dataset.themeSet, x.textContent.trim(), x.querySelectorAll('svg').length])")
          == [["carbon", "Dark mode", 1], ["paper", "Light mode", 1], ["night", "Night vision", 1], ["auto", "Match device", 1]] and "Mono Carbon" not in page.content() and "Mono Paper" not in page.content())
    page.evaluate(DIP_WATCH)
    page.click('[data-theme-set="%s"]' % other)
    check(T + "pressing a mode starts the animation and marks the button at once", page.evaluate("document.documentElement.classList.contains('theme-anim')") and page.get_attribute('[data-theme-set="%s"]' % other, "aria-pressed") == "true"
          and page.evaluate("localStorage.getItem('hondacare.theme')") == other)
    page.wait_for_function("document.documentElement.dataset.theme === '%s'" % other)
    page.wait_for_timeout(200)
    shot(page, theme + "-02a-mode-animating")
    page.wait_for_function("!document.documentElement.classList.contains('theme-anim')")
    dip = page.evaluate("(window.__dipStop = true, window.__dip)")
    check(T + "the page is re-coloured only while fully covered, between two opacity-only fades", dip == DIP, dip)
    check(T + "the cover goes away afterwards and never takes a press", page.evaluate("(() => { const c = document.querySelector('#modeCurtain'), cs = getComputedStyle(c); return cs.display === 'none' && cs.pointerEvents === 'none'; })()"))
    check(T + "theme switches from inside the menu", page.get_attribute("html", "data-theme") == other and page.evaluate("getComputedStyle(document.body).backgroundColor") == ("rgb(244, 244, 245)" if other == "paper" else "rgb(9, 9, 11)"))
    page.click('[data-theme-set="%s"]' % theme)
    page.wait_for_function("document.documentElement.dataset.theme === '%s' && !document.documentElement.classList.contains('theme-anim')" % theme)
    check(T + "and back", page.get_attribute("html", "data-theme") == theme and is_open() and page.evaluate("getComputedStyle(document.body).backgroundColor") == ("rgb(244, 244, 245)" if theme == "paper" else "rgb(9, 9, 11)"))
    page.click('[data-theme-set="%s"]' % theme)
    check(T + "pressing the mode you are already in does nothing", not page.evaluate("document.documentElement.classList.contains('theme-anim')") and page.get_attribute("html", "data-theme") == theme)
    page.keyboard.press("Escape")

    # ---- one-tap switch on the sticky bar
    bg = lambda: page.evaluate("getComputedStyle(document.body).backgroundColor")
    settle = lambda want: page.wait_for_function("t => document.documentElement.dataset.theme === t && !document.documentElement.classList.contains('theme-anim') && !document.documentElement.classList.contains('theme-fade')", arg=want)
    icon = lambda: page.evaluate("['.mode-sun', '.mode-moon', '.mode-night'].map(s => getComputedStyle(document.querySelector(s)).opacity)")
    CYCLE = ["carbon", "night", "paper"]                      # the bar switch steps through dark, night vision, light
    nxt = CYCLE[(CYCLE.index(theme) + 1) % 3]
    BG = {"carbon": "rgb(9, 9, 11)", "paper": "rgb(244, 244, 245)", "night": "rgb(2, 10, 5)"}
    ICON = {"carbon": ["0", "1", "0"], "paper": ["1", "0", "0"], "night": ["0", "0", "1"]}
    LABEL = {"carbon": "Switch to night vision", "night": "Switch to light mode", "paper": "Switch to dark mode"}

    def cycle_to(want):
        for _ in range(3):
            if page.get_attribute("html", "data-theme") == want:
                break
            now = page.get_attribute("html", "data-theme")
            page.click("#themeToggle")
            settle(CYCLE[(CYCLE.index(now) + 1) % 3])
        settle(want)
        page.wait_for_timeout(450)          # let the sun / moon icon finish turning

    page.wait_for_timeout(600)          # the icon takes half a second to finish turning after a mode change
    check(T + "quick switch sits on the sticky bar and names what it will do", page.is_visible("#themeToggle") and page.evaluate("document.querySelector('#themeToggle').closest('.rail') !== null")
          and page.get_attribute("#themeToggle", "aria-label") == LABEL[theme] and icon() == ICON[theme], icon())
    page.click("#themeToggle")
    check(T + "quick switch starts the same animation", page.evaluate("document.documentElement.classList.contains('theme-anim')"))
    settle(nxt)
    page.wait_for_timeout(550)
    check(T + "quick switch moves to the next mode, with its icon and label, and saves it", bg() == BG[nxt] and icon() == ICON[nxt]
          and page.get_attribute("#themeToggle", "aria-label") == LABEL[nxt] and page.evaluate("localStorage.getItem('hondacare.theme')") == nxt
          and page.get_attribute('[data-theme-set="%s"]' % nxt, "aria-pressed") == "true", [bg(), icon()])
    check(T + "quick switch readable in this mode", page.evaluate("""() => { const lum = c => { const v = c.match(/[\\d.]+/g).slice(0, 3).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
        const ratio = () => { const el = document.querySelector('#themeToggle'), own = getComputedStyle(el).backgroundColor, clear = own === 'transparent' || /, 0\\)$/.test(own);
            const f = lum(getComputedStyle(el).color), b = lum(clear ? getComputedStyle(document.body).backgroundColor : own); return (Math.max(f, b) + 0.05) / (Math.min(f, b) + 0.05); };
        return ratio() >= 4.5; }"""))
    page.mouse.move(5, 300)
    page.wait_for_timeout(200)
    check(T + "quick switch readable at rest too", page.evaluate("""() => { const lum = c => { const v = c.match(/[\\d.]+/g).slice(0, 3).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
        const el = document.querySelector('#themeToggle'), own = getComputedStyle(el).backgroundColor, clear = own === 'transparent' || /, 0\\)$/.test(own);
        const f = lum(getComputedStyle(el).color), b = lum(clear ? getComputedStyle(document.body).backgroundColor : own); return clear && (Math.max(f, b) + 0.05) / (Math.min(f, b) + 0.05) >= 4.5; }"""))

    # ---- a second open tab follows along
    tab2 = page.context.new_page()
    tab2.goto(base + "/")
    tab2.wait_for_function("window.__hondacare")
    check(T + "a new tab opens in the saved mode", tab2.get_attribute("html", "data-theme") == nxt)
    cycle_to(theme)
    check(T + "the bar switch steps dark, night vision, light and round again", page.get_attribute("html", "data-theme") == theme and icon() == ICON[theme] and page.get_attribute("#themeToggle", "aria-label") == LABEL[theme])
    tab2.wait_for_function("t => document.documentElement.dataset.theme === t", arg=theme)
    check(T + "changing the mode in one tab changes the other tab too", tab2.get_attribute("html", "data-theme") == theme and tab2.get_attribute('[data-theme-set="%s"]' % theme, "aria-pressed") == "true")
    tab2.close()

    # ---- Match device: follows the device's own setting, live, and survives a reload
    page.emulate_media(color_scheme="dark" if theme == "carbon" else "light")
    page.click("#menuBtn")
    page.click('[data-theme-set="auto"]')
    pressed = lambda: page.eval_on_selector_all("[data-theme-set]", "b => b.filter(x => x.getAttribute('aria-pressed') === 'true').map(x => x.dataset.themeSet)")
    check(T + "Match device keeps the current look when the device already agrees", page.get_attribute("html", "data-theme") == theme and page.get_attribute("html", "data-theme-pref") == "auto"
          and page.get_attribute('[data-theme-set="auto"]', "aria-pressed") == "true" and page.evaluate("localStorage.getItem('hondacare.theme')") == "auto")
    check(T + "with Match device on, the mode you are looking at is still the highlighted one", pressed() == [theme, "auto"], pressed())
    check(T + "Match device is its own switch under the two modes, with a line saying what it does", page.evaluate("document.querySelector('[data-theme-set=auto]').closest('.theme-switch') === null")
          and page.locator(".theme-switch [data-theme-set]").count() == 3 and "light / dark setting" in page.inner_text("#themeAutoHint")
          and page.evaluate("getComputedStyle(document.querySelector('.theme-auto .ta-box'), '::before').content") == '"\u2713"')
    page.click('[data-theme-set="auto"]')
    check(T + "pressing Match device again switches it off and keeps the look", pressed() == [theme] and page.get_attribute("html", "data-theme") == theme and page.evaluate("localStorage.getItem('hondacare.theme')") == theme
          and not page.evaluate("document.documentElement.classList.contains('theme-anim')"))
    page.click('[data-theme-set="auto"]')
    page.keyboard.press("Escape")
    page.emulate_media(color_scheme="light" if theme == "carbon" else "dark")
    settle(other)
    check(T + "Match device follows the device when it changes", bg() == ("rgb(244, 244, 245)" if other == "paper" else "rgb(9, 9, 11)") and page.evaluate("localStorage.getItem('hondacare.theme')") == "auto")
    check(T + "and the highlight moves with it", pressed() == [other, "auto"], pressed())
    page.reload()
    page.wait_for_function("window.__hondacare")
    check(T + "Match device survives a reload", page.get_attribute("html", "data-theme") == other and page.get_attribute("html", "data-theme-pref") == "auto" and pressed() == [other, "auto"]
          and page.get_attribute('meta[name="theme-color"]', "content") == ("#f4f4f5" if other == "paper" else "#09090b"))
    page.emulate_media(color_scheme="dark" if theme == "carbon" else "light")
    settle(theme)

    # ---- the animation needs no newer browser feature: with it taken away, the very same animation plays
    page.evaluate("document.startViewTransition = undefined")
    page.evaluate(DIP_WATCH)
    page.click("#themeToggle")
    settle(nxt)
    dip = page.evaluate("(window.__dipStop = true, window.__dip)")
    check(T + "older browsers get the very same animation", dip == DIP and bg() == BG[nxt], dip)
    cycle_to(theme)
    check(T + "back in the starting mode, saved as an explicit choice", page.evaluate("localStorage.getItem('hondacare.theme')") == theme and bg() == ("rgb(244, 244, 245)" if theme == "paper" else "rgb(9, 9, 11)"))
    page.reload()
    page.wait_for_function("window.__hondacare")
    page.click("#homeStart")
    pick_vehicle(page, 2025, "prologue")
    page.click("#menuBtn")
    page.click('#menuNav [data-menu="guide"][data-goto="lights"]')
    page.click("#menuBtn")
    page.wait_for_timeout(400)
    check(T + "open menu is a solid panel once it has slid in", page.evaluate("""(() => { const d = document.querySelector('#menuDialog'), cs = getComputedStyle(d);
        return cs.opacity === '1' && cs.transform === 'none' && !/rgba\\(.*, 0(\\.\\d+)?\\)$/.test(cs.backgroundColor) && cs.backgroundColor !== 'transparent'; })()"""))
    shot(page, theme + "-02b-menu-open")
    page.click('#menuNav [data-menu="page"][data-goto="1"]')
    check(T + "menu returns to Your Honda", page.is_visible("#page1") and page.is_visible("#pathGuide") and not is_open())

    # ---- Car Safety Guide flow
    page.click("#pathGuide")
    check(T + "guide page shown", page.is_visible("#guidePage") and page.is_hidden("#page1"))
    check(T + "4 guide tabs", page.eval_on_selector_all('#guideTabs [role="tab"]', "t => t.map(x => x.textContent)") == ["Warning Lights", "Why Cars Stop", "Under-Hood Checks", "Maintenance Minder Decoder"])
    lights = page.inner_text("#tab-lights")
    check(T + "EV lights hide ICE entries", "Oil Pressure" not in lights and "Fuel Cap" not in lights and "Hybrid / EV Power System" in lights)
    shot(page, theme + "-03-guide-lights")
    page.click('[data-tab="stops"]')
    check(T + "why cars stop tab", page.is_visible("#tab-stops") and "Drive battery ran flat" in page.inner_text("#tab-stops") and "Ran out of fuel" not in page.inner_text("#tab-stops"))
    page.click('[data-tab="hood"]')
    hood = page.inner_text("#tab-hood")
    check(T + "under-hood tab", "Open the hood" in hood and "Engine oil level" not in hood and "orange HV cables" in hood)
    page.click('[data-tab="minder"]')
    page.fill("#minderInput", "B12")
    codes = page.eval_on_selector_all("#minderOutput .minder-row", "r => r.map(x => x.dataset.code)")
    check(T + "minder B12 decodes live", codes == ["B", "1", "2"], codes)
    page.fill("#minderInput", "a137")
    codes = page.eval_on_selector_all("#minderOutput .minder-row", "r => r.map(x => x.dataset.code)")
    check(T + "minder A137 decodes live", codes == ["A", "1", "3", "7"], codes)
    check(T + "minder EV note", "does not apply" in page.inner_text("#minderOutput").lower())
    page.fill("#minderInput", "Z9")
    check(T + "minder rejects bad code", page.is_visible("#minderError"))
    page.fill("#minderInput", "A137")
    shot(page, theme + "-04-guide-minder")
    page.click('#minderOutput .minder-row[data-code="7"] .guide-open')
    check(T + "minder item opens page 4 on brake fluid", page.is_visible("#page4") and dbg(page)["focus"] == "brake_fluid", dbg(page))
    page.click("#backToGuide")
    page.click('[data-tab="lights"]')
    page.click('#tab-lights [data-entry="hv_system"] .guide-open')
    check(T + "guide light opens page 4", page.is_visible("#page4") and page.is_visible("#backToGuide"))
    check(T + "focused on HV part", dbg(page)["focus"] == "hv_cables", dbg(page))
    check(T + "verdict is STOP tier", page.get_attribute("#verdictMini", "data-tier") == "MECHANIC_ONLY")
    chips = page.eval_on_selector_all("#partBar .chip", "c => c.map(x => x.dataset.part)")
    check(T + "EV part bar hides gas cap + dipstick", "gas_cap" not in chips and "oil_dipstick" not in chips and "engine" not in chips and "hv_cables" in chips and "charge_port" in chips, chips)
    check(T + "step counter format", page.inner_text("#stepCounter") == "Step 1/3", page.inner_text("#stepCounter"))
    check(T + "no stray rendering artefacts", "false" not in page.inner_text("#page4") and "undefined" not in page.inner_text("#page4") and "null" not in page.inner_text("#page4"))
    page.wait_for_timeout(1000)
    shot(page, theme + "-05-guide-3d-hv")

    # ---- 3D viewer interactions
    page.fill("#cutaway", "80")
    check(T + "cutaway slider drives viewer", abs(dbg(page)["cutaway"] - 0.8) < 1e-6 and page.inner_text("#cutawayValue") == "80%")
    page.fill("#cutaway", "0")
    check(T + "cutaway 0%", dbg(page)["cutaway"] == 0)
    for label, val in (("Full", 0), ("X-Ray", 0.6), ("Parts Only", 1)):
        page.click('#cutPresets button:has-text("%s")' % label)
        check(T + "cutaway preset " + label, abs(dbg(page)["cutaway"] - val) < 1e-6)
    page.click('#cutPresets button:has-text("X-Ray")')
    for cam in ("hood", "cabin", "rear", "overview"):
        page.click('#camPresets [data-cam="%s"]' % cam)
        check(T + "camera preset " + cam, dbg(page)["preset"] == cam and page.get_attribute('#camPresets [data-cam="%s"]' % cam, "aria-pressed") == "true")
    page.wait_for_timeout(1000)
    box = page.locator("#carCanvas").bounding_box()
    pt = page.evaluate("window.__hondacare.viewer.screenPointOf('charge_port')")
    page.mouse.move(box["x"] + pt["x"], box["y"] + pt["y"])
    page.wait_for_timeout(120)
    hud = page.inner_text("#hud") if page.is_visible("#hud") else ""
    check(T + "hover raycast HUD tooltip", "Charge port" in hud and "Click to inspect" in hud and "•" in hud, hud)
    page.mouse.click(box["x"] + pt["x"], box["y"] + pt["y"])
    check(T + "click inspects part", "Charge port" in page.inner_text("#partInfo"), page.inner_text("#partInfo"))
    z0 = dbg(page)["zoom"]
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, -4000)
    page.wait_for_timeout(80)
    zin = dbg(page)["zoom"]
    page.mouse.wheel(0, 9000)
    page.wait_for_timeout(80)
    zout = dbg(page)["zoom"]
    check(T + "wheel zoom clamps 0.75x-2.8x", zin > z0 and abs(zin - 2.8) < 1e-6 and abs(zout - 0.75) < 1e-6, (z0, zin, zout))
    yaw0 = dbg(page)["yaw"]
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] * 0.25
    page.mouse.move(cx, cy); page.mouse.down(); page.mouse.move(cx + 60, cy + 5, steps=4); page.mouse.move(cx + 140, cy + 10, steps=4); page.mouse.up()
    yaw1 = dbg(page)["yaw"]
    page.wait_for_timeout(250)
    yaw2 = dbg(page)["yaw"]
    check(T + "drag orbits with inertia", abs(yaw1 - yaw0) > 0.5 and abs(yaw2 - yaw1) > 0.001, (yaw0, yaw1, yaw2))
    page.mouse.dblclick(cx, cy)
    page.wait_for_timeout(1000)
    d = dbg(page)
    check(T + "double-click resets view", d["preset"] == "overview" and abs(d["zoom"] - 1) < 0.01, d)

    # ---- Fix / Check My Car: five pages
    page.click('#wizard [data-page="1"]')
    page.click("#pathFix")
    check(T + "page 2 shown", page.is_visible("#page2"))
    titles = page.eval_on_selector_all("#situationCards .s-title", "t => t.map(x => x.textContent)")
    check(T + "5 situation cards", titles == ["Car Stopped on Road", "Car Won't Start", "Something Stopped Working", "Warning Light Came On", "Under-Hood Visual Checks"], titles)
    check(T + "priority card", page.get_attribute("#situationCards button:first-child", "class") == "situation priority")
    shot(page, theme + "-06-page2")

    # won't start -> matcher
    page.click('[data-situation="no_start"]')
    check(T + "page 3 matcher visible", page.is_visible("#page3") and page.is_visible("#matcher"))
    check(T + "verdict actions locked until choice", page.is_disabled("#open3d") and page.is_disabled("#openText"))
    opts = page.eval_on_selector_all("#optionList .o-title", "t => t.map(x => x.textContent)")
    check(T + "4 matcher behaviours", opts == ["Single Click", "Rapid Clicking", "Silent / Dead Dash", "Key Fob Not Detected"], opts)
    page.click('[data-option="rapid_click"]')
    check(T + "cadence strip shows rapid pulses", page.locator("#cadenceStrip i.hit").count() >= 8 and "RAPID CLICKING" in page.inner_text("#cadenceLabel"))
    page.click('[data-option="silent"]')
    check(T + "cadence strip silent", page.locator("#cadenceStrip i.hit").count() == 0)
    check(T + "sound preview muted by default", page.get_attribute("#soundToggle", "aria-pressed") == "false")
    page.click("#soundToggle")
    page.click('[data-option="single_click"]')
    page.wait_for_timeout(300)
    check(T + "sound preview toggles on", page.get_attribute("#soundToggle", "aria-pressed") == "true")
    check(T + "EV single click escalates to STOP", page.get_attribute("#verdictBox", "data-tier") == "MECHANIC_ONLY")
    page.click("#soundToggle")
    page.click('[data-option="fob"]')
    check(T + "fob verdict is SAFE", page.get_attribute("#verdictBox", "data-tier") == "DIY_NOW" and "HIGH-VOLTAGE GUARD" in page.inner_text("#verdictBox"))
    shot(page, theme + "-07-page3-matcher")
    page.click("#openText")
    check(T + "text / 2D steps only", page.is_visible("#page4") and page.get_attribute("#workspace", "data-view") == "text" and page.is_hidden("#viewerPanel") and page.is_visible("#textPanel"))
    check(T + "text steps listed", page.locator("#textSteps li").count() == 3 and "Touch the fob" in page.inner_text("#textSteps"))
    check(T + "2D fuse grid in text mode", page.is_visible("#fuseGrid2d") and page.is_hidden("#fuseStage") and page.locator("#fuseGrid2d .fuse-cell").count() > 10)
    shot(page, theme + "-08-page4-text")

    # something stopped working -> fuse flow in 3D
    page.click('#wizard [data-page="2"]')
    page.click('[data-situation="stopped_working"]')
    page.click('[data-option="socket"]')
    vb = page.inner_text("#verdictBox")
    check(T + "caution verdict with exact-amp warning", page.get_attribute("#verdictBox", "data-tier") == "TEMP_GET_HOME" and WARNING in vb, vb)
    check(T + "verdict border is dashed", page.evaluate("getComputedStyle(document.querySelector('#verdictBox')).borderTopStyle") == "dashed")
    page.click('[data-option="wipers"]')
    check(T + "wiper drive limit", "Do not drive in rain" in page.inner_text("#verdictBox"))
    page.click('[data-option="headlights"]')
    check(T + "headlight drive limit", "Do not drive at night" in page.inner_text("#verdictBox"))
    page.click('[data-option="windows"]')
    check(T + "non-accessory fuse is STOP with double border", page.get_attribute("#verdictBox", "data-tier") == "MECHANIC_ONLY" and page.evaluate("getComputedStyle(document.querySelector('#verdictBox')).borderTopStyle") == "double")
    page.click('[data-option="socket"]')
    shot(page, theme + "-09-page3-verdict")
    page.click("#open3d")
    check(T + "3D guided helper opens", page.is_visible("#page4") and page.get_attribute("#workspace", "data-view") == "3d" and page.is_visible("#carCanvas"))
    check(T + "Step 1/5", page.inner_text("#stepCounter") == "Step 1/5")
    check(T + "step callout on component", dbg(page)["focus"] == "socket_12v")
    page.click("#stepCheck")
    check(T + "checkoff updates Mechanic Handoff (1)", page.inner_text("#handoffBtn").replace("\n", "") == "Mechanic Handoff (1)", page.inner_text("#handoffBtn"))
    check(T + "Menu button carries the handoff count too", page.is_visible("#menuCount") and page.inner_text("#menuCount") == "1")
    page.keyboard.press("ArrowRight")
    check(T + "ArrowRight -> Step 2/5", page.inner_text("#stepCounter") == "Step 2/5" and dbg(page)["focus"] == "cabin_fuse")
    page.keyboard.press("ArrowLeft")
    check(T + "ArrowLeft -> Step 1/5", page.inner_text("#stepCounter") == "Step 1/5")
    page.click("#stepNext"); page.click("#stepNext")
    check(T + "Next -> Step 3/5 targets fuse", page.inner_text("#stepCounter") == "Step 3/5" and dbg(page, "tray")["target"] is not None and dbg(page, "tray")["box"] == "CABIN_MICU")
    check(T + "step text names the real slot", "F01 · 20A" in page.inner_text("#stepText"), page.inner_text("#stepText"))
    page.click("#stepCheck")
    page.click("#stepNext")
    check(T + "swap step shows exact-amp warning", page.is_visible("#stepFuseWarning") and WARNING in page.inner_text("#stepFuseWarning"))
    page.wait_for_timeout(900)
    shot(page, theme + "-10-page4-3d-fuse")

    # fuse tray: hover highlights circuit zone, click opens comparator
    page.locator("#fusePanel").scroll_into_view_if_needed()
    target = dbg(page, "tray")["target"]
    fb = page.locator("#fuseCanvas").bounding_box()
    fp = page.evaluate("id => window.__hondacare.tray.screenPointOf(id)", target)
    page.mouse.move(fb["x"] + fp["x"], fb["y"] + fp["y"])
    page.wait_for_timeout(150)
    check(T + "fuse hover HUD", page.is_visible("#fuseHud") and "F01 · 20A" in page.inner_text("#fuseHud"), page.inner_text("#fuseHud") if page.is_visible("#fuseHud") else "")
    check(T + "fuse hover highlights circuit zone on car", dbg(page)["zone"] == "CONSOLE", dbg(page))
    page.mouse.click(fb["x"] + fp["x"], fb["y"] + fp["y"])
    check(T + "comparator opens intact", page.is_visible("#comparator") and page.get_attribute("#comparator", "data-state") == "intact" and page.get_attribute("#cmpIntact", "aria-pressed") == "true")
    intact_svg = page.inner_html("#cmpArt")
    page.click("#cmpBlown")
    check(T + "comparator toggles to blown U-wire", page.get_attribute("#comparator", "data-state") == "blown" and page.inner_html("#cmpArt") != intact_svg and "melted" in page.inner_text("#comparator"))
    check(T + "comparator exact-amp warning", WARNING in page.inner_text("#cmpWarning") and "20A" in page.inner_text("#cmpWarning"))
    shot(page, theme + "-11-comparator")
    page.mouse.move(5, 5)
    page.click('#fuseTabs [data-box="ENGINE_BAY"]')
    check(T + "engine bay tray", dbg(page, "tray")["box"] == "ENGINE_BAY" and page.is_hidden("#comparator"))
    hv_slot = page.evaluate("window.__hondacare.state.vehicle.fuseBoxes.find(b => b.boxType === 'ENGINE_BAY').slots.find(s => s.category === 'HV').id")
    fp = page.evaluate("id => window.__hondacare.tray.screenPointOf(id)", hv_slot)
    fb = page.locator("#fuseCanvas").bounding_box()
    page.mouse.click(fb["x"] + fp["x"], fb["y"] + fp["y"])
    check(T + "HV fuse is look-only", "Look only" in page.inner_text("#cmpWarning") and page.evaluate("getComputedStyle(document.querySelector('#comparator')).borderTopStyle") == "double", page.inner_text("#cmpWarning"))
    page.focus("#fuseCanvas")
    page.keyboard.press("ArrowRight")
    check(T + "arrows inside tray do not change step", page.inner_text("#stepCounter") == "Step 4/5")
    page.mouse.move(5, 5)

    # free explore + modals + search
    page.click('#partBar [data-part="hv_battery"]')
    check(T + "free explore focuses part", dbg(page)["focus"] == "hv_battery" and "High-voltage battery" in page.inner_text("#partInfo"))
    page.keyboard.press("Escape")
    check(T + "Esc returns to step focus", dbg(page)["focus"] == "cabin_fuse", dbg(page))
    page.click("#handoffBtn")
    check(T + "handoff modal opens", page.evaluate("document.querySelector('#handoffDialog').open") and "[x] 1." in page.input_value("#handoffText"))
    page.keyboard.press("Escape")
    check(T + "Esc closes handoff modal", not page.evaluate("document.querySelector('#handoffDialog').open"))
    page.click("#searchBtn")
    page.fill("#searchInput", "charger")
    page.wait_for_selector("#searchResults .sr-item")
    check(T + "search finds generation fuse", "Onboard Charger" in page.inner_text("#searchResults"))
    page.fill("#searchInput", "oil")
    page.wait_for_function("!document.querySelector('#searchResults').textContent.includes('Onboard')")
    check(T + "EV search hides oil pressure light", "Oil Pressure" not in page.inner_text("#searchResults"))
    page.fill("#searchInput", "brake")
    page.wait_for_selector('#searchResults [data-light="brake"]')
    shot(page, theme + "-12-search")
    page.keyboard.press("Escape")
    check(T + "Esc closes search", not page.evaluate("document.querySelector('#searchDialog').open"))

    # result + report
    page.click("#solvedNo")
    check(T + "page 5 shown", page.is_visible("#page5") and page.get_attribute("#outcome", "data-outcome") == "unsolved")
    report = page.input_value("#reportText")
    for needle in ("2025 Honda Prologue EV", "1st generation (BEV3)", "LHD", "12V socket / phone charger dead", "TEMP_GET_HOME", "[x] 1.", "[x] 3.", "[ ] 2.", "NOT SOLVED", "HIGH-VOLTAGE GUARD"):
        check(T + "report contains " + needle, needle in report)
    page.click("#copyReport")
    page.wait_for_function("document.querySelector('#copyStatus').textContent.length > 0")
    check(T + "copy report feedback", "COPIED" in page.inner_text("#copyStatus"), page.inner_text("#copyStatus"))
    shot(page, theme + "-13-page5")

    # ---- RHD mirroring, then a 2000 gas car (morph + ICE parts back)
    page.click('#wizard [data-page="1"]')
    page.click('#driveSideSeg [data-side="RHD"]')
    page.wait_for_function("document.querySelector('#vehicleBadgeText').textContent.includes('RHD')")
    z_rhd = page.evaluate("window.__hondacare.viewer.geometry().parts.hood_latch.c[2]")
    page.click('#driveSideSeg [data-side="LHD"]')
    page.wait_for_function("document.querySelector('#vehicleBadgeText').textContent.includes('LHD')")
    z_lhd = page.evaluate("window.__hondacare.viewer.geometry().parts.hood_latch.c[2]")
    check(T + "LHD/RHD mirrors footwell parts", z_lhd < 0 < z_rhd and abs(z_lhd + z_rhd) < 1e-6, (z_lhd, z_rhd))
    pick_vehicle(page, 2019, "ridgeline")
    len_truck = page.evaluate("window.__hondacare.state.vehicle.shell.length")
    pick_vehicle(page, 2000, "civic")
    check(T + "switching car clears handoff", page.inner_text("#handoffCount") == "0")
    check(T + "gas car has no HV guard", page.is_hidden("#hvChip") and page.locator("#hvGuard").count() == 0 and "false" not in page.inner_text("#genSummary"))
    page.wait_for_timeout(900)
    check(T + "body morphs truck -> sedan", dbg(page, "preview")["bodyLength"] < len_truck - 0.5, (dbg(page, "preview")["bodyLength"], len_truck))
    page.click("#pathFix")
    page.click('[data-situation="warning_light"]')
    page.click('[data-option="cel_blink"]')
    check(T + "blinking CEL is STOP", page.get_attribute("#verdictBox", "data-tier") == "MECHANIC_ONLY")
    page.click('[data-option="cel_steady"]')
    check(T + "steady CEL is SAFE (solid border)", page.get_attribute("#verdictBox", "data-tier") == "DIY_NOW" and page.evaluate("getComputedStyle(document.querySelector('#verdictBox')).borderTopStyle") == "solid")
    page.click("#open3d")
    chips = page.eval_on_selector_all("#partBar .chip", "c => c.map(x => x.dataset.part)")
    check(T + "gas car shows gas cap + dipstick, no HV", "gas_cap" in chips and "oil_dipstick" in chips and "hv_cables" not in chips, chips)
    page.click("#stepNext"); page.click("#stepNext")
    check(T + "3 clicks step on gas cap", "3 CLICKS" in page.inner_text("#stepTitle").upper() and dbg(page)["focus"] == "gas_cap" and "3 clicks" in page.inner_text("#stepMeta").lower(), page.inner_text("#stepTitle"))
    page.wait_for_timeout(1000)
    shot(page, theme + "-14-civic-gascap")
    page.click("#solvedYes")
    check(T + "solved outcome", page.get_attribute("#outcome", "data-outcome") == "solved" and "SOLVED" in page.input_value("#reportText") and "2000 Honda Civic" in page.input_value("#reportText"))
    page.click("#startOver")
    check(T + "start over re-locks", page.is_visible("#page1") and page.inner_text("#vehicleBadgeText") == "Not selected yet" and page.is_disabled("#guideBtn") and page.is_hidden("#pathCards"))

    # ---- phone-width sanity
    page.set_viewport_size({"width": 375, "height": 740})
    pick_vehicle(page, 2024, "cr-v")
    page.wait_for_timeout(700)
    check(T + "no horizontal overflow at 375px (page 1)", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.evaluate("document.documentElement.scrollWidth"))
    shot(page, theme + "-15-mobile-p1")
    page.click("#pathFix")
    page.click('[data-situation="stopped_working"]')
    page.click('[data-option="wipers"]')
    page.click("#open3d")
    page.wait_for_timeout(900)
    check(T + "no horizontal overflow at 375px (page 4)", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.evaluate("document.documentElement.scrollWidth"))
    shot(page, theme + "-16-mobile-p4")
    page.click("#brandHome")
    page.wait_for_timeout(2200)
    check(T + "no horizontal overflow at 375px (front page)", page.is_visible("#homePage") and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.evaluate("document.documentElement.scrollWidth"))
    check(T + "start button reachable without scrolling on a phone", page.evaluate("document.querySelector('#homeStart').getBoundingClientRect().bottom <= document.querySelector('#safetyFooter').getBoundingClientRect().top"))
    shot(page, theme + "-17-mobile-front")
    # ---- phone menu: one header row, Menu button always in reach
    check(T + "phone: quick mode switch on the sticky bar, big enough to tap", page.is_visible("#themeToggle") and page.evaluate("(() => { const r = document.querySelector('#themeToggle').getBoundingClientRect(); return r.width >= 44 && r.height >= 44; })()")
          and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
    check(T + "phone header is one row: logo and language only", page.is_hidden("#guideBtn") and page.is_hidden("#handoffBtn") and page.is_hidden("#searchBtn") and page.is_visible("#langSelect")
          and page.evaluate("document.querySelector('.top').getBoundingClientRect().height") <= 60, page.evaluate("document.querySelector('.top').getBoundingClientRect().height"))
    check(T + "phone menu takes under 200 px before the content starts", page.evaluate("document.querySelector('main').getBoundingClientRect().top + scrollY") <= 200, page.evaluate("document.querySelector('main').getBoundingClientRect().top + scrollY"))
    page.evaluate("window.scrollTo(0, 500)")
    page.wait_for_timeout(150)
    check(T + "Menu button stays on screen while scrolling", page.evaluate("(() => { const r = document.querySelector('#menuBtn').getBoundingClientRect(); return r.top >= 0 && r.bottom <= 70 && r.height >= 40; })()"))
    page.click("#menuBtn")
    page.wait_for_timeout(350)
    check(T + "phone menu fits the screen", page.evaluate("(() => { const r = document.querySelector('#menuDialog').getBoundingClientRect(); return r.left >= 0 && Math.abs(r.right - innerWidth) < 1 && document.documentElement.scrollWidth <= innerWidth; })()"))
    check(T + "phone menu opens at the top", page.evaluate("document.querySelector('#menuDialog .menu-scroll').scrollTop") == 0 or page.locator('#menuNav [aria-current="page"]').count() == 1)
    shot(page, theme + "-18-mobile-menu")
    page.click('#menuNav [data-menu="guide"][data-goto="hood"]')
    check(T + "phone: guide section reachable from the menu", page.is_visible("#guidePage") and page.get_attribute("#tabbtn-hood", "aria-selected") == "true"
          and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
    page.click("#menuBtn")
    page.click('#menuNav [data-menu="home"]')

    check(T + "zero JS console errors", not errors, errors)
    ctx.close()


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANG_NAMES = {"en": "English", "hi": "हिन्दी", "de": "Deutsch", "fr": "Français", "ja": "日本語"}


def pack(lang, name):
    import json
    with open(os.path.join(ROOT, "web", "i18n", lang, name + ".json"), encoding="utf-8") as fh:
        return json.load(fh)


def set_lang(page, lang):
    page.select_option("#langSelect", lang)
    page.wait_for_function("l => document.documentElement.lang === l && window.__hondacare.currentLang() === l", arg=lang)


def run_language(browser, base, lang):
    print("\n== language: %s ==" % lang)
    T = lang + ": "
    ui, content, steps, veh = (pack(lang, n) for n in ("ui", "content", "steps", "vehicles"))
    ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US")
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror: %s" % e))
    page.on("requestfailed", lambda r: errors.append("requestfailed: %s" % r.url))
    page.on("response", lambda r: errors.append("http %s %s" % (r.status, r.url)) if r.status >= 400 else None)
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    tc = lambda sel: page.text_content(sel).strip()

    # ---- switcher, static text, persistence
    check(T + "switcher lists five languages in their own names", options(page, "#langSelect") == [LANG_NAMES[c] for c in ("en", "hi", "de", "fr", "ja")], options(page, "#langSelect"))
    check(T + "starts in English for an English browser", page.get_attribute("html", "lang") == "en" and tc("#p1Title") == "Your Honda")
    set_lang(page, lang)
    check(T + "static text translated", tc("#p1Title") == ui["p1.title"] and tc("#guideBtn") == ui["hdr.guide"] and tc("#pathFix .path-title") == ui["path.fix.title"])
    check(T + "footer translated + machine-translation note", ui["foot.text"] in tc("#safetyFooter") and ui["foot.note"] in tc("#safetyFooter"))
    check(T + "lock status + badge translated", tc("#lockStatus") == ui["status.step1"] and tc("#vehicleBadgeText") == ui["badge.none"])
    check(T + "aria + placeholder translated", page.get_attribute("#searchInput", "placeholder") == ui["search.ph"] and page.get_attribute("#zoomIn", "aria-label") == ui["zoom.in"])
    check(T + "document title translated", page.title() == ui["doc.title"])
    page.click("#menuBtn")
    check(T + "menu translated", tc("#menuBtn") == ui["menu.title"] and tc("#menuTitle") == ui["menu.title"] and tc("#menuLock") == ui["menu.lock"] and tc("#menuCarBtn") == ui["menu.pick"]
          and tc('#menuNav [data-menu="home"] span:last-child') == ui["menu.home"] and tc('#menuNav [data-goto="minder"] span:last-child') == ui["tab.minder"]
          and page.eval_on_selector_all(".menu-kicker", "k => k.map(x => x.textContent)") == [ui["menu.fix"], ui["hdr.guide"], ui["menu.tools"], ui["menu.display"]])
    check(T + "mode names translated", page.eval_on_selector_all("#menuDialog [data-theme-set]", "b => b.map(x => x.textContent.trim())") == [ui["theme.dark"], ui["theme.light"], ui["theme.night"], ui["theme.auto"]]
          and page.get_attribute("#themeToggle", "aria-label") in (ui["theme.toLight"], ui["theme.toDark"], ui["theme.toNight"]) and page.get_attribute("#themeToggle", "title") == page.get_attribute("#themeToggle", "aria-label")
          and tc("#themeAutoHint") == ui["theme.autoHint"])
    shot(page, "lang-%s-00-menu" % lang)
    page.keyboard.press("Escape")
    page.reload()
    page.wait_for_function("window.__hondacare")
    page.evaluate("window.__hondacare.langReady")
    check(T + "language persists after reload", page.get_attribute("html", "lang") == lang and page.input_value("#langSelect") == lang and tc("#p1Title") == ui["p1.title"])
    check(T + "locks unchanged", page.is_disabled("#guideBtn") and page.is_hidden("#pathCards") and tc("#yearSelect option") == ui["opt.year"])
    check(T + "front page translated", page.is_visible("#homePage") and tc("#homeTitle") == ui["home.title"] and tc("#homeStart") == ui["home.start"] and tc(".home-steps li:nth-child(3) h2") == ui["home.s3.title"] and page.get_attribute("#brandHome", "aria-label") == ui["brand.home"])
    page.wait_for_function("!document.querySelector('#homeStat').hidden")
    check(T + "coverage line translated", tc("#homeStat") == ui["home.stat"].replace("{n}", "12").replace("{min}", "1996").replace("{max}", "2026").replace("{langs}", "5"), tc("#homeStat"))
    page.click("#creditsBtn")
    bullets = lambda row: page.eval_on_selector_all('#creditsDialog [data-credit="%s"] .cr-list > li' % row, "l => l.map(x => x.textContent)")
    check(T + "credits translated", tc("#creditsBtn") == ui["cr.btn"] and tc("#creditsTitle") == ui["cr.title"] and bullets("ai") == ui["cr.ai.v"].split("\n")
          and tc('#creditsDialog [data-credit="made"] dt') == ui["cr.made.k"] and "Jeremy Tribby" in tc('#creditsDialog [data-credit="fonts"] dd') and "Design Arena Agent" in tc("#creditsDialog")
          and tc("#creditName") == "Hridhay S Vasan" and bullets("about") == ui["cr.about.v"].split("\n") and "CGPA" not in json.dumps(ui) and "CGPA" not in page.content() and bullets("exp") == ui["cr.exp.v"].split("\n") and len(bullets("cert")) == 4
          and tc("#creditsDialog .cr-group") == ui["cr.group.maker"] and bullets("made") == ui["cr.made.v"].split("\n") and page.locator("#creditsDialog .cr-list > li").count() == 34)
    shot(page, "lang-%s-01b-credits" % lang)
    page.keyboard.press("Escape")
    page.wait_for_timeout(2200)
    shot(page, "lang-%s-01-front-page" % lang)
    page.click("#homeStart")

    # ---- vehicle lock in this language
    page.select_option("#yearSelect", "2025")
    page.wait_for_selector("#modelField:not([hidden])")
    check(T + "model names stay as on the car", "Prologue EV" in options(page, "#modelSelect") and options(page, "#modelSelect")[0] == ui["opt.model"])
    page.select_option("#modelSelect", "prologue")
    page.wait_for_selector("#pathCards:not([hidden])")
    check(T + "path question translated", tc("#pathQuestion") == ui["path.question"].replace("{vehicle}", "2025 Prologue EV"), tc("#pathQuestion"))
    check(T + "HV guard translated", content["hvGuard"]["badge"] in tc("#hvGuard") and content["hvGuard"]["text"] in tc("#hvGuard") and tc("#hvChip") == content["hvGuard"]["badge"])
    check(T + "hidden ICE parts named in this language", content["parts"]["gas_cap"][0] in tc("#hiddenItems") and content["parts"]["oil_dipstick"][0] in tc("#hiddenItems"))
    check(T + "generation note translated", veh["notes"]["prologue|BEV3"] in tc("#genSummary") and veh["gen"].replace("{n}", "1") in tc("#genSummary"))
    check(T + "no raw placeholders or stray values on page 1", not any(x in page.inner_text("#page1") for x in ("{", "undefined", "null", "false")))
    page.wait_for_timeout(500)
    shot(page, "lang-%s-02-vehicle" % lang)

    # ---- fix flow
    page.click("#pathFix")
    titles = page.eval_on_selector_all("#situationCards .s-title", "t => t.map(x => x.textContent)")
    check(T + "situation cards translated", titles == [content["situations"][k][0] for k in ("stopped", "no_start", "stopped_working", "warning_light", "under_hood")], titles)
    shot(page, "lang-%s-03-situations" % lang)
    page.click('[data-situation="stopped"]')
    page.click('[data-option="knocking"]')
    check(T + "EV override text translated", content["overrides"]["stopCauses.knocking.EV"] in tc("#optionList"))
    check(T + "help-nearby panel translated on a STOP verdict", page.is_visible("#nearby3") and tc("#nbTitle") == ui["nb.title"] and tc("#nbLocate") == ui["nb.locate"]
          and tc("#nbPrivacy") == ui["nb.privacy"] and tc("#nearby3 .nb-links a") == ui["nb.link.honda"])
    page.click("#openText")
    ts = page.eval_on_selector_all("#textSteps .ts-title", "t => t.map(x => x.textContent)")
    check(T + "scoped EV steps map to the right translations", ts == [steps["knocking"]["s"][0][0], steps["knocking"]["s"][3][0]], ts)
    page.click('#wizard [data-page="2"]')
    page.click('[data-situation="no_start"]')
    check(T + "matcher intro translated", tc("#matcherIntro") == content["startMatcher"]["intro"] and tc("#soundToggle") == ui["sound.off"])
    page.click('[data-option="rapid_click"]')
    check(T + "cadence label translated", ui["cad.pulses"].replace("{n}", "10").replace("{s}", "1.6") in tc("#cadenceLabel"), tc("#cadenceLabel"))
    page.click('#wizard [data-page="2"]')
    page.click('[data-situation="stopped_working"]')
    page.click('[data-option="socket"]')
    vb = tc("#verdictBox")
    check(T + "verdict translated, tier unchanged", page.get_attribute("#verdictBox", "data-tier") == "TEMP_GET_HOME" and steps["fuse_socket"]["v"] in vb and content["fuseSwapWarning"] in vb and ui["tier.TEMP_GET_HOME.label"] in vb)
    check(T + "HV guard row in verdict", content["hvGuard"]["text"] in vb)
    shot(page, "lang-%s-04-verdict" % lang)
    page.click("#open3d")
    check(T + "step counter + first step translated", tc("#stepCounter") == ui["step.counter"].replace("{i}", "1").replace("{n}", "5") and tc("#stepTitle") == steps["fuse_socket"]["s"][0][0])
    page.click("#stepCheck")
    page.click("#stepNext"); page.click("#stepNext")
    slot_name = veh["circuits"]["Accessory Power Socket (Front 12V)"]
    st = tc("#stepText")
    check(T + "fuse step names the real slot in this language", "F01 · 20A (%s)" % slot_name in st and "{" not in st, st)
    check(T + "fuse tray still targets the same fuse", dbg(page, "tray")["target"] is not None and dbg(page, "tray")["box"] == "CABIN_MICU" and dbg(page)["focus"] == "cabin_fuse")
    page.click("#stepNext")
    check(T + "exact-amp warning translated on swap step", tc("#stepFuseWarning") == content["fuseSwapWarning"])
    page.wait_for_timeout(900)
    shot(page, "lang-%s-05-3d" % lang)
    page.locator("#fusePanel").scroll_into_view_if_needed()
    target = dbg(page, "tray")["target"]
    fb = page.locator("#fuseCanvas").bounding_box()
    fp = page.evaluate("id => window.__hondacare.tray.screenPointOf(id)", target)
    page.mouse.move(fb["x"] + fp["x"], fb["y"] + fp["y"])
    page.wait_for_timeout(150)
    check(T + "fuse HUD translated", page.is_visible("#fuseHud") and slot_name in tc("#fuseHud"))
    page.mouse.click(fb["x"] + fp["x"], fb["y"] + fp["y"])
    page.click("#cmpBlown")
    check(T + "comparator translated", ui["cmp.capBlown"] in tc("#comparator") and content["fuseSwapWarning"] in tc("#cmpWarning") and tc("#cmpBlown") == ui["cmp.blown"])
    shot(page, "lang-%s-06-comparator" % lang)
    page.mouse.move(5, 5)
    box = page.locator("#carCanvas").bounding_box()
    page.click('#camPresets [data-cam="overview"]')
    page.wait_for_timeout(900)
    pt = page.evaluate("window.__hondacare.viewer.screenPointOf('charge_port')")
    page.locator("#carCanvas").scroll_into_view_if_needed()
    box = page.locator("#carCanvas").bounding_box()
    page.mouse.move(box["x"] + pt["x"], box["y"] + pt["y"])
    page.wait_for_timeout(150)
    hud = tc("#hud") if page.is_visible("#hud") else ""
    check(T + "3D hover HUD translated", content["parts"]["charge_port"][0] in hud and ui["hud.click"] in hud, hud)
    page.mouse.move(5, 5)

    # ---- switching language mid-flow keeps progress
    set_lang(page, "en")
    check(T + "switch to English mid-flow keeps the step and the checkoff", tc("#stepCounter") == "Step 4/5" and tc("#handoffCount") == "1" and "Pull it and inspect" in tc("#stepTitle") and tc("#p1Title") == "Your Honda")
    set_lang(page, lang)
    check(T + "and back again", tc("#stepCounter") == ui["step.counter"].replace("{i}", "4").replace("{n}", "5") and tc("#stepTitle") == steps["fuse_socket"]["s"][3][0] and tc("#handoffCount") == "1")

    # ---- search in this language, report
    page.click("#searchBtn")
    charger = veh["circuits"]["Onboard Charger"]
    page.fill("#searchInput", charger)
    page.wait_for_selector("#searchResults .sr-item")
    check(T + "search matches translated fuse names", charger in tc("#searchResults"))
    page.fill("#searchInput", "20a")
    page.wait_for_function("document.querySelectorAll('#searchResults .sr-item').length > 3")
    check(T + "server results shown in this language", slot_name in tc("#searchResults") and "Accessory Power Socket" not in tc("#searchResults"))
    page.keyboard.press("Escape")
    page.click("#solvedNo")
    report = page.input_value("#reportText")
    for needle in (ui["rep.title"], "2025 Honda Prologue EV", "BEV3", content["stoppedWorking"]["socket"][0], "TEMP_GET_HOME", "[x] 1. " + steps["fuse_socket"]["s"][0][0], ui["out.unsolved.status"], ui["rep.hvYes"]):
        check(T + "report contains " + needle[:28], needle in report)
    check(T + "report has no raw placeholders", "{" not in report and "undefined" not in report)
    check(T + "outcome translated", ui["out.unsolved.title"] in tc("#outcome"))
    shot(page, "lang-%s-07-report" % lang)

    # ---- guide + minder
    page.click("#guideBtn")
    check(T + "guide tabs translated", page.eval_on_selector_all('#guideTabs [role="tab"]', "t => t.map(x => x.textContent)") == [ui["tab.lights"], ui["tab.stops"], ui["tab.hood"], ui["tab.minder"]])
    check(T + "warning lights translated", content["warningLights"]["hv_system"][0] in tc("#tab-lights") and content["warningLights"]["brake"][3] in tc("#tab-lights") and content["warningLights"]["oil_pressure"][0] not in tc("#tab-lights"))
    shot(page, "lang-%s-08-guide" % lang)
    page.click('[data-tab="minder"]')
    page.fill("#minderInput", "B12")
    mm = content["maintenanceMinder"]
    out = tc("#minderOutput")
    check(T + "minder decodes in this language (EV wording)", mm["main"]["B"][2] in out and mm["sub"]["1"][0] in out and mm["sub"]["2"][2] in out and mm["evNote"] in out, out)
    page.click('#minderOutput .minder-row[data-code="1"] .guide-open')
    check(T + "minder item opens 3D on tires", page.is_visible("#page4") and dbg(page)["focus"] == "tires" and mm["sub"]["1"][0] in tc("#verdictMini"))
    set_lang(page, "en")
    check(T + "minder option survives a language switch", "Maintenance Minder 1: Rotate tires" in tc("#verdictMini"))
    set_lang(page, lang)

    # ---- a keyed gas car: other scoping + NO_PUSH override
    page.click('#wizard [data-page="1"]')
    pick_vehicle(page, 2000, "civic")
    check(T + "variant + generation names translated", veh["variantWords"]["Sedan"] in tc("#variantSelect") and veh["variantWords"]["Gas"] in tc("#variantSelect") and veh["gen"].replace("{n}", "6") in tc("#genSummary"))
    page.click("#pathFix")
    page.click('[data-situation="no_start"]')
    check(T + "keyed-ignition override translated", content["overrides"]["startMatcher.fob.NO_PUSH"] in tc("#optionList"))
    page.click('[data-option="rapid_click"]')
    page.click("#openText")
    ts = page.eval_on_selector_all("#textSteps .ts-title", "t => t.map(x => x.textContent)")
    want = [steps["weak_battery"]["s"][i][0] for i in (0, 1, 2, 4)]
    check(T + "gas car skips the HV step and keeps the right text", ts == want, ts)
    check(T + "driver side word filled in", ui["side.left"] in tc("#textSteps") and "{" not in tc("#textSteps"))
    check(T + "fuse box access steps translated", any(veh["boxAccess"][b][3] in tc("#textBoxInfo") for b in ("ENGINE_BAY", "CABIN_MICU")))

    # ---- phone width
    page.set_viewport_size({"width": 375, "height": 740})
    page.click('#wizard [data-page="1"]')
    page.wait_for_timeout(300)
    check(T + "no horizontal overflow at 375px (page 1)", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.evaluate("document.documentElement.scrollWidth"))
    shot(page, "lang-%s-09-mobile-p1" % lang)
    page.click('#wizard [data-page="4"]')
    page.click("#view3d")
    page.wait_for_timeout(700)
    check(T + "no horizontal overflow at 375px (page 4)", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.evaluate("document.documentElement.scrollWidth"))
    shot(page, "lang-%s-10-mobile-p4" % lang)
    page.click('#wizard [data-page="2"]')
    check(T + "no horizontal overflow at 375px (page 2)", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.evaluate("document.documentElement.scrollWidth"))
    page.click("#brandHome")
    page.wait_for_timeout(2200)
    check(T + "no horizontal overflow at 375px (front page)", page.is_visible("#homePage") and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.evaluate("document.documentElement.scrollWidth"))
    check(T + "start button reachable without scrolling on a phone", page.evaluate("document.querySelector('#homeStart').getBoundingClientRect().bottom <= document.querySelector('#safetyFooter').getBoundingClientRect().top"))
    shot(page, "lang-%s-11-mobile-front" % lang)

    check(T + "zero JS console errors", not errors, errors)
    ctx.close()


def run_browser_language(browser, base):
    """A browser set to another language opens in that language without being asked."""
    print("\n== browser-language detection ==")
    for locale, lang in (("fr-FR", "fr"), ("ja-JP", "ja"), ("es-ES", "en")):
        ctx = browser.new_context(locale=locale)
        page = ctx.new_page()
        page.goto(base + "/")
        page.wait_for_function("window.__hondacare")
        page.evaluate("window.__hondacare.langReady")
        check("browser locale %s opens in %s" % (locale, lang), page.get_attribute("html", "lang") == lang and page.input_value("#langSelect") == lang)
        ctx.close()


def run_bar_widths(browser, base):
    """The sticky bar (car, steps, mode switch, Menu) is one tidy row in a full-size tab at any window width."""
    print("\n== sticky bar at every window width ==")
    measure = """() => { const q = s => document.querySelector(s).getBoundingClientRect(), rail = q('.rail'), m = q('#themeToggle'), menu = q('#menuBtn'), nav = q('.rail nav'), badge = q('#vehicleBadge'), val = document.querySelector('#vehicleBadgeText');
        return { rail: Math.round(rail.height), sameRow: Math.abs(m.top - menu.top) < 1 && Math.abs(m.top - nav.top) < 1 && Math.abs(m.top - badge.top) < 1, flush: Math.round(menu.left - m.right) === 0 && Math.round(m.left - nav.right) === 0,
                 btn: [Math.round(m.width), Math.round(m.height)], cut: val.scrollWidth - val.clientWidth, overflow: document.documentElement.scrollWidth > innerWidth }; }"""
    for lang, widths in (("en", (761, 800, 900, 1024, 1100, 1241, 1366, 1920)), ("fr", (761, 1024, 1366)), ("hi", (800, 1280))):
        for w in widths:
            ctx = browser.new_context(viewport={"width": w, "height": 800}, locale="en-US")
            page = ctx.new_page()
            page.goto(base + "/")
            page.wait_for_function("window.__hondacare")
            if lang != "en":
                set_lang(page, lang)
            page.click("#homeStart")
            pick_vehicle(page, 2025, "prologue")
            page.click("#pathFix")
            page.mouse.move(10, 600)
            page.wait_for_timeout(120)
            r = page.evaluate(measure)
            check("bar %s %4d px: one row, mode switch 48x44 flush between the steps and Menu, car name not cut" % (lang, w),
                  r["rail"] <= 46 and r["sameRow"] and r["flush"] and r["btn"] == [48, 44] and r["cut"] <= 4 and not r["overflow"], r)
            if w == 1024 and lang == "en":
                page.click("#themeToggle")
                page.wait_for_function("document.documentElement.dataset.theme === 'night' && !document.documentElement.classList.contains('theme-anim')")
                page.wait_for_timeout(600)
                look = page.evaluate("""() => { const el = document.querySelector('#themeToggle'), cs = getComputedStyle(el), root = getComputedStyle(document.documentElement), norm = c => { const d = document.createElement('i'); d.style.color = c; document.body.append(d); const v = getComputedStyle(d).color; d.remove(); return v; };
                    return { hover: el.matches(':hover'), bg: cs.backgroundColor, color: cs.color, raise: norm(root.getPropertyValue('--raise')), fg: norm(root.getPropertyValue('--fg')), inv: norm(root.getPropertyValue('--inv-bg')) }; }""")
                check("after a click, with the pointer still on it, the switch is a quiet highlight, not a solid inverted block", look["hover"] and look["bg"] == look["raise"] and look["color"] == look["fg"] and look["bg"] != look["inv"], look)
                shot(page, "bar-1024-after-click")
            ctx.close()
    ctx = browser.new_context(**{k: v for k, v in dict(viewport={"width": 412, "height": 840}, has_touch=True, is_mobile=True).items()})
    page = ctx.new_page()
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    page.tap("#themeToggle")
    page.wait_for_function("document.documentElement.dataset.theme === 'night' && !document.documentElement.classList.contains('theme-anim')")
    page.wait_for_timeout(300)
    check("touch screen: no highlight left stuck on the switch after a tap", page.evaluate("(() => { const c = getComputedStyle(document.querySelector('#themeToggle')).backgroundColor; return c === 'transparent' || /, 0\\)$/.test(c); })()"))
    ctx.close()


def run_same_button_everywhere(browser, base):
    """A preview frame and a full tab remember the mode separately. Whatever each one has saved, a dark page must show the same Dark mode button."""
    print("\n== dark-mode button: preview frame vs a tab with its own saved choice ==")

    def look(saved, scheme, framed=False):
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme=scheme, locale="en-US")
        if saved:
            ctx.add_init_script("try { localStorage.setItem('hondacare.theme', '%s'); } catch (e) {}" % saved)
        host = ctx.new_page()
        if framed:
            host.set_content('<body style="margin:0"><iframe id="f" sandbox="allow-scripts allow-same-origin allow-forms allow-popups" src="%s/" style="width:1440px;height:900px;border:0;display:block"></iframe>' % base)
            host.frame_locator("#f").locator("#themeToggle").wait_for()
            page = [f for f in host.frames if f != host.main_frame][0]
        else:
            host.goto(base + "/")
            page = host
        page.wait_for_function("window.__hondacare")
        host.mouse.move(5, 895)
        host.wait_for_timeout(300)
        bar = page.locator("#themeToggle").screenshot()
        page.locator("#menuBtn").click()
        host.wait_for_timeout(450)
        page.locator("#themeAutoHint").scroll_into_view_if_needed()
        host.mouse.move(5, 895)
        host.wait_for_timeout(250)
        out = {"bar": bar, "dark": page.locator('[data-theme-set="carbon"]').screenshot(), "light": page.locator('[data-theme-set="paper"]').screenshot(),
               "theme": page.evaluate("document.documentElement.dataset.theme"),
               "pressed": page.evaluate("[...document.querySelectorAll('[data-theme-set]')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.dataset.themeSet)")}
        ctx.close()
        return out

    preview = look(None, "dark", framed=True)
    check("preview frame opens dark with Dark mode highlighted", preview["theme"] == "carbon" and preview["pressed"] == ["carbon"], preview["pressed"])
    for saved, scheme, what in (("carbon", "dark", "saved Dark mode"), ("carbon", "light", "saved Dark mode, device is light"), ("auto", "dark", "saved Match device, device is dark")):
        tab = look(saved, scheme)
        check("new tab that %s: page dark, Dark mode highlighted" % what, tab["theme"] == "carbon" and tab["pressed"][0] == "carbon", tab["pressed"])
        check("new tab that %s: bar switch and both mode buttons are pixel-identical to the preview" % what, tab["bar"] == preview["bar"] and tab["dark"] == preview["dark"] and tab["light"] == preview["light"])
    light_ref = look("paper", "dark")
    for saved, scheme, what in (("auto", "light", "saved Match device, device is light"),):
        tab = look(saved, scheme)
        check("new tab that %s: page light, Light mode highlighted, same buttons as a tab that chose Light" % what,
              tab["theme"] == "paper" and tab["pressed"] == ["paper", "auto"] and tab["bar"] == light_ref["bar"] and tab["dark"] == light_ref["dark"] and tab["light"] == light_ref["light"], tab["pressed"])


def run_night_vision(browser, base):
    """Night vision: every page in one green on black, readable, remembered, with the diagrams' real colours kept."""
    print("\n== night vision mode ==")
    T = "night: "
    ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US")
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror: %s" % e))
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    settled = "document.documentElement.dataset.theme === 'night' && !document.documentElement.classList.contains('theme-anim')"
    page.click("#menuBtn")
    page.click('[data-theme-set="night"]')
    check(T + "choosing Night vision animates like the other modes", page.evaluate("document.documentElement.classList.contains('theme-anim')"))
    page.wait_for_function(settled)
    check(T + "Night vision is highlighted and saved", page.eval_on_selector_all("[data-theme-set]", "b => b.filter(x => x.getAttribute('aria-pressed') === 'true').map(x => x.dataset.themeSet)") == ["night"]
          and page.evaluate("localStorage.getItem('hondacare.theme')") == "night" and page.get_attribute('meta[name="theme-color"]', "content") == "#020a05")
    page.keyboard.press("Escape")

    # every visible piece of text: green-dominant or black, and readable against what is behind it
    audit = """() => { const rgb = c => c.match(/[\\d.]+/g).map(Number), lum = c => { const v = rgb(c).slice(0, 3).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
        const solid = c => { const v = rgb(c); return v.length < 4 || v[3] > 0.5; };
        const bgOf = el => { for (let e = el; e; e = e.parentElement) { const c = getComputedStyle(e).backgroundColor; if (solid(c) && c !== 'transparent') return c; } return 'rgb(0, 0, 0)'; };
        const green = c => { const [r, g, b] = rgb(c); return (g >= r && g >= b) && !(r > 60 && Math.abs(r - g) < 25 && Math.abs(g - b) < 25); };
        const scope = [...document.querySelectorAll('dialog[open]')].pop() || document.body, seen = new Set(), bad = []; let n = 0;
        const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            const el = node.parentElement; if (!node.textContent.trim() || seen.has(el) || el.closest('svg, script, style, [hidden], .sr-only, .skip, option')) continue; seen.add(el);
            const cs = getComputedStyle(el), r = el.getBoundingClientRect(); if (!r.width || !r.height || cs.visibility === 'hidden' || (scope === document.body && el.closest('dialog'))) continue;
            let op = 1; for (let e = el; e; e = e.parentElement) op *= parseFloat(getComputedStyle(e).opacity);
            const fg = cs.color, bg = bgOf(el), ratio = (Math.max(lum(fg), lum(bg)) + 0.05) / (Math.min(lum(fg), lum(bg)) + 0.05), faded = op < 0.99 || el.closest(':disabled, [aria-disabled="true"]');
            n++; if (!green(fg) || !green(bg) || (!faded && ratio < 4.5)) bad.push([el.tagName + (el.id ? '#' + el.id : '') + '.' + String(el.className).split(' ')[0], node.textContent.trim().slice(0, 24), fg, bg, Math.round(ratio * 10) / 10]);
        }
        return { n, bad: bad.slice(0, 6) }; }"""

    def audit_page(name, min_texts=8):
        page.mouse.move(5, 500)
        page.wait_for_timeout(150)
        r = page.evaluate(audit)
        check(T + "%s: all text green on black and readable" % name, r["n"] >= min_texts and not r["bad"], r)
        check(T + "%s: page stays in night vision" % name, page.get_attribute("html", "data-theme") == "night" and page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(2, 10, 5)")

    page.wait_for_timeout(1700)
    audit_page("front page")
    shot(page, "night-01-front")
    page.click("#homeStart")
    pick_vehicle(page, 2025, "prologue")
    audit_page("Your Honda, with the high-voltage warning", 20)
    page.click("#pathFix")
    audit_page("situations")
    page.click('[data-situation="stopped_working"]')
    page.click('[data-option="socket"]')
    audit_page("details and verdict (caution)", 20)
    check(T + "severity still shown by border style, not colour", page.evaluate("getComputedStyle(document.querySelector('#verdictBox')).borderTopStyle") == "dashed"
          and page.eval_on_selector_all("#optionList .option", "o => [...new Set(o.map(x => getComputedStyle(x).borderTopStyle))].sort()") == ["dashed", "double", "solid"])
    page.click('[data-option="windows"]')
    audit_page("details and verdict (stop)", 20)
    page.click('[data-option="socket"]')
    page.click("#open3d")
    page.click("#stepNext")
    page.click("#stepNext")
    page.wait_for_function("!window.__hondacare.viewer.debug().building", timeout=8000)
    page.wait_for_timeout(1100)
    audit_page("3D guide", 30)
    if Image is not None:      # readability measured on the real pixels, with glow, grain and rim all applied
        def contrast(sel):
            im = Image.open(io.BytesIO(page.locator(sel).screenshot())).convert("RGB")
            px = list(im.get_flattened_data()) if hasattr(im, "get_flattened_data") else list(im.getdata())
            lum = sorted(0.2126 * ((r / 255) ** 2.2) + 0.7152 * ((g / 255) ** 2.2) + 0.0722 * ((b / 255) ** 2.2) for r, g, b in px)
            light, mid, dark = lum[int(len(lum) * 0.995)], lum[len(lum) // 2], lum[int(len(lum) * 0.005)]
            return round(max((light + 0.05) / (mid + 0.05), (mid + 0.05) / (dark + 0.05)), 1)      # light text on dark, or dark text on a bright chip
        body_text, small_text = contrast("#stepText"), contrast("#stepCounter")
        check(T + "step text is still clearly readable through the effects (contrast %s and %s, need 4.5)" % (body_text, small_text), body_text >= 4.5 and small_text >= 4.5, [body_text, small_text])
    if Image is not None:      # the grain must stay a faint texture: flat card background, measured on the real pixels
        card = Image.open(io.BytesIO(page.locator("#solvedCard").screenshot())).convert("RGB")
        strip = [card.getpixel((x, y))[1] for y in range(card.height - 11, card.height - 4) for x in range(24, card.width - 24)]
        mean = sum(strip) / len(strip)
        spread = (sum((v - mean) ** 2 for v in strip) / len(strip)) ** 0.5
        specks = round(100 * sum(1 for v in strip if v > mean + 25) / len(strip), 2)
        check(T + "not glittery: grain is a faint texture (brightness spread %.1f, bright specks %s%%; it was 14.6 and 6.3%%)" % (spread, specks), spread <= 8 and specks <= 0.5 and max(strip) <= mean + 45, [round(mean, 1), round(spread, 1), specks, max(strip)])
    check(T + "3D viewer draws with the night-vision colours", page.evaluate("window.__hondacare.viewer.colors") == {"fg": [61, 240, 122], "bg": [2, 10, 5], "card": [5, 20, 9], "muted": [43, 181, 92]}, page.evaluate("window.__hondacare.viewer.colors"))
    if Image is not None:
        car = Image.open(io.BytesIO(page.locator("#carCanvas").screenshot())).convert("RGB")
        px = list(car.get_flattened_data()) if hasattr(car, "get_flattened_data") else list(car.getdata())
        lit = [q for q in px if max(q) > 70]
        greenish = sum(1 for r, g, b in lit if g >= 1.25 * max(r, b))                 # green clearly dominant (the lit centre counts too)
        orange = sum(1 for r, g, b in lit if r > 180 and 70 < g < 190 and b < 90)     # the cable, allowing for the glow and grain laid over it
        check(T + "3D car is drawn in green, and the high-voltage cable keeps its real orange", len(lit) > 3000 and greenish / len(lit) > 0.85 and orange > 40, [len(lit), greenish, orange])
        page.locator("#fuseCanvas").scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        fuses = Image.open(io.BytesIO(page.locator("#fuseCanvas").screenshot())).convert("RGB")
        fpx = list(fuses.get_flattened_data()) if hasattr(fuses, "get_flattened_data") else list(fuses.getdata())
        kinds = {"red": sum(1 for r, g, b in fpx if r > 180 and g < 90 and b < 90), "blue": sum(1 for r, g, b in fpx if b > 180 and r < 110), "yellow": sum(1 for r, g, b in fpx if r > 200 and g > 160 and b < 110)}
        check(T + "fuse tray keeps the real amp colours you match a spare by", all(v > 60 for v in kinds.values()), kinds)
        page.evaluate("window.scrollTo(0, 0)")
    shot(page, "night-02-3d-guide")
    page.click("#solvedNo")
    audit_page("result and handoff report", 15)
    page.click("#guideBtn")
    audit_page("safety guide", 40)
    for opener, name in (("#searchBtn", "quick search"), ("#creditsBtn", "credits"), ("#menuBtn", "menu")):
        page.click(opener)
        page.wait_for_timeout(450)
        audit_page(name + " panel", 3)
        if opener == "#menuBtn":
            shot(page, "night-03-menu")
        page.keyboard.press("Escape")
    look = page.evaluate("""() => { const o = getComputedStyle(document.body, '::after'), body = getComputedStyle(document.body), vp = document.querySelector('#viewport') || document.querySelector('.viewport');
        return { overlay: o.content !== 'none', clicks: o.pointerEvents, fixed: o.position, covers: parseFloat(o.width) >= innerWidth && parseFloat(o.height) >= innerHeight, grain: o.backgroundImage.includes('feTurbulence'), rim: o.backgroundImage.includes('radial-gradient'),
                 stripes: o.backgroundImage.includes('repeating'), shimmer: o.animationName, glow: body.textShadow, tube: getComputedStyle(document.body, '::before').backgroundImage.includes('radial-gradient') && body.backgroundAttachment !== 'fixed',
                 corners: getComputedStyle(vp, '::after').backgroundImage.split('linear-gradient').length - 1, lit: getComputedStyle(vp).backgroundImage.split('radial-gradient').length - 1 }; }""")
    check(T + "looks like a night-vision display: phosphor glow on the text, lit centre fading to black", "rgba(61, 240, 122" in look["glow"] and look["tube"], look)
    check(T + "sensor grain and a dark rim over the page, never blocking a press", look["overlay"] and look["clicks"] == "none" and look["fixed"] == "fixed" and look["covers"] and look["grain"] and look["rim"], look)
    check(T + "nothing in Night vision animates continuously (grain is still, no filter on the moving 3D view)", look["shimmer"] == "none" and page.evaluate("getComputedStyle(document.querySelector('.viewport canvas')).filter") == "none"
          and page.evaluate("document.getAnimations().filter(a => a.playState === 'running' && a.effect && a.effect.getTiming().iterations === Infinity).length") == 0, look)
    check(T + "no stripe pattern (the thing that broke at 125% / 150% scaling)", not look["stripes"], look)
    check(T + "3D view has viewfinder corner marks and a lit centre", look["corners"] == 8 and look["lit"] == 2, look)

    # remembered, and not confused with Match device
    page.reload()
    page.wait_for_function("window.__hondacare")
    check(T + "Night vision survives a reload", page.get_attribute("html", "data-theme") == "night" and page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(2, 10, 5)"
          and page.get_attribute('[data-theme-set="night"]', "aria-pressed") == "true" and page.get_attribute("#themeToggle", "aria-label") == "Switch to light mode"
          and page.evaluate("['.mode-sun', '.mode-moon', '.mode-night'].map(s => getComputedStyle(document.querySelector(s)).opacity)") == ["0", "0", "1"])
    page.emulate_media(color_scheme="light")
    page.wait_for_timeout(300)
    check(T + "the device switching to light does not pull the page out of night vision", page.get_attribute("html", "data-theme") == "night")
    page.click("#menuBtn")
    page.click('[data-theme-set="auto"]')
    page.wait_for_function("document.documentElement.dataset.theme === 'paper' && !document.documentElement.classList.contains('theme-anim')")
    check(T + "turning Match device on leaves night vision for the device's own mode", page.eval_on_selector_all("[data-theme-set]", "b => b.filter(x => x.getAttribute('aria-pressed') === 'true').map(x => x.dataset.themeSet)") == ["paper", "auto"])
    page.click('[data-theme-set="night"]')
    page.wait_for_function(settled)
    check(T + "choosing Night vision again turns Match device off", page.eval_on_selector_all("[data-theme-set]", "b => b.filter(x => x.getAttribute('aria-pressed') === 'true').map(x => x.dataset.themeSet)") == ["night"]
          and page.evaluate("localStorage.getItem('hondacare.theme')") == "night")
    page.keyboard.press("Escape")
    de = pack("de", "ui")
    set_lang(page, "de")
    check(T + "translated: mode name and the bar switch's label", page.get_attribute("#themeToggle", "aria-label") == de["theme.toLight"] and page.text_content('[data-theme-set="night"]').strip() == de["theme.night"])
    set_lang(page, "en")

    page.set_viewport_size({"width": 375, "height": 740})
    page.click("#homeStart")
    pick_vehicle(page, 2024, "cr-v")
    page.wait_for_timeout(400)
    audit_page("phone, Your Honda", 15)
    check(T + "phone: no sideways scrolling", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
    shot(page, "night-04-phone")
    check(T + "zero JS console errors", not errors, errors)
    ctx.close()

    # ---- bright fills are one flat green at every display scaling (a texture here once striped unevenly at 125% / 150% / phone scalings)
    if Image is not None:
        for scale, size in ((1, (1920, 1080)), (1.25, (1536, 864)), (1.5, (1280, 720)), (1.1, (1745, 982)), (2.625, (412, 800))):
            ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, device_scale_factor=scale, locale="en-US")
            ctx.add_init_script("try { localStorage.setItem('hondacare.theme', 'night'); } catch (e) {}")
            page = ctx.new_page()
            page.goto(base + "/")
            page.wait_for_function("window.__hondacare")
            page.wait_for_timeout(2300)
            page.mouse.move(3, 3)
            box = page.locator("#homeStart").bounding_box()
            im = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
            x0, x1 = int((box["x"] + 3) * scale), int((box["x"] + 12) * scale)
            rows = [sum(im.getpixel((x, y))[1] for x in range(x0, x1)) / (x1 - x0) for y in range(int((box["y"] + 4) * scale), int((box["y"] + box["height"] - 4) * scale))]
            swing = round(100 * (max(rows) - min(rows)) / max(rows), 1)     # the old scan lines swung 12%; grain and rim stay within a few percent
            check(T + "display scaling %s: bright fills stay even, no stripes (brightness varies %s%%)" % (scale, swing), page.get_attribute("html", "data-theme") == "night" and swing <= 5 and min(rows) >= 185, [round(min(rows)), round(max(rows))])
            ctx.close()

    ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US", reduced_motion="reduce")
    ctx.add_init_script("try { localStorage.setItem('hondacare.theme', 'night'); } catch (e) {}")
    page = ctx.new_page()
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    check(T + "with 'reduce motion' on, the grain holds still", page.evaluate("getComputedStyle(document.body, '::after').animationName") == "none" and page.get_attribute("html", "data-theme") == "night")
    ctx.close()

    # ---- a brand-new tab (nothing saved yet): Night vision is one press away, and no press is ever lost
    watch = "() => { window.__seen = []; new MutationObserver(() => window.__seen.push(document.documentElement.dataset.theme)).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] }); }"
    idle = "!document.documentElement.classList.contains('theme-anim')"
    for presses, gap in ((1, 0), (2, 70), (2, 250), (3, 120), (6, 90)):
        ctx = browser.new_context(viewport={"width": 1536, "height": 864}, locale="en-US")
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.goto(base + "/")
        page.wait_for_function("window.__hondacare")
        fresh = page.evaluate("[document.documentElement.dataset.theme, document.querySelector('#themeToggle').getAttribute('aria-label')]")
        page.evaluate(watch)
        box = page.locator("#themeToggle").bounding_box()
        for i in range(presses):
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)      # real pointer presses, so a swallowed one shows up
            if i < presses - 1:
                page.wait_for_timeout(gap)
        page.wait_for_function(idle)
        page.wait_for_timeout(650)
        want = ["carbon", "night", "paper"][presses % 3]
        got = page.evaluate("[document.documentElement.dataset.theme, localStorage.getItem('hondacare.theme'), window.__seen, [...document.documentElement.classList]]")
        if presses == 1:
            check(T + "new tab: opens dark, and one press of the bar switch gives night vision without passing through a white screen",
                  fresh == ["carbon", "Switch to night vision"] and got[:3] == ["night", "night", ["night"]] and page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(2, 10, 5)" and not errs, [fresh, got, errs])
        else:
            check(T + "new tab: %d presses %d ms apart all count (ends in %s, without flashing through every mode on the way)" % (presses, gap, want), got[0] == want and got[1] == want and 1 <= len(got[2]) <= presses and got[3] == [] and not errs, [got, errs])
        ctx.close()
    ctx = browser.new_context(viewport={"width": 1536, "height": 864}, locale="en-US")
    page = ctx.new_page()
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    box, menu = page.locator("#themeToggle").bounding_box(), page.locator("#menuBtn").bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_timeout(120)
    page.mouse.click(menu["x"] + menu["width"] / 2, menu["y"] + menu["height"] / 2)           # a different control, pressed while the reveal is still playing
    page.wait_for_function("document.querySelector('#menuDialog').open")
    page.wait_for_function("document.documentElement.dataset.theme === 'night' && !document.documentElement.classList.contains('theme-anim')")
    check(T + "a press on another control during the mode animation is not lost either", page.get_attribute("html", "data-theme") == "night" and page.get_attribute('[data-theme-set="night"]', "aria-pressed") == "true")
    check(T + "the window's own scroll bar and drop-down lists are green too", page.evaluate("getComputedStyle(document.documentElement).scrollbarColor") == "rgb(31, 138, 69) rgb(2, 10, 5)"
          and page.evaluate("(() => { const cs = getComputedStyle(document.querySelector('#langSelect option')); return [cs.backgroundColor, cs.color]; })()") == ["rgb(5, 20, 9)", "rgb(61, 240, 122)"])
    ctx.close()


def launch_like_a_real_browser(pw, block_cookies=False):
    """Real browsers give a site inside a frame its own separate storage. The test browser switches that rule off by default; switch it back on.
    block_cookies: also block cross-site cookies, as Safari, Firefox, Brave and private windows do."""
    import subprocess
    probe = pw.chromium.launch()
    out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    probe.close()
    flags = [a for line in out.splitlines() for a in line.split(" ") if a.startswith("--disable-features=") and "ThirdPartyStoragePartitioning" in a]
    extra = ["--test-third-party-cookie-phaseout"] if block_cookies else []
    if not flags:
        return pw.chromium.launch(args=["--enable-features=ThirdPartyStoragePartitioning"] + extra)
    keep = ",".join(f for f in flags[0].split("=", 1)[1].split(",") if f != "ThirdPartyStoragePartitioning")
    return pw.chromium.launch(ignore_default_args=[flags[0]], args=["--disable-features=" + keep, "--enable-features=ThirdPartyStoragePartitioning"] + extra)


def run_mode_follows(pw, base):
    """A mode chosen inside a preview-style frame must be the mode a new tab opens in, and the other way round."""
    import http.server
    print("\n== the chosen mode follows from a preview frame to a new tab ==")
    T = "follow: "
    page_html = ('<!doctype html><body style="margin:0;background:#888"><iframe id="f" src="%s/" style="width:1400px;height:850px;border:0"></iframe>' % base).encode()

    class Host(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(page_html))); self.end_headers(); self.wfile.write(page_html)

        def log_message(self, *a):
            pass

    host = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Host)
    threading.Thread(target=host.serve_forever, daemon=True).start()
    host_url = "http://localhost:%d/" % host.server_address[1]      # a different site from the app, as a preview panel is
    browser = launch_like_a_real_browser(pw)
    state = "() => ({ theme: document.documentElement.dataset.theme, pressed: [...document.querySelectorAll('[data-theme-set]')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.dataset.themeSet).join('+'), bg: getComputedStyle(document.body).backgroundColor, probe: localStorage.getItem('probe') })"
    idle = "!document.documentElement.classList.contains('theme-anim')"
    # records the mode the page is in at the instant it is first shown, and whether a mode animation ever ran afterwards
    shown = "new MutationObserver(() => { const r = document.documentElement; if (!r.hasAttribute('data-mode-wait') && window.__shownAs === undefined) window.__shownAs = r.dataset.theme; if (r.classList.contains('theme-anim')) window.__animated = true; }).observe(document, { subtree: true, attributes: true, attributeFilter: ['data-mode-wait', 'class'] });"
    watch = "new MutationObserver(() => (window.__modes = window.__modes || []).push(document.documentElement.dataset.theme)).observe(document, { subtree: true, attributes: true, attributeFilter: ['data-theme'] });"

    def framed(ctx):
        pv = ctx.new_page()
        pv.goto(host_url)
        pv.frame_locator("#f").locator("#themeToggle").wait_for()
        fr = [f for f in pv.frames if f != pv.main_frame][0]
        fr.wait_for_function("window.__hondacare")
        return pv, fr

    def choose(target, mode):
        target.locator("#menuBtn").click()
        target.locator('[data-theme-set="%s"]' % mode).click()
        target.wait_for_function(idle)
        target.locator("#menuDialog [data-close]").click()

    try:
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, screen={"width": 1440, "height": 900}, locale="en-US")
        errors = []
        ctx.on("weberror", lambda e: errors.append(str(e.error)))
        pv, fr = framed(ctx)
        fr.evaluate("localStorage.setItem('probe', 'set-in-frame')")
        choose(fr, "night")
        tab = ctx.new_page()
        tab.add_init_script(watch)
        tab.goto(base + "/")
        tab.wait_for_function("window.__hondacare")
        tab.wait_for_timeout(300)
        st = tab.evaluate(state)
        check(T + "the test browser keeps a framed site's storage separate, as real browsers do", st["probe"] is None, st)
        check(T + "Night vision chosen in the preview frame: a new tab opens in Night vision", st["theme"] == "night" and st["pressed"] == "night" and st["bg"] == "rgb(2, 10, 5)", st)
        check(T + "it is applied before the page paints (no flash of another mode)", set(tab.evaluate("window.__modes") or ["none"]) == {"night"}, tab.evaluate("window.__modes"))
        check(T + "the tab's 3D drawings are green too", tab.evaluate("window.__hondacare.preview.colors.fg") == [61, 240, 122])
        saved = [c for c in ctx.cookies() if c["name"] == "hc_theme"]
        check(T + "the choice is kept in one small cookie both views can read", len(saved) == 1 and re.fullmatch(r"night\.\d{13}", saved[0]["value"]) and saved[0]["sameSite"] == "None" and saved[0]["secure"] and saved[0]["path"] == "/"
              and saved[0]["expires"] - time.time() > 300 * 86400, saved)

        choose(tab, "paper")
        fr.evaluate("document.dispatchEvent(new Event('visibilitychange'))")       # what the browser does when you switch back to the preview
        fr.wait_for_function("document.documentElement.dataset.theme === 'paper'")
        fr.wait_for_function(idle)
        check(T + "Light mode chosen in the tab: the preview follows when you return to it", fr.evaluate(state)["theme"] == "paper" and fr.evaluate(state)["pressed"] == "paper")
        pv.reload()
        pv.frame_locator("#f").locator("#themeToggle").wait_for()
        fr = [f for f in pv.frames if f != pv.main_frame][0]
        fr.wait_for_function("window.__hondacare")
        check(T + "and the preview still shows it after a reload", fr.evaluate(state)["theme"] == "paper" and fr.evaluate(state)["pressed"] == "paper")

        choose(fr, "carbon")
        tab.evaluate("window.dispatchEvent(new Event('focus'))")
        tab.wait_for_function("document.documentElement.dataset.theme === 'carbon'")
        check(T + "Dark mode chosen in the preview: an already-open tab follows when you come back to it", tab.evaluate(state)["pressed"] == "carbon")
        choose(tab, "night")
        tab.reload()
        tab.wait_for_function("window.__hondacare")
        check(T + "the most recent choice wins: the tab's newer Night vision is not undone by the preview's older Dark", tab.evaluate(state)["theme"] == "night")
        choose(tab, "auto")
        tab.emulate_media(color_scheme="light")
        tab.wait_for_function("document.documentElement.dataset.theme === 'paper'")
        pv.reload()
        pv.frame_locator("#f").locator("#themeToggle").wait_for()
        fr = [f for f in pv.frames if f != pv.main_frame][0]
        fr.wait_for_function("window.__hondacare")
        check(T + "Match device carries over as well", fr.evaluate("document.documentElement.dataset.themePref") == "auto" and "auto" in fr.evaluate(state)["pressed"])
        check(T + "zero JS errors in either view", not errors, errors)
        ctx.close()

        # a mode chosen in the preview BEFORE this fix existed (saved without a time stamp) carries over too
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, screen={"width": 1600, "height": 900}, locale="en-US")
        ctx.add_init_script("try { if (window.top !== window.self && !localStorage.getItem('seeded')) { localStorage.setItem('hondacare.theme', 'night'); localStorage.setItem('seeded', '1'); } } catch (e) {}")
        pv, fr = framed(ctx)
        tab = ctx.new_page()
        tab.goto(base + "/")
        tab.wait_for_function("window.__hondacare")
        check(T + "a Night vision choice made in the preview before this fix also reaches a new tab", fr.evaluate(state)["theme"] == "night" and tab.evaluate(state)["theme"] == "night", [fr.evaluate(state), tab.evaluate(state)])
        ctx.close()

        # cookies blocked or unavailable: everything still works, the mode is simply remembered per view as before
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, screen={"width": 1680, "height": 1050}, locale="en-US")
        ctx.add_init_script("Object.defineProperty(Document.prototype, 'cookie', { get() { throw new DOMException('blocked', 'SecurityError'); }, set() { throw new DOMException('blocked', 'SecurityError'); } });")
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.goto(base + "/")
        page.wait_for_function("window.__hondacare")
        choose(page, "night")
        page.reload()
        page.wait_for_function("window.__hondacare")
        check(T + "with cookies blocked the mode still works and is still remembered in that view", page.evaluate(state)["theme"] == "night" and not errs, errs)
        ctx.close()
    finally:
        browser.close()

    # ---- the same, in a browser that also blocks cross-site cookies (Safari, Firefox, Brave, private windows): the server hands the mode over
    browser = launch_like_a_real_browser(pw, block_cookies=True)
    try:
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, screen={"width": 1366, "height": 768}, locale="en-US")
        errors = []
        ctx.on("weberror", lambda e: errors.append(str(e.error)))
        pv, fr = framed(ctx)
        with pv.expect_response(lambda r: "/api/mode" in r.url and r.request.method == "POST") as sent:
            choose(fr, "night")
        check(T + "cookies blocked: the frame cannot keep the shared cookie, so it tells the server instead", fr.evaluate("document.cookie") == "" and sent.value.status == 200, [fr.evaluate("document.cookie"), sent.value.status])
        tab = ctx.new_page()
        tab.add_init_script(shown)
        tab.goto(base + "/")
        tab.wait_for_function("window.__hondacare")
        tab.wait_for_function("!document.documentElement.hasAttribute('data-mode-wait')")
        tab.wait_for_timeout(900)
        st = tab.evaluate(state)
        check(T + "cookies blocked: a new tab still ends up in Night vision", st["theme"] == "night" and st["pressed"] == "night" and st["bg"] == "rgb(2, 10, 5)" and st["probe"] is None, st)
        first = tab.evaluate("[window.__shownAs, !!window.__animated, getComputedStyle(document.body).opacity]")
        check(T + "it OPENS in Night vision: already in it when first shown, no switch afterwards", first == ["night", False, "1"], first)
        check(T + "and the choice is then saved in the tab", tab.evaluate("localStorage.getItem('hondacare.theme')") == "night")
        tab.reload()
        tab.wait_for_function("window.__hondacare")
        check(T + "after that the tab opens straight into Night vision", tab.evaluate("document.documentElement.dataset.theme") == "night")
        with tab.expect_response(lambda r: "/api/mode" in r.url and r.request.method == "POST"):
            choose(tab, "paper")
        pv.wait_for_timeout(3100)
        fr.evaluate("document.dispatchEvent(new Event('visibilitychange'))")       # switching back to the preview
        fr.wait_for_function("document.documentElement.dataset.theme === 'paper'", timeout=8000)
        check(T + "cookies blocked: a mode chosen in the tab reaches the preview when you return to it", fr.evaluate(state)["pressed"] == "paper")
        check(T + "zero JS errors with cookies blocked", not errors, errors)
        other = browser.new_context(viewport={"width": 1280, "height": 800}, screen={"width": 1280, "height": 800}, locale="en-US", user_agent="Mozilla/5.0 (X11; Linux x86_64) AnotherVisitor/1.0")
        stranger = other.new_page()
        stranger.goto(base + "/")
        stranger.wait_for_function("window.__hondacare")
        stranger.wait_for_timeout(2500)
        check(T + "a different device visiting at the same moment is not affected", stranger.evaluate("document.documentElement.dataset.theme") == "carbon")
        other.close()
        ctx.close()
    finally:
        browser.close()
        host.shutdown()


def run_animation_consistency(browser, base):
    """Every way a mode can change plays the same animation, and a new page opens in its mode without switching after it appears."""
    print("\n== one animation for every mode change; pages open in their mode ==")
    T = "animation: "
    idle = "!document.documentElement.classList.contains('theme-anim')"
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US", color_scheme="dark")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    page.click("#homeStart")
    pick_vehicle(page, 2025, "prologue")
    page.click("#pathFix")
    page.click('[data-situation="stopped_working"]')
    page.click('[data-option="socket"]')
    page.click("#open3d")            # the heaviest page: 3D car, fuse tray, long panel
    page.wait_for_timeout(600)

    def change(name, act, want, wait_ms=0):
        page.evaluate(DIP_WATCH)
        act()
        page.wait_for_function("t => document.documentElement.dataset.theme === t", arg=want, timeout=10000)
        page.wait_for_function(idle)
        page.wait_for_timeout(120)
        dip = page.evaluate("(window.__dipStop = true, window.__dip)")
        check(T + "%s -> %s: the same dip-and-fade as every other change" % (name, want), dip == DIP, dip)

    change("bar button", lambda: page.click("#themeToggle"), "night")
    page.click("#menuBtn")
    page.wait_for_timeout(350)
    page.evaluate("new MutationObserver(() => { window.__top = document.querySelector('#modeCurtain').matches(':popover-open'); }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })")
    change("menu: Light mode", lambda: page.click('[data-theme-set="paper"]'), "paper")
    check(T + "with the menu open, the cover sits above the menu too, so the whole screen changes together", page.evaluate("window.__top") is True and page.evaluate("document.querySelector('#menuDialog').open"))
    change("menu: Night vision", lambda: page.click('[data-theme-set="night"]'), "night")
    change("menu: Match device (device is dark)", lambda: page.click('[data-theme-set="auto"]'), "carbon")
    page.keyboard.press("Escape")
    change("the device itself switching to light", lambda: page.emulate_media(color_scheme="light"), "paper")
    tab2 = ctx.new_page()
    tab2.goto(base + "/")
    tab2.wait_for_function("window.__hondacare")
    tab2.click("#menuBtn")
    change("a change made in another tab", lambda: tab2.click('[data-theme-set="carbon"]'), "carbon")
    tab2.close()
    page.wait_for_timeout(3100)
    soon = int(time.time() * 1000) + 60000
    page.route(re.compile(r"/api/mode\?"), lambda route: route.fulfill(status=200, content_type="application/json", body='{"pref": "night", "at": %d}' % soon))
    change("a newer choice arriving from another view of the site", lambda: page.evaluate("window.dispatchEvent(new Event('focus'))"), "night")
    page.unroute(re.compile(r"/api/mode\?"))

    # fast presses: each re-colouring still happens under full cover, and it ends where the presses say
    page.evaluate(DIP_WATCH)
    box = page.locator("#themeToggle").bounding_box()
    for _ in range(4):                        # night -> light -> dark -> night -> light
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.wait_for_timeout(80)
    page.wait_for_function(idle)
    page.wait_for_timeout(150)
    dip = page.evaluate("(window.__dipStop = true, window.__dip)")
    check(T + "four fast presses: ends in the right mode, and the page is only ever re-coloured under full cover", page.get_attribute("html", "data-theme") == "paper" and dip["covered"] and set(dip["covered"]) == {"1"}
          and page.evaluate("localStorage.getItem('hondacare.theme')") == "paper" and not dip["other"], dip)
    check(T + "nothing is left behind: cover hidden, page fully visible", page.evaluate("(() => { const c = document.querySelector('#modeCurtain'); return getComputedStyle(c).display === 'none' && !c.matches(':popover-open') && getComputedStyle(document.body).opacity === '1'; })()"))
    check(T + "no per-element colour transitions and no page-wide filter (the two things that made the old animations stutter)",
          page.evaluate("getComputedStyle(document.body).transitionDuration") in ("0s", "") and page.evaluate("getComputedStyle(document.querySelector('#stepCard')).transitionProperty") in ("all", "none")
          and page.evaluate("getComputedStyle(document.querySelector('#stepCard')).transitionDuration") == "0s")
    check(T + "zero JS errors", not errors, errors)
    ctx.close()

    # ---- a page opens in its mode: held back until the last-chosen mode is known, never longer than 0.7 s
    shown = "window.__t0 = performance.now(); new MutationObserver(() => { const r = document.documentElement; if (!r.hasAttribute('data-mode-wait') && window.__shownAs === undefined) { window.__shownAs = r.dataset.theme; window.__shownAt = Math.round(performance.now() - window.__t0); } if (r.classList.contains('theme-anim')) window.__animated = true; }).observe(document, { subtree: true, attributes: true, attributeFilter: ['data-mode-wait', 'class'] });"
    soon = int(time.time() * 1000) + 60000

    def opened(answer=None, delay_ms=0, status=200):
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
        page = ctx.new_page()
        page.add_init_script(shown)

        def reply(route):
            if delay_ms:
                time.sleep(delay_ms / 1000)
            route.fulfill(status=status, content_type="application/json", body=answer or '{"pref": null, "at": 0}')

        page.route(re.compile(r"/api/mode(\?|$)"), reply)
        page.goto(base + "/")
        page.wait_for_function("window.__hondacare")
        page.wait_for_function("window.__shownAs !== undefined")
        return ctx, page

    ctx, page = opened('{"pref": "night", "at": %d}' % soon)
    page.wait_for_timeout(700)
    got = page.evaluate("[window.__shownAs, !!window.__animated, document.documentElement.dataset.theme, getComputedStyle(document.body).opacity]")
    check(T + "a new tab whose last-chosen mode is Night vision is in Night vision the moment it appears, with no switch afterwards", got == ["night", False, "night", "1"], got)
    ctx.close()
    ctx, page = opened()
    got = page.evaluate("[window.__shownAs, window.__shownAt < 600, getComputedStyle(document.body).opacity]")
    check(T + "nothing chosen anywhere: opens Dark, shown as soon as the answer is in", got == ["carbon", True, "1"], [got, page.evaluate("window.__shownAt")])
    ctx.close()
    ctx, page = opened(status=404)
    got = page.evaluate("[window.__shownAs, window.__shownAt < 600, getComputedStyle(document.body).opacity]")
    check(T + "server route missing: the page is not held up", got == ["carbon", True, "1"], [got, page.evaluate("window.__shownAt")])
    ctx.close()
    ctx, page = opened('{"pref": "night", "at": %d}' % soon, delay_ms=1800)
    at = page.evaluate("window.__shownAt")
    check(T + "server slow to answer: the page is shown anyway after 0.7 s", page.evaluate("window.__shownAs") == "carbon" and 550 <= at <= 1300, at)
    page.evaluate(DIP_WATCH)
    page.wait_for_function("document.documentElement.dataset.theme === 'night'", timeout=8000)
    page.wait_for_function(idle)
    dip = page.evaluate("(window.__dipStop = true, window.__dip)")
    check(T + "and when the late answer arrives, the mode changes with the same animation as any other change", dip == DIP, dip)
    ctx.close()


def run_stays_up_to_date(browser, base):
    """A tab left open notices when a newer copy of the site has been published, and never throws away work in progress to get it."""
    print("\n== an open tab keeps itself up to date ==")
    T = "update: "
    meta = re.compile(r'<meta name="build" content="[^"]*">')

    def tab(page_build, server):
        """page_build: the build code baked into the page this tab loads. server: dict the test can change; 'build' is what the server says is current."""
        ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US")
        page = ctx.new_page()
        loads, errors = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def document(route):
            loads.append(1)
            res = route.fetch()
            body = res.text() if page_build is None else meta.sub('<meta name="build" content="%s">' % page_build, res.text())
            route.fulfill(response=res, body=body)

        def version(route):
            server["asked"] = server.get("asked", 0) + 1
            if server.get("build") is None:
                route.fulfill(status=404, body="not found")
            else:
                route.fulfill(status=200, content_type="application/json", body='{"build": "%s"}' % server["build"])

        page.route(re.compile(r"^%s/(\?.*)?$" % re.escape(base)), document)
        page.route(re.compile(r"/version\.json"), version)
        page.goto(base + "/")
        page.wait_for_function("window.__hondacare")
        return ctx, page, loads, errors

    # this copy is the current one: nothing happens
    server = {"build": "aaaa1111"}
    ctx, page, loads, errors = tab("aaaa1111", server)
    page.wait_for_timeout(700)
    check(T + "current copy: no reload, no bar, and the footer shows which copy this is", len(loads) == 1 and page.is_hidden("#updateBar") and page.inner_text("#buildStamp") == "v aaaa1111" and server["asked"] >= 1 and not errors, [len(loads), errors])
    # a triage is in progress when a newer copy is published: offer it, do not take the work away
    page.click("#homeStart")
    pick_vehicle(page, 2024, "cr-v")
    badge = page.inner_text("#vehicleBadgeText")
    server["build"] = "bbbb2222"
    page.wait_for_timeout(5200)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")          # what the browser does when you come back to the tab
    page.wait_for_selector("#updateBar:not([hidden])")
    check(T + "newer copy published while a car is chosen: a bar offers it, nothing is reloaded, the chosen car is still there", len(loads) == 1 and page.inner_text("#vehicleBadgeText") == badge and "2024" in badge
          and "newer version" in page.inner_text("#updateBar") and page.is_visible("#updateReload"), [len(loads), badge])
    check(T + "the bar sits clear of the footer and inside the window", page.evaluate("(() => { const b = document.querySelector('#updateBar').getBoundingClientRect(), f = document.querySelector('#safetyFooter').getBoundingClientRect(); return b.bottom <= f.top && b.left >= 0 && b.right <= innerWidth; })()"))
    shot(page, "update-bar")
    page.click("#updateReload")
    page.wait_for_function("window.__hondacare")
    page.wait_for_timeout(600)
    check(T + "pressing Reload loads the site again", len(loads) == 2, len(loads))
    ctx.close()

    # a tab still showing an older copy, with nothing to lose: it reloads itself, once
    server = {"build": "bbbb2222"}
    ctx, page, loads, errors = tab("aaaa1111", server)          # the page stays "old" however often it is loaded, like a server that is slow to update
    page.wait_for_selector("#updateBar:not([hidden])", timeout=10000)
    page.wait_for_timeout(1500)
    check(T + "older copy with nothing to lose: reloads itself exactly once, then offers the bar instead of looping", len(loads) == 2 and not errors, [len(loads), errors])
    ctx.close()

    # the server cannot say what is current (plain file hosting, or offline): the site just carries on
    server = {"build": None}
    ctx, page, loads, errors = tab("aaaa1111", server)
    page.wait_for_timeout(700)
    check(T + "no version information available: nothing happens, no errors", len(loads) == 1 and page.is_hidden("#updateBar") and not errors, [len(loads), errors])
    ctx.close()

    # the copy as actually served
    server = {"build": None}
    ctx, page, loads, errors = tab(None, server)
    page.unroute(re.compile(r"/version\.json"))
    build = page.get_attribute('meta[name="build"]', "content")
    if build == "local":
        check(T + "local copy: marked 'local', never asks for updates, no stamp shown", server.get("asked", 0) == 0 and page.is_hidden("#buildStamp") and page.is_hidden("#updateBar"))
    else:
        live = page.evaluate("fetch('version.json', { cache: 'no-store' }).then(r => r.json())")
        refs = page.evaluate("[document.querySelector('link[rel=stylesheet]').getAttribute('href'), document.querySelector('script[type=module]').getAttribute('src')]")
        check(T + "published copy: carries build code %s, the server reports the same, stylesheet and script are requested under it" % build,
              re.fullmatch(r"[0-9a-f]{8}", build) and live == {"build": build} and refs == ["styles.css?v=" + build, "js/app.js?v=" + build] and page.inner_text("#buildStamp") == "v " + build and page.is_hidden("#updateBar"), [live, refs])
    check(T + "zero JS errors", not errors, errors)
    ctx.close()


def run_build_animation(browser, base):
    """The 3D car is assembled from the ground up when it first appears, and never gets in the way."""
    print("\n== the 3D car builds itself ==")
    T = "build: "
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    page.click("#homeStart")
    dbg = lambda which="viewer": page.evaluate("w => window.__hondacare[w].debug()", which)

    page.evaluate("""() => {
        // bright pixels drawn above a given line of the view (line in CSS px from the top)
        window.__litAbove = (sel, line) => { const c = document.querySelector(sel), k = c.width / c.getBoundingClientRect().width, rows = Math.max(0, Math.floor(line * k)); if (!rows) return 0;
            const d = c.getContext('2d').getImageData(0, 0, c.width, rows).data; let lit = 0;
            for (let i = 0; i < d.length; i += 4) if (d[i + 3] > 40 && Math.max(d[i], d[i + 1], d[i + 2]) > 110) lit++; return lit; };
        // In the very frame in which the build is between two stages: where the build plane is on screen, and how much is drawn above it.
        // Nothing should be: the car exists only below the plane. Resolves null if the build ended first.
        window.__planeAt = (which, sel, lo, hi) => new Promise((done) => { const tick = () => { const v = window.__hondacare[which], d = v.debug();
            if (d.building && d.built >= lo && d.built <= hi) { const g = v.geometry().d, b = v.basis(), h = d.built * (v.shell.height + 0.1);
                const ys = [[g.xN + 0.25, -g.hw - 0.25], [g.xN + 0.25, g.hw + 0.25], [g.xR - 0.25, g.hw + 0.25], [g.xR - 0.25, -g.hw - 0.25]].map(([x, z]) => v.project([x, h, z], b)[1]);
                const line = Math.min(...ys) - 4; done({ built: Math.round(d.built * 100) / 100, line: Math.round(line), above: window.__litAbove(sel, line), preset: d.preset, zoom: d.zoom }); }
            else if (!d.building) done(null); else requestAnimationFrame(tick); }; tick(); }); }""")

    # ---- page 1: the preview car is built when a model is first chosen
    page.evaluate("""() => { window.__b = []; const tick = () => { const p = window.__hondacare.preview; if (p && p.shell) window.__b.push([Math.round(performance.now()), p.debug().building, p.debug().built]); requestAnimationFrame(tick); }; tick(); }""")
    pick_vehicle(page, 2025, "cr-v")
    page.wait_for_function("window.__hondacare.preview.debug().building")
    early = page.evaluate("window.__planeAt('preview', '#previewCanvas', 0.15, 0.45)")
    page.wait_for_function("!window.__hondacare.preview.debug().building", timeout=8000)
    page.wait_for_timeout(200)
    late = page.evaluate("l => window.__litAbove('#previewCanvas', l)", early["line"]) if early else None
    log = page.evaluate("window.__b")
    grow = [f[2] for f in log if f[1]]
    took = (max(f[0] for f in log if f[1]) - min(f[0] for f in log if f[1])) if grow else 0
    check(T + "choosing a model starts the assembly from nothing", bool(grow) and grow[0] < 0.05, grow[:3])
    check(T + "it only ever moves forward, and finishes whole (took %.1f s)" % (took / 1000), all(b >= a for a, b in zip(grow, grow[1:])) and dbg("preview")["built"] == 1 and 1500 <= took <= 3500, [took, grow[-3:]])
    check(T + "part-way up, nothing at all is drawn above the build plane; when finished, the rest of the car is there",
          early is not None and early["above"] == 0 and late > 150, [early, late])

    # ---- no rebuild for a different trim or steering side of the same car; a different model is built afresh
    options = page.eval_on_selector_all("#variantSelect option", "o => o.map(x => x.value)")
    if len(options) > 1:
        page.select_option("#variantSelect", options[1])
        page.wait_for_timeout(500)
        check(T + "changing the powertrain does not rebuild the car", not dbg("preview")["building"])
    page.click('#driveSideSeg [data-side="RHD"]')
    page.wait_for_timeout(500)
    check(T + "switching steering side does not rebuild the car", not dbg("preview")["building"])
    page.select_option("#modelSelect", "civic")
    page.wait_for_selector("#pathCards:not([hidden])")
    check(T + "choosing a different model builds that car afresh", dbg("preview")["building"])

    # ---- page 4: the main car waits until it is actually on screen, then builds; markers and the step callout wait for the whole car
    page.wait_for_timeout(2600)
    check(T + "the main 3D view has not used up its animation while it was off screen", dbg("viewer")["building"] and dbg("viewer")["built"] == 0, dbg("viewer"))
    page.click("#pathFix")
    page.click('[data-situation="stopped_working"]')
    page.click('[data-option="wipers"]')
    page.click("#open3d")
    page.mouse.move(5, 600)
    mid = page.evaluate("window.__planeAt('viewer', '#carCanvas', 0.25, 0.6)")
    page.wait_for_function("!window.__hondacare.viewer.debug().building", timeout=8000)
    page.wait_for_timeout(700)
    end = page.evaluate("l => window.__litAbove('#carCanvas', l)", mid["line"]) if mid else None
    check(T + "opening the 3D guide builds the car there", mid is not None and dbg("viewer")["built"] == 1 and dbg("viewer")["focus"] == "wipers", [mid, dbg("viewer")])
    page.wait_for_timeout(500)
    check(T + "the camera stays on the whole car while it is built, and only then moves in on the part the step is about", mid is not None and mid["preset"] == "overview" and abs(mid["zoom"] - 1) < 0.02
          and dbg("viewer")["zoom"] > 1.2, [mid, dbg("viewer")["zoom"]])
    check(T + "half-built, nothing is drawn above the plane (no roof, no part markers yet); finished, they are all there", mid is not None and mid["above"] == 0 and end > 150, [mid, end])
    check(T + "the step and its target are ready the moment the car is whole", page.inner_text("#stepCounter").startswith("Step 1/") and page.is_visible("#stepNext"))

    # ---- a mouse travelling over the car, or the wheel, must not cut the build short (this is what made it "not work" in a real tab)
    box = page.locator("#carCanvas").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    record = """() => { window.__run = { t0: null, t1: null, hud: false }; const tick = () => { const d = window.__hondacare.viewer.debug(), now = performance.now();
        if (d.building && d.built > 0 && window.__run.t0 === null) window.__run.t0 = now; if (!document.querySelector('#hud').hidden) window.__run.hud = true;
        if (!d.building && window.__run.t0 !== null && window.__run.t1 === null) window.__run.t1 = now; if (window.__run.t1 === null) requestAnimationFrame(tick); }; tick(); }"""
    page.mouse.move(5, 600)
    page.evaluate("window.__hondacare.viewer.rebuild()")
    page.evaluate(record)
    page.wait_for_function("window.__run.t0 !== null")
    page.mouse.move(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * 0.85)
    page.mouse.move(box["x"] + box["width"] * 0.12, box["y"] + box["height"] * 0.25, steps=40)       # right across the car and its parts
    page.mouse.move(cx, cy, steps=10)
    page.mouse.wheel(0, -120)
    page.wait_for_function("window.__run.t1 !== null", timeout=8000)
    run = page.evaluate("window.__run")
    ran = (run["t1"] - run["t0"]) / 1000
    check(T + "a mouse sweeping across the car and a turn of the wheel do not interrupt it (it ran %.1f s)" % ran, ran >= 1.7 and not run["hud"], run)
    page.mouse.move(5, 600)
    page.evaluate("window.__hondacare.viewer.rebuild()")
    page.wait_for_function("(() => { const d = window.__hondacare.viewer.debug(); return d.building && d.built > 0.02; })()")
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.up()
    page.wait_for_timeout(80)
    check(T + "a press on the view still finishes it at once, so it never gets in the way", not dbg("viewer")["building"] and dbg("viewer")["built"] == 1, dbg("viewer"))
    page.mouse.move(5, 600)
    page.wait_for_timeout(900)
    pt = page.evaluate("window.__hondacare.viewer.screenPointOf('wipers')")
    page.mouse.move(box["x"] + pt["x"], box["y"] + pt["y"], steps=4)
    page.wait_for_timeout(250)
    check(T + "once the car is whole, pointing at a part shows its label as before", page.is_visible("#hud") and "Click to inspect" in page.inner_text("#hud"), dbg("viewer")["hover"])

    # ---- replay button
    page.mouse.move(5, 600)
    check(T + "replay button is in the view's corner, labelled", page.is_visible("#rebuildBtn") and page.get_attribute("#rebuildBtn", "aria-label") == "Replay the build animation")
    page.click("#rebuildBtn")
    page.mouse.move(5, 600)
    page.wait_for_function("(() => { const d = window.__hondacare.viewer.debug(); return d.building && d.built > 0.05 && d.built < 0.9; })()")
    check(T + "pressing it builds the car again from the overview", dbg("viewer")["preset"] == "overview")
    page.wait_for_function("!window.__hondacare.viewer.debug().building", timeout=8000)
    page.wait_for_timeout(1000)
    check(T + "and afterwards the view moves back in on the step's part", dbg("viewer")["built"] == 1 and dbg("viewer")["focus"] == "wipers" and dbg("viewer")["zoom"] > 1.2, dbg("viewer"))
    page.mouse.move(5, 600)
    check(T + "zero JS errors", not errors, errors)
    ctx.close()

    # ---- phone: the preview car sits below the form, so the build must wait until it is actually scrolled into view
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, locale="en-US")
    page = ctx.new_page()
    perrors = []
    page.on("pageerror", lambda e: perrors.append(str(e)))
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    page.tap("#homeStart")
    pick_vehicle(page, 2025, "cr-v")
    seen = """(() => { const r = document.querySelector('#previewCanvas').getBoundingClientRect(), top = document.querySelector('.rail').getBoundingClientRect().bottom, bottom = document.querySelector('#safetyFooter').getBoundingClientRect().top;
        return Math.round(100 * Math.max(0, Math.min(r.bottom, bottom) - Math.max(r.top, top)) / r.height); })()"""
    page.wait_for_timeout(2600)
    d = page.evaluate("window.__hondacare.preview.debug()")
    off = page.evaluate(seen)
    check(T + "phone: with the car still out of sight below the form (%d%% visible), the build has not been spent" % off, off < 40 and d["building"] and d["built"] == 0, [off, d["building"], d["built"]])
    page.evaluate("""() => { window.__vis = []; const tick = () => { const d = window.__hondacare.preview.debug(); if (d.building && d.built > 0) window.__vis.push(%s); if (d.building) requestAnimationFrame(tick); else window.__visDone = true; }; tick(); }""" % seen)
    page.evaluate("document.querySelector('#previewCanvas').scrollIntoView({ block: 'center' })")
    page.wait_for_function("window.__visDone === true", timeout=10000)
    vis = page.evaluate("window.__vis")
    check(T + "phone: scrolled into view, the car is built in front of you (at least %d%% of it on screen throughout)" % (min(vis) if vis else 0), len(vis) > 30 and min(vis) >= 50 and page.evaluate("window.__hondacare.preview.debug().built") == 1, [len(vis), vis[:2]])
    page.tap("#pathFix")
    page.tap('[data-situation="stopped_working"]')
    page.tap('[data-option="wipers"]')
    page.tap("#open3d")
    page.wait_for_function("(() => { const d = window.__hondacare.viewer.debug(); return d.building && d.built > 0; })()", timeout=8000)
    check(T + "phone: the 3D guide's car builds too, with no sideways scrolling", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.is_visible("#rebuildBtn"))
    page.wait_for_function("!window.__hondacare.viewer.debug().building", timeout=8000)
    check(T + "phone: zero JS errors", not perrors, perrors)
    ctx.close()

    # ---- 'reduce motion': the car is simply there
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US", reduced_motion="reduce")
    page = ctx.new_page()
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    page.click("#homeStart")
    pick_vehicle(page, 2025, "cr-v")
    page.wait_for_timeout(300)
    whole = page.evaluate("""(() => { const c = document.querySelector('#previewCanvas'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let top = c.height;
        for (let y = 0; y < c.height; y += 2) for (let x = 0; x < c.width; x += 2) { const i = (y * c.width + x) * 4; if (d[i + 3] > 40 && Math.max(d[i], d[i + 1], d[i + 2]) > 110 && y < top) top = y; }
        return Math.round(100 * (1 - top / c.height)) / 100; })()""")
    check(T + "with 'reduce motion' on there is no assembly: the whole car is drawn at once", not page.evaluate("window.__hondacare.preview.debug().building") and whole > 0.45, whole)
    ctx.close()


def run_download(browser, base):
    """A visible way to get the whole project as a ZIP, that really downloads a usable file."""
    import zipfile
    print("\n== download the project as a ZIP ==")
    T = "download: "
    ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US", accept_downloads=True)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    check(T + "a 'Download project (ZIP)' button is in the footer of the very first screen, before anything is chosen", page.is_visible("#downloadBtn") and page.is_enabled("#downloadBtn")
          and page.inner_text("#downloadBtn") == "Download project (ZIP)" and page.evaluate("(() => { const r = document.querySelector('#downloadBtn').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight && r.right <= innerWidth; })()"))
    page.click("#downloadBtn")
    page.wait_for_function("document.querySelector('#downloadFile').textContent.includes('KB')")
    check(T + "it opens a panel with the file name, its size and a Download ZIP button", page.evaluate("document.querySelector('#downloadDialog').open") and re.fullmatch(r"hondacare-3d\.zip · \d{3,4} KB", page.inner_text("#downloadFile")) is not None
          and page.is_visible("#downloadGet") and page.is_hidden("#downloadMissing") and page.is_hidden("#downloadFrameNote"), page.inner_text("#downloadFile"))
    with page.expect_download() as got:
        page.click("#downloadGet")
    path = got.value.path()
    names, problem = [], None
    try:
        with zipfile.ZipFile(path) as z:
            problem = z.testzip()
            names = z.namelist()
    except Exception as err:      # noqa: BLE001
        problem = str(err)
    check(T + "pressing it saves a real file called hondacare-3d.zip", got.value.suggested_filename == "hondacare-3d.zip" and os.path.getsize(path) > 300000, [got.value.suggested_filename, os.path.getsize(path)])
    check(T + "the saved ZIP opens and holds the project (%d files), with no key file in it" % len(names), problem is None and "hondacare-3d/server.py" in names and "hondacare-3d/web/index.html" in names
          and "hondacare-3d/tests/test_app.py" in names and "hondacare-3d/.env" not in names and not any("node_modules" in n for n in names), problem)
    check(T + "the link to copy is the full address of the ZIP", page.input_value("#downloadLink") == base + "/download/hondacare-3d.zip")
    ctx.grant_permissions(["clipboard-read", "clipboard-write"])
    page.click("#downloadCopy")
    page.wait_for_function("document.querySelector('#downloadCopyStatus').textContent !== ''")
    check(T + "Copy link confirms", page.inner_text("#downloadCopyStatus") == "COPIED ✓", page.inner_text("#downloadCopyStatus"))
    page.keyboard.press("Escape")
    page.click("#menuBtn")
    check(T + "the same option is in the Menu, open even before a car is chosen", page.is_enabled('#menuNav [data-menu="download"]') and page.inner_text('#menuNav [data-menu="download"] span:last-child') == "Download project (ZIP)")
    page.click('#menuNav [data-menu="download"]')
    check(T + "choosing it from the Menu opens the same panel", page.evaluate("document.querySelector('#downloadDialog').open") and not page.evaluate("document.querySelector('#menuDialog').open"))
    page.keyboard.press("Escape")
    set_lang(page, "hi")
    hi = pack("hi", "ui")
    check(T + "translated", page.text_content("#downloadBtn") == hi["dl.btn"] and page.text_content("#downloadGet") == hi["dl.get"] and page.text_content("#downloadTitle") == hi["dl.title"])
    page.set_viewport_size({"width": 375, "height": 740})
    check(T + "phone: the footer button is there, and nothing scrolls sideways", page.is_visible("#downloadBtn") and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
          and page.evaluate("(() => { const r = document.querySelector('#downloadBtn').getBoundingClientRect(); return r.bottom <= innerHeight && r.right <= innerWidth; })()"))
    check(T + "zero JS errors", not errors, errors)
    ctx.close()

    # inside a preview-style frame that blocks downloads: the panel says so and offers the link
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US", accept_downloads=True)
    host = ctx.new_page()
    saved = []
    host.on("download", lambda d: saved.append(d))
    host.set_content('<body style="margin:0"><iframe id="f" sandbox="allow-scripts allow-same-origin allow-forms allow-popups" src="%s/" style="width:1400px;height:860px;border:0;display:block"></iframe>' % base)
    host.frame_locator("#f").locator("#downloadBtn").wait_for()
    fr = [f for f in host.frames if f != host.main_frame][0]
    fr.wait_for_function("window.__hondacare")
    fr.locator("#downloadBtn").click()
    fr.locator("#downloadGet").click()
    host.wait_for_timeout(1200)
    check(T + "in a preview frame that blocks downloads: the panel explains, and gives the full link to copy", fr.locator("#downloadFrameNote").is_visible() and "preview frame" in fr.locator("#downloadFrameNote").inner_text()
          and fr.locator("#downloadLink").input_value() == base + "/download/hondacare-3d.zip" and not saved, [len(saved)])
    ctx.close()

    # a copy of the site whose ZIP has not been built (a fresh clone from GitHub, for instance)
    ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US")
    page = ctx.new_page()
    page.route(re.compile(r"/download/hondacare-3d\.zip"), lambda route: route.fulfill(status=404, body="not found"))
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    page.click("#downloadBtn")
    page.wait_for_selector("#downloadMissing:not([hidden])")
    check(T + "no ZIP built in this copy: says so and shows the command that makes it, instead of a dead button", page.is_hidden("#downloadGet") and "python3 scripts/package_zip.py" in page.inner_text("#downloadMissing"))
    ctx.close()


def run_reduced_motion(browser, base):
    """With 'reduce motion' on, the mode changes at once with no animation."""
    print("\n== reduced motion ==")
    ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US", reduced_motion="reduce")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    page.click("#menuBtn")
    page.click('[data-theme-set="paper"]')
    instant = page.get_attribute("html", "data-theme") == "paper" and not page.evaluate("document.documentElement.classList.contains('theme-anim') || document.documentElement.classList.contains('theme-fade')")
    page.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")   # let the browser paint once
    check("reduced motion: mode changes instantly, no animation", instant and page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(244, 244, 245)"
          and page.evaluate("document.getAnimations().filter(a => a.effect && String(a.effect.pseudoElement || '').startsWith('::view-transition')).length") == 0 and not errors, errors)
    ctx.close()


# ---------------------------------------------------------------- location + nearest Honda service
HERE = {"latitude": 12.9716, "longitude": 77.5946, "accuracy": 18}
# Made-up places in the real response shape of the OpenStreetMap search, so the checks never depend on live map data.
PLACES = [
    {"place_id": 2, "lat": "12.99005", "lon": "77.60003", "category": "shop", "type": "car_repair", "name": "Test Honda North",
     "display_name": "Test Honda North, 12, Sample Road, Northtown, Testville, 560001, Testland", "extratags": None},
    {"place_id": 1, "lat": "12.9900", "lon": "77.6000", "category": "shop", "type": "car", "name": "Test Honda North",
     "display_name": "Test Honda North, 12, Sample Road, Northtown, Testville, 560001, Testland",
     "extratags": {"phone": "+91 80 5550 0101; +91 80 5550 0102", "opening_hours": "Mo-Sa 09:00-18:00", "brand": "Honda"}},
    {"place_id": 3, "lat": "12.9500", "lon": "77.5800", "category": "shop", "type": "car_repair", "name": "Test Honda Service South",
     "display_name": "Test Honda Service South, South Street, Testville", "extratags": {}},
    {"place_id": 4, "lat": "12.9720", "lon": "77.5950", "category": "leisure", "type": "stadium", "name": "Honda Arena", "display_name": "Honda Arena, Testville", "extratags": {}},
    {"place_id": 5, "lat": "12.9721", "lon": "77.5951", "category": "shop", "type": "motorcycle", "name": "Honda Bikes", "display_name": "Honda Bikes, Testville", "extratags": {"phone": "+91 80 5550 0999"}},
    {"place_id": 6, "lat": "13.3000", "lon": "77.9000", "category": "shop", "type": "car", "name": "<img src=x onerror=alert(1)> Honda Far",
     "display_name": "<img src=x onerror=alert(1)> Honda Far, Far Road, Farville", "extratags": {"phone": "javascript:alert(1)"}},
]


def to_stop_verdict(page, option="windows"):
    page.click("#homeStart")
    pick_vehicle(page, 2025, "prologue")
    page.click("#pathFix")
    page.click('[data-situation="stopped_working"]')
    page.click('[data-option="%s"]' % option)


def run_location(browser, base):
    import json
    import math
    from urllib.parse import parse_qs, urlparse
    print("\n== location + nearest Honda service ==")
    T = "location: "

    def km(lat, lon):
        a, b = math.radians(lat - HERE["latitude"]), math.radians(lon - HERE["longitude"])
        x = math.sin(a / 2) ** 2 + math.cos(math.radians(HERE["latitude"])) * math.cos(math.radians(lat)) * math.sin(b / 2) ** 2
        return 12742 * math.asin(math.sqrt(x))

    def dist(lat, lon):
        d = km(lat, lon)
        f = lambda v: ("%.1f" % v) if v < 100 else str(round(v))
        return "%s km · %s mi" % (f(d), f(d * 0.621371))

    # ---- 1. permission granted, search answers
    ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US", geolocation=HERE, permissions=["geolocation"])
    calls, errors, mode = [], [], {"rows": PLACES}
    ctx.route("https://nominatim.openstreetmap.org/**", lambda route: (calls.append(route.request.url),
              route.fulfill(status=200, content_type="application/json", headers={"access-control-allow-origin": "*"}, body=json.dumps(mode["rows"]))))
    page = ctx.new_page()
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror: %s" % e))
    page.on("dialog", lambda d: (errors.append("dialog opened: %s" % d.message), d.dismiss()))
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    tc = lambda sel: page.text_content(sel).strip()
    to_stop_verdict(page, "park")
    check(T + "no panel when the answer is SAFE", page.get_attribute("#verdictBox", "data-tier") == "DIY_NOW" and page.is_hidden("#nearby3"))
    page.click('[data-option="windows"]')
    check(T + "panel appears when a mechanic is required", page.get_attribute("#verdictBox", "data-tier") == "MECHANIC_ONLY" and page.is_visible("#nearby3") and tc("#nbTitle") == "Get help near you")
    check(T + "nothing is requested before the button is pressed", calls == [] and page.evaluate("window.__hondacare.nearby.pos") is None and tc("#nbLocate") == "Use my current location")
    check(T + "privacy note and emergency line shown up front", "Nothing is shared until you press the button" in tc("#nbPrivacy") and "about 1 km" in tc("#nbPrivacy") and "emergency number first" in tc("#nearby3 .nb-emergency"))
    links = page.eval_on_selector_all("#nearby3 .nb-links a", "a => a.map(x => [x.href, x.target, x.rel])")
    check(T + "map-search links work without any location", len(links) == 2 and links[0][0].endswith("/maps/search/Honda+service+center+near+me") and links[1][0].endswith("/maps/search/tow+truck+near+me") and all(l[1] == "_blank" and "noopener" in l[2] for l in links), links)
    shot(page, "loc-01-idle")
    page.click("#nbLocate")
    page.wait_for_selector("#nbList .nb-item")
    check(T + "exact position shown for the tow driver", page.input_value("#nbCoords") == "12.97160, 77.59460" and "18 m" in tc("#nbAcc") and page.locator("#nbLow").count() == 0, tc("#nbAcc"))
    q = parse_qs(urlparse(calls[0]).query)
    box = [float(v) for v in q["viewbox"][0].split(",")]
    check(T + "one search request, sent only after the press", len(calls) == 1 and q["q"] == ["Honda"] and q["layer"] == ["poi"] and q["format"] == ["jsonv2"], calls)
    check(T + "the search gets a position rounded to about 1 km, never the exact one", "12.9716" not in calls[0] and "77.5946" not in calls[0]
          and abs((box[1] + box[3]) / 2 - 12.97) < 1e-6 and abs((box[0] + box[2]) / 2 - 77.59) < 1e-6 and 0.06 < (box[1] - box[3]) / 2 < 0.08, box)
    names = page.eval_on_selector_all("#nbList .nb-name", "n => n.map(x => x.textContent)")
    check(T + "nearest first; stadium and motorcycle shop left out; duplicate merged", names == ["Test Honda North", "Test Honda Service South", "<img src=x onerror=alert(1)> Honda Far"], names)
    dists = page.eval_on_selector_all("#nbList .nb-dist", "n => n.map(x => x.textContent)")
    check(T + "distances in km and miles", dists == [dist(12.99005, 77.60003), dist(12.95, 77.58), dist(13.3, 77.9)], dists)
    first = page.locator("#nbList .nb-item").nth(0)
    check(T + "phone number becomes a tap-to-call link", first.locator(".nb-call").get_attribute("href") == "tel:+918055500101" and first.locator(".nb-call").text_content() == "Call +91 80 5550 0101")
    check(T + "merged entry keeps both kinds, address and hours", first.locator(".nb-kind").text_content() == "DEALER · REPAIR SHOP" and "12, Sample Road, Northtown, Testville" in first.text_content() and "Mo-Sa 09:00-18:00" in first.text_content())
    check(T + "directions link points at the place", "destination=12.99005,77.60003" in first.locator(".nb-directions").get_attribute("href"))
    second = page.locator("#nbList .nb-item").nth(1)
    check(T + "no phone on the map: says so and offers a look-up link, never invents one", second.locator(".nb-call").count() == 0 and "No phone number listed" in second.text_content()
          and "query=Test+Honda+Service+South+South+Street,+Testville" in second.locator(".nb-findphone").get_attribute("href"))
    third = page.locator("#nbList .nb-item").nth(2)
    check(T + "hostile map text stays text; a non-number is never a call link", page.locator("#nbList img").count() == 0 and third.locator(".nb-call").count() == 0
          and page.eval_on_selector_all("#nearby3 a", "a => a.every(x => /^(https:\\/\\/www\\.google\\.com\\/maps|tel:\\+?\\d+$)/.test(x.getAttribute('href')))"))
    check(T + "opened in its own tab: plain new-tab links, no frame notice", page.locator("#nbFrame").count() == 0
          and page.eval_on_selector_all("#nearby3 a[href^='https://www.google.com/maps']", "a => a.length >= 5 && a.every(x => x.target === '_blank' && x.rel.includes('noopener'))"))
    check(T + "source, attribution and not-official note", "© OpenStreetMap contributors" in tc("#nbSource") and "not an official Honda list" in tc("#nbSource"))
    links = page.eval_on_selector_all("#nearby3 .nb-links a", "a => a.map(x => x.href)")
    check(T + "map-search links now centre on the position", all("@12.9716,77.5946" in l for l in links), links)
    gmaps = page.eval_on_selector_all("#nearby3 a[href^='https://www.google.com/maps']", "a => a.map(x => x.getAttribute('href'))")
    check(T + "Google Maps links use + for spaces: no %20 or %2C anywhere", len(gmaps) >= 5 and not any("%20" in l or "%2C" in l.upper() for l in gmaps)
          and "/maps/search/Honda+service+center/@" in links[0] and "/maps/search/tow+truck/@" in links[1], gmaps)
    check(T + "screen-reader status announces the result", "Found 3 Honda service places" in page.text_content("#nearbyLive"))
    page.wait_for_timeout(300)
    shot(page, "loc-02-results")
    page.click("#nbCopy")
    page.wait_for_function("document.querySelector('#nbCopyStatus').textContent.length > 0")
    check(T + "copy position feedback", "COPIED" in tc("#nbCopyStatus"), tc("#nbCopyStatus"))
    page.click('[data-option="socket"]')
    check(T + "results stay when the verdict changes; no second request", page.get_attribute("#verdictBox", "data-tier") == "TEMP_GET_HOME" and page.locator("#nbList .nb-item").count() == 3 and len(calls) == 1)
    page.click('[data-option="park"]')
    check(T + "panel hides again on a SAFE answer", page.is_hidden("#nearby3"))
    page.click('[data-option="windows"]')
    page.click("#open3d")
    check(T + "same panel on the 3D steps page", page.is_visible("#nearby4") and page.locator("#nearby4 .nb-item").count() == 3 and page.locator("#nearby3 .nb-item").count() == 0)
    page.click("#solvedNo")
    report = page.input_value("#reportText")
    check(T + "panel on the result page", page.is_visible("#nearby5") and page.locator("#nearby5 .nb-item").count() == 3)
    check(T + "handoff report carries the position", "LOCATION" in report and "12.97160, 77.59460 (±18 m)" in report and "https://www.google.com/maps?q=12.97160,77.59460" in report, report[:700])
    page.locator("#nearby5").scroll_into_view_if_needed()
    page.wait_for_timeout(200)
    shot(page, "loc-03-result-page")
    de = pack("de", "ui")
    set_lang(page, "de")
    check(T + "panel follows the language, results kept", tc("#nbTitle") == de["nb.title"] and page.locator("#nearby5 .nb-item").count() == 3 and de["rep.location"] in page.input_value("#reportText") and len(calls) == 1)
    set_lang(page, "en")
    page.click("#nbLocate")
    page.wait_for_function("window.__hondacare.nearby.loc === 'ok' && window.__hondacare.nearby.search === 'done'")
    check(T + "updating the location from the same spot reuses the results", len(calls) == 1 and page.locator("#nearby5 .nb-item").count() == 3)
    page.set_viewport_size({"width": 375, "height": 740})
    page.wait_for_timeout(300)
    check(T + "no horizontal overflow at 375px with results", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.evaluate("document.documentElement.scrollWidth"))
    page.locator("#nearby5").scroll_into_view_if_needed()
    shot(page, "loc-04-mobile")
    check(T + "zero JS console errors", not errors, errors)
    ctx.close()

    # ---- 2. permission refused
    ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US")
    calls2 = []
    ctx.route("https://nominatim.openstreetmap.org/**", lambda route: (calls2.append(route.request.url), route.abort()))
    ctx.add_init_script("Object.defineProperty(navigator, 'geolocation', { configurable: true, value: { getCurrentPosition: (ok, err) => setTimeout(() => err({ code: 1, message: 'denied' }), 20) } });")
    page = ctx.new_page()
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    to_stop_verdict(page)
    page.click("#nbLocate")
    page.wait_for_selector("#nbError")
    check(T + "refused permission: clear message, no search, links still offered", "Location permission was refused" in page.text_content("#nbError") and calls2 == []
          and page.locator("#nearby3 .nb-links a").count() == 2 and page.is_enabled("#nbLocate") and page.locator("#nbCoords").count() == 0)
    check(T + "focus stays on the button after the panel redraws", page.evaluate("document.activeElement.id") == "nbLocate")
    shot(page, "loc-05-denied")
    ctx.close()

    # ---- 3. search unreachable, then nothing listed
    ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US", geolocation=HERE, permissions=["geolocation"])
    calls3, fail = [], {"on": True}
    ctx.route("https://nominatim.openstreetmap.org/**", lambda route: (calls3.append(route.request.url),
              route.abort() if fail["on"] else route.fulfill(status=200, content_type="application/json", headers={"access-control-allow-origin": "*"}, body="[]")))
    page = ctx.new_page()
    crashes = []
    page.on("pageerror", lambda e: crashes.append(str(e)))
    page.goto(base + "/")
    page.wait_for_function("window.__hondacare")
    to_stop_verdict(page)
    page.click("#nbLocate")
    page.wait_for_selector("#nbFailed")
    check(T + "search unreachable: position still shown, retry offered", page.input_value("#nbCoords") == "12.97160, 77.59460" and "Could not reach the map search" in page.text_content("#nbFailed") and len(calls3) == 1 and page.locator("#nbList").count() == 0)
    fail["on"] = False
    page.click("#nbRetry")
    page.wait_for_selector("#nbEmpty", timeout=15000)
    sizes = [round((float(parse_qs(urlparse(u).query)["viewbox"][0].split(",")[1]) - float(parse_qs(urlparse(u).query)["viewbox"][0].split(",")[3])) / 2 * 111.2) for u in calls3[1:]]
    check(T + "nothing listed: search widens 8, 30, 120 km and then says so", sizes == [8, 30, 120] and "within about 120 km" in page.text_content("#nbEmpty") and page.locator("#nearby3 .nb-links a").count() == 2, sizes)
    check(T + "no script crashes in the failure paths", not crashes, crashes)
    ctx.close()

    # ---- 4. inside a preview frame that blocks new tabs: Google Maps cannot open, so the link is offered as text to copy
    ctx = browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-US")
    host = ctx.new_page()
    opened, crashes = [], []
    ctx.on("page", lambda p: opened.append(p) if p is not host else None)
    host.on("pageerror", lambda e: crashes.append(str(e)))
    host.set_content('<body style="margin:0"><iframe id="f" sandbox="allow-scripts allow-same-origin allow-forms" src="%s/" style="width:1360px;height:900px;border:0"></iframe>' % base)
    fr = host.frame_locator("#f")
    fr.locator("#homeStart").click()
    fr.locator("#yearSelect").select_option("2025")
    fr.locator("#modelSelect").select_option("prologue")
    fr.locator("#pathFix").click()
    fr.locator('[data-situation="stopped_working"]').click()
    fr.locator('[data-option="windows"]').click()
    hrefs = fr.locator("#nearby3 .nb-links a").evaluate_all("a => a.map(x => x.href)")
    check(T + "in a preview frame: says Google Maps cannot open there and shows the link as text", fr.locator("#nbFrame").is_visible() and "inside a preview frame" in fr.locator("#nbFrame").text_content()
          and fr.locator("#nbFrameLink").input_value() == hrefs[0] and hrefs[0].startswith("https://www.google.com/maps/search/"), hrefs)
    fr.locator("#nearby3 .nb-links a").nth(1).click()
    host.wait_for_timeout(700)
    check(T + "in a preview frame: the pressed link (blocked by the frame) is the one ready to copy", opened == [] and fr.locator("#nbFrameLink").input_value() == hrefs[1] and "tow+truck" in hrefs[1], [len(opened), fr.locator("#nbFrameLink").input_value()])
    fr.locator("#nbFrameCopy").click()
    host.wait_for_timeout(500)
    status = fr.locator("#nbFrameStatus").text_content()
    check(T + "in a preview frame: copy link gives feedback and the link stays selectable", ("COPIED" in status or "copy it manually" in status) and fr.locator("#nbFrameLink").get_attribute("readonly") is not None, status)
    host.screenshot(path=os.path.join(SHOTS, "loc-06-framed.png")) if SHOTS else None
    check(T + "in a preview frame: no script crashes", not crashes, crashes)
    ctx.close()


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else None
    httpd = tmp = None
    if not base:
        import server
        tmp = tempfile.TemporaryDirectory()
        httpd = server.make_server("127.0.0.1", 0, os.path.join(tmp.name, "e2e.db"))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % httpd.server_address[1]
    print("E2E against", base)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            plain_context = browser.new_context

            def isolated_context(**kw):
                ctx = plain_context(**kw)
                ctx.route(re.compile(r"/api/mode(\?|$)"), lambda route: route.fulfill(status=200, content_type="application/json", body='{"pref": null, "at": 0, "ok": true}'))
                return ctx

            browser.new_context = isolated_context
            part = os.environ.get("E2E_PART", "all")
            if part in ("all", "themes"):
                for theme in ("carbon", "paper"):
                    run_theme(browser, base, theme)
            if part in ("all", "modes"):
                run_night_vision(browser, base)
                run_reduced_motion(browser, base)
                run_download(browser, base)
                run_build_animation(browser, base)
                run_stays_up_to_date(browser, base)
                run_animation_consistency(browser, base)
                run_same_button_everywhere(browser, base)
                run_bar_widths(browser, base)
                run_mode_follows(pw, base)
            if part in ("all", "location"):
                run_location(browser, base)
            if part in ("all", "langs"):
                run_browser_language(browser, base)
                for lang in (os.environ.get("E2E_LANGS") or "hi,de,fr,ja").split(","):
                    run_language(browser, base, lang)
            browser.close()
    finally:
        if httpd:
            httpd.shutdown(); httpd.server_close(); tmp.cleanup()
    failed = [r for r in results if not r[1]]
    print("\n%d checks, %d failed" % (len(results), len(failed)))
    for name, _, detail in failed:
        print("FAILED:", name, detail)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
