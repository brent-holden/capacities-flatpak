#!/usr/bin/env python3
"""Nightly Hermes trigger for the long-running Capacities Flatpak build.

The actual build runs in the background on aurora because Hermes cron jobs
have a three-minute hard limit. This script only checks whether a release is
needed and starts the host builder through the forced-command SSH key.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

FEED_URL = "https://2vks4.upcloudobjects.com/capacities-desktop-app/latest-linux.yml"
GITHUB_REPO = "brent-holden/capacities-flatpak"
TOKEN_FILE = Path("/opt/data/capacities/github-token")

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


def github_release(version: str, token: str) -> dict | None:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{GITHUB_REPO}/releases/tags/v{version}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "capacities-flatpak-hermes",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"GitHub release check failed: {error.code} {detail}"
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

    release = github_release(version, token)
    if release and any(
        asset.get("name") == asset_name for asset in release.get("assets", [])
    ):
        return

    build = subprocess.run(
        SSH_BUILD_COMMAND,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=30,
    )
    if build.returncode != 0:
        raise RuntimeError(
            f"could not start host build ({build.returncode}):\n{build.stdout}"
        )

    print(f"Started Capacities {version} Flatpak build on aurora")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Capacities Flatpak build trigger failed: {error}", file=sys.stderr)
        sys.exit(1)