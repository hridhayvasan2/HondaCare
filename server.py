#!/usr/bin/env python3
"""HondaCare 3D - zero-build local server.

Run:   python3 server.py            (then open http://127.0.0.1:8000)
Test:  python3 -m unittest discover -s tests -v

Standard library only: http.server + sqlite3. The SQLite database at
db/hondacare.db is created and seeded automatically from data/vehicles.json
the first time the server starts (and re-seeded whenever that file changes).
"""
import argparse
import contextlib
import hashlib
import json
import os
import sqlite3
import sys
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
DATA_DIR = ROOT / "data"
DEFAULT_DB = ROOT / "db" / "hondacare.db"

YEAR_MIN, YEAR_MAX = 1996, 2026
POWERTRAINS = ("GAS", "HYBRID", "PHEV", "EV")
ELECTRIFIED = ("HYBRID", "PHEV", "EV")
TIERS = ("DIY_NOW", "TEMP_GET_HOME", "MECHANIC_ONLY")
DIY_FUSE_CATEGORIES = ("ACCESSORY", "VISIBILITY")
# Fuse categories hidden per powertrain (ICE-only parts never appear on a full EV, etc.)
HIDDEN_FUSE_CATEGORIES = {
    "GAS": ("HV", "CHARGING"),
    "HYBRID": ("CHARGING",),
    "PHEV": (),
    "EV": ("ENGINE",),
}

SCHEMA = """
CREATE TABLE models (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  default_body_class TEXT NOT NULL, sort_order INTEGER NOT NULL DEFAULT 0);
CREATE TABLE generations (
  id INTEGER PRIMARY KEY, model_id INTEGER NOT NULL REFERENCES models(id),
  gen_code TEXT NOT NULL, name TEXT NOT NULL,
  year_start INTEGER NOT NULL, year_end INTEGER NOT NULL,
  body_class TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
  CHECK (year_start <= year_end));
CREATE TABLE variants (
  id INTEGER PRIMARY KEY, generation_id INTEGER NOT NULL REFERENCES generations(id),
  name TEXT NOT NULL,
  powertrain TEXT NOT NULL CHECK (powertrain IN ('GAS','HYBRID','PHEV','EV')),
  body_style TEXT NOT NULL, has_push_start INTEGER NOT NULL DEFAULT 0,
  is_hybrid_or_ev INTEGER NOT NULL DEFAULT 0,
  year_start INTEGER, year_end INTEGER);
CREATE TABLE fuse_boxes (
  id INTEGER PRIMARY KEY, generation_id INTEGER NOT NULL REFERENCES generations(id),
  box_type TEXT NOT NULL CHECK (box_type IN ('ENGINE_BAY','CABIN_MICU')),
  title TEXT NOT NULL, location_lhd TEXT NOT NULL, location_rhd TEXT NOT NULL,
  access_steps TEXT NOT NULL,
  UNIQUE (generation_id, box_type));
CREATE TABLE fuse_slots (
  id INTEGER PRIMARY KEY, fuse_box_id INTEGER NOT NULL REFERENCES fuse_boxes(id),
  code TEXT NOT NULL, circuit_name TEXT NOT NULL, amperage REAL NOT NULL,
  category TEXT NOT NULL, grid_row INTEGER NOT NULL, grid_col INTEGER NOT NULL,
  diy_safe INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '',
  zone TEXT NOT NULL DEFAULT 'CABIN',
  UNIQUE (fuse_box_id, code), UNIQUE (fuse_box_id, grid_row, grid_col));
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX idx_gen_model_years ON generations(model_id, year_start, year_end);
CREATE INDEX idx_slots_box ON fuse_slots(fuse_box_id);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# --------------------------------------------------------------------------- seed

def load_json(name):
    with open(DATA_DIR / name, encoding="utf-8") as fh:
        return json.load(fh)


def seed_hash():
    return hashlib.sha1((DATA_DIR / "vehicles.json").read_bytes()).hexdigest()


def build_slots(gen, box_type, vehicles):
    """Expand the era template into concrete, gridded fuse slots for one box."""
    tpl = vehicles["fuseTemplates"]
    grid = vehicles["grid"][box_type]
    notes_by_cat = vehicles["slotNotes"]
    powertrains = {v[1] for v in gen["variants"]}
    bodies = {gen["body"]} | {v[2] for v in gen["variants"]}
    has_ice = bool(powertrains & {"GAS", "HYBRID", "PHEV"})

    picked = []
    for entry in tpl[box_type]:
        name, amp, category, zone, eras = entry[:5]
        only = entry[5] if len(entry) > 5 else None
        if gen["era"] not in eras:
            continue
        if only and not (bodies & set(only)):
            continue
        if category == "ENGINE" and not has_ice:
            continue
        extra = ""
        if only and not bodies <= set(only):
            extra = " Fitted on: " + ", ".join(b.title() for b in only if b in bodies) + "."
        picked.append((name, amp, category, zone, extra))
    if powertrains & set(ELECTRIFIED):
        picked += [(n, a, c, z, "") for n, a, c, z in tpl["HV"][box_type]]
    if powertrains & {"PHEV", "EV"}:
        picked += [(n, a, c, z, "") for n, a, c, z in tpl["PLUG"][box_type]]
    if "EV" in powertrains:
        picked += [(n, a, c, z, "") for n, a, c, z in tpl["EV"][box_type]]

    slots = []
    for i, (name, amp, category, zone, extra) in enumerate(picked):
        note = notes_by_cat.get(category, notes_by_cat["DEFAULT"]) + extra
        slots.append({
            "code": "%s%02d" % (grid["prefix"], i + 1),
            "circuit_name": name, "amperage": float(amp), "category": category,
            "grid_row": i // grid["cols"], "grid_col": i % grid["cols"],
            "diy_safe": 1 if category in DIY_FUSE_CATEGORIES else 0,
            "notes": note, "zone": zone,
        })
    return slots


def seed_database(conn, vehicles):
    conn.executescript(SCHEMA)
    model_ids = {}
    for order, m in enumerate(vehicles["models"], start=1):
        cur = conn.execute(
            "INSERT INTO models (slug, name, default_body_class, sort_order) VALUES (?,?,?,?)",
            (m["slug"], m["name"], m["default_body_class"], order))
        model_ids[m["slug"]] = cur.lastrowid
    box_text = vehicles["boxText"]
    for gen in vehicles["generations"]:
        cur = conn.execute(
            "INSERT INTO generations (model_id, gen_code, name, year_start, year_end, body_class, notes)"
            " VALUES (?,?,?,?,?,?,?)",
            (model_ids[gen["model"]], gen["code"], gen["name"], gen["ys"], gen["ye"], gen["body"], gen["notes"]))
        gen_id = cur.lastrowid
        for v in gen["variants"]:
            name, powertrain, body_style, push = v[:4]
            ys = v[4] if len(v) > 4 else None
            ye = v[5] if len(v) > 5 else None
            conn.execute(
                "INSERT INTO variants (generation_id, name, powertrain, body_style, has_push_start,"
                " is_hybrid_or_ev, year_start, year_end) VALUES (?,?,?,?,?,?,?,?)",
                (gen_id, name, powertrain, body_style, int(push), int(powertrain in ELECTRIFIED), ys, ye))
        ev_only = all(v[1] == "EV" for v in gen["variants"])
        for box_type in ("ENGINE_BAY", "CABIN_MICU"):
            text = box_text[box_type]
            title = text["title"]
            if box_type == "ENGINE_BAY" and ev_only:
                title = text["title_ev"]
            if box_type == "CABIN_MICU" and gen["era"] == "A":
                title = text["title_a"]
            cur = conn.execute(
                "INSERT INTO fuse_boxes (generation_id, box_type, title, location_lhd, location_rhd, access_steps)"
                " VALUES (?,?,?,?,?,?)",
                (gen_id, box_type, title, text["location_lhd"], text["location_rhd"], "\n".join(text["access_steps"])))
            box_id = cur.lastrowid
            conn.executemany(
                "INSERT INTO fuse_slots (fuse_box_id, code, circuit_name, amperage, category, grid_row, grid_col,"
                " diy_safe, notes, zone) VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(box_id, s["code"], s["circuit_name"], s["amperage"], s["category"], s["grid_row"], s["grid_col"],
                  s["diy_safe"], s["notes"], s["zone"]) for s in build_slots(gen, box_type, vehicles)])
    conn.execute("INSERT INTO meta (key, value) VALUES ('seed_hash', ?)", (seed_hash(),))
    conn.commit()


def ensure_database(db_path):
    """Create and seed the SQLite file if it is missing or out of date."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    current = None
    if db_path.exists():
        try:
            with contextlib.closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute("SELECT value FROM meta WHERE key='seed_hash'").fetchone()
                current = row[0] if row else None
        except sqlite3.Error:
            current = None
    if current == seed_hash():
        return False
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    try:
        seed_database(conn, load_json("vehicles.json"))
    finally:
        conn.close()
    return True


# --------------------------------------------------------------------------- domain

def fmt_amp(value):
    value = float(value)
    return int(value) if value.is_integer() else value


def parse_year(raw, required=True):
    if raw is None or raw == "":
        if required:
            raise ApiError(400, "year is required (%d-%d)" % (YEAR_MIN, YEAR_MAX))
        return None
    try:
        year = int(raw)
    except (TypeError, ValueError):
        raise ApiError(400, "year must be a whole number")
    if not YEAR_MIN <= year <= YEAR_MAX:
        raise ApiError(400, "year must be between %d and %d" % (YEAR_MIN, YEAR_MAX))
    return year


def scope_item(item, powertrain=None, push_start=None):
    """Apply powertrain / ignition scoping to one content item. Returns None when hidden."""
    if powertrain and "scope" in item and powertrain not in item["scope"]:
        return None
    if push_start is not None and "pushStart" in item and bool(item["pushStart"]) != bool(push_start):
        return None
    out = {k: v for k, v in item.items() if k != "overrides"}
    overrides = item.get("overrides") or {}
    if powertrain in ELECTRIFIED and "HV" in overrides:
        out.update(overrides["HV"])
    if powertrain == "EV" and "EV" in overrides:
        out.update(overrides["EV"])
    if push_start is not None and not push_start and "NO_PUSH" in overrides:
        out.update(overrides["NO_PUSH"])
    return out


def scope_list(items, powertrain=None, push_start=None):
    scoped = (scope_item(i, powertrain, push_start) for i in items)
    return [i for i in scoped if i is not None]


class App:
    """Database + content access shared by the HTTP handler and the tests."""

    def __init__(self, db_path=DEFAULT_DB):
        self.modes = {}  # display-mode handoff between views of the site (see Handler.handle_mode)
        self.db_path = str(db_path)
        ensure_database(self.db_path)
        self.content = load_json("content.json")

    @contextlib.contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # ---- /api/models
    def models(self, params):
        year = parse_year(params.get("year"), required=False)
        with self.connect() as conn:
            if year is None:
                rows = conn.execute(
                    "SELECT m.slug, m.name, m.default_body_class, MIN(g.year_start) AS ys, MAX(g.year_end) AS ye"
                    " FROM models m JOIN generations g ON g.model_id = m.id GROUP BY m.id ORDER BY m.sort_order").fetchall()
                return {"year": None, "yearMin": YEAR_MIN, "yearMax": YEAR_MAX, "models": [
                    {"slug": r["slug"], "name": r["name"], "defaultBodyClass": r["default_body_class"],
                     "yearStart": r["ys"], "yearEnd": r["ye"]} for r in rows]}
            rows = conn.execute(
                "SELECT m.slug, m.name, m.default_body_class, g.gen_code, g.name AS gen_name, g.year_start, g.year_end,"
                " g.body_class FROM models m JOIN generations g ON g.model_id = m.id"
                " WHERE g.year_start <= ? AND g.year_end >= ? ORDER BY m.sort_order", (year, year)).fetchall()
        return {"year": year, "yearMin": YEAR_MIN, "yearMax": YEAR_MAX, "models": [
            {"slug": r["slug"], "name": r["name"], "defaultBodyClass": r["default_body_class"],
             "generation": {"genCode": r["gen_code"], "name": r["gen_name"], "yearStart": r["year_start"],
                            "yearEnd": r["year_end"], "bodyClass": r["body_class"]}} for r in rows]}

    # ---- shared vehicle resolution
    def resolve(self, conn, params):
        slug = (params.get("model") or "").strip().lower()
        if not slug:
            raise ApiError(400, "model is required")
        year = parse_year(params.get("year"))
        drive_side = (params.get("driveSide") or "LHD").strip().upper()
        if drive_side not in ("LHD", "RHD"):
            raise ApiError(400, "driveSide must be LHD or RHD")
        model = conn.execute("SELECT * FROM models WHERE slug = ?", (slug,)).fetchone()
        if model is None:
            raise ApiError(404, "Unknown model '%s'" % slug)
        gen = conn.execute(
            "SELECT * FROM generations WHERE model_id = ? AND year_start <= ? AND year_end >= ? ORDER BY year_start",
            (model["id"], year, year)).fetchone()
        if gen is None:
            raise ApiError(404, "No %s was built for model year %d" % (model["name"], year))
        variants = conn.execute(
            "SELECT * FROM variants WHERE generation_id = ? AND (year_start IS NULL OR year_start <= ?)"
            " AND (year_end IS NULL OR year_end >= ?) ORDER BY id", (gen["id"], year, year)).fetchall()
        variant = variants[0]
        raw_variant = params.get("variantId")
        if raw_variant not in (None, ""):
            try:
                wanted = int(raw_variant)
            except ValueError:
                raise ApiError(400, "variantId must be a number")
            match = [v for v in variants if v["id"] == wanted]
            if not match:
                raise ApiError(400, "variantId %d is not offered for this %d %s" % (wanted, year, model["name"]))
            variant = match[0]
        return year, drive_side, model, gen, variants, variant

    def fuse_boxes(self, conn, gen_id, powertrain, drive_side):
        hidden = HIDDEN_FUSE_CATEGORIES[powertrain]
        boxes = []
        for box in conn.execute("SELECT * FROM fuse_boxes WHERE generation_id = ? ORDER BY box_type DESC", (gen_id,)):
            all_slots = conn.execute(
                "SELECT * FROM fuse_slots WHERE fuse_box_id = ? ORDER BY grid_row, grid_col", (box["id"],)).fetchall()
            slots = [{
                "id": s["id"], "code": s["code"], "circuitName": s["circuit_name"], "amperage": fmt_amp(s["amperage"]),
                "category": s["category"], "gridRow": s["grid_row"], "gridCol": s["grid_col"],
                "diySafe": bool(s["diy_safe"]), "tier": "TEMP_GET_HOME" if s["diy_safe"] else "MECHANIC_ONLY",
                "zone": s["zone"], "notes": s["notes"],
            } for s in all_slots if s["category"] not in hidden]
            boxes.append({
                "id": box["id"], "boxType": box["box_type"], "title": box["title"],
                "location": box["location_lhd"] if drive_side == "LHD" else box["location_rhd"],
                "locationLhd": box["location_lhd"], "locationRhd": box["location_rhd"],
                "accessSteps": box["access_steps"].split("\n"),
                "rows": max((s["grid_row"] for s in all_slots), default=0) + 1,
                "cols": max((s["grid_col"] for s in all_slots), default=0) + 1,
                "slots": slots,
            })
        return boxes

    def shell(self, slug, body_style):
        shells = self.content["shells"]
        base = shells["classes"].get(body_style) or shells["classes"]["SEDAN"]
        scale = shells["modelScale"].get(slug, 1.0)
        out = {k: round(v * scale, 4) for k, v in base.items()}
        out["bodyStyle"] = body_style
        return out

    # ---- /api/vehicle
    def vehicle(self, params):
        with self.connect() as conn:
            year, drive_side, model, gen, variants, variant = self.resolve(conn, params)
            powertrain = variant["powertrain"]
            boxes = self.fuse_boxes(conn, gen["id"], powertrain, drive_side)
        push = bool(variant["has_push_start"])
        all_parts = self.content["parts"]
        hotspots = scope_list(all_parts, powertrain, push)
        shown = {p["id"] for p in hotspots}
        hv_guard = powertrain in ELECTRIFIED

        def variant_json(v):
            return {"id": v["id"], "name": v["name"], "powertrain": v["powertrain"], "bodyStyle": v["body_style"],
                    "hasPushStart": bool(v["has_push_start"]), "isHybridOrEv": bool(v["is_hybrid_or_ev"])}

        return {
            "year": year, "driveSide": drive_side,
            "driverSide": "left" if drive_side == "LHD" else "right",
            "model": {"slug": model["slug"], "name": model["name"], "defaultBodyClass": model["default_body_class"]},
            "generation": {"id": gen["id"], "genCode": gen["gen_code"], "name": gen["name"],
                           "yearStart": gen["year_start"], "yearEnd": gen["year_end"],
                           "bodyClass": gen["body_class"], "notes": gen["notes"]},
            "variants": [variant_json(v) for v in variants],
            "variant": variant_json(variant),
            "safety": {
                "hvGuard": hv_guard, "isFullEv": powertrain == "EV",
                "hvBadge": self.content["hvGuard"]["badge"] if hv_guard else None,
                "hvWarning": self.content["hvGuard"]["text"] if hv_guard else None,
                "hiddenParts": [p["id"] for p in all_parts if p["id"] not in shown],
                "hiddenPartNames": [p["name"] for p in all_parts if p["id"] not in shown],
            },
            "fuseBoxes": boxes,
            "shell": self.shell(model["slug"], variant["body_style"]),
            "hotspots": hotspots,
        }

    # ---- /api/triage
    def triage(self, params):
        powertrain = (params.get("powertrain") or "").strip().upper() or None
        if powertrain and powertrain not in POWERTRAINS:
            raise ApiError(400, "powertrain must be one of GAS, HYBRID, PHEV, EV")
        raw_push = params.get("pushStart")
        push = None if raw_push in (None, "") else raw_push in ("1", "true", "True")
        c = self.content
        sequences = {}
        for seq_id, seq in c["solveSequences"].items():
            scoped = scope_item(seq, powertrain, push)
            if scoped is None:
                continue
            scoped["id"] = seq_id
            scoped["steps"] = scope_list(seq["steps"], powertrain, push)
            sequences[seq_id] = scoped
        matcher = dict(c["startMatcher"])
        matcher["options"] = scope_list(c["startMatcher"]["options"], powertrain, push)
        return {
            "powertrain": powertrain, "pushStart": push,
            "tiers": c["tiers"], "fuseSwapWarning": c["fuseSwapWarning"], "hvGuard": c["hvGuard"],
            "situations": c["situations"],
            "warningLights": scope_list(c["warningLights"], powertrain, push),
            "stopCauses": scope_list(c["stopCauses"], powertrain, push),
            "underHoodChecks": scope_list(c["underHoodChecks"], powertrain, push),
            "stoppedWorking": scope_list(c["stoppedWorking"], powertrain, push),
            "startMatcher": matcher,
            "maintenanceMinder": c["maintenanceMinder"],
            "solveSequences": sequences,
        }

    # ---- /api/search
    def search(self, params):
        q = (params.get("q") or "").strip()
        with self.connect() as conn:
            year, drive_side, model, gen, _variants, variant = self.resolve(conn, params)
            boxes = self.fuse_boxes(conn, gen["id"], variant["powertrain"], drive_side)
        tokens = q.lower().split()
        fuses, lights = [], []
        if tokens:
            for box in boxes:
                for s in box["slots"]:
                    hay = " ".join([s["code"], s["circuitName"], s["category"], "%sa" % s["amperage"],
                                    s["notes"], box["title"]]).lower()
                    if all(t in hay for t in tokens):
                        fuses.append({"slotId": s["id"], "code": s["code"], "circuitName": s["circuitName"],
                                      "amperage": s["amperage"], "category": s["category"], "diySafe": s["diySafe"],
                                      "tier": s["tier"], "boxType": box["boxType"], "boxTitle": box["title"]})
            for light in scope_list(self.content["warningLights"], variant["powertrain"], bool(variant["has_push_start"])):
                hay = " ".join([light["name"], light["abbr"], light["meaning"], light["action"],
                                light.get("keywords", "")]).lower()
                if all(t in hay for t in tokens):
                    lights.append({"id": light["id"], "abbr": light["abbr"], "name": light["name"], "lamp": light["lamp"],
                                   "tier": light["tier"], "meaning": light["meaning"]})
        fuses = fuses[:40]
        return {"q": q, "model": model["slug"], "year": year,
                "generation": {"genCode": gen["gen_code"], "name": gen["name"]},
                "fuses": fuses, "warningLights": lights, "total": len(fuses) + len(lights)}


# --------------------------------------------------------------------------- http

MODE_PREFS = ("carbon", "paper", "night", "auto")
MODE_TTL_MS = 10 * 60 * 1000


class Handler(SimpleHTTPRequestHandler):
    server_version = "HondaCare3D/1.0"
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
        ".svg": "image/svg+xml", ".json": "application/json", ".woff2": "font/woff2", ".html": "text/html",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path.rstrip("/") == "/api/mode":
            return self.handle_mode(parsed)
        if parsed.path.startswith("/api/"):
            return self.handle_api(parsed)
        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path.rstrip("/") != "/api/mode":
            return self.send_json(404 if parsed.path.startswith("/api/") else 405, {"error": "Unknown endpoint"})
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 4096)
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except (ValueError, UnicodeDecodeError):
            return self.send_json(400, {"error": "Body must be a JSON object"})
        return self.handle_mode(parsed, body)

    def handle_mode(self, parsed, body=None):
        """Hand the chosen display mode from one view of the site to another on the same device.

        A framed view (a preview panel) and a full tab get separate storage from the browser, so a mode chosen in one never
        reached the other. They are matched by what they share: network address, browser and the device details the page
        sends. Only a one-way hash is kept, in memory, and it is ignored after ten minutes."""
        store, now = self.server.app.modes, int(time.time() * 1000)
        device = body.get("d", "") if body is not None else parse_qs(parsed.query).get("d", [""])[0]
        raw = "|".join((self.client_address[0], self.headers.get("User-Agent", ""), str(device)[:200]))
        key = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]
        if body is None:
            rec = store.get(key)
            live = rec and now - rec["seen"] <= MODE_TTL_MS
            return self.send_json(200, {"pref": rec["pref"], "at": rec["at"]} if live else {"pref": None, "at": 0})
        at = body.get("at")
        if body.get("pref") not in MODE_PREFS:
            return self.send_json(400, {"error": "pref must be one of carbon, paper, night, auto"})
        if isinstance(at, bool) or not isinstance(at, int) or at <= 0 or at > now + 86400000:
            return self.send_json(400, {"error": "at must be a time in milliseconds"})
        for old in [k for k, v in store.items() if now - v["seen"] > 86400000]:
            del store[old]
        prev = store.get(key)
        if prev and now - prev["seen"] <= MODE_TTL_MS and prev["at"] > at:
            prev["seen"] = now  # a view repeating an older choice keeps the note alive but never replaces a newer one
        else:
            store[key] = {"pref": body["pref"], "at": at, "seen": now}
        return self.send_json(200, {"ok": True})

    def send_json(self, status, body):
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def handle_api(self, parsed):
        app = self.server.app
        params = {k: v[0] for k, v in parse_qs(parsed.query, keep_blank_values=True).items()}
        routes = {"/api/models": app.models, "/api/vehicle": app.vehicle,
                  "/api/triage": app.triage, "/api/search": app.search}
        route = routes.get(parsed.path.rstrip("/"))
        try:
            if route is None:
                raise ApiError(404, "Unknown endpoint")
            status, body = 200, route(params)
        except ApiError as err:
            status, body = err.status, {"error": err.message}
        except Exception as err:  # pragma: no cover - defensive
            status, body = 500, {"error": "Server error: %s" % err}
        self.send_json(status, body)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def log_message(self, fmt, *args):
        if getattr(self.server, "verbose", False):
            super().log_message(fmt, *args)


def make_server(host="127.0.0.1", port=8000, db_path=DEFAULT_DB, verbose=False):
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    httpd.app = App(db_path)
    httpd.verbose = verbose
    return httpd


def main(argv=None):
    parser = argparse.ArgumentParser(description="HondaCare 3D local server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    parser.add_argument("--db", default=os.environ.get("HONDACARE_DB", str(DEFAULT_DB)))
    parser.add_argument("--verbose", action="store_true", help="log every request")
    args = parser.parse_args(argv)
    httpd = make_server(args.host, args.port, args.db, args.verbose)
    print("HondaCare 3D running at http://%s:%d  (database: %s)" % (args.host, args.port, args.db))
    print("Press Ctrl+C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
