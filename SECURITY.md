# Security policy

## Report a vulnerability

[Send a private report through GitHub](https://github.com/abbycantcode/Markveil/security/advisories/new). Keep undisclosed vulnerabilities out of public issues and pull requests.

Describe the impact and include steps to reproduce it or a minimal sample file. Include your Linux distribution, GTK and WebKit2GTK versions, and Markveil version or commit. Use synthetic clipboard and board data. Leave out access tokens.

We aim to acknowledge reports promptly, verify the issue and coordinate a fix before disclosure. We apply security fixes to the latest 2.x release on `main`. Versions before 2.0 are unsupported.

## Local data

[Clipboard history](docs/clipboard.md#enable-capture) lasts for the session. Saving clips to [Inbox notes](docs/notes.md), files or [boards](docs/message-boards.md#storage-and-trust) creates separate copies. Board storage is unencrypted. Review who can read the board before posting.

## Document rendering

Markveil generates a fresh nonce with `secrets.token_urlsafe(16)` for each render. The Content Security Policy includes `default-src 'none'`, `script-src 'nonce-<nonce>'`, `connect-src 'none'`, `media-src 'none'`, `object-src 'none'` and `frame-src 'none'`.

`mdviewer/sanitizer.py` uses Python's `html.parser.HTMLParser` to allow only supported HTML. It applies these rules before Markveil restores KaTeX math and Mermaid diagrams from escaped attributes. Mermaid runs with `securityLevel: "strict"`.

- Remove the contents of these tags along with the tags themselves. The list includes `script`, `style`, `iframe`, `frame`, `frameset`, `object`, `embed`, `applet`, `noscript`, `template`, `textarea`, `select`, `form`, `meta`, `base`, `link` and `svg`.
- Strip `on*` event attributes, `srcdoc` and `formaction`. Allow inline styles only for `text-align` on `th` and `td`. Allow `<input>` only for task-list checkboxes.
- Reject `javascript:`, `vbscript:`, `data:text/html` and `data:image/svg+xml` URLs. Outside `data:` URIs, normalize backslashes to `/` before checking the scheme.
- Block remote images by default (`allow_remote_images = False`). Keep `http:`, `https:` and protocol-relative `//` sources in `data-blocked-src` placeholders until the user allows them.

WebKit2 views set `allow_universal_access_from_file_urls = False` and `enable_page_cache = False`. The `decide-policy` handler opens external links in the system browser.

## Agent files and commands

`mdviewer/agentic_env.py` limits scans to four levels and reads at most the first 2,048 bytes for previews. It tracks real paths to avoid symlink cycles and skips the contents of configuration files.

- Excluded directories include `sessions`, `archived_sessions`, `brain`, `conversations`, `projects`, `chats`, `history`, `telemetry`, `cache`, `logs`, `.git`, `node_modules`, `.venv` and `worktrees`.
- Excluded filename patterns include `*credentials*`, `*auth*`, `*secret*`, `*token*`, `*accounts*`, `*.env`, `.env`, `.env.*`, `*.sqlite*`, `*.db`, `*.jsonl`, `*.key` and `*.pem`.

The [session picker](docs/documents.md#session-sources-and-resume-options) is separate from file discovery. Opening a provider reads its known stores on demand. It queries SQLite in read-only mode and reads bounded transcript excerpts. ChatGPT requires an explicitly selected export. Markveil does not save a transcript index, send previews to agents or inspect browser cookies. Previews and copied text may contain sensitive information. Only resume sessions from trusted projects, since an agent may load configuration from its saved working directory.

Markveil runs agent commands with `shell=False`, rejects desktop GUI binaries and limits how much document text it sends.
