"""Reusable Dropbox client: refresh_token → fresh access_token → API calls."""
import json
import os
import time
import requests

SECRETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".secrets.json")
_cache = {"token": None, "exp": 0}


def _cfg():
    with open(SECRETS) as f:
        return json.load(f)


def access_token():
    if _cache["token"] and time.time() < _cache["exp"] - 60:
        return _cache["token"]
    c = _cfg()
    r = requests.post(
        "https://api.dropboxapi.com/oauth2/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": c["dropbox_refresh_token"],
            "client_id": c["dropbox_app_key"],
            "client_secret": c["dropbox_app_secret"],
        },
        timeout=30,
    )
    r.raise_for_status()
    d = r.json()
    _cache["token"] = d["access_token"]
    _cache["exp"] = time.time() + d.get("expires_in", 14400)
    return _cache["token"]


def team_headers(extra=None):
    c = _cfg()
    h = {
        "Authorization": f"Bearer {access_token()}",
        "Dropbox-API-Path-Root": json.dumps(
            {".tag": "namespace_id", "namespace_id": c["dropbox_team_namespace_id"]}
        ),
        "Content-Type": "application/json",
    }
    if extra:
        h.update(extra)
    return h


def save_url(dropbox_path, source_url):
    r = requests.post(
        "https://api.dropboxapi.com/2/files/save_url",
        headers=team_headers(),
        data=json.dumps({"path": dropbox_path, "url": source_url}),
        timeout=60,
    )
    return r.status_code, r.json() if r.text else {}


def list_folder(dropbox_path):
    r = requests.post(
        "https://api.dropboxapi.com/2/files/list_folder",
        headers=team_headers(),
        data=json.dumps(
            {"path": dropbox_path, "recursive": False, "include_deleted": False}
        ),
        timeout=60,
    )
    return r.status_code, r.json() if r.text else {}


if __name__ == "__main__":
    # smoke test
    print("access_token (first 40):", access_token()[:40], "...")
