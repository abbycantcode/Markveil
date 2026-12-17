# Markveil UI work

Read [DESIGN.md](DESIGN.md) before changing the interface. Keep the document prominent. Use one compact row for mode controls, one overflow menu per repeated item, and borderless secondary actions. Avoid large gray buttons, repeated action strips and stacked toolbars. Check the actual GTK window at narrow and desktop sizes.

## Releases

Follow [the release guide](docs/releases.md). Raising the app and Arch versions in a PR starts media preparation. Merging the version increase to `main` requests publication. Keep version changes in intentional release PRs. Let CI create the tag and GitHub release.

When a demonstrated workflow changes, update the sample scenes, their state checks and the matching captions. Use synthetic data only. Inspect the `release-preview` artifact and verify the generated commit is included before merging. Fix any failed capture at its source. Never edit the media hashes by hand.
