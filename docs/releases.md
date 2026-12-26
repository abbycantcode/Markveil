# Releasing Markveil

**Merging a version increase to main starts publication.** Use a release PR when you are ready to ship. An ordinary PR can change the app without publishing anything.

1. Set the same new `X.Y.Z` in `mdviewer/__init__.py` and `packaging/aur/PKGBUILD`. Open a PR against `main` from a branch in this repository.
2. [CI](https://github.com/abbycantcode/Markveil/blob/main/.github/workflows/ci.yml) runs the tests and launches Markveil in private Linux desktop sessions. It captures ten screenshots, records a table moving from Live Clipboard to a board reply, encodes the GIF from that MP4, updates two marked captions and writes [the media manifest](release-media.json). It also builds and installs the Arch package and compares the installed guides and media with the source files.
3. CI pushes a documentation commit to the PR branch when needed. Inspect the diff and download **release-preview** from the Actions run for the full before and after sets. Follow the [visual checks](appearance.md#release-previews). If GitHub prompts for approval of the bot commit's checks, approve the run after reviewing the diff. Pull the generated commit before editing that branch again.
4. Merge the reviewed commit. The run on `main` repeats the tests, verifies the captured inputs, media and captions, and builds the package from the merged tree. Only then does it tag that commit and create the GitHub release with generated notes, the Arch package and `SHA256SUMS`.

If a fork needs new media, CI uploads the preview and fails the check because it cannot push to the fork. Apply `git apply --index /path/to/media.patch` from the artifact or run the local capture command. Commit and push the results to rerun the check.

## Local capture

Start with the [development prerequisites](../CONTRIBUTING.md#development-setup). On Ubuntu, install the additional capture tools and run the command from the repository root.

```bash
sudo apt-get install xvfb xauth dbus-x11 x11-xserver-utils ffmpeg fonts-noto-core fonts-dejavu-core adwaita-icon-theme librsvg2-common
.venv/bin/python scripts/release_media.py
```

Use `.venv/bin/python scripts/release_media.py --check` to validate the current checkout without writing files. It checks the input fingerprint, captions, links, checksums, frame dimensions, duration and transitions. Changes to application source between releases will make this check report stale media until the next capture.

To preview the release on GitHub, run **Actions → CI → Run workflow** with the retry field empty. The workflow generates a preview and tests packaging without pushing, tagging or publishing.

## Updating the scenes

- [Screenshots](https://github.com/abbycantcode/Markveil/blob/main/scripts/media_scenes.py) use a sample library, agent files, project conversations and clipboard clips. Each scene gets a temporary home directory, X server and D-Bus session.
- The [demo](https://github.com/abbycantcode/Markveil/blob/main/scripts/media_demo.py) filters clips to tables and copies the pilot timings. It checks the pasted text, sends a **Done** reply to Sam on a local board and checks the selected reply in Team activity.
- [Capture and verification](https://github.com/abbycantcode/Markveil/blob/main/scripts/release_media.py) own the lines immediately below the `markveil:demo` and `markveil:picker` markers. Edit those templates when the story changes. Keep screenshot links and alt text in the [clipboard](clipboard.md), [board](message-boards.md) and [document](documents.md) guides. Keep the GIF and MP4 links in the [README](../README.md).

## Recovery

A failed test, stale manifest, missing media, invalid recording or failed package check blocks the workflow. Fix the underlying problem on the PR branch. If the branch advanced during capture, use the newer run. If main changed the same files, update the branch from main and check the new preview.

- **Before a tag exists**, if main has stale media after the merge, run the local capture command on a repair branch and commit the result in a PR. A same-version repair does not request publication. Once merged, use **Actions → CI → Run workflow** on main with the current version in **retry_version**. This verifies the committed files again.
- **After tagging**, check for an existing draft or published release. If no release exists and main still points at the tagged commit, retry that version. If main has moved or an upload left a draft, recover the verified package and checksums from that commit's **release-package** artifact and finish the upload against the original tag. Never move the tag or substitute a later build.

Use the workflow for releases. Creating a tag or release directly in GitHub or with the CLI bypasses its checks.
