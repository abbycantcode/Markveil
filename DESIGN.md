# Markveil interface guidelines

Give the document most of the window. Keep controls near the content they affect.

## Controls

- Avoid large gray or outlined buttons in toolbars, panels and lists. A new command should usually fit an existing menu, shortcut or context menu.
- Give each repeated item one quiet overflow menu. Put actions such as Edit, Resolve, Reattach and Delete there. Make the rest of the row a useful click target. Keep destructive actions separate from the default action.
- Keep a single compact row above the document. When a comparison opens, replace the Watch controls in that space. A status change should update that row without pushing the text down.
- Use a familiar symbolic icon for common actions, a short text action for unfamiliar ones, and a subtle hover or focus treatment. Reserve solid emphasis for a single primary decision where it helps. Secondary controls should have transparent backgrounds and borders at rest.
- Reuse the native GTK controls in `mdviewer/controls.py` and theme colors in `mdviewer/gtk_styles.py`. Keep keyboard access, visible focus, accessible names and tooltips. Keep click targets usable even when the visible icon is small.
- Show state in text. Keep counts, saved status, warnings and paused capture understandable without color. Preserve explicit confirmation for actions that discard work.

## Before merging a UI change

Check a real populated window at 540 px and a desktop width. Inspect light and dark themes, keyboard navigation, and the empty, active and disabled states. Look for clipped titles, duplicate actions, boxed controls, extra toolbar rows and shifts in the reading position. Include tests for controls that move into menus.

## Release screenshots and demo

Use the [release capture command](docs/releases.md#local-capture) to show the running GTK app with the sample search rollout plan. Keep the same themes and window sizes so changes are easy to compare. Capture the launcher, Agents, Split, Comments, Watch, the diff, the clipboard picker, the Folio overview, Message Boards and Live Clipboard.

Compare both folders of the release preview at full size and at README width. Check the rendered diagram, table, comment menus and status text. Check that the board shows a conversation and Team activity and that Live Clipboard shows the selected clip and capture status. Reject cropped controls, empty previews, stray tooltips, personal data or a second toolbar. Play the GIF and MP4 through the [clipboard and board checks](docs/appearance.md#release-previews). When controls move, update the recorded interactions and captions together.
