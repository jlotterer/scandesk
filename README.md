# ScanDesk — ScanSnap iX1500 + Google Drive + Gemini AI

ScanDesk runs in Docker on your home lab (`192.168.1.13`) and connects directly to your **Google Drive** via API — **no Samba shares and no scan files stored on your server**.

Your **ScanSnap iX1500** uploads scans directly to Google Drive via **ScanSnap Cloud**. ScanDesk watches your Google Drive Inbox folder, reads each PDF with **Gemini**, automatically names and moves high-confidence scans into your fixed Google Drive subfolders, holds low-confidence scans in `_NeedsReview`, and gives you a fast web UI at `http://192.168.1.13:8765` to preview, edit metadata, rename, move in Drive, and full-text search all your scans.

---

## Fresh Start on `192.168.1.13`

1. **Unpack & start ScanDesk:**
   ```bash
   cd scandesk
   cp .env.example .env
   nano .env   # add your GEMINI_API_KEY (or set it in the Web UI)
   docker compose up -d --build
   ```
2. **Open `http://192.168.1.13:8765`** in any browser on your LAN.
3. **Connect Google Drive** (`Settings → Google Drive` tab):
   - Follow the 4-step Google Cloud Console checklist right inside the modal to create a **Desktop app** OAuth Client ID and download `credentials.json`.
   - Upload `credentials.json` (or paste Client ID & Secret).
   - Click **Open Google Sign-In ↗**, sign in & grant Drive access, copy the redirected `http://127.0.0.1:8765/api/drive/callback?code=...` URL from your browser's address bar, and paste it into **Complete Connection**.
   - Pick your ScanSnap Cloud Inbox folder (e.g., `ScanSnap`) and your Archive folder (e.g., `Scans Archive`) using **Browse Drive Folders**.
4. **Link ScanSnap iX1500 via ScanSnap Cloud:**
   - Connect Google Drive in ScanSnap Cloud / ScanSnap Home so your iX1500 touchscreen profile sends searchable PDFs straight into your Google Drive `ScanSnap` folder — no PC required!
