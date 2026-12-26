# Live Clipboard

Press `Alt+3` or run `mdv --live-clipboard` to open your clipboard history beside a preview. For a smaller picker, run `mdv --clipboard-history` or press `Super+V` if you've assigned it. Both views share clips, projects and capture settings.

<img src="screenshots/live-clipboard.png" alt="Six clips in Live Clipboard with the Friday handoff note selected and its full text on the right.">

## Enable capture

Background capture is off by default. It records text, which can include passwords and other private information. For a single paste, copy the text and run `mdv --clipboard` without enabling history.

| Desktop | How to collect clips |
| --- | --- |
| GNOME 46 on Wayland | Run `mdv --clipboard-history-install-gnome`, then sign out and back in to load the extension. |
| Native X11 with XFixes | Choose **Enable capture…** under **Clipboard actions**. Capture starts at future logins too. |
| Other Wayland sessions | Use `mdv --clipboard` for each copy. This opens the current clip in Studio. |

History stays in memory and starts empty at login. The default is 100 clips of up to 64 KiB each, with a 16 MiB total limit. Save clips you need before signing out. If you're upgrading from the standalone picker, sign out and back in once to update the service. See [tested desktop setups](clipboard-history-verification.md).

Choose **Pause all capture** in the picker or GNOME project menu to suspend history and project recording for this session. **Resume all capture** restores each previous setting.

## Find and reuse a clip

Press `Ctrl+F` to search. Use the filter beside search (`Alt+T`) to show just tables, code, links or another type. The counts reflect your search. Drag the divider to change the list width.

Press `Space` on a result or `Alt+P` while typing to preview the match. Use `Alt+Left` and `Alt+Right` to browse matches. Previewing leaves the clipboard alone. Press `Enter` or click **Copy clip** to restore the original text, including spaces and tabs. You can also choose **Keep in Inbox** or **Open in Documents**.

<img src="screenshots/clipboard-history.png" width="440" alt="The quick picker lists a note, list, table, Markdown, code and link while capture is paused.">

To repeat the [demo](demo/markveil-clipboard-boards.mp4), enable capture and copy this tab-separated table. Copy another line so the table moves down the list.

```text
Region	p95	Target
West	87 ms	100 ms
East	81 ms	100 ms
```

Filter by **Tables** and choose **Copy clip**. Press `Alt+2`, open a [board](message-boards.md#start-locally) and choose **Reply** from a message's menu. Paste the table, change **Message** to **Done** and press `Ctrl+Enter`. Expand **Team activity** to see the reply.

## Record a project

1. Choose **+** in Live Clipboard and name the project. Markveil opens a Markdown document.
2. Wait for the recording indicator. Copy passages in any app. Markveil appends them in order, including repeated copies and line breaks.
3. Switch to **Edit** to tidy the note or press `Ctrl+S` to save it. Recording continues in the saved file.

Only the active project receives new copies by default. To keep them in history too, enable history and choose **Also save project clips to clipboard history** in the picker. History keeps one copy of repeated text.

On GNOME 46, run `mdv --install-project-dock` to install or update the dock controls and Wayland bridge. Save your work and sign out and back in. Run `gnome-extensions info clipboard-history@markveil` to check the loaded version. Version 7 keeps deliberate repeats and avoids adding a copy when the source window closes.

The dock groups up to four open projects. A red stop badge marks the active one. Click its badge to pause or resume. Open the stack to switch projects, open a note or close a project. Closing stops recording and leaves the document open. The picker also has project controls.

## Combine earlier clips

1. Choose **Select clips** in the picker menu. Click rows or press `Enter` to select them. Searches and filters keep your selection.
2. Choose **Review** (`Ctrl+Enter`). Clips start oldest first. Move them with `Alt+Up` and `Alt+Down`. Preview plain blocks, bullets, numbered lists, blockquotes or separate sections.
3. Under **Source and annotation**, you can add a title, an HTTP or HTTPS link and a comment. Choose **New note**, **Append to note** or **Send to project**.

Sending a batch to an open project makes one undoable edit. It works while recording is paused and leaves your recording settings alone.

## Paste web content or images

Press `Ctrl+Shift+V` on Home or in Documents outside text inputs, use `Super+Shift+M` on GNOME or run `mdv --clipboard` to convert copied HTML to Markdown. Markveil preserves text that's already Markdown. In Edit or Split, right-click and choose **Paste as Markdown here** for one undoable edit. To link selected words, copy an HTTP or HTTPS URL and choose **Make link from clipboard**.

In Documents, `Ctrl+Shift+V` pastes plain text into the focused editor or text field. In Vim Normal mode it does nothing. Switch to Insert mode to paste.

For a screenshot, open a saved Markdown file in Edit or Split. Copy an image of up to 32 megapixels, then choose **Paste image…** in the editor's context menu or the Clipboard menu. Check the preview, enter alternative text and choose **Insert**. Markveil writes a uniquely named PNG beside the file and inserts a relative link. Undo removes the link and keeps the PNG. Include the image when sharing the file.
