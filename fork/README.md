# Fork bootstrap (experimental)

Goal: migrate compatible RG28XX and RG34XX SP cards without reformatting, then use the existing signed A/B updater. No custom bootloader, update parser or partition editor is introduced. `main` can remain aligned with upstream; integrate upstream and both forks' exact revisions on a separate release branch. Never publish an upstream-only image on the fork channel.

## 1. Read-only preflight on the console

Enable SSH from Settings if supported, copy `bootstrap.sh` to `/tmp` and run `sh /tmp/bootstrap.sh --probe` as root. The script requires the native updater, confirmed good slot 2 or 4, both system slots, layout 1, H700 and the official channel. It does not remount or write anything in this mode. If it refuses, stop; older stock images may not implement the A/B updater and may need a first reflash. Save a full backup of SD1 before any write. SD2 is not a migration target.

## 2. Build the first signed fork release (maintainer)

Use a supported build host (upstream currently documents Apple-silicon macOS, Docker; update packaging requires Python 3.14). Keep the private key in a secure directory outside Git and back it up separately. Never upload the private seed in a commit, log or chat.

```sh
python3 -I tools/make_update.py keygen "$HOME/.config/haaomas-paperplane" --name fork-release
python3 -I fork/configure-release.py --version 0.2.1 --public-key "$HOME/.config/haaomas-paperplane/fork-release.pub"
# Review the printed manifests; choose a version higher than BOTH upstream and last fork publication.
python3 -I fork/configure-release.py --version 0.2.1 --public-key "$HOME/.config/haaomas-paperplane/fork-release.pub" --apply
```

Commit both generated manifests together on the fork release branch, verifying that neither holds the upstream trust keys or URLs. The release version example assumes the current `0.2.0` base; adjust it to the real installed version. Build a full image for each target with the Haaomas menu checkout (`PAPERPLANE_MENU`). Use the native `tools/clean_build.sh` or `tools/make_image.sh` as documented in `docs/building.md`; pin both commits. Use `tools/make_update.py build` and `verify` on each image, using the fork key and generated trust manifest. Use `tools/make_update.py index` with `--base https://github.com/Haaomas/paperplane/releases/download/<version-tag>` and `--files https://github.com/Haaomas/paperplane/releases/download/`; verify the resulting index with `verify-index`. Publish the signed index and update files together on the release tag after hardware validation. Stable uses GitHub's latest non-prerelease; beta uses the dedicated `fork-beta` tag's index (only publish once provisioned). Do not publish a beta as latest stable. No private key goes into an image or release. A valid update image must itself contain these fork release URLs and fork-only trust.

## 3. Migrate once (only after the release is built and validated)

Copy the correct, verified `.update` to `/mnt/games/Update/` on SD1; verify the public key fingerprint through the maintainer's trusted source and copy **only** the `.pub` into `/tmp`. Run with charger connected. Close any Update screen before staging; do not run simultaneous updater operations.

```sh
sh /tmp/bootstrap.sh --probe
sh /tmp/bootstrap.sh --stage /tmp/fork-release.pub /mnt/games/Update/paperplane-rg28xx-0.2.1.update
```

The script backs up trust on the active slot and temporarily replaces only the trusted-key file, leaving the official addresses intact. It validates the exact local file using `ppupdate check` (signed header, model, newer version and card fit; not full payload verification). On failure it restores the original trust. On success, immediately open Settings > General > Update and install the **local** file, without searching online. The native updater performs full signature/payload/read-back checks and schedules the inactive slot for a trial boot. It also checks battery in the UI. Do not install any unverified file. The signed new system supplies the permanent fork URLs and public key. If cancelling or boot returns to the stock system, run `sh /tmp/bootstrap.sh --restore` on that original slot to restore its original update trust. If interrupted during staging, check the original system and use `--restore` before retrying. Never modify both slots or the boot control record manually.

After the first successful boot check both URLs and the public key, games/saves/settings, Wi-Fi, restart and a later fork update. The native fallback is a first-boot test, not a guarantee of application functionality. Only after two device tests and a failure/recovery test should the release be called stable. H700 loader updates are the native updater's responsibility; a power cut during a separate loader write can still require a recovery flash.

No release, signing key, hardware test or automatic upstream-sync build has been provisioned by this branch yet.
