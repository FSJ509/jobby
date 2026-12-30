# Security and privacy

Jobby is built to run on one person's computer and to be safe by default.

## What it does
- Listens only on `127.0.0.1:8765`. Every request must have a `Host` and `Origin` of localhost, which blocks other websites from talking to it through your browser.
- Answers only the person who started it. Each start makes a new secret key, kept in a file private to your computer account (`.jobby_key`). Starting Jobby opens a window with a ticket that works once; without it, other people signed in to the same computer see only a page with no data. They could still make Jobby quit, which loses nothing.
- Uses only the Python standard library. No third-party packages to audit or update.
- Stores everything in local files (SQLite database, text files) in its own folder. No telemetry, no accounts, no analytics.
- Fetches only public job pages. Address checks refuse private and local addresses so a pasted link cannot point the app at your network.
- AI keys are saved in the computer's own password store, never in Jobby's files, and never shown again after you paste them. Each key is sent only to the service it belongs to: never to another address, never through a redirect, and never over an unencrypted connection to the internet. If the computer has no password store, the key is only remembered until Jobby quits. Deleting a profile or erasing everything deletes its keys.
- With an online AI set up, Jobby asks that service for its list of models once a day. Nothing about you is in that request.
- The email scan is optional and read-only. The email app password is saved in the computer's own password store (Windows Credential Manager, the Mac Keychain, or the Linux Secret Service), never in Jobby's files. You can instead keep it in an environment variable, and Jobby then saves only the variable's name. Use an app-specific password you can revoke. Older setups that kept the password in `data/config.json` still work; saving the password in the Email tab replaces that.
- Your experience database and saved documents are append-only: the app cannot silently change or remove them.

## Profiles
Each profile has its own folder. A PIN (stored as a salted PBKDF2 hash, with throttling) stops the app opening a profile. Deleting a profile overwrites its files with zeros and removes them.

## Limits (be aware)
- Files are **not encrypted**. Anyone who can read your user folder can read them, and so can any program you run yourself. If you run Jobby from the code, keep it inside your own user folder, not a shared one. Use separate OS accounts or full-disk encryption (BitLocker, FileVault, LUKS) for real separation.
- Zero-overwrite deletion cannot reach backups, cloud-synced copies (OneDrive, Dropbox, iCloud) or SSD wear-levelling remnants. Keep the app folder out of synced folders.
- A cloud AI, or pasting prompts into a chat assistant, sends the text of those prompts to that service.
- Do not expose port 8765 to a network or run this on a shared server.

## Reporting a problem
Please do not open a public issue for a security problem. On the repository's Security tab, choose **Report a vulnerability** to send it privately to the maintainer.
