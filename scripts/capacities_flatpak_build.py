#!/usr/bin/env python3
"""Build the latest Capacities AppImage into a single-file Flatpak bundle.

This runs on aurora as the brent user, triggered by Hermes over a forced-
command SSH key. The workspace is the hermes-data host volume, so the Hermes
container sees the resulting bundle at /opt/data/capacities-flatpak/dist/.

The AppImage is accepted only when its SHA-512 matches Capacities'
official latest-linux.yml feed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

FEED_URL = "https://2vks4.upcloudobjects.com/capacities-desktop-app/latest-linux.yml"
DOWNLOAD_BASE = "https://2vks4.upcloudobjects.com/capacities-desktop-app/"
APP_ID = "io.capacities.app"
RUNTIME_VERSION = "25.08"

# Host path of the hermes-data volume on aurora. In the Hermes container this
# same directory is /opt/data/capacities-flatpak.
WORK = Path("/opt/nomad/volumes/7d7e8e61-9e7f-7dbf-7eb4-a6aaf4069161/capacities-flatpak")
DIST = WORK / "dist"

DESKTOP_FILE = """[Desktop Entry]
Name=Capacities
Comment=Capacities note-taking
Exec=capacities --disable-dev-shm-usage %U
Terminal=false
Type=Application
Icon=io.capacities.app
StartupWMClass=io.capacities.app
MimeType=x-scheme-handler/capacities;
Categories=Education;Office;
"""

MANIFEST = f"""app-id: {APP_ID}
runtime: org.freedesktop.Platform
runtime-version: '{RUNTIME_VERSION}'
sdk: org.freedesktop.Platform
command: capacities
finish-args:
  - --share=ipc
  - --share=network
  - --socket=fallback-x11
  - --socket=wayland
  - --device=dri
  - --talk-name=org.freedesktop.Notifications
  - --filesystem=xdg-documents
  - --filesystem=xdg-download
modules:
  - name: capacities
    buildsystem: simple
    build-commands:
      - mkdir -p /app/lib/capacities /app/bin
      - cp -a . /app/lib/capacities/
      - ln -s ../lib/capacities/AppRun /app/bin/capacities
      - install -Dm644 /app/lib/capacities/usr/share/icons/hicolor/scalable/apps/capacities.svg /app/share/icons/hicolor/scalable/apps/io.capacities.app.svg
      - install -Dm644 /app/lib/capacities/io.capacities.app.desktop /app/share/applications/io.capacities.app.desktop
    sources:
      - type: dir
        path: squashfs-root
      - type: file
        path: io.capacities.app.desktop
"""


def fetch(url: str, timeout: int = 120) -> bytes:
    request = urllib.request.Request(
        url, headers={"User-Agent": "capacities-flatpak-builder"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def run_quiet(command: list[str], **kwargs) -> None:
    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        **kwargs,
    )
    if result.returncode != 0:
        print(result.stdout, file=sys.stderr)
        raise SystemExit(result.returncode)


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(parents=True, exist_ok=True)

    metadata = fetch(FEED_URL).decode("utf-8")
    version_match = re.search(r"^version:\s*([0-9][^\s]*)\s*$", metadata, re.MULTILINE)
    appimage_match = re.search(
        r"^  - url:\s*(\S+\.AppImage)\s*\n\s+sha512:\s*(\S+)\s*$",
        metadata,
        re.MULTILINE,
    )
    if not version_match or not appimage_match:
        raise SystemExit("could not parse Capacities latest-linux.yml")

    version = version_match.group(1)
    appimage_url = urllib.parse.urljoin(DOWNLOAD_BASE, appimage_match.group(1))
    expected_sha512 = appimage_match.group(2)
    bundle = DIST / f"Capacities-{version}-x86_64.flatpak"
    marker = DIST / f".{bundle.name}.complete"

    if bundle.is_file():
        marker.write_text(json.dumps({"version": version, "bundle": str(bundle)}))
        print(json.dumps({"version": version, "bundle": str(bundle), "rebuilt": False}))
        return

    appimage_data = fetch(appimage_url)
    actual_sha512 = base64.b64encode(
        hashlib.sha512(appimage_data).digest()
    ).decode("ascii")
    if actual_sha512 != expected_sha512:
        raise SystemExit(
            f"SHA-512 mismatch for {appimage_url}: "
            f"expected {expected_sha512}, got {actual_sha512}"
        )

    appimage = WORK / f"Capacities-{version}.AppImage"
    appimage.write_bytes(appimage_data)
    appimage.chmod(0o755)

    shutil.rmtree(WORK / "squashfs-root", ignore_errors=True)
    run_quiet([str(appimage), "--appimage-extract"], cwd=WORK)

    (WORK / "io.capacities.app.desktop").write_text(DESKTOP_FILE)
    (WORK / "io.capacities.app.yml").write_text(MANIFEST)

    run_quiet(
        [
            "flatpak-builder",
            "--user",
            "--disable-rofiles-fuse",
            "--force-clean",
            f"--state-dir={WORK / '.flatpak-builder'}",
            f"--repo={WORK / 'repo'}",
            str(WORK / "build"),
            str(WORK / "io.capacities.app.yml"),
        ],
        cwd=WORK,
    )
    run_quiet(
        [
            "flatpak",
            "build-bundle",
            "--runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo",
            str(WORK / "repo"),
            str(bundle),
            APP_ID,
            "master",
        ],
        cwd=WORK,
    )

    marker.write_text(json.dumps({"version": version, "bundle": str(bundle)}))
    print(json.dumps({"version": version, "bundle": str(bundle), "rebuilt": True}))


if __name__ == "__main__":
    main()