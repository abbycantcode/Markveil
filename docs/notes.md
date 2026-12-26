# Notes

Run `mdv --quick-note` or choose **Quick Note** from the desktop launcher. Type a note and press `Ctrl+Enter` or `Esc` to save it to the Inbox and close the window. `Enter` starts a new line. The first nonblank line becomes the title.

To assign a global shortcut, add `mdv --quick-note` in your desktop's keyboard settings. On GNOME, open **Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts**. If the desktop can't find `mdv`, use the full path from `command -v mdv`.

Choose **Keep in Inbox** to save a draft or a clip from [clipboard history](clipboard.md). Markveil stores Inbox notes in `$XDG_DATA_HOME/markveil/notes.sqlite3`, usually `~/.local/share/markveil/notes.sqlite3`. **Export Markdown…** writes a UTF-8 copy. Further edits in the Inbox tab still go to the Inbox.

## Search notes and folders

Open **Notes → Find Notes** (`Ctrl+Shift+F`). Choose **Folders → Add folder…** to search existing `.md` and `.txt` files in place. Removing a folder from search leaves the files on disk.

- **Inbox** and **Selected folders** work across launches. If a file is open in this window, the search includes unsaved edits.
- **This window** includes open drafts. Use `Ctrl+F` for the current document.

Press `Enter` on a result to jump to its first match. Press `Right` to see matching lines, then `Enter` on the line you want.

To collect passages, check lines across results or select them with `Space`. Choose **Save excerpts** (`Ctrl+Enter`) to save the full lines and their sources in selection order in a new Inbox note. Changing the query clears your selection. Markveil checks each source before saving. If a passage changed, refresh the results and select it again.

## Save a quotation with its source

Select a passage in the editor or preview. Choose **Add selection to note…** from the context menu or **Review & Agent**. Check the source, add an optional observation and choose an existing or new Inbox note.

Editor selections include a line range. Preview selections include the location Markveil can identify. File links open the local source. Inbox links open the original note and keep its ID in exports. Unsaved drafts use the tab label.

An exported quotation might look like this.

````markdown
### Excerpt

Source: [survey.md](file:///home/reader/Field%20notes/survey.md#L12) · line 12

```
The west plot retained water overnight.
```

**Observation**

Compare this with the east plot after the next rainfall.
````

Open a source file or Inbox note and choose **Context → Backlinks** to see which Inbox notes quote it. Click a title to read that note. **Quote changed** means Markveil couldn't find the quotation. For preview selections it also checks rendered text, so changing emphasis can leave the match intact.

You can edit the surrounding note and observation. Removing a saved quotation block removes its backlink. Markveil tracks its own excerpt blocks and ignores handwritten links.

## Group related notes

In **Find Notes**, open the **⋮** menu to create a project or move a selected Inbox note. Use the project filter to narrow your results. You can also pick a project in Quick Note.

After saving, Quick Note offers **View earlier note** if it finds a close match in the same project or among unassigned notes. Choose **Keep both** or **Append dated observation**. Appending adds the text and date to the earlier entry and keeps the new capture searchable. You can also dismiss the suggestion.

## Restore or delete notes

Choose **Move to Trash…** in an Inbox note. **Notes → Undo move to Trash** restores the last deletion in this window. For older notes, open **Notes → Trash…** to search, preview and restore them. They keep their project and source details. Trashed notes stay out of search and survive restarts.

To remove a note for good, select it in Trash and confirm **Delete permanently…** in its **⋮** menu. You can't undo this. Other notes that quote it keep their own copies.

## Import unsaved Sublime Text buffers

Choose **Workspace → Import Sublime workspace…** and open a named project's `.sublime-workspace` file. Check the previews and choose **Import selected**. Each selected buffer becomes an Inbox note with its original text and source. A **File reference** contains only a path and size. Add the original folder in Find Notes to search it.

Markveil supports workspaces up to 16 MiB and 2,048 buffers in the format tested with Sublime Text build 4215. This format stores unsaved text in `buffers[].contents` and maps open sheets to buffers by index. A `.sublime-project` file holds the project definition. For other formats, save buffers as `.txt` or `.md` in Sublime and add their folder in Find Notes.

Markveil skips previously imported versions, even after you delete the note. **Changed version** imports a separate note. To detect repeats, Markveil checks the resolved workspace path and a digest of the text. It identifies named buffers by path and occurrence, and untitled buffers by position. Moving the workspace or reordering untitled buffers can affect repeat detection.
