"""Language-pack completeness tests.  Run:  python3 -m unittest discover -s tests -v

Every language under web/i18n/ must translate every string the app shows:
interface keys, triage content, solve steps, fuse names and generation notes.
"""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ("hi", "de", "fr", "ja")
SCRIPT = {"hi": re.compile(r"[\u0900-\u097F]"), "ja": re.compile(r"[\u3040-\u30FF\u4E00-\u9FFF]")}
PH = re.compile(r"\{(\w+)\}")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def load(*parts):
    return json.loads(read(*parts))


def placeholders(text):
    return sorted(PH.findall(text))


CONTENT = load("data", "content.json")
VEHICLES = load("data", "vehicles.json")
I18N_JS = read("web", "js", "i18n.js")
EN_BLOCK = I18N_JS[I18N_JS.index("export const EN = {"):I18N_JS.index("\n};", I18N_JS.index("export const EN = {"))]
EN = {m.group(1): (m.group(2) if m.group(2) is not None else m.group(3))
      for m in re.finditer(r"'([\w.]+)':\s*(?:'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\")", EN_BLOCK)}
INDEX = read("web", "index.html")
STATIC_KEYS = set(re.findall(r'data-i18n="([^"]+)"', INDEX))
LIST_ITEMS = {key: len(re.findall(r"<li>", body)) for key, body in re.findall(r'data-i18n-list="([^"]+)">(.*?)</ul>', INDEX, re.S)}
STATIC_KEYS.update(LIST_ITEMS)
for attr in re.findall(r'data-i18n-attr="([^"]+)"', INDEX):
    STATIC_KEYS.update(pair.split(":")[1].strip() for pair in attr.split(";"))
APP_JS = read("web", "js", "app.js")


class TestEnglishBase(unittest.TestCase):
    def test_every_literal_key_used_by_the_app_has_english(self):
        self.assertGreater(len(EN), 140)
        used = set(re.findall(r"\bt\('([\w.]+)'", APP_JS))
        self.assertGreater(len(used), 80)
        self.assertEqual(sorted(used - set(EN)), [])

    def test_language_list_matches_packs(self):
        codes = re.findall(r"\{ code: '(\w+)'", I18N_JS)
        self.assertEqual(codes, ["en", "hi", "de", "fr", "ja"])
        for code in LANGS:
            for name in ("ui", "content", "steps", "vehicles"):
                self.assertTrue(os.path.exists(os.path.join(ROOT, "web", "i18n", code, name + ".json")), (code, name))


class PackTests:
    lang = None

    @classmethod
    def setUpClass(cls):
        cls.ui = load("web", "i18n", cls.lang, "ui.json")
        cls.content = load("web", "i18n", cls.lang, "content.json")
        cls.steps = load("web", "i18n", cls.lang, "steps.json")
        cls.vehicles = load("web", "i18n", cls.lang, "vehicles.json")

    def filled(self, value, where):
        self.assertIsInstance(value, str, where)
        self.assertTrue(value.strip(), where)

    def pair(self, value, n, where):
        self.assertIsInstance(value, list, where)
        self.assertGreaterEqual(len(value), n, where)
        for item in value[:n]:
            self.filled(item, where)

    # ---- interface
    def test_ui_has_exactly_the_required_keys(self):
        required = set(EN) | STATIC_KEYS
        self.assertEqual(sorted(required - set(self.ui)), [], "missing interface keys")
        self.assertEqual(sorted(set(self.ui) - required), [], "unknown interface keys")
        for key, value in self.ui.items():
            self.filled(value, key)

    def test_bullet_lists_have_the_same_points_as_english(self):
        self.assertEqual(len(LIST_ITEMS), 12)
        for key, count in LIST_ITEMS.items():
            bullets = self.ui[key].split("\n")
            self.assertEqual(len(bullets), count, key)
            for bullet in bullets:
                self.assertEqual(bullet, bullet.strip(), key)
                self.assertTrue(bullet, key)

    def test_ui_placeholders_survive(self):
        for key, english in EN.items():
            self.assertEqual(placeholders(self.ui[key]), placeholders(english), key)

    # ---- triage content
    def test_parts_situations_and_lists(self):
        c = self.content
        self.filled(c["fuseSwapWarning"], "fuseSwapWarning")
        self.filled(c["hvGuard"]["badge"], "hvGuard.badge")
        self.filled(c["hvGuard"]["text"], "hvGuard.text")
        for part in CONTENT["parts"]:
            self.pair(c["parts"].get(part["id"]), 2, part["id"])
        for sit in CONTENT["situations"]:
            self.pair(c["situations"].get(sit["id"]), 3, sit["id"])
        for section, n in (("stopCauses", 2), ("stoppedWorking", 2), ("underHoodChecks", 2), ("warningLights", 4)):
            for item in CONTENT[section]:
                where = "%s.%s" % (section, item["id"])
                got = c[section].get(item["id"])
                self.pair(got, n, where)
                if "driveLimit" in item:
                    self.pair(got, n + 1, where + ".driveLimit")
        self.filled(c["startMatcher"]["intro"], "startMatcher.intro")
        for opt in CONTENT["startMatcher"]["options"]:
            self.pair(c["startMatcher"].get(opt["id"]), 2, opt["id"])

    def test_powertrain_overrides_are_translated(self):
        expected = set()
        for section, items in (("stopCauses", CONTENT["stopCauses"]), ("warningLights", CONTENT["warningLights"]),
                               ("stoppedWorking", CONTENT["stoppedWorking"]), ("underHoodChecks", CONTENT["underHoodChecks"]),
                               ("startMatcher", CONTENT["startMatcher"]["options"])):
            for item in items:
                for scope, patch in (item.get("overrides") or {}).items():
                    if "detail" in patch:
                        expected.add("%s.%s.%s" % (section, item["id"], scope))
        self.assertEqual(len(expected), 4)
        self.assertEqual(set(self.content["overrides"]), expected)
        for key, value in self.content["overrides"].items():
            self.filled(value, key)

    def test_maintenance_minder(self):
        mm, src = self.content["maintenanceMinder"], CONTENT["maintenanceMinder"]
        self.filled(mm["intro"], "intro")
        self.filled(mm["evNote"], "evNote")
        for group in ("main", "sub"):
            self.assertEqual(sorted(mm[group]), sorted(src[group]))
            for code, item in src[group].items():
                self.pair(mm[group][code], 3 if "evTitle" in item else 2, "%s.%s" % (group, code))

    def test_solve_sequences_match_english_step_for_step(self):
        src = CONTENT["solveSequences"]
        self.assertEqual(sorted(self.steps), sorted(src))
        for seq_id, seq in src.items():
            got = self.steps[seq_id]
            self.filled(got["t"], seq_id)
            self.filled(got["v"], seq_id)
            self.assertNotEqual(got["v"], seq["verdict"], seq_id)
            self.assertEqual(placeholders(got["v"]), placeholders(seq["verdict"]), seq_id)
            for short, long_key in (("dl", "driveLimit"), ("si", "stopIf")):
                self.assertEqual(short in got, long_key in seq, "%s.%s" % (seq_id, long_key))
                if short in got:
                    self.filled(got[short], "%s.%s" % (seq_id, short))
            self.assertEqual(len(got["s"]), len(seq["steps"]), seq_id)
            for i, (step, tr) in enumerate(zip(seq["steps"], got["s"])):
                where = "%s step %d" % (seq_id, i + 1)
                self.pair(tr, 2, where)
                self.assertNotEqual(tr[1], step["d"], where)
                self.assertEqual(placeholders(tr[0]), placeholders(step["t"]), where)
                self.assertEqual(placeholders(tr[1]), placeholders(step["d"]), where)

    def test_safety_wording_is_kept(self):
        # The radiator-cap and fuse rules must survive translation as real sentences, not blanks.
        overheat = self.steps["overheat"]
        self.assertGreater(len(overheat["v"]), 20)
        self.assertGreater(len(self.content["fuseSwapWarning"]), 20)
        self.assertNotEqual(self.content["fuseSwapWarning"], CONTENT["fuseSwapWarning"])
        self.assertNotEqual(self.content["hvGuard"]["text"], CONTENT["hvGuard"]["text"])

    def test_native_script_is_used(self):
        pattern = SCRIPT.get(self.lang)
        if not pattern:
            self.skipTest("Latin-script language")
        for seq_id, seq in self.steps.items():
            self.assertRegex(seq["v"], pattern, seq_id)
            for step in seq["s"]:
                self.assertRegex(step[0], pattern, seq_id)
                self.assertRegex(step[1], pattern, seq_id)
        for part in self.content["parts"].values():
            self.assertRegex(part[1], pattern)
        for key in ("p1.lede", "verdict.pending", "status.step1"):
            self.assertRegex(self.ui[key], pattern, key)

    # ---- vehicle data
    def test_every_fuse_circuit_has_a_name(self):
        names = set()
        tpl = VEHICLES["fuseTemplates"]
        for box in ("ENGINE_BAY", "CABIN_MICU"):
            names.update(entry[0] for entry in tpl[box])
            for group in ("HV", "PLUG", "EV"):
                names.update(entry[0] for entry in tpl[group][box])
        self.assertEqual(len(names), 85)
        self.assertEqual(sorted(names - set(self.vehicles["circuits"])), [])
        self.assertEqual(sorted(set(self.vehicles["circuits"]) - names), [])
        for name, value in self.vehicles["circuits"].items():
            self.filled(value, name)

    def test_generation_notes_and_names(self):
        keys = {"%s|%s" % (g["model"], g["code"]) for g in VEHICLES["generations"]}
        self.assertEqual(sorted(keys - set(self.vehicles["notes"])), [])
        self.assertEqual(sorted(set(self.vehicles["notes"]) - keys), [])
        for key, value in self.vehicles["notes"].items():
            self.filled(value, key)
        self.assertEqual(placeholders(self.vehicles["gen"]), ["n"])
        self.filled(self.vehicles["genNA"], "genNA")
        for word in ("Sedan", "Hatchback", "Minivan", "Pickup", "Gas", "Hybrid", "Plug-In Hybrid", "Electric",
                     "Fuel Cell (hydrogen)", "non-US", "select markets", "Single-motor 2WD", "Dual-motor AWD"):
            self.filled(self.vehicles["variantWords"].get(word), word)

    def test_fuse_box_text(self):
        v, src = self.vehicles, VEHICLES["boxText"]
        english_titles = {src["ENGINE_BAY"]["title"], src["ENGINE_BAY"]["title_ev"], src["CABIN_MICU"]["title"], src["CABIN_MICU"]["title_a"]}
        self.assertEqual(set(v["boxTitles"]), english_titles)
        for box in ("ENGINE_BAY", "CABIN_MICU"):
            self.pair(v["boxLocation"][box], 2, box)
            self.assertNotEqual(v["boxLocation"]["CABIN_MICU"][0], v["boxLocation"]["CABIN_MICU"][1])
            self.assertEqual(len(v["boxAccess"][box]), len(src[box]["access_steps"]))
            for step in v["boxAccess"][box]:
                self.filled(step, box)
        self.assertEqual(sorted(v["slotNotes"]), sorted(VEHICLES["slotNotes"]))
        self.assertEqual(placeholders(v["fittedOn"]), ["list"])


class TestHindi(PackTests, unittest.TestCase):
    lang = "hi"


class TestGerman(PackTests, unittest.TestCase):
    lang = "de"


class TestFrench(PackTests, unittest.TestCase):
    lang = "fr"


class TestJapanese(PackTests, unittest.TestCase):
    lang = "ja"


if __name__ == "__main__":
    unittest.main(verbosity=2)
