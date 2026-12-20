# Appearance and layout

Choose the half-circle in the left rail or open **Preferences → Theme**. Hover over a palette or use the arrow keys to preview its text, syntax and current line. Click or press `Enter` to choose it. In Preferences, select **Apply** to save. Press `Esc` or click the same menu button to dismiss the chooser without changing the selection.

Press `Ctrl+T` to try the next palette in Studio. **Follow system** picks Folio on light desktops and Tokyo Night on dark desktops. It is a preference, separate from the seven palettes.

## Colors and type

| Palette | Command-line name | Editor background | Body text | Current line |
| --- | --- | --- | --- | --- |
| Folio | `folio` | `#FBFAF6` | `#303836` | `#E5EFEB` |
| [Tokyo Night](https://github.com/folke/tokyonight.nvim/blob/main/lua/tokyonight/colors/night.lua) | `tokyo-night` | `#1A1B26` | `#C0CAF5` | `#24283B` |
| [Catppuccin](https://catppuccin.com/palette/) | `catppuccin` | `#1E1E2E` | `#CDD6F4` | `#2A2A3E` |
| [Monokai](https://github.com/pygments/pygments/blob/master/pygments/styles/monokai.py) | `monokai` | `#272822` | `#F8F8F2` | `#35362F` |
| [Nord](https://www.nordtheme.com/docs/colors-and-palettes/) | `nord` | `#2E3440` | `#D8DEE9` | `#394152` |
| [Kanagawa](https://github.com/rebelot/kanagawa.nvim/blob/master/lua/kanagawa/colors.lua) | `kanagawa` | `#1F1F28` | `#DCD7BA` | `#2A2A37` |
| [Rosé Pine](https://rosepinetheme.com/palette/) | `rose-pine` | `#191724` | `#E0DEF4` | `#262335` |

Try `mdv --theme kanagawa --split README.md`. Earlier settings and command lines still work. Paper, Sepia and Light select Folio. Obsidian and Dark select Tokyo Night. Nordic selects Nord.

Folio pairs a warm page with dark ink and a pale green current line. The six dark palettes use adjusted secondary text and syntax colors so comments remain legible on the highlighted line. Custom preview CSS can override document styles. Printing uses a light palette in every theme.

Changing the palette keeps your selection, expanded sections and scroll position in a loaded preview. An open comparison keeps the same revisions. Pages with Mermaid diagrams reload to apply new colors inside the diagram.

[Geist and Geist Mono](https://vercel.com/font) ship in the application under the [SIL Open Font License](../assets/vendor/geist/OFL.txt). GTK registers the faces for the running process. WebKit loads them offline. The browser board serves its own copy of Geist from the relay. No desktop font installation is needed.

## Jump to a file, section or command

Press `Ctrl+K` anywhere in the main window, or click the path above your document. Type a file name, workspace, loaded board or theme. Use the arrow keys and `Enter` to choose a result. `Esc` restores focus and keeps your selection. Searches run locally using titles, paths, the current outline and available actions. They leave clipboard history, message bodies and unsent drafts out of the results.

- Type `#setup` to find the Setup heading or `:42` to go to line 42. The section name and cursor position in the status bar open these searches directly.
- Type `>` or use `Ctrl+Shift+P` to see available commands. For example, type `>show context` to open the Context inspector.
- Type `theme` to compare color samples. Typing `rose pine` also finds Rosé Pine.

## Working across panels

- **Home** opens recent files, agent environments and note shortcuts. Hover over a recent file or focus its row to reveal the pin. Pinned files stay above recent files and remain searchable. Dates show when each file was modified. An unavailable pin can still be removed. Use `Alt+Home` while working and `Esc` to return. The first button in the header opens the same workspace choices on small screens.
- **Documents** keeps files and inspectors in one column. Drag a file to move its tab, or focus its row and press `Alt+Up` or `Alt+Down`. The tab strip appears when the navigator is hidden and several files are open.
- **Split** remembers the proportion of the editor and preview. The dividers beside and below the file list control the navigator width and inspector height independently. On small windows the navigator can fill the window and Split places the preview below the editor.
- **Review** matches open comments to unique, visible passages in the preview. Choose a numbered margin marker to open its comment or select the comment to return to its quote. If the passage changes or appears twice, select the right text and use **Reattach**. Resolved comments remain in the inspector. Margin markers are excluded from print.
- **Message Boards** gives the conversation priority as the window narrows. Drag either edge of the conversation or focus a divider and press the arrow keys. See [board controls and the reply timeline](message-boards.md#arrange-the-board).
- **Live Clipboard** remembers the list width. Press `Space` to read a full clip even when the preview pane is folded, then `Esc` to return. The icons describe the contents. Copy always returns the stored text.

## Implementation notes

Search combines the cross-workspace navigation of [Linear search](https://linear.app/docs/search) with the action list in [Zed’s command palette](https://zed.dev/docs/command-palette). The line and section shortcuts take inspiration from [VS Code navigation](https://code.visualstudio.com/docs/editing/editingevolved).

The workspace uses a persistent rail and adapts its reading area to the available width. The [Linear interface redesign](https://linear.app/now/how-we-redesigned-the-linear-ui), [Apple split views](https://developer.apple.com/design/human-interface-guidelines/split-views) and [GNOME adaptive layouts](https://developer.gnome.org/hig/guidelines/adaptive.html) informed the navigation and folding behavior. Board replies keep their source in view, with work reports shown separately. See [Slack threads](https://slack.com/help/articles/115000769927-Use-threads-to-organize-discussions) and [Linear’s guidance on agent activity](https://linear.app/developers/agent-best-practices). The clipboard pairs immediate search with an optional reading pane, informed by [Raycast Clipboard History](https://manual.raycast.com/clipboard-history).

The shared palette lives in `mdviewer/themes.py`. Each GtkSourceView scheme defines its own text, selection, line and syntax colors. GTK also sets the text node and gutter explicitly. The browser uses the same palette values and portrait shapes as the native board. Regenerate these assets from the project root after changing the palette or board artwork.

```bash
python -m scripts.generate_schemes
python -m scripts.generate_board_themes
```

For [contrast](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html), check body text at 7:1 or better and syntax at 4.5:1 or better on both the editor and active line. Verify selected and hovered rows as well. For [keyboard resizing](https://www.w3.org/WAI/ARIA/apg/patterns/windowsplitter/), check each panel at both limits, fold the window and restore the desktop size. Run the tests on a disposable X11 display with `MARKVEIL_TEST_X11=1`, a private session bus and both light and dark GTK settings. Inspect the actual GTK and WebKit output at normal and large text sizes.

## Release previews

Use the [release workflow](releases.md) to capture the synthetic library and conversations. Compare the before and after images in the `release-preview` artifact at full size.

- Check that the heading, table, Mermaid diagram and task labels fit. In Split, inspect the active line, the line numbers and both sides of the divider.
- Check the board list, conversation, composer and Activity together. All four participants should appear in the timeline and roster.
- Make sure the six sample clips and the capture status fit in the picker. The selected note in Live Clipboard should match the preview.
- Play the recording through the end. Confirm that both edits appear in the comparison, that the reviewer marks the revision reviewed and that the final comment status reads **All resolved**.
