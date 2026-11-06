"""Publish this directory to Netlify through the deploy API.

Deliberately does not shell out to netlify-cli: installing it costs roughly
half a minute of CI time on every 15-minute run, and all we need is the
three-step digest deploy.

  1. POST the manifest of {path: sha1}
  2. Netlify answers with the shas it does not already hold
  3. PUT only those files

Unchanged files are deduplicated server-side, so a routine run that only
touches data.json uploads one file.

Needs NETLIFY_AUTH_TOKEN and NETLIFY_SITE_ID in the environment.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
API = "https://api.netlify.com/api/v1"

# Only these are served. Everything else (the Python, the workflows) stays in
# the repo and off the site.
INCLUDE_SUFFIX = {".html", ".json", ".css", ".js", ".svg", ".png", ".ico",
                  ".webmanifest", ".txt", ".toml"}
EXCLUDE_NAMES = {"requirements.txt"}
EXCLUDE_DIRS = {".git", ".github", "__pycache__", ".netlify", "node_modules"}


def build_stamp() -> str:
    """A publish-time identifier baked into the HTML.

    Reviewers kept reporting on builds older than the one they meant to read,
    and there is no way to tell from the outside which version a fetch
    returned. This makes that visible without running any JavaScript.
    """
    import subprocess
    sha = "nogit"
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                           cwd=ROOT, capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            sha = r.stdout.strip()
    except Exception:                                          # noqa: BLE001
        pass
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ") + " · " + sha


def stamp_html(path: Path, stamp: str) -> bytes:
    """Substitute the build token, in memory only; the source keeps __BUILD__."""
    b = path.read_bytes()
    if path.suffix.lower() == ".html" and b"__BUILD__" in b:
        b = b.replace(b"__BUILD__", stamp.encode("utf-8"))
    return b


def collect() -> dict[str, Path]:
    out: dict[str, Path] = {}
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        if any(part in EXCLUDE_DIRS for part in p.relative_to(ROOT).parts):
            continue
        if p.suffix.lower() not in INCLUDE_SUFFIX or p.name in EXCLUDE_NAMES:
            continue
        out["/" + p.relative_to(ROOT).as_posix()] = p
    return out


def main() -> int:
    token = os.environ.get("NETLIFY_AUTH_TOKEN")
    site = os.environ.get("NETLIFY_SITE_ID")
    if not token or not site:
        print("NETLIFY_AUTH_TOKEN and NETLIFY_SITE_ID must be set",
              file=sys.stderr)
        return 2

    files = collect()
    if "/index.html" not in files:
        print("refusing to deploy: no index.html", file=sys.stderr)
        return 2
    # A missing research.json would render the page half-empty; better to
    # fail the run loudly than to publish a broken dashboard.
    if "/research.json" not in files:
        print("refusing to deploy: research.json missing", file=sys.stderr)
        return 2

    stamp = build_stamp()
    blobs = {k: stamp_html(p, stamp) for k, p in files.items()}
    digests = {k: hashlib.sha1(b).hexdigest() for k, b in blobs.items()}
    print(f"build stamp: {stamp}")
    print(f"{len(digests)} file(s) in the manifest")

    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {token}"

    r = s.post(f"{API}/sites/{site}/deploys",
               json={"files": digests, "draft": False}, timeout=60)
    if r.status_code >= 400:
        print(f"deploy create failed {r.status_code}: {r.text[:400]}",
              file=sys.stderr)
        return 1
    dep = r.json()
    need = set(dep.get("required") or [])
    print(f"deploy {dep['id']}: {len(need)} file(s) to upload")

    by_sha: dict[str, list[str]] = {}
    for path, sha in digests.items():
        by_sha.setdefault(sha, []).append(path)

    for sha in need:
        for path in by_sha.get(sha, []):
            body = blobs[path]
            for attempt in range(3):
                u = s.put(f"{API}/deploys/{dep['id']}/files{path}",
                          data=body,
                          headers={"Content-Type": "application/octet-stream"},
                          timeout=120)
                if u.status_code < 400:
                    print(f"  uploaded {path} ({len(body)} bytes)")
                    break
                print(f"  retry {path}: {u.status_code}", file=sys.stderr)
                time.sleep(2 * (attempt + 1))
            else:
                print(f"  FAILED {path}", file=sys.stderr)
                return 1

    for _ in range(40):
        st = s.get(f"{API}/deploys/{dep['id']}", timeout=30).json()
        state = st.get("state")
        if state == "ready":
            print(f"live: {st.get('ssl_url') or st.get('url')}")
            return 0
        if state == "error":
            print(f"deploy errored: {st.get('error_message')}", file=sys.stderr)
            return 1
        time.sleep(3)
    print("timed out waiting for the deploy to go ready", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
