#!/usr/bin/env python3
"""Hermes cron entry point: build and publish a new Capacities Flatpak.

Runs inside the Hermes container as the hermes user. It checks Capacities'
official Electron feed, asks aurora's host Flatpak builder to produce a
single-file bundle when GitHub does not have that release yet, then uploads
the bundle to a private GitHub Release.

Empty output means there was nothing to do. Any output is delivered by
Hermes to the configured destination.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

FEED_URL = "https://2vks4.upcloudobjects.com/capacities-desktop-app/latest-linux.yml"
GITHUB_REPO = "brent-holden/capacities-flatpak"
BUNDLE_DIR = Path("/opt/data/capacities-flatpak/dist")

SSH_BUILD_COMMAND = [
    "ssh",
    "-T",
    "-i",
    "/opt/data/capacities/ssh/id_ed25519",
    "-o",
    "IdentitiesOnly=yes",
    "-o",
    "BatchMode=yes",
    "-o",
    "ConnectTimeout=10",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "UserKnownHostsFile=/opt/data/capacities/ssh/known_hosts",
    "brent@192.168.0.11",
]


def fetch(url: str, timeout: int = 60) -> bytes:
    request = urllib.request.Request(
        url, headers={"User-Agent": "capacities-flatpak-hermes"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def github_api(
    path_or_url: str,
    token: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
    raw_body: bytes | None = None,
    content_type: str = "application/json",
) -> dict | None:
    url = (
        path_or_url
        if path_or_url.startswith("https://")
        else f"https://api.github.com{path_or_url}"
    )
    body = raw_body
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "capacities-flatpak-hermes",
            "Content-Type": content_type,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            response_body = response.read()
            return json.loads(response_body) if response_body else {}
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"GitHub API {method} {url} failed: {error.code} {detail}"
        ) from error


def main() -> None:
    metadata = fetch(FEED_URL).decode("utf-8")
    version_match = re.search(r"^version:\s*([0-9][^\s]*)\s*$", metadata, re.MULTILINE)
    if not version_match:
        raise RuntimeError("could not read version from latest-linux.yml")
    version = version_match.group(1)
    asset_name = f"Capacities-{version}-x86_64.flatpak"

    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN is not set in the Hermes environment")

    release = github_api(
        f"/repos/{GITHUB_REPO}/releases/tags/v{version}", token
    )
    if release and any(
        asset.get("name") == asset_name for asset in release.get("assets", [])
    ):
        return

    build = subprocess.run(
        SSH_BUILD_COMMAND,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if build.returncode != 0:
        raise RuntimeError(
            f"host Flatpak build failed ({build.returncode}):\n{build.stdout}"
        )

    bundle = BUNDLE_DIR / asset_name
    if not bundle.is_file():
        raise RuntimeError(f"build completed but {bundle} does not exist")

    if release is None:
        release = github_api(
            f"/repos/{GITHUB_REPO}/releases",
            token,
            method="POST",
            payload={
                "tag_name": f"v{version}",
                "name": f"Capacities {version}",
                "body": (
                    f"Capacities {version} packaged as a Flatpak from the "
                    "official AppImage.\n\n"
                    "This is an unofficial local package, not a Flathub release."
                ),
                "draft": False,
                "prerelease": False,
            },
        )
    if release is None:
        raise RuntimeError("could not create GitHub release")

    upload_url = release["upload_url"].split("{", 1)[0]
    upload_url += "?" + urllib.parse.urlencode({"name": asset_name})
    github_api(
        upload_url,
        token,
        method="POST",
        raw_body=bundle.read_bytes(),
        content_type="application/octet-stream",
    )

    print(
        f"Capacities {version} Flatpak published: "
        f"https://github.com/{GITHUB_REPO}/releases/tag/v{version}"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Capacities Flatpak release failed: {error}", file=sys.stderr)
        sys.exit(1)