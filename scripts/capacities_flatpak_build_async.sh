#!/usr/bin/env bash
# Start the host build in the background and return immediately.
#
# Hermes cron jobs have a three-minute hard limit, while a clean bundle
# build takes longer. The build writes a .complete marker next to the
# bundle when it finishes; the publisher job watches for that marker.
set -euo pipefail

WORK=/opt/nomad/volumes/7d7e8e61-9e7f-7dbf-7eb4-a6aaf4069161/capacities-flatpak
mkdir -p "$WORK"

exec 9>"$WORK/.build.lock"
if ! flock -n 9; then
    exit 0
fi

nohup /home/brent/.local/bin/capacities-flatpak-build \
    >"$WORK/build.log" 2>&1 </dev/null &
