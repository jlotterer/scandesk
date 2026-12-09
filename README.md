# ScanDesk

ScanDesk names, files, and indexes your scanned paper for you. It is a self-hosted web app for
one household that works with a ScanSnap scanner, Google Drive, and Gemini.

Your scanner uploads PDFs to a Google Drive inbox folder through ScanSnap Cloud. ScanDesk watches
that folder, reads each document with Gemini, renames it, and moves it into one of your fixed
Drive folders. Scans it is unsure about wait in `_NeedsReview` until you approve them.

Your documents stay in Google Drive. The server keeps only a search index, its settings, and the
Google sign-in token.

![ScanDesk main window: scan list, document preview, and filing details](docs/screenshots/main.png)

## What it does

- **Files scans automatically.** Gemini extracts the date, vendor, title, amount, tax year, tags,
  and a summary, then picks one of your folders. Scans at or above your confidence threshold are
  renamed and moved without you.
- **Holds uncertain scans for review.** Low-confidence and failed scans go to `_NeedsReview` with
  Gemini's suggestion filled in, so you can check and approve them.
- **Lets you correct anything.** Preview the PDF or its extracted text, edit the details, rename,
  move to another folder, re-analyze, or delete to Drive Trash.
- **Combines documents.** Add a receipt to the invoice it belongs to. **Merge into…** adds one
  scan's pages to another scan. **Add pages** adds the pages of a PDF from your computer. You
  choose whether the pages go at the end or at the beginning.
- **Searches everything.** Full-text search covers file names, vendors, tags, notes, and the text
  of every PDF.
- **Accepts direct uploads.** You can add a file from the browser without the scanner.

## Requirements

- A machine on your network that runs Docker and Docker Compose
- A Google account with Google Drive
- A [Gemini API key](https://aistudio.google.com/apikey)
- A scanner that uploads to Google Drive. ScanDesk was built for the ScanSnap iX1500 with
  ScanSnap Cloud, but any source that drops PDFs into a Drive folder works.

## Install

1. Get the code and start the container:

   ```bash
   git clone <repository-url> scandesk
   cd scandesk
   cp .env.example .env
   nano .env   # add your GEMINI_API_KEY, or set it later in the web UI
   docker compose up -d --build
   ```

2. Open `http://<server-address>:8765` in a browser on your network.

To update later, run `git pull` and then `docker compose up -d --build`.

## Set up

Select the gear icon to open **Settings**. It has four tabs.

### 1. Connect Google Drive

![Settings, Google Drive tab](docs/screenshots/settings-google-drive.png)

1. On the **Google Drive** tab, follow the Google Cloud Console checklist to create a
   **Desktop app** OAuth client ID and download `credentials.json`.
2. Upload `credentials.json`, or paste the client ID and secret.
3. Select **Open Google Sign-In**, sign in, and grant Drive access.
4. Your browser is sent to an address that starts with
   `http://127.0.0.1:8765/api/drive/callback?code=`. Copy that address from the address bar and
   paste it into **Complete Connection**.
5. Use **Browse Drive Folders** to choose the inbox folder your scanner uploads to (for example,
   `ScanSnap/Inbox`) and the archive folder ScanDesk files into (for example, `ScanSnap/Archive`).

### 2. Set the Gemini key and filing rules

![Settings, Gemini & Filing tab](docs/screenshots/settings-gemini-filing.png)

On the **Gemini & Filing** tab, set the API key and model, turn automatic filing on or off, and
set the confidence threshold. Scans below the threshold go to `_NeedsReview`. The filename
pattern controls how files are named; the default is `{date}_{vendor}_{title}`.

### 3. Define your folders

![Settings, Fixed Folders tab](docs/screenshots/settings-fixed-folders.png)

On the **Fixed Folders** tab, list the folders Gemini may file into. Gemini chooses only from
this list. A clear description for each folder helps it file tricky documents correctly.
ScanDesk creates these folders, and `_NeedsReview`, inside your archive folder.

### 4. Point the scanner at the inbox

![Settings, ScanSnap Cloud Guide tab](docs/screenshots/settings-scansnap-guide.png)

In ScanSnap Home or the ScanSnap Cloud mobile app, connect Google Drive as a cloud service. Then
create a scanner profile that saves searchable PDFs to your inbox folder. After that, scanning
needs no computer: select the profile on the scanner, and the file appears in ScanDesk within
seconds.

## Things to know

- **Re-analyzing a filed scan does not move it.** The file keeps its folder and name. If the new
  analysis suggests a different folder, the filing panel shows the suggestion with an **Apply**
  button. The file moves only when you save.
- **Renaming, moving, and approving need Google Drive.** If Drive is disconnected, ScanDesk
  refuses these changes instead of updating its index alone. You can still edit notes, tags, and
  other details.
- **Delete removes the record only after the file reaches Drive Trash.** If Drive is
  disconnected or the trash request fails, the scan stays in ScanDesk so you can try again. If the
  file is already gone from Drive, the record is removed.
- **Only PDFs can be combined.** **Merge into…** and **Add pages** are not offered for JPG or
  PNG scans, and the file you add must be a PDF that is not password-protected.
- **Adding pages changes the file in Google Drive in place.** The scan keeps its name, folder,
  details, and Drive link. Gemini is not asked again; choose **Re-analyze** if you want a new
  analysis of the combined document.
- **A merge cannot be undone inside ScanDesk, but nothing is lost.** To get the document back
  as it was, open it in Google Drive, choose **File information → Manage versions**, and
  download the earlier version, which ScanDesk marks **Keep forever**. The scan you merged is
  in Google Drive Trash, where you can restore it for 30 days.
- **There is no sign-in yet.** Anyone who can reach the port can use the app. Run it on a
  trusted home network and do not expose it to the internet.

## Configuration

Settings in `.env`:

| Variable | Default | Purpose |
|----------|---------|---------|
| `GEMINI_API_KEY` | none | Gemini API key. You can set it in the web UI instead. |
| `SCANDESK_PORT` | `8765` | Port for the web UI. |
| `PUID`, `PGID` | `1000` | Linux user and group that own `./data`. Check yours with `id`. |
| `SCANDESK_GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model. |
| `SCANDESK_POLL_SECONDS` | `15` | How often ScanDesk checks the inbox. |
| `TZ` | `America/Los_Angeles` | Time zone. |

The `./data` folder holds the search index (`scandesk.db`), `config.json`, and the Google sign-in
token. Back it up, and keep it private: it contains your API key and Drive access.

`config.json` also records which storage and AI services this installation uses, as
`storage_provider` (`google_drive`) and `ai_provider` (`gemini`). These are the only values
available, and ScanDesk adds them to an existing `config.json` the first time it starts. If
either names a service this version does not have, ScanDesk stops at startup and says so.

## Development

The tests run offline against an in-memory stand-in for Google Drive and a stub in place of
Gemini. They need no Google account and no Gemini key.

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

[CONTRIBUTING.md](CONTRIBUTING.md) explains how storage and AI providers sit behind interfaces,
what each must do, and how to check a new one.

The project is specified with [Spec Kit](https://github.com/github/spec-kit).
[.specify/memory/constitution.md](.specify/memory/constitution.md) holds the rules every change
follows. Each feature has a folder under [specs/](specs/):

| Feature | What it covers | State |
|---------|----------------|-------|
| [001-scandesk-baseline](specs/001-scandesk-baseline/) | The app as first released, including its HTTP API and data model. Later features record what they changed in their own `contracts/` and `data-model.md`. | Reference |
| [002-close-baseline-gaps](specs/002-close-baseline-gaps/) | Fixes for 13 known gaps | Part A is done: the four fixes that keep the index consistent with Drive and make the sign-in page safe. Part B is not started. |
| [003-provider-interfaces](specs/003-provider-interfaces/) | Storage and AI providers behind interfaces, so others can be added later | Done |
| [004-append-pages](specs/004-append-pages/) | **Merge into…** and **Add pages** | Done |

## License

Copyright 2026 Jeffrey Lotterer.

Licensed under the [Apache License, Version 2.0](LICENSE).
