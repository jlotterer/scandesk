# Quickstart: ScanDesk Baseline

**Date**: 2026-12-05 | **Plan**: [plan.md](plan.md)

How to run ScanDesk, run its tests, and confirm each user story in [spec.md](spec.md) works.
API details are in [contracts/http-api.md](contracts/http-api.md); storage details are in
[data-model.md](data-model.md).

## Prerequisites

- Docker with Compose, **or** Python 3.12
- A Google account, and a Google Cloud project where you can create an OAuth client
- A Gemini API key
- For the scanner path: a ScanSnap with ScanSnap Cloud linked to Google Drive

## Run with Docker

```bash
cp .env.example .env        # set GEMINI_API_KEY, or leave it and enter the key in Settings
docker compose up -d --build
```

Open `http://<server-address>:8765`. State is kept in `./data` on the host.

To update a running install:

```bash
git pull
docker compose up -d --build
```

## Run without Docker

```bash
python -m venv .venv
.venv/Scripts/activate      # Windows; on Linux or macOS: source .venv/bin/activate
pip install -r requirements.txt
python run.py               # binds 127.0.0.1:8765 and opens a browser
```

`python run.py --host 0.0.0.0 --no-browser` listens on the network. State is kept in `./data`
unless `SCANDESK_DATA_DIR` is set.

## Environment Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `GEMINI_API_KEY` | none | Fallback Gemini key when none is saved in Settings (`GOOGLE_API_KEY` is also read) |
| `SCANDESK_PORT` | `8765` | Port; in Compose this is the host port |
| `SCANDESK_HOST` | `127.0.0.1` (`0.0.0.0` in the image) | Bind address |
| `SCANDESK_DATA_DIR` | `./data` (`/data` in the image) | Index, settings, and OAuth files |
| `SCANDESK_GEMINI_MODEL` | `gemini-2.5-flash` | Default model for a new install |
| `SCANDESK_POLL_SECONDS` | `15` | Default inbox poll interval for a new install |
| `SCANDESK_DISABLE_WATCHER` | unset | `1` or `true` stops the background poller (used by tests) |
| `PUID`, `PGID` | `1000` | User and group the container runs as and that owns `./data` |
| `TZ` | `America/Los_Angeles` | Container time zone |

## Run the Tests

The tests need three packages that `requirements.txt` does not list.

```bash
pip install pytest httpx reportlab
python -m pytest -q
```

Or, without installing anything into your environment:

```bash
uv run --no-project --with-requirements requirements.txt --with pytest --with httpx --with reportlab python -m pytest -q
```

**Expected**: `2 passed`. No network access or credentials are needed.

## Regenerate the API Contract

Run after changing any route in `app/main.py`:

```bash
SCANDESK_DISABLE_WATCHER=1 python -c "import json, pathlib; from app.main import app; pathlib.Path('specs/001-scandesk-baseline/contracts/openapi.json').write_text(json.dumps(app.openapi(), indent=2, ensure_ascii=False) + '\n', encoding='utf-8')"
```

## Validate End to End

Each scenario names the user story it proves. Scenarios 1 to 3 need real Google and Gemini
credentials; the automated test covers the same flows for stories 1, 2, 4, 5, 6, and 7
against fakes.

### 1. Connect and configure (User Story 3)

1. Open Settings. On the **Google Drive** tab, follow the four credential steps shown there
   to create a **Desktop app** OAuth client, then upload `credentials.json`.
2. Select **Open Google Sign-In**, approve access, copy the full address the browser is
   redirected to (`http://127.0.0.1:8765/api/drive/callback?code=...`; the page itself will
   not load unless you are on the server), paste it, and select **Complete Connection**.
3. Use **Browse Drive Folders** to pick the inbox and archive folders. Save.
4. On **Gemini & Filing**, enter the API key. Save.

**Expected**: the connection card shows your account email; the sync button in the top bar
shows the healthy icon; in Drive, the archive folder contains `_NeedsReview` and one folder
per entry on the **Fixed Folders** tab; `GET /api/health` reports `drive_connected: true` and
`has_api_key: true`.

### 2. Auto-file from the inbox (User Story 1)

1. Put a clearly identifiable searchable PDF, such as a utility bill, into the Drive inbox
   folder (scan it, or upload it to Drive by hand).
2. Wait one poll interval, or select **Sync Now** in Settings.

**Expected**: the file leaves the inbox and appears in the matching archive subfolder named
like `2026-11-15_Vendor_Document-Title.pdf`; it appears in the scan list under **Filed** with
date, vendor, title, and a confidence at or above the threshold.

### 3. Hold an uncertain scan and approve it (User Story 2)

1. In Settings, raise the confidence threshold to 100% and save.
2. Put another PDF in the inbox and sync.
3. Open the **Needs Review** tab, select the scan, change the folder or filename, and select
   **Approve & File**.
4. Restore the threshold.

**Expected** after step 2: the file is in `_NeedsReview` in Drive and the Needs Review count
is 1. After step 3: the file is in the chosen folder under the chosen name, the status is
Filed, and the count is 0.

### 4. Search (User Story 4)

1. Type a word that appears only in the body of one document.
2. Clear the search, open the filter menu, and pick a folder and a sort order.

**Expected**: step 1 returns that document with the word highlighted in an excerpt; step 2
lists only that folder's scans in the chosen order.

### 5. Preview, edit, and refile (User Story 5)

1. Select a filed scan. Switch between **Document** and **Extracted Text**.
2. Change the destination folder and select **Save & Update in Drive**.
3. Select **Re-analyze**.

**Expected**: the document renders inline and the text view shows its content; after step 2
the file is in the new folder in Drive; after step 3 the metadata fields refresh and the file
stays where it is.

### 6. Upload (User Story 6)

1. Drag a PDF onto the window. Drag the same PDF again.
2. Drag a `.txt` file.

**Expected**: two scans are created, the second with `_2` before the extension; the text file
is rejected with a message naming PDF, JPG, and PNG.

### 7. Delete (User Story 7)

1. Select one of the uploaded duplicates, select the trash button, and confirm.

**Expected**: the scan disappears from the list and from search, and the file is in Google
Drive Trash.

### 8. Health and status (User Story 8)

1. In Settings, on **Google Drive**, select **Disconnect**.
2. Reconnect using scenario 1, step 2.

**Expected** after step 1: the setup banner appears, the sync button shows the problem icon,
and `GET /api/health` reports `drive_connected: false`. After step 2: both clear, and the
existing scans are still listed.

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| The Google redirect page says the site cannot be reached | Expected when your browser is not on the server; the redirect goes to `127.0.0.1` | Copy the address from the address bar and paste it into ScanDesk |
| "Google OAuth error: access_denied" | Your account is not a test user on the OAuth consent screen | Add your Gmail address under Test users in Google Cloud |
| Scans arrive in `_NeedsReview` under their original names | No Gemini key is set, or analysis failed | Add the key in Settings; open the scan to read the error, then **Re-analyze** |
| Nothing is picked up from the inbox | Drive is disconnected, or the inbox setting points at a different folder with the same name | Check the sync button's tooltip; re-pick the folder with **Browse Drive Folders** |
| `./data` files are owned by the wrong user | `PUID`/`PGID` do not match the host user | Set them in `.env` to the output of `id -u` and `id -g`, then recreate the container |
| `No module named pytest` | Test packages are not in `requirements.txt` | Install them as shown under Run the Tests |
