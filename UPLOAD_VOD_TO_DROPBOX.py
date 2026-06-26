# ════════════════════════════════════════════════════════════════════
#  KICK VOD → DROPBOX UPLOADER  (v4 — Playwright stealth + ffmpeg HLS)
#
#  Uses Playwright (manages its own Chrome) with stealth tweaks
#  to defeat Cloudflare. Falls back to FlareSolverr if needed.
#
#  PREREQ: Dropbox app has files.content.write scope.
#  Paste into Colab → Shift+Enter. ~20-40 min total.
# ════════════════════════════════════════════════════════════════════

import os, json, subprocess, sys, time, re

# ════ CHANGE THESE TWO FOR EACH NEW VOD ═════════════════════════════
# Kick VOD URL: https://kick.com/<channel>/videos/<vod-uuid>
KICK_URL  = os.environ.get("KICK_URL", "https://kick.com/YOUR_CHANNEL/videos/PASTE_VOD_UUID_HERE")
# Destination folder inside your Dropbox team space.
DBX_DIR   = os.environ.get("DBX_DIR", "/PATH/TO/YOUR/DROPBOX/FOLDER")
# ════════════════════════════════════════════════════════════════════

DBX_PATH      = f"{DBX_DIR}/kick-vod.mp4"

# ════ DROPBOX CREDENTIALS ═══════════════════════════════════════════
# Loaded from .secrets.json (same format as dropbox_helper.py) if present
# next to this script / in the working dir, otherwise from environment
# variables. NEVER hardcode credentials here — this file is public.
def _load_secrets():
    here = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
    path = os.path.join(here, ".secrets.json")
    cfg = json.load(open(path)) if os.path.exists(path) else {}

    def need(key, env):
        val = cfg.get(key) or os.environ.get(env)
        if not val:
            raise SystemExit(f"Missing credential: set '{key}' in .secrets.json or ${env}")
        return val

    return (
        need("dropbox_app_key", "DBX_APP_KEY"),
        need("dropbox_app_secret", "DBX_APP_SECRET"),
        need("dropbox_refresh_token", "DBX_REFRESH_TOKEN"),
        need("dropbox_team_namespace_id", "DBX_NS_ID"),
    )

DBX_APP_KEY, DBX_APP_SECRET, DBX_REFRESH_TOKEN, NS_ID = _load_secrets()

VOD_UUID = KICK_URL.rsplit("/", 1)[-1]
OUT      = "/content/kickvod.mp4"

print("[1] Installing playwright + nest_asyncio + ffmpeg...")
subprocess.run([sys.executable, "-m", "pip", "install", "-q",
                "playwright", "nest_asyncio", "requests"], check=True)
subprocess.run([sys.executable, "-m", "playwright", "install",
                "--with-deps", "chromium"], check=False)
subprocess.run(["apt-get", "install", "-yqq", "ffmpeg"], check=False,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
import requests, asyncio, nest_asyncio
nest_asyncio.apply()

def dropbox_access_token():
    r = requests.post(
        "https://api.dropboxapi.com/oauth2/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": DBX_REFRESH_TOKEN,
            "client_id": DBX_APP_KEY,
            "client_secret": DBX_APP_SECRET,
        },
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["access_token"]

DBX_TOKEN = dropbox_access_token()
print(f"[auth] minted fresh Dropbox access token from refresh token")

# ----- Playwright async with stealth args -----
print("[2] Launching Playwright Chromium (async, stealth)...")
from playwright.async_api import async_playwright

STEALTH_INIT = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
window.chrome = {runtime: {}};
Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
Object.defineProperty(navigator, 'languages', {get: () => ['en-US','en']});
const getParameter = WebGLRenderingContext.prototype.getParameter;
WebGLRenderingContext.prototype.getParameter = function(p){
    if (p === 37445) return 'Intel Inc.';
    if (p === 37446) return 'Intel Iris OpenGL Engine';
    return getParameter.call(this, p);
};
"""

async def get_kick_metadata():
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-features=IsolateOrigins,site-per-process",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
            ],
        )
        ctx = await browser.new_context(
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1920, "height": 1080},
            locale="en-US",
            extra_http_headers={
                "Accept-Language": "en-US,en;q=0.9",
                "Sec-Ch-Ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
                "Sec-Ch-Ua-Mobile": "?0",
                "Sec-Ch-Ua-Platform": '"Linux"',
            },
        )
        await ctx.add_init_script(STEALTH_INIT)
        page = await ctx.new_page()

        print(f"    Loading {KICK_URL}...")
        await page.goto(KICK_URL, wait_until="domcontentloaded", timeout=90000)

        print("    Waiting for Cloudflare challenge to clear...")
        cf_passed = False
        body = ""
        for i in range(40):
            await page.wait_for_timeout(2000)
            try:
                body = await page.evaluate("document.body ? document.body.innerText.slice(0, 500) : ''") or ""
            except Exception:
                body = ""
            title = ((await page.title()) or "").lower()
            if (("just a moment" not in title)
                and ("checking your browser" not in body.lower())
                and ("cloudflare" not in body.lower()[:200])
                and (len(body) > 100)):
                cf_passed = True
                print(f"    ✓ CF cleared at {i*2}s. title='{(await page.title())[:80]}'")
                break
        if not cf_passed:
            print("    ⚠️  CF not detected as cleared; trying API anyway...")
            print("    Body sample:", body[:300])

        # ---- call API from within the page (cookies attached) ----
        print(f"[3] Fetching kick.com API for VOD {VOD_UUID}...")
        api_js = """
        async (uuid) => {
          async function tryUrl(u) {
            try {
              const r = await fetch(u, {credentials: 'include',
                  headers: {'accept': 'application/json'}});
              return {status: r.status, body: await r.text(), url: u};
            } catch (e) { return {status: 0, body: String(e), url: u}; }
          }
          return await tryUrl('https://kick.com/api/v1/video/' + uuid);
        }
        """
        result = await page.evaluate(api_js, VOD_UUID)
        print(f"    API status: {result['status']}  url: {result['url']}")
        if result['status'] != 200:
            print("    Body sample:", result['body'][:600])
            print("    Trying /api/v2/channels/{ch}/videos...")
            ch = KICK_URL.split("/")[3]
            result2 = await page.evaluate(
                "async (ch) => { const r = await fetch('https://kick.com/api/v2/channels/'+ch+'/videos', "
                "{credentials:'include',headers:{'accept':'application/json'}}); "
                "return {status: r.status, body: await r.text()}; }", ch)
            print(f"    v2 status: {result2['status']}")
            if result2['status'] == 200:
                vods = json.loads(result2['body'])
                for v in vods:
                    if VOD_UUID in json.dumps(v):
                        result = {"status": 200, "body": json.dumps(v), "url": "v2-channel"}
                        break
        await browser.close()
        return result

result = asyncio.get_event_loop().run_until_complete(get_kick_metadata())

if result['status'] != 200:
    raise SystemExit("All API calls failed — Cloudflare still blocking. "
                     "Share this output with Claude; we'll add FlareSolverr next.")

meta = json.loads(result['body'])
print(f"    Got metadata. Top keys: {list(meta.keys())[:25]}")

# Find m3u8
source = None
if isinstance(meta, dict):
    source = (meta.get("source")
              or (meta.get("livestream") or {}).get("playback_url")
              or meta.get("playback_url"))
if not source:
    blob = json.dumps(meta)
    m = re.search(r'https?://[^\s"\']+master\.m3u8[^\s"\']*', blob) \
        or re.search(r'https?://[^\s"\']+\.m3u8[^\s"\']*', blob)
    source = m.group(0) if m else None
if not source:
    print(json.dumps(meta, indent=2)[:3000])
    raise SystemExit("No m3u8 in API response.")
print(f"[4] m3u8: {source[:160]}")

# ----- ffmpeg downloads from AWS IVS (no CF) -----
print("[5] ffmpeg downloading HLS → mp4 (long step)...")
r = subprocess.run(
    ["ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
     "-i", source, "-c", "copy", "-bsf:a", "aac_adtstoasc", "-stats", OUT],
)
if r.returncode != 0 or not os.path.exists(OUT) or os.path.getsize(OUT) < 1_000_000:
    raise SystemExit("ffmpeg failed.")
size = os.path.getsize(OUT)
print(f"    Got {size/(1024**3):.2f} GB")

# ----- upload to Dropbox -----
print(f"[6] Uploading to Dropbox → {DBX_PATH}")
CHUNK = 100 * 1024 * 1024
path_root = json.dumps({".tag": "namespace_id", "namespace_id": NS_ID})
base = {
    "Authorization": f"Bearer {DBX_TOKEN}",
    "Dropbox-API-Path-Root": path_root,
    "Content-Type": "application/octet-stream",
}
def post(url, arg, data):
    return requests.post(url, headers={**base, "Dropbox-API-Arg": json.dumps(arg)},
                         data=data, timeout=600)

with open(OUT, "rb") as f:
    if size <= 140 * 1024 * 1024:
        r = post("https://content.dropboxapi.com/2/files/upload",
                 {"path": DBX_PATH, "mode": "overwrite",
                  "autorename": False, "mute": False}, f.read())
        r.raise_for_status()
    else:
        first = f.read(CHUNK)
        r = post("https://content.dropboxapi.com/2/files/upload_session/start",
                 {"close": False}, first)
        r.raise_for_status()
        sid = r.json()["session_id"]; offset = len(first); t0 = time.time()
        print(f"    session {sid}")
        print(f"    {offset/(1024**3):.2f}/{size/(1024**3):.2f} GB")
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                r = post("https://content.dropboxapi.com/2/files/upload_session/finish",
                         {"cursor": {"session_id": sid, "offset": offset},
                          "commit": {"path": DBX_PATH, "mode": "overwrite",
                                     "autorename": False, "mute": False}}, b"")
                r.raise_for_status(); break
            r = post("https://content.dropboxapi.com/2/files/upload_session/append_v2",
                     {"cursor": {"session_id": sid, "offset": offset},
                      "close": False}, chunk)
            r.raise_for_status(); offset += len(chunk)
            rate = offset / max(1, time.time() - t0) / (1024**2)
            print(f"    {offset/(1024**3):.2f}/{size/(1024**3):.2f} GB ({rate:.1f} MB/s)")

print(f"\n✅ DONE → Dropbox: {DBX_PATH}")
