#!/usr/bin/env python3
"""Nightly Hermes trigger for the long-running Capacities Flatpak build.

The actual build runs in the background on aurora because Hermes cron jobs
have a three-minute hard limit. This script only checks whether a release is
needed and starts the host builder through the forced-command SSH key.
"""

from __future__ import annotations

import re
import subprocess
import sys
import urllib.request
from pathlib import Path

FEED_URL = "https://2vks4.upcloudobjects.com/capacities-desktop-app/latest-linux.yml"
PAGES_URL = "https://brent-holden.github.io/capacities-flatpak"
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


def main() -> None:
    metadata = fetch(FEED_URL).decode("utf-8")
    version_match = re.search(r"^version:\s*([0-9][^\s]*)\s*$", metadata, re.MULTILINE)
    if not version_match:
        raise RuntimeError("could not read version from latest-linux.yml")
    version = version_match.group(1)
    asset_name = f"Capacities-{version}-x86_64.flatpak"
    marker = BUNDLE_DIR / f".{asset_name}.complete"

    try:
        pages_version = fetch(
            f"{PAGES_URL}/version.txt", timeout=30
        ).decode("utf-8").strip()
    except Exception:
        pages_version = None
    if pages_version == version or marker.is_file():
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