#!/usr/bin/env python3
"""Package the project's source into one zip, ready to upload to GitHub.

Run:   python3 scripts/package_zip.py            -> web/download/hondacare-3d.zip
       python3 scripts/package_zip.py out.zip    -> anywhere else

What goes in: everything needed to run, test and host the project (server.py, web/, data/, tests/, api/, scripts/, package files).
What stays out, on purpose:
  - .env and the "env" block of vercel.json: they hold this deployment's database address and keys, which must never be published.
    The zip carries a vercel.json without them and a .env.example that names the variables to set instead.
  - anything generated or downloaded: node_modules/, dist/, db/*.db, __pycache__/, and this zip itself;
  - files that belong to the preview platform, not to the project.
Before the zip is written every text file in it is scanned, and packaging stops if anything that looks like a key is found.
The zip is byte-for-byte reproducible: the same source always gives the same file.
"""
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOP = "hondacare-3d"                                   # the one folder the zip unpacks into
DEFAULT_OUT = ROOT / "web" / "download" / "hondacare-3d.zip"

INCLUDE_FILES = ["server.py", "package.json", "package-lock.json", "vite.config.js", ".gitignore"]
INCLUDE_DIRS = ["web", "data", "tests", "api", "scripts"]
SKIP_DIR_NAMES = {"node_modules", "dist", "__pycache__", ".git", ".vercel"}
SKIP_PATHS = {"web/download", "scripts/preview-picker.html"}
SKIP_SUFFIXES = (".pyc", ".db", ".zip")
TEXT_SUFFIXES = {".py", ".js", ".mjs", ".json", ".html", ".css", ".svg", ".md", ".txt", ".example", ""}

ENV_EXAMPLE = """# Copy to .env and fill in. Only the hosted copy (the api/ folder on Vercel) needs these;
# the local version (python3 server.py) needs none of them.
NEXT_PUBLIC_SUPABASE_URL=
SUPABASE_SERVICE_ROLE_KEY=
"""

# Things that must never appear in a published file: signed tokens, a project's own database address, an OAuth client id.
SECRET_PATTERNS = [
    ("signed token (JWT)", re.compile(r"eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}")),
    ("Supabase project address", re.compile(r"[a-z0-9]{16,}\.supabase\.co")),
    ("Google OAuth client id", re.compile(r"[0-9]{6,}-[a-z0-9]{20,}\.apps\.googleusercontent\.com")),
    ("Supabase secret key", re.compile(r"\bsb_secret_[A-Za-z0-9_-]{10,}|\bsbp_[A-Za-z0-9]{20,}")),
]


def source_files():
    """(path inside the zip, bytes) for every file to publish, in a fixed order."""
    out = []
    for name in INCLUDE_FILES:
        path = ROOT / name
        if path.is_file():
            out.append((name, path.read_bytes()))
    for folder in INCLUDE_DIRS:
        for path in sorted((ROOT / folder).rglob("*")):
            rel = path.relative_to(ROOT).as_posix()
            if not path.is_file() or any(part in SKIP_DIR_NAMES for part in path.parts) or rel.endswith(SKIP_SUFFIXES):
                continue
            if any(rel == skip or rel.startswith(skip + "/") for skip in SKIP_PATHS):
                continue
            out.append((rel, path.read_bytes()))
    # vercel.json without this deployment's settings, and a template naming the variables to supply instead
    vercel = {}
    if (ROOT / "vercel.json").is_file():
        vercel = {k: v for k, v in json.loads((ROOT / "vercel.json").read_text(encoding="utf-8")).items() if k != "env"}
    out.append(("vercel.json", (json.dumps(vercel, indent=2) + "\n").encode("utf-8")))
    out.append((".env.example", ENV_EXAMPLE.encode("utf-8")))
    return sorted(out)


def find_secrets(files):
    """[(file, what)] for anything key-like in the text files, plus any literal value taken from a local .env."""
    known = []
    env = ROOT / ".env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
            value = line.partition("=")[2].strip().strip("\"'")
            if len(value) >= 16:
                known.append(value)
    found = []
    for rel, data in files:
        if Path(rel).suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = data.decode("utf-8", errors="replace")
        for what, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                found.append((rel, what))
        if any(value in text for value in known):
            found.append((rel, "a value from the local .env file"))
    return found


def build(out_path=None):
    """Write the zip (or return its bytes if out_path is None). Raises ValueError if a key would be published."""
    files = source_files()
    secrets = find_secrets(files)
    if secrets:
        raise ValueError("refusing to package: " + "; ".join("%s contains %s" % pair for pair in secrets))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel, data in files:
            info = zipfile.ZipInfo("%s/%s" % (TOP, rel), date_time=(2026, 1, 1, 0, 0, 0))   # fixed stamp: same source, same zip
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if rel in ("server.py", "scripts/package_zip.py") else 0o644) << 16
            zf.writestr(info, data)
    data = buf.getvalue()
    if out_path is not None:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
    return data, files


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    out = Path(argv[0]) if argv else DEFAULT_OUT
    data, files = build(out)
    print("%s  (%d files, %.0f KB)" % (out, len(files), len(data) / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())
