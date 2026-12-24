# capacities-flatpak

Nightly Capacities Flatpak packaging, driven by Hermes instead of GitHub
Actions.

Capacities has no Flathub package. This project takes the official Linux
AppImage, verifies it against Capacities' Electron update feed, wraps it in a
Flatpak, and publishes a signed Flatpak repository to GitHub Pages.

## Install

```sh
flatpak install --user https://brent-holden.github.io/capacities-flatpak/capacities.flatpakref
flatpak run io.capacities.app
```

Updates arrive through `flatpak update` or GNOME Software. The repository is
signed with a dedicated GPG key, and the `.flatpakref` carries its public key.

Single-file `.flatpak` bundles are also attached to GitHub Releases for
manual installs.

## Flow

1. A nightly Hermes cron job runs `scripts/capacities_build_trigger.py` at
   03:17 America/New_York. It reads
   `https://2vks4.upcloudobjects.com/capacities-desktop-app/latest-linux.yml`
   and exits silently if GitHub Pages is already current or the completed
   build marker exists.
2. If a build is needed, it connects to aurora's host OS through a dedicated
   forced-command SSH key and starts `scripts/capacities_flatpak_build.py`
   in the background. Hermes cron jobs have a three-minute limit, so the
   long build must not run inside the cron process.
3. The host builder downloads the AppImage, checks its published SHA-512,
   builds the Flatpak, and signs it. It then updates the OSTree repository
   on the `gh-pages` branch, writes the `.flatpakref`, and creates a
   single-file bundle in the shared `hermes-data` volume.
4. A second Hermes cron job runs `scripts/capacities_release.py` every 15
   minutes. It waits for the completed marker, verifies that GitHub Pages is
   serving the new version, uploads the bundle to GitHub Releases, and posts
   the `.flatpakref` URL to Slack.

No GitHub Actions are involved, and the laptop does not need to be online.

## Files

- `scripts/capacities_build_trigger.py` - nightly Hermes job that starts the
  background build. Reads a GitHub token from
  `/opt/data/capacities/github-token` on the Hermes volume, with
  `GITHUB_TOKEN` as a fallback. No token is stored in this repository.
- `scripts/capacities_release.py` - short Hermes publish job that verifies
  GitHub Pages and uploads a completed bundle to GitHub Releases.
- `scripts/capacities_flatpak_build.py` - host-side builder and GitHub Pages
  publisher. Uses the `flatpak` and `flatpak-builder` packages on aurora.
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

The repository signing key is a passphrase-less, sign-only GPG key in the
`hermes-data` volume at `capacities/gnupg`. Back it up; losing it means
clients will not trust future repository updates.

## Sandbox permissions

The wrapper grants network access, Wayland/X11, graphics acceleration,
notifications, and access to Documents and Downloads. It is an unofficial
local package, not a Flathub release.