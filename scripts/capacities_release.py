#!/usr/bin/env python3
"""Publish a completed Capacities Flatpak bundle to GitHub Releases.

This runs inside the Hermes container as the hermes user, every few minutes.
It is deliberately short: the long build runs in the background on aurora
and writes a .complete marker next to the finished bundle. This script stays
silent until both the bundle and marker exist.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

FEED_URL = "https://2vks4.upcloudobjects.com/capacities-desktop-app/latest-linux.yml"
GITHUB_REPO = "brent-holden/capacities-flatpak"
PAGES_URL = "https://brent-holden.github.io/capacities-flatpak"
BUNDLE_DIR = Path("/opt/data/capacities-flatpak/dist")
TOKEN_FILE = Path("/opt/data/capacities/github-token")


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

    token = TOKEN_FILE.read_text().strip() if TOKEN_FILE.is_file() else ""
    token = token or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError(
            "no GitHub token in /opt/data/capacities/github-token "
            "or GITHUB_TOKEN"
        )

    release = github_api(
        f"/repos/{GITHUB_REPO}/releases/tags/v{version}", token
    )
    if release and any(
        asset.get("name") == asset_name for asset in release.get("assets", [])
    ):
        return

    bundle = BUNDLE_DIR / asset_name
    marker = BUNDLE_DIR / f".{asset_name}.complete"
    if not bundle.is_file() or not marker.is_file():
        return

    try:
        published_version = fetch(
            f"{PAGES_URL}/version.txt", timeout=30
        ).decode("utf-8").strip()
    except Exception as error:
        raise RuntimeError(
            f"GitHub Pages is not serving the Flatpak repository yet: {error}"
        ) from error
    if published_version != version:
        raise RuntimeError(
            f"GitHub Pages still advertises {published_version!r}, "
            f"expected {version!r}"
        )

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
        f"{PAGES_URL}/capacities.flatpakref"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Capacities Flatpak release failed: {error}", file=sys.stderr)
        sys.exit(1)