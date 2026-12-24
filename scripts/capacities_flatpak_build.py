#!/usr/bin/env python3
"""Build and publish the latest Capacities AppImage as a Flatpak.

This runs on aurora as the brent user, triggered by Hermes over a forced-
command SSH key. The workspace is the hermes-data host volume, so the Hermes
container sees the resulting bundle at /opt/data/capacities-flatpak/dist/.

The AppImage is accepted only when its SHA-512 matches Capacities'
official latest-linux.yml feed. The published Flatpak repository is signed
with the dedicated key in the hermes-data volume.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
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
GITHUB_REPO = "brent-holden/capacities-flatpak"
PAGES_URL = "https://brent-holden.github.io/capacities-flatpak"

# Host path of the hermes-data volume on aurora. In the Hermes container this
# same directory is /opt/data/capacities-flatpak.
VOLUME = Path("/opt/nomad/volumes/7d7e8e61-9e7f-7dbf-7eb4-a6aaf4069161")
WORK = VOLUME / "capacities-flatpak"
DIST = WORK / "dist"
PAGES = WORK / "pages"
GNUPGHOME = VOLUME / "capacities" / "gnupg"
KEY_ID_FILE = VOLUME / "capacities" / "gnupg-key-id"
TOKEN_FILE = VOLUME / "capacities" / "github-token"

os.environ["GNUPGHOME"] = str(GNUPGHOME)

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


def github_url() -> str:
    token = TOKEN_FILE.read_text().strip()
    if not token:
        raise RuntimeError(f"{TOKEN_FILE} is empty")
    return (
        f"https://x-access-token:{urllib.parse.quote(token, safe='')}"
        f"@github.com/{GITHUB_REPO}.git"
    )


def write_pages_metadata(version: str, key_id: str) -> None:
    keydata = subprocess.check_output(["gpg", "--export", key_id])
    key_b64 = base64.b64encode(keydata).decode("ascii")
    homepage = f"https://github.com/{GITHUB_REPO}"

    (PAGES / "capacities.flatpakrepo").write_text(
        f"""[Flatpak Repo]
Title=Capacities
Url={PAGES_URL}/repo/
Homepage={homepage}
Comment=Unofficial Capacities Flatpak repository
DefaultBranch=master
GPGKey={key_b64}
"""
    )
    (PAGES / "capacities.flatpakref").write_text(
        f"""[Flatpak Ref]
Name={APP_ID}
Branch=master
Title=Capacities
Url={PAGES_URL}/repo/
SuggestRemoteName=capacities
Homepage={homepage}
RuntimeRepo=https://dl.flathub.org/repo/flathub.flatpakrepo
IsRuntime=false
GPGKey={key_b64}
"""
    )
    (PAGES / "version.txt").write_text(f"{version}\n")
    (PAGES / ".nojekyll").write_text("")
    (PAGES / "index.html").write_text(
        f"""<!doctype html>
<meta charset="utf-8">
<title>Capacities Flatpak</title>
<h1>Capacities Flatpak</h1>
<p>Unofficial Flatpak packaging of Capacities {version}.</p>
<p>Install it, and receive updates through <code>flatpak update</code>:</p>
<pre>flatpak install --user {PAGES_URL}/capacities.flatpakref</pre>
<p>Source and release notes: <a href="{homepage}">{homepage}</a></p>
"""
    )


def publish_pages(version: str, key_id: str) -> None:
    if PAGES.exists():
        shutil.rmtree(PAGES)
    PAGES.mkdir(parents=True)

    remote = github_url()
    has_pages = (
        subprocess.run(
            ["git", "ls-remote", "--exit-code", remote, "gh-pages"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )
    if has_pages:
        run_quiet(
            [
                "git",
                "clone",
                "--quiet",
                "--branch",
                "gh-pages",
                "--single-branch",
                "--depth",
                "1",
                remote,
                str(PAGES),
            ]
        )
    else:
        run_quiet(["git", "init", "--quiet", "-b", "gh-pages", str(PAGES)])
        run_quiet(["git", "-C", str(PAGES), "remote", "add", "origin", remote])

    repo = PAGES / "repo"
    if not repo.exists():
        run_quiet(["ostree", "init", "--mode=archive-z2", f"--repo={repo}"])
    for directory in ("refs/remotes", "refs/mirrors", "tmp", "extensions"):
        (repo / directory).mkdir(parents=True, exist_ok=True)

    run_quiet(
        [
            "flatpak",
            "build-commit-from",
            f"--gpg-sign={key_id}",
            f"--src-repo={WORK / 'repo'}",
            f"--subject=Capacities {version}",
            str(repo),
            f"app/{APP_ID}/x86_64/master",
        ]
    )
    run_quiet(
        [
            "flatpak",
            "build-update-repo",
            f"--gpg-sign={key_id}",
            "--generate-static-deltas",
            "--prune",
            "--prune-depth=3",
            "--title=Capacities",
            f"--homepage=https://github.com/{GITHUB_REPO}",
            "--default-branch=master",
            str(repo),
        ]
    )

    write_pages_metadata(version, key_id)

    run_quiet(["git", "-C", str(PAGES), "config", "user.name", "Capacities Flatpak Builder"])
    run_quiet(
        [
            "git",
            "-C",
            str(PAGES),
            "config",
            "user.email",
            "capacities-flatpak@localhost",
        ]
    )
    run_quiet(["git", "-C", str(PAGES), "checkout", "--quiet", "--orphan", "gh-pages-new"])
    run_quiet(["git", "-C", str(PAGES), "add", "-A"])
    run_quiet(
        [
            "git",
            "-C",
            str(PAGES),
            "commit",
            "--quiet",
            "-m",
            f"Flatpak repository: Capacities {version}",
        ]
    )
    run_quiet(["git", "-C", str(PAGES), "branch", "--quiet", "-M", "gh-pages"])
    run_quiet(["git", "-C", str(PAGES), "push", "--quiet", "--force", "origin", "gh-pages"])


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
    key_id = KEY_ID_FILE.read_text().strip()

    if not bundle.is_file():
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

    publish_pages(version, key_id)
    marker.write_text(json.dumps({"version": version, "bundle": str(bundle)}))
    print(json.dumps({"version": version, "bundle": str(bundle), "published": True}))


if __name__ == "__main__":
    main()