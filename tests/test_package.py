"""The GitHub zip: complete enough to run, and free of this deployment's keys.  Run:  python3 -m unittest discover -s tests -v"""
import io
import json
import os
import sys
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import package_zip  # noqa: E402


class TestPackage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, _ = package_zip.build(None)
        cls.zip = zipfile.ZipFile(io.BytesIO(cls.data))
        cls.names = cls.zip.namelist()

    def test_unpacks_into_one_folder_with_everything_needed_to_run(self):
        self.assertTrue(all(n.startswith("hondacare-3d/") for n in self.names))
        for needed in ("server.py", "web/index.html", "web/styles.css", "web/js/app.js", "web/js/viewer3d.js", "web/js/fusebox3d.js", "web/js/i18n.js", "web/i18n/hi/ui.json",
                       "web/fonts/barlow-400.woff2", "web/favicon.svg", "data/vehicles.json", "data/content.json", "tests/test_app.py", "tests/test_i18n.py", "tests/e2e_browser.py",
                       "api/mode.js", "api/models.js", "api/db-client.js", "scripts/build-static.mjs", "scripts/package_zip.py", "package.json", ".gitignore", ".env.example", "vercel.json"):
            self.assertIn("hondacare-3d/" + needed, self.names, needed)

    def test_nothing_generated_or_private_is_included(self):
        for name in self.names:
            rel = name[len("hondacare-3d/"):]
            self.assertNotEqual(rel, ".env", name)
            for banned in ("node_modules/", "dist/", "__pycache__/", "web/download/", ".agon-env", ".vite-source-tags", "preview-picker"):
                self.assertNotIn(banned, rel, name)
            self.assertFalse(rel.endswith((".db", ".pyc", ".zip")), name)

    def test_no_keys_in_any_file(self):
        for name in self.names:
            text = self.zip.read(name).decode("utf-8", errors="replace")
            for what, pattern in package_zip.SECRET_PATTERNS:
                self.assertIsNone(pattern.search(text), "%s contains a %s" % (name, what))
        vercel = json.loads(self.zip.read("hondacare-3d/vercel.json"))
        self.assertNotIn("env", vercel)
        example = self.zip.read("hondacare-3d/.env.example").decode("utf-8")
        self.assertIn("SUPABASE_SERVICE_ROLE_KEY=\n", example)      # names only, no values
        self.assertIn("NEXT_PUBLIC_SUPABASE_URL=\n", example)

    def test_a_key_in_the_source_stops_the_packaging(self):
        # assembled here rather than written out, so that this file itself contains nothing key-shaped
        fake = ".".join(("ey" + "J" + "hbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9", "ey" + "J" + "yb2xlIjoic2VydmljZV9yb2xlIn0", "c2lnbmF0dXJlLXBsYWNlaG9sZGVy"))
        files = [("api/leak.js", ("const key = '%s';" % fake).encode("utf-8")), ("web/ok.js", b"const fine = 1;")]
        self.assertEqual(package_zip.find_secrets(files), [("api/leak.js", "signed token (JWT)")])

    def test_the_zip_offered_for_download_is_current(self):
        """The site's Download button serves web/download/hondacare-3d.zip; it must be the zip of the source as it is now."""
        if not os.path.exists(str(package_zip.DEFAULT_OUT)):
            self.skipTest("no zip built in this copy (run: python3 scripts/package_zip.py)")
        with open(str(package_zip.DEFAULT_OUT), "rb") as fh:
            self.assertEqual(fh.read(), self.data, "web/download/hondacare-3d.zip is out of date: run python3 scripts/package_zip.py")

    def test_same_source_gives_the_same_zip(self):
        again, _ = package_zip.build(None)
        self.assertEqual(again, self.data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
