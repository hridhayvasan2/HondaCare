"""HondaCare 3D API tests.  Run:  python3 -m unittest discover -s tests -v"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402

FUSE_WARNING = "Replace once ONLY with matching amps. If it blows again, stop and see a mechanic."
STANDARD_AMPS = {5, 7.5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 80, 100, 120, 125, 150}


class ApiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls.tmp.name, "test.db")
        cls.httpd = server.make_server("127.0.0.1", 0, cls.db_path)
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def get(self, path, **params):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        try:
            with urllib.request.urlopen(url) as res:
                return res.status, json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def ok(self, path, **params):
        status, body = self.get(path, **params)
        self.assertEqual(status, 200, body)
        return body

    def model_names(self, year):
        return [m["name"] for m in self.ok("/api/models", year=year)["models"]]


class TestModelsByYear(ApiTestCase):
    def test_2000_only_four_models(self):
        self.assertEqual(self.model_names(2000), ["Civic", "Accord", "CR-V", "Odyssey"])

    def test_1996_is_civic_and_accord(self):
        self.assertEqual(self.model_names(1996), ["Civic", "Accord"])

    def test_2025_includes_prologue_excludes_insight_clarity(self):
        names = self.model_names(2025)
        self.assertIn("Prologue EV", names)
        self.assertNotIn("Insight", names)
        self.assertNotIn("Clarity", names)
        self.assertEqual(len(names), 10)

    def test_insight_has_two_separate_spans(self):
        for year, expected in ((2009, False), (2010, True), (2014, True), (2016, False), (2019, True), (2022, True), (2023, False)):
            self.assertEqual("Insight" in self.model_names(year), expected, year)

    def test_ridgeline_gap_years(self):
        for year, expected in ((2005, False), (2006, True), (2014, True), (2015, False), (2016, False), (2017, True), (2026, True)):
            self.assertEqual("Ridgeline" in self.model_names(year), expected, year)

    def test_model_coverage_spans(self):
        spans = {m["slug"]: (m["yearStart"], m["yearEnd"]) for m in self.ok("/api/models")["models"]}
        self.assertEqual(spans, {
            "civic": (1996, 2026), "accord": (1996, 2026), "cr-v": (1997, 2026), "hr-v": (2015, 2026),
            "fit": (2001, 2026), "pilot": (2003, 2026), "odyssey": (1999, 2026), "ridgeline": (2006, 2026),
            "passport": (2019, 2026), "insight": (2010, 2022), "clarity": (2017, 2021), "prologue": (2024, 2026)})

    def test_every_listed_model_resolves_for_every_year(self):
        for year in range(server.YEAR_MIN, server.YEAR_MAX + 1):
            models = self.ok("/api/models", year=year)["models"]
            self.assertTrue(models, year)
            for m in models:
                gen = m["generation"]
                self.assertLessEqual(gen["yearStart"], year)
                self.assertGreaterEqual(gen["yearEnd"], year)
                v = self.ok("/api/vehicle", model=m["slug"], year=year)
                self.assertTrue(v["variants"], (m["slug"], year))
                self.assertEqual(len(v["fuseBoxes"]), 2)

    def test_generations_never_overlap(self):
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute("SELECT model_id, year_start, year_end FROM generations ORDER BY model_id, year_start").fetchall()
        for a, b in zip(rows, rows[1:]):
            if a[0] == b[0]:
                self.assertLess(a[2], b[1])

    def test_invalid_year_rejected(self):
        for bad in ("1995", "2027", "abc", "20x5"):
            status, body = self.get("/api/models", year=bad)
            self.assertEqual(status, 400, bad)
            self.assertIn("error", body)


class TestVehicleRules(ApiTestCase):
    def test_lhd_rhd_locations_mirror(self):
        lhd = self.ok("/api/vehicle", model="civic", year=2018, driveSide="LHD")
        rhd = self.ok("/api/vehicle", model="civic", year=2018, driveSide="RHD")
        cabin_l = next(b for b in lhd["fuseBoxes"] if b["boxType"] == "CABIN_MICU")
        cabin_r = next(b for b in rhd["fuseBoxes"] if b["boxType"] == "CABIN_MICU")
        self.assertIn("(left)", cabin_l["location"])
        self.assertIn("(right)", cabin_r["location"])
        self.assertEqual(cabin_l["locationRhd"], cabin_r["location"])
        self.assertEqual((lhd["driverSide"], rhd["driverSide"]), ("left", "right"))
        self.assertEqual([s["code"] for s in cabin_l["slots"]], [s["code"] for s in cabin_r["slots"]])

    def test_bad_drive_side_and_unknowns(self):
        self.assertEqual(self.get("/api/vehicle", model="civic", year=2018, driveSide="MID")[0], 400)
        self.assertEqual(self.get("/api/vehicle", model="nsx", year=2018)[0], 404)
        self.assertEqual(self.get("/api/vehicle", model="prologue", year=2000)[0], 404)
        self.assertEqual(self.get("/api/vehicle", year=2018)[0], 400)
        self.assertEqual(self.get("/api/vehicle", model="civic", year=2018, variantId=999999)[0], 400)

    def test_prologue_is_full_ev_with_hv_guard(self):
        v = self.ok("/api/vehicle", model="prologue", year=2025)
        self.assertEqual(v["variant"]["powertrain"], "EV")
        self.assertTrue(v["safety"]["hvGuard"])
        self.assertTrue(v["safety"]["isFullEv"])
        self.assertEqual(v["safety"]["hvBadge"], "HIGH-VOLTAGE GUARD")
        self.assertIn("ORANGE", v["safety"]["hvWarning"])
        ids = {h["id"] for h in v["hotspots"]}
        for hidden in ("gas_cap", "oil_dipstick", "engine", "radiator_cap"):
            self.assertNotIn(hidden, ids)
            self.assertIn(hidden, v["safety"]["hiddenParts"])
        for shown in ("hv_cables", "hv_battery", "charge_port"):
            self.assertIn(shown, ids)
        cats = {s["category"] for b in v["fuseBoxes"] for s in b["slots"]}
        self.assertNotIn("ENGINE", cats)
        self.assertIn("HV", cats)
        self.assertEqual(v["shell"]["bodyStyle"], "SUV")

    def test_gas_car_has_no_hv_items(self):
        v = self.ok("/api/vehicle", model="pilot", year=2020)
        self.assertFalse(v["safety"]["hvGuard"])
        ids = {h["id"] for h in v["hotspots"]}
        self.assertIn("gas_cap", ids)
        self.assertIn("oil_dipstick", ids)
        self.assertFalse(ids & {"hv_cables", "hv_battery", "charge_port"})
        cats = {s["category"] for b in v["fuseBoxes"] for s in b["slots"]}
        self.assertFalse(cats & {"HV", "CHARGING"})

    def test_hybrid_keeps_gas_cap_and_gets_guard(self):
        base = self.ok("/api/vehicle", model="cr-v", year=2024)
        hybrid = next(x for x in base["variants"] if x["powertrain"] == "HYBRID")
        v = self.ok("/api/vehicle", model="cr-v", year=2024, variantId=hybrid["id"])
        self.assertTrue(v["safety"]["hvGuard"])
        self.assertFalse(v["safety"]["isFullEv"])
        ids = {h["id"] for h in v["hotspots"]}
        self.assertTrue({"gas_cap", "oil_dipstick", "hv_cables"} <= ids)
        self.assertNotIn("charge_port", ids)
        cats = {s["category"] for b in v["fuseBoxes"] for s in b["slots"]}
        self.assertIn("HV", cats)
        self.assertNotIn("CHARGING", cats)
        # The same generation's gas variant must not see HV fuses.
        cats_gas = {s["category"] for b in base["fuseBoxes"] for s in b["slots"]}
        self.assertEqual(base["variant"]["powertrain"], "GAS")
        self.assertNotIn("HV", cats_gas)

    def test_mixed_generation_filters_by_variant(self):
        base = self.ok("/api/vehicle", model="clarity", year=2018)
        by_pt = {}
        for x in base["variants"]:
            by_pt.setdefault(x["powertrain"], x)
        ev = self.ok("/api/vehicle", model="clarity", year=2018, variantId=by_pt["EV"]["id"])
        phev = self.ok("/api/vehicle", model="clarity", year=2018, variantId=by_pt["PHEV"]["id"])
        self.assertNotIn("gas_cap", {h["id"] for h in ev["hotspots"]})
        self.assertIn("gas_cap", {h["id"] for h in phev["hotspots"]})
        self.assertIn("charge_port", {h["id"] for h in phev["hotspots"]})
        self.assertNotIn("ENGINE", {s["category"] for b in ev["fuseBoxes"] for s in b["slots"]})
        self.assertIn("ENGINE", {s["category"] for b in phev["fuseBoxes"] for s in b["slots"]})

    def test_variants_respect_model_year(self):
        self.assertFalse(any(x["powertrain"] == "HYBRID" for x in self.ok("/api/vehicle", model="civic", year=2023)["variants"]))
        self.assertTrue(any(x["powertrain"] == "HYBRID" for x in self.ok("/api/vehicle", model="civic", year=2025)["variants"]))
        self.assertEqual({x["powertrain"] for x in self.ok("/api/vehicle", model="clarity", year=2021)["variants"]}, {"PHEV", "EV"})

    def test_electrified_flag_matches_powertrain(self):
        with sqlite3.connect(self.db_path) as conn:
            for pt, flag in conn.execute("SELECT powertrain, is_hybrid_or_ev FROM variants"):
                self.assertEqual(bool(flag), pt in ("HYBRID", "PHEV", "EV"))

    def test_shell_dimensions_per_body_class(self):
        expect = {("civic", 2018): "SEDAN", ("fit", 2016): "HATCHBACK", ("cr-v", 2010): "SUV",
                  ("odyssey", 2012): "MINIVAN", ("ridgeline", 2019): "TRUCK"}
        shells = {}
        for (slug, year), body in expect.items():
            shell = self.ok("/api/vehicle", model=slug, year=year)["shell"]
            self.assertEqual(shell["bodyStyle"], body)
            for key in ("length", "width", "height", "wheelbase", "hoodLength", "roofRear", "deckStart"):
                self.assertGreater(shell[key], 0)
            self.assertLess(shell["wheelbase"], shell["length"])
            self.assertLess(shell["hoodLength"], shell["roofFront"])
            self.assertLess(shell["roofFront"], shell["roofRear"])
            self.assertLessEqual(shell["roofRear"], shell["deckStart"])
            self.assertLess(shell["deckStart"], shell["length"])
            shells[body] = shell
        self.assertGreater(shells["TRUCK"]["length"], shells["HATCHBACK"]["length"])
        self.assertGreater(shells["MINIVAN"]["height"], shells["SEDAN"]["height"])

    def test_hotspots_all_have_valid_tier(self):
        v = self.ok("/api/vehicle", model="accord", year=2019)
        for h in v["hotspots"]:
            self.assertIn(h["tier"], server.TIERS, h["id"])
        tiers = {h["id"]: h["tier"] for h in v["hotspots"]}
        self.assertEqual(tiers["hood_latch"], "DIY_NOW")
        self.assertEqual(tiers["gas_cap"], "DIY_NOW")
        self.assertEqual(tiers["radiator_cap"], "MECHANIC_ONLY")
        self.assertEqual(tiers["coolant_reservoir"], "MECHANIC_ONLY")


class TestFuseGeometry(ApiTestCase):
    def test_slots_are_unique_gridded_and_in_bounds(self):
        with sqlite3.connect(self.db_path) as conn:
            boxes = conn.execute("SELECT id, box_type FROM fuse_boxes").fetchall()
            self.assertGreater(len(boxes), 80)
            for box_id, box_type in boxes:
                slots = conn.execute(
                    "SELECT code, grid_row, grid_col, amperage, category, diy_safe FROM fuse_slots WHERE fuse_box_id = ?"
                    " ORDER BY grid_row, grid_col", (box_id,)).fetchall()
                self.assertGreaterEqual(len(slots), 12, box_id)
                cols = 6 if box_type == "ENGINE_BAY" else 8
                prefix = "E" if box_type == "ENGINE_BAY" else "F"
                self.assertEqual(len({s[0] for s in slots}), len(slots))
                self.assertEqual(len({(s[1], s[2]) for s in slots}), len(slots))
                for i, (code, row, col, amps, category, diy) in enumerate(slots):
                    self.assertRegex(code, r"^%s\d{2}$" % prefix)
                    self.assertEqual((row, col), (i // cols, i % cols))  # contiguous, row-major, no gaps
                    self.assertIn(amps, STANDARD_AMPS)
                    self.assertEqual(bool(diy), category in ("ACCESSORY", "VISIBILITY"))

    def test_api_grid_bounds_and_tiers(self):
        v = self.ok("/api/vehicle", model="odyssey", year=2020)
        types = [b["boxType"] for b in v["fuseBoxes"]]
        self.assertEqual(sorted(types), ["CABIN_MICU", "ENGINE_BAY"])
        for box in v["fuseBoxes"]:
            self.assertTrue(box["accessSteps"])
            for s in box["slots"]:
                self.assertTrue(0 <= s["gridRow"] < box["rows"])
                self.assertTrue(0 <= s["gridCol"] < box["cols"])
                self.assertEqual(s["tier"], "TEMP_GET_HOME" if s["diySafe"] else "MECHANIC_ONLY")

    def test_roadside_fuses_exist_for_every_generation(self):
        with sqlite3.connect(self.db_path) as conn:
            gens = [r[0] for r in conn.execute("SELECT id FROM generations")]
            for gen_id in gens:
                names = [r[0].lower() for r in conn.execute(
                    "SELECT s.circuit_name FROM fuse_slots s JOIN fuse_boxes b ON b.id = s.fuse_box_id"
                    " WHERE b.generation_id = ? AND s.diy_safe = 1", (gen_id,))]
                for needle in ("accessory power socket", "wiper motor", "headlight"):
                    self.assertTrue(any(needle in n for n in names), (gen_id, needle))

    def test_safety_critical_fuses_never_diy(self):
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT circuit_name FROM fuse_slots WHERE diy_safe = 1 AND (circuit_name LIKE '%SRS%' OR circuit_name LIKE '%ABS%'"
                " OR circuit_name LIKE '%Fuel%' OR circuit_name LIKE '%Brake%' OR category IN ('HV','CHARGING','SAFETY','ENGINE','POWER'))").fetchall()
        self.assertEqual(rows, [])


class TestTriageSafety(ApiTestCase):
    def setUp(self):
        self.t = self.ok("/api/triage")

    def all_items(self, t=None):
        t = t or self.t
        return (t["warningLights"] + t["stopCauses"] + t["underHoodChecks"] + t["stoppedWorking"] + t["startMatcher"]["options"])

    def test_every_item_has_a_tier_and_a_real_sequence(self):
        for item in self.all_items():
            self.assertIn(item["tier"], server.TIERS, item["id"])
            self.assertIn(item["sequenceId"], self.t["solveSequences"], item["id"])
        for seq_id, seq in self.t["solveSequences"].items():
            self.assertIn(seq["tier"], server.TIERS, seq_id)
            self.assertGreaterEqual(len(seq["steps"]), 3, seq_id)
            self.assertTrue(seq["verdict"], seq_id)

    def test_five_situations_with_priority_card(self):
        titles = [s["title"] for s in self.t["situations"]]
        self.assertEqual(titles, ["Car Stopped on Road", "Car Won't Start", "Something Stopped Working",
                                  "Warning Light Came On", "Under-Hood Visual Checks"])
        self.assertEqual([s["priority"] for s in self.t["situations"]], [True, False, False, False, False])

    def test_stop_conditions_are_mechanic_only(self):
        lights = {l["id"]: l for l in self.t["warningLights"]}
        for light_id in ("cel_blink", "oil_pressure", "coolant_temp", "brake"):
            self.assertEqual(lights[light_id]["tier"], "MECHANIC_ONLY", light_id)
        causes = {c["id"]: c for c in self.t["stopCauses"]}
        for cause_id in ("smoke", "overheat", "oil_stop", "knocking"):
            self.assertEqual(causes[cause_id]["tier"], "MECHANIC_ONLY", cause_id)
        for seq_id in ("cel_blinking", "oil_pressure", "overheat", "brake_warning", "knocking", "smoke", "hv_warning"):
            self.assertEqual(self.t["solveSequences"][seq_id]["tier"], "MECHANIC_ONLY", seq_id)

    def test_item_tier_never_looser_than_sequence(self):
        rank = {t: i for i, t in enumerate(server.TIERS)}
        for item in self.all_items():
            seq = self.t["solveSequences"][item["sequenceId"]]
            self.assertGreaterEqual(rank[item["tier"]], rank[seq["tier"]], item["id"])

    def test_overheat_never_opens_radiator_cap(self):
        text = json.dumps(self.t["solveSequences"]["overheat"]).lower()
        self.assertIn("never open", text)
        self.assertIn("radiator cap", text)

    def test_diy_examples_are_safe_tier(self):
        seqs = self.t["solveSequences"]
        for seq_id in ("fob_dead", "fuel_cap", "hood_open", "shift_park"):
            self.assertEqual(seqs[seq_id]["tier"], "DIY_NOW", seq_id)
        self.assertIn("three clicks", json.dumps(seqs["fuel_cap"]).lower())
        self.assertEqual([s["part"] for s in seqs["hood_open"]["steps"]][:2], ["hood_latch", "hood_catch"])
        self.assertIn("brake", seqs["shift_park"]["steps"][1]["t"].lower())

    def test_fuse_swaps_only_in_caution_tier_with_limits(self):
        self.assertEqual(self.t["fuseSwapWarning"], FUSE_WARNING)
        seqs = self.t["solveSequences"]
        for seq_id, seq in seqs.items():
            swaps = any(step.get("motion") == "swap" for step in seq["steps"])
            if swaps:
                self.assertEqual(seq["tier"], "TEMP_GET_HOME", seq_id)
                self.assertIn("fuse", seq, seq_id)
                self.assertTrue(seq.get("driveLimit"), seq_id)
                self.assertTrue(seq.get("stopIf"), seq_id)
            if seq["tier"] == "TEMP_GET_HOME":
                self.assertTrue(seq.get("driveLimit"), seq_id)
        self.assertIn("rain", seqs["fuse_wipers"]["driveLimit"].lower())
        self.assertIn("night", seqs["fuse_headlights"]["driveLimit"].lower())

    def test_ev_triage_hides_ice_items(self):
        ev = self.ok("/api/triage", powertrain="EV", pushStart=1)
        ids = {i["id"] for i in self.all_items(ev)}
        for hidden in ("cel_blink", "cel_steady", "oil_pressure", "fuel_cap", "oil", "fuel_empty", "oil_stop"):
            self.assertNotIn(hidden, ids)
        for shown in ("hv_system", "hv_stop", "ev_depleted", "hv_orange"):
            self.assertIn(shown, ids)
        for seq_id in ("fuel_cap", "oil_look", "oil_pressure", "cel_blinking"):
            self.assertNotIn(seq_id, ev["solveSequences"])
        ice_parts = {"gas_cap", "oil_dipstick", "engine", "radiator_cap"}
        for item in self.all_items(ev):
            self.assertIn(item["sequenceId"], ev["solveSequences"], item["id"])
            self.assertNotIn(item["partId"], ice_parts, item["id"])

    def test_gas_triage_hides_hv_items(self):
        gas = self.ok("/api/triage", powertrain="GAS", pushStart=0)
        ids = {i["id"] for i in self.all_items(gas)}
        self.assertFalse(ids & {"hv_system", "hv_stop", "ev_depleted", "hv_orange", "fob_low", "fob_weak"})
        for seq in gas["solveSequences"].values():
            for step in seq["steps"]:
                self.assertNotIn(step["part"], ("hv_cables", "hv_battery", "charge_port"))
        fob = next(o for o in gas["startMatcher"]["options"] if o["id"] == "fob")
        self.assertEqual(fob["sequenceId"], "key_not_recognised")

    def test_start_matcher_has_four_behaviours(self):
        titles = [o["title"] for o in self.t["startMatcher"]["options"]]
        self.assertEqual(titles, ["Single Click", "Rapid Clicking", "Silent / Dead Dash", "Key Fob Not Detected"])
        for o in self.t["startMatcher"]["options"]:
            self.assertIsInstance(o["pattern"], list)
            self.assertGreater(o["loop"], 0)

    def test_maintenance_minder_codes(self):
        mm = self.t["maintenanceMinder"]
        self.assertEqual(sorted(mm["main"]), ["A", "B"])
        self.assertEqual(sorted(mm["sub"]), ["1", "2", "3", "4", "5", "6", "7"])
        self.assertIn("oil", mm["main"]["A"]["title"].lower())
        self.assertIn("tires", mm["sub"]["1"]["title"].lower())
        self.assertIn("brake fluid", mm["sub"]["7"]["title"].lower())

    def test_bad_powertrain_rejected(self):
        self.assertEqual(self.get("/api/triage", powertrain="DIESEL")[0], 400)


class TestSearch(ApiTestCase):
    def test_fuse_search_is_generation_scoped(self):
        new = self.ok("/api/search", q="usb", model="civic", year=2020)
        old = self.ok("/api/search", q="usb", model="civic", year=1998)
        self.assertTrue(any("USB" in f["circuitName"] for f in new["fuses"]))
        self.assertEqual(old["fuses"], [])
        self.assertEqual(new["generation"]["genCode"], "FC/FK")

    def test_search_by_code_and_circuit(self):
        wipers = self.ok("/api/search", q="wiper", model="cr-v", year=2015)
        self.assertTrue(any(f["boxType"] == "ENGINE_BAY" and f["diySafe"] for f in wipers["fuses"]))
        code = wipers["fuses"][0]["code"]
        by_code = self.ok("/api/search", q=code.lower(), model="cr-v", year=2015)
        self.assertIn(code, [f["code"] for f in by_code["fuses"]])
        multi = self.ok("/api/search", q="accessory socket 20a", model="cr-v", year=2015)
        self.assertTrue(multi["fuses"])
        for f in multi["fuses"]:
            self.assertEqual(f["amperage"], 20)

    def test_warning_light_search(self):
        res = self.ok("/api/search", q="oil", model="accord", year=2010)
        self.assertIn("oil_pressure", [l["id"] for l in res["warningLights"]])
        self.assertEqual(next(l for l in res["warningLights"] if l["id"] == "oil_pressure")["tier"], "MECHANIC_ONLY")

    def test_ev_search_hides_ice_results(self):
        res = self.ok("/api/search", q="oil", model="prologue", year=2025)
        self.assertNotIn("oil_pressure", [l["id"] for l in res["warningLights"]])
        fuel = self.ok("/api/search", q="fuel", model="prologue", year=2025)
        self.assertEqual(fuel["fuses"], [])
        self.assertEqual(fuel["warningLights"], [])
        hv = self.ok("/api/search", q="charger", model="prologue", year=2025)
        self.assertTrue(hv["fuses"])
        self.assertTrue(all(f["tier"] == "MECHANIC_ONLY" for f in hv["fuses"]))

    def test_empty_query_and_errors(self):
        res = self.ok("/api/search", q="", model="civic", year=2020)
        self.assertEqual(res["total"], 0)
        self.assertEqual(self.get("/api/search", q="wiper", model="civic")[0], 400)
        self.assertEqual(self.get("/api/search", q="wiper", model="insight", year=2016)[0], 404)


class TestStaticAndRouting(ApiTestCase):
    def fetch(self, path):
        with urllib.request.urlopen(self.base + path) as res:
            return res.status, res.headers.get("Content-Type", ""), res.read()

    def test_index_and_modules_served(self):
        status, ctype, body = self.fetch("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"HondaCare", body)
        self.assertIn(b"-- Select Model Year --", body)
        for module in ("/js/app.js", "/js/viewer3d.js", "/js/fusebox3d.js"):
            status, ctype, _ = self.fetch(module)
            self.assertEqual(status, 200, module)
            self.assertIn("javascript", ctype, module)
        self.assertIn("text/css", self.fetch("/styles.css")[1])

    def test_front_page_logo_and_tab_icons(self):
        body = self.fetch("/")[2]
        self.assertIn(b'id="homePage"', body)
        self.assertIn(b'id="homeStart"', body)
        self.assertIn(b'class="brand-mark"', body)
        for href in (b'href="favicon.ico?v=6"', b'href="favicon.svg?v=6"', b'href="apple-touch-icon.png?v=6"', b'href="manifest.json"'):
            self.assertIn(href, body)
        for path in ("/favicon.ico?v=6", "/favicon.svg", "/apple-touch-icon.png", "/icon-192.png", "/icon-512.png"):
            status, ctype, data = self.fetch(path)
            self.assertEqual(status, 200, path)
            self.assertTrue(ctype.startswith("image/"), (path, ctype))
            self.assertGreater(len(data), 300, path)

    def test_one_logo_everywhere(self):
        """Header logo, front-page logo and the icon source file are the same two paths."""
        import re
        svg = self.fetch("/favicon.svg")[2].decode("utf-8")
        lid = re.search(r'data-logo="lid"[^>]*? d="([^"]+)"', svg).group(1)
        body = re.search(r'data-logo="body"[^>]*? d="([^"]+)"', svg).group(1)
        small = re.search(r'data-logo="lid-small"[^>]*? d="([^"]+)"', svg).group(1)
        self.assertEqual(lid.count(" Z"), 2)    # the lid outline plus the C cut into it
        self.assertEqual(small.count(" Z"), 2)  # the 16 px tab-icon drawing carries a C too
        self.assertIn("max-width:24px", svg)
        html = self.fetch("/")[2].decode("utf-8")
        self.assertEqual(re.findall(r'data-logo="lid"[^>]*? d="([^"]+)"', html), [lid, lid])
        self.assertEqual(re.findall(r'data-logo="body"[^>]*? d="([^"]+)"', html), [body, body])
        self.assertNotIn("M8 23V9h2.6", html)  # the first, pre-cube logo is gone
        self.assertNotRegex(lid + body, r"[AaCcQq]")  # C and H are both straight-stroke block letters
        manifest = json.loads(self.fetch("/manifest.json")[2])
        self.assertEqual([i["sizes"] for i in manifest["icons"]], ["192x192", "512x512", "512x512"])

    def test_help_nearby_panel_is_wired_and_private_by_default(self):
        html = self.fetch("/")[2].decode("utf-8")
        for host in ("nearby3", "nearby4", "nearby5"):
            self.assertIn('id="%s" hidden' % host, html)   # hidden until a tow or mechanic is needed
        js = self.fetch("/js/app.js")[2].decode("utf-8")
        self.assertEqual(js.count("getCurrentPosition("), 1)
        self.assertIn("onclick: locateUser", js)             # location is only ever asked for from the button
        self.assertNotIn("watchPosition", js)
        self.assertNotIn("localStorage.setItem('hondacare.pos", js)
        self.assertIn("pos.lat.toFixed(2)", js)              # the place search gets a rounded position
        self.assertIn("https://nominatim.openstreetmap.org/search", js)
        self.assertIn(".replace(/%20/g, '+')", js)             # Google Maps links are written with + for spaces
        self.assertEqual(js.count("encodeURIComponent("), 1)  # ... and every one of them goes through that helper
        self.assertIn("window.self !== window.top", js)      # inside a preview frame the map links are also offered as text to copy

    def test_menu_is_in_the_page(self):
        import re
        html = self.fetch("/")[2].decode("utf-8")
        self.assertIn('id="menuBtn" aria-haspopup="dialog" aria-expanded="false" aria-controls="menuDialog"', html)
        menu = html[html.index('<dialog id="menuDialog"'):html.index("</dialog>", html.index('<dialog id="menuDialog"'))]
        self.assertEqual(re.findall(r'data-menu="(\w+)"(?: data-goto="(\w+)")?', menu),
                         [("page", "1"), ("home", ""), ("page", "1"), ("page", "2"), ("page", "3"), ("page", "4"), ("page", "5"),
                          ("guide", "lights"), ("guide", "stops"), ("guide", "hood"), ("guide", "minder"), ("search", ""), ("handoff", ""), ("credits", ""), ("download", "")])
        self.assertEqual(menu.count("data-theme-set="), 4)
        self.assertIn('data-theme-set="night"', menu)
        self.assertIn('data-i18n="theme.night">Night vision<', menu)
        self.assertIn("t === 'night'", html[:html.index('<link rel="stylesheet"')])   # a saved Night vision choice is applied before the page paints
        head = html[:html.index('<link rel="stylesheet"')]
        self.assertIn("hc_theme=", head)                                                   # the pre-paint script also reads the shared cookie, so a new tab opens in the mode chosen in a preview frame
        js = self.fetch("/js/app.js")[2].decode("utf-8")
        self.assertIn("SameSite=None; Secure", js)
        self.assertIn("function adoptNewerTheme", js)
        self.assertIn('class="theme-auto" data-theme-set="auto"', menu)                    # Match device is its own switch...
        switch = menu[menu.index('class="seg theme-switch"'):menu.index('class="theme-auto"')]
        self.assertEqual(switch.count("data-theme-set="), 3)                                # ...below the three modes (dark, light, night vision), not a fourth beside them
        self.assertIn('id="themeAutoHint"', menu)
        self.assertIn('data-i18n="theme.auto">Match device<', menu)
        self.assertIn('id="themeToggle" aria-label="Switch to night vision"', html)       # one-tap switch on the sticky bar
        self.assertIn('<meta name="color-scheme" content="dark light">', html)
        self.assertIn("t === 'auto'", html[:html.index('<link rel="stylesheet"')])      # the saved "match device" choice is applied before the page paints
        self.assertIn('data-i18n="theme.dark">Dark mode<', menu)
        self.assertIn('data-i18n="theme.light">Light mode<', menu)
        self.assertNotIn("Mono Carbon", html)
        self.assertNotIn("Mono Paper", html)
        header = html[html.index('<header class="top">'):html.index("</header>")]
        self.assertNotIn("data-theme-set", header)     # the theme switch moved into the menu
        for control in ('id="guideBtn"', 'id="handoffBtn"', 'id="searchBtn"', 'id="langSelect"'):
            self.assertIn(control, header)

    def test_page_can_tell_which_copy_it_is(self):
        """The local copy is marked 'local' (no update checks); the hosting build stamps a real build code over it."""
        html = self.fetch("/")[2].decode("utf-8")
        self.assertIn('<meta name="build" content="local">', html)
        self.assertIn('<div class="update-bar" id="updateBar" role="status" hidden>', html)
        self.assertIn('id="updateReload"', html)
        self.assertNotIn('id="safetyFooter"', html)
        self.assertIn('<link rel="stylesheet" href="styles.css">', html)                     # exactly the strings the hosting build looks for
        self.assertIn('<script type="module" src="js/app.js"></script>', html)

    def test_download_option_is_in_the_page(self):
        html = self.fetch("/")[2].decode("utf-8")
        menu = html[html.index('<dialog id="menuDialog"'):html.index("</dialog>", html.index('<dialog id="menuDialog"'))]
        self.assertIn('data-menu="download"', menu)
        self.assertIn('<a class="btn primary btn-big" id="downloadGet" href="download/hondacare-3d.zip" download="hondacare-3d.zip"', html)
        self.assertIn('id="downloadFrameNote" hidden', html)
        self.assertIn('id="downloadMissing" hidden', html)

    def test_credits_are_in_the_page(self):
        html = self.fetch("/")[2].decode("utf-8")
        menu = html[html.index('<dialog id="menuDialog"'):html.index("</dialog>", html.index('<dialog id="menuDialog"'))]
        self.assertIn('data-menu="credits"', menu)
        self.assertIn('id="creditsDialog"', html)
        for row in ("made", "about", "exp", "proj", "skills", "cert", "contact", "ai", "data", "map", "fonts", "tech", "honda"):
            self.assertIn('data-credit="%s"' % row, html)
        self.assertIn("https://www.openstreetmap.org/copyright", html)
        self.assertIn('id="creditName">Hridhay S Vasan<', html)
        self.assertIn("https://github.com/hridhayvasan2", html)
        self.assertIn('href="tel:+916266638242">+91-6266638242<', html)   # published at the owner's request
        self.assertNotIn("CGPA", html)   # removed at the owner's request

    def mode(self, method="GET", body=None, agent="UnitTest/1.0", device="1440|900|UTC|en"):
        url = self.base + "/api/mode" + ("?" + urllib.parse.urlencode({"d": device}) if method == "GET" else "")
        data = None if body is None else json.dumps(dict(body, d=device) if isinstance(body, dict) else body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": agent, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return res.status, json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_mode_handover_between_views(self):
        """A mode chosen in one view of the site (a preview frame) can be picked up by another (a new tab) on the same device."""
        now = int(time.time() * 1000)
        self.assertEqual(self.mode(agent="Fresh/1.0"), (200, {"pref": None, "at": 0}))
        self.assertEqual(self.mode("POST", {"pref": "night", "at": now}), (200, {"ok": True}))
        self.assertEqual(self.mode(), (200, {"pref": "night", "at": now}))                       # same network, browser and device details
        self.assertEqual(self.mode(agent="SomeoneElse/2.0"), (200, {"pref": None, "at": 0}))     # another browser
        self.assertEqual(self.mode(device="390|844|Asia/Kolkata|hi"), (200, {"pref": None, "at": 0}))  # another device
        self.assertEqual(self.mode("POST", {"pref": "paper", "at": now + 5}), (200, {"ok": True}))
        self.assertEqual(self.mode()[1], {"pref": "paper", "at": now + 5})                       # the latest choice replaces the earlier one
        self.assertEqual(self.mode("POST", {"pref": "night", "at": now}), (200, {"ok": True}))
        self.assertEqual(self.mode()[1], {"pref": "paper", "at": now + 5})                       # a view repeating an older choice does not undo it
        for bad in ({"pref": "purple", "at": now}, {"pref": "night"}, {"pref": "night", "at": "soon"}, {"pref": "night", "at": -4}, {"pref": "night", "at": now + 10 ** 12}, ["night"]):
            self.assertEqual(self.mode("POST", bad)[0], 400, bad)
        store = self.httpd.app.modes
        self.assertTrue(all(len(k) == 40 and "UnitTest" not in k and "127.0.0.1" not in k for k in store))   # only a one-way hash is kept
        for rec in store.values():
            rec["seen"] -= server.MODE_TTL_MS + 1000
        self.assertEqual(self.mode(), (200, {"pref": None, "at": 0}))                            # ignored after ten minutes

    def test_unknown_api_route_is_json_404(self):
        status, body = self.get("/api/nope")
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_database_is_auto_seeded_with_schema(self):
        with sqlite3.connect(self.db_path) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"models", "generations", "variants", "fuse_boxes", "fuse_slots"} <= tables)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM models").fetchone()[0], 12)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(fuse_slots)")}
            self.assertTrue({"fuse_box_id", "code", "circuit_name", "amperage", "category", "grid_row", "grid_col", "diy_safe", "notes"} <= cols)


if __name__ == "__main__":
    unittest.main(verbosity=2)
