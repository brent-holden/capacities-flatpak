# capacities-flatpak

Nightly Capacities Flatpak packaging, driven by Hermes instead of GitHub
Actions.

Capacities has no Flathub package. This project takes the official Linux
AppImage, verifies it against Capacities' Electron update feed, wraps it in a
Flatpak, and publishes a single-file `.flatpak` bundle to a private GitHub
Release.

The repository is private so the packaged application is not publicly
redistributed.

## Flow

1. A nightly Hermes cron job runs `scripts/capacities_build_trigger.py` at
   03:17 America/New_York. It reads
   `https://2vks4.upcloudobjects.com/capacities-desktop-app/latest-linux.yml`
   and exits silently if the GitHub Release already has that version.
2. If a build is needed, it connects to aurora's host OS through a dedicated
   forced-command SSH key and starts `scripts/capacities_flatpak_build.py`
   in the background. Hermes cron jobs have a three-minute limit, so the
   long build must not run inside the cron process.
3. The host builder downloads the AppImage, checks its published SHA-512,
   builds the Flatpak, and creates a `.flatpak` bundle plus a `.complete`
   marker in the shared `hermes-data` volume.
4. A second Hermes cron job runs `scripts/capacities_release.py` every 15
   minutes. It stays silent until the marker exists, then uploads the bundle
   to the GitHub Release and posts the release URL to Slack.

No GitHub Actions are involved, and the laptop does not need to be online.

## Install a release

Download the `.flatpak` asset from the private GitHub Release, then:

```sh
flatpak install --user ./Capacities-<version>-x86_64.flatpak
flatpak run io.capacities.app
```

Or with the GitHub CLI:

```sh
gh release download --repo brent-holden/capacities-flatpak --pattern '*.flatpak'
flatpak install --user ./Capacities-<version>-x86_64.flatpak
```

## Update behavior

These are single-file bundles, not a hosted OSTree repository. Installing a
new release is a manual `flatpak install` step. A GitHub Pages Flatpak
repository can be added later if automatic `flatpak update` support is
wanted.

## Files

- `scripts/capacities_build_trigger.py` - nightly Hermes job that starts the
  background build. Reads a GitHub token from
  `/opt/data/capacities/github-token` on the Hermes volume, with
  `GITHUB_TOKEN` as a fallback. No token is stored in this repository.
- `scripts/capacities_release.py` - short Hermes publish job that uploads a
  completed bundle to GitHub Releases.
- `scripts/capacities_flatpak_build.py` - host-side builder. Uses the
  `flatpak` and `flatpak-builder` packages on aurora.
- `scripts/capacities_flatpak_build_async.sh` - forced-command wrapper that
  starts the host build in the background and returns immediately.
- `hermes/cron-job.json` - the Hermes schedules and delivery settings.

## Host setup

The host builder runs as `brent` on aurora. Its workspace is the host path of
the `hermes-data` volume:

```text
/opt/nomad/volumes/7d7e8e61-9e7f-7dbf-7eb4-a6aaf4069161/capacities-flatpak
```

The same directory is visible in the Hermes container as:

```text
/opt/data/capacities-flatpak
```

The forced-command SSH key only permits the background build wrapper. Hermes
cannot use it for a general shell on aurora. Install the wrapper alongside the
builder:

```sh
install -m755 scripts/capacities_flatpak_build_async.sh \
  ~/.local/bin/capacities-flatpak-build-async
```

Required host packages:

```sh
sudo dnf install flatpak flatpak-builder
flatpak --user remote-add --if-not-exists flathub \
  https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak --user install -y flathub org.freedesktop.Platform//25.08
```

## Sandbox permissions

The wrapper grants network access, Wayland/X11, graphics acceleration,
notifications, and access to Documents and Downloads. It is an unofficial
local package, not a Flathub release.