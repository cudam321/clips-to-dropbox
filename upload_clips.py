"""Upload OpusClip project clips to Dropbox via /files/save_url."""
import json
import os
import re
import sys
import time
import requests
import dropbox_helper as dbx

OPUS_BASE = "https://api.opus.pro/api/exportable-clips"
SECRETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".secrets.json")


def sanitize(name):
    # Dropbox-safe filename: drop / \ ? * < > | ", trim, collapse spaces
    n = re.sub(r'[\\/:?*<>|"]', "", name).strip().rstrip(". ")
    n = re.sub(r"\s+", " ", n)
    return n[:200]  # keep within filename limits


def fetch_clips(project_id):
    cfg = json.load(open(SECRETS))
    r = requests.get(
        OPUS_BASE,
        params={
            "q": "findByProjectId",
            "projectId": project_id,
            "pageSize": 200,
        },
        headers={
            "Authorization": f"Bearer {cfg['opusclip_api_key']}",
            "x-opus-org-id": cfg["opusclip_org_id"],
        },
        timeout=60,
    )
    r.raise_for_status()
    return r.json().get("data", [])


def upload_project(project_id, dropbox_dir):
    clips = fetch_clips(project_id)
    print(f"\n[{project_id}] {len(clips)} clips")
    ok, fail = 0, []
    for i, c in enumerate(clips, 1):
        title = c.get("title") or c["id"]
        fname = sanitize(title) + ".mp4"
        url = c.get("uriForExport")
        if not url:
            fail.append((title, "no uriForExport"))
            continue
        path = f"{dropbox_dir}/{fname}"
        status, body = dbx.save_url(path, url)
        if status == 200 and "async_job_id" in body:
            ok += 1
            print(f"  {i:3d}/{len(clips)} ✓ {fname[:70]}")
        else:
            fail.append((fname, f"HTTP {status}: {body}"))
            print(f"  {i:3d}/{len(clips)} ✗ {fname[:70]} -> {status} {body}")
        time.sleep(0.05)  # gentle throttle
    return ok, fail


def main():
    if len(sys.argv) < 3:
        print("usage: upload_clips.py <DROPBOX_DIR> <PROJECT_ID> [PROJECT_ID...]")
        sys.exit(2)
    dropbox_dir = sys.argv[1].rstrip("/")
    projects = sys.argv[2:]
    summary = []
    for pid in projects:
        ok, fail = upload_project(pid, dropbox_dir)
        summary.append((pid, ok, len(fail), fail))

    print("\n=== SUMMARY ===")
    for pid, ok, fcount, fail in summary:
        print(f"{pid}: queued {ok} / failed {fcount}")
        for f in fail:
            print(f"  - {f[0]}: {f[1]}")

    # verify final count
    status, body = dbx.list_folder(dropbox_dir)
    if status == 200:
        entries = body.get("entries", [])
        print(f"\n[verify] {len(entries)} entries currently in folder")


if __name__ == "__main__":
    main()
