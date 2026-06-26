# clips-to-dropbox

Two small utilities for archiving a livestream pipeline into Dropbox, with no
local round-trip where possible.

- **opusclip-to-dropbox** (`upload_clips.py` + `dropbox_helper.py`) — pulls an
  [OpusClip](https://www.opus.pro/) project's clips and pushes their CDN URLs
  straight into a Dropbox folder via the Dropbox `/files/save_url` API. Dropbox
  fetches each clip server-side, so nothing is downloaded to your machine.
- **kick-vod-to-dropbox** (`UPLOAD_VOD_TO_DROPBOX.py`) — a Google Colab cell that
  scrapes a [Kick.com](https://kick.com/) VOD's HLS manifest with Playwright
  (Cloudflare-stealth), downloads it with `ffmpeg`, and chunk-uploads the
  resulting `.mp4` to Dropbox.

Both tools talk directly to the official Dropbox API — no Zapier, no task quotas.

## Requirements

- Python 3.8+
- `pip install -r requirements.txt` (core: `requests`; the Kick VOD tool also
  needs `playwright` + `nest_asyncio` and `ffmpeg` on PATH — in Colab these are
  installed by the cell automatically)

## Setup

### 1. Create a Dropbox app

1. Go to the [Dropbox App Console](https://www.dropbox.com/developers/apps) and
   create an app with **Scoped Access**.
2. Under **Permissions**, enable at least `files.content.write` (and
   `files.content.read` if you want the folder-count verification in
   `upload_clips.py`). Re-generate tokens after changing scopes.
3. Note the app's **App key** and **App secret**.
4. Generate a long-lived **refresh token** (OAuth `token_access_type=offline`).
   A refresh token never expires, so you authenticate once and the helpers mint
   short-lived access tokens automatically on every run.

### 2. Find your team namespace ID

If you upload into a Dropbox **Team / shared** space rather than your personal
folder, every API call must carry a `Dropbox-API-Path-Root` header pointing at
the team namespace. This is the numeric **namespace ID** of the team space (look
it up via the Dropbox `/2/users/get_current_account` or
`/2/team/namespaces/list` endpoints, or from a shared-folder's metadata). Put it
in `dropbox_team_namespace_id`. For a purely personal account you can use your
root namespace ID.

### 3. Get an OpusClip API key (for the clips tool)

From your OpusClip account, obtain an **API key** and your **org ID**. These map
to `opusclip_api_key` and `opusclip_org_id`.

### 4. Fill in your secrets

Copy the example file and fill in real values:

```bash
cp .secrets.example.json .secrets.json
# edit .secrets.json
```

`.secrets.json` is git-ignored. **Never commit it.**

```json
{
  "dropbox_app_key": "...",
  "dropbox_app_secret": "...",
  "dropbox_refresh_token": "...",
  "dropbox_team_namespace_id": "...",
  "opusclip_api_key": "...",
  "opusclip_org_id": "..."
}
```

## Usage

### opusclip-to-dropbox

```bash
python upload_clips.py <DROPBOX_DIR> <PROJECT_ID> [PROJECT_ID ...]
```

- `<DROPBOX_DIR>` — destination folder inside the (team) namespace, e.g.
  `/Archive/2026/05.20 - my stream/highlights`.
- `<PROJECT_ID>` — one or more OpusClip project IDs. Each project's clips are
  queued into the destination folder; filenames are derived from clip titles and
  sanitized for cross-platform safety.

The script prints a per-clip success/failure log, a summary, and (if read scope
is enabled) a final count of the entries in the destination folder.

### kick-vod-to-dropbox

`UPLOAD_VOD_TO_DROPBOX.py` is designed to be pasted into a **Google Colab** cell
(it installs Playwright, Chromium, and ffmpeg at runtime). Before running, set
the two per-VOD values at the top of the file (or via environment variables):

- `KICK_URL` — the VOD URL, `https://kick.com/<channel>/videos/<vod-uuid>`
- `DBX_DIR` — destination Dropbox folder

Credentials are read from `.secrets.json` if present, otherwise from the
environment variables `DBX_APP_KEY`, `DBX_APP_SECRET`, `DBX_REFRESH_TOKEN`, and
`DBX_NS_ID`. In Colab, set them with `os.environ[...] = ...` in a prior cell or
upload a `.secrets.json`.

The cell loads the VOD page through a stealth-configured Playwright browser to
clear Cloudflare, reads the VOD's `m3u8` source from the Kick API (using the
cookies the browser earned), downloads it with `ffmpeg -c copy`, and uploads the
result to Dropbox — directly for small files, or via a chunked
`upload_session` (100 MB chunks) for large ones.

## Security

This repo is intentionally free of credentials. All secrets live in
`.secrets.json` (git-ignored) or environment variables and are never hardcoded.
If you fork this, keep it that way.

## License

MIT — see [LICENSE](LICENSE).
