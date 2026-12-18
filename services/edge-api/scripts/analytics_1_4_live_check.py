"""Read live camera and relay status. Does not change operational records."""

from __future__ import annotations

import json
import urllib.request

BASE = "http://127.0.0.1:8024"


def req(method: str, path: str, token: str | None = None, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=20) as res:
        raw = res.read()
        return json.loads(raw) if raw else None


def main() -> None:
    login = req("POST", "/api/v1/auth/login", body={"username": "admin", "password": "admin123"})
    token = login["access_token"]
    cameras = req("GET", "/api/v1/cameras", token)
    rows = []
    for cam in cameras:
        item = {"id": cam["id"], "name": cam["name"], "enabled": cam["enabled"], "status": cam.get("status")}
        if cam.get("enabled"):
            try:
                live = req("GET", f"/api/v1/cameras/{cam['id']}/live", token)
                item["live"] = {
                    "running": live.get("running"),
                    "connection_state": live.get("connection_state"),
                    "frame_age_sec": live.get("frame_age_sec"),
                    "received_fps": live.get("received_fps"),
                    "last_error": (live.get("last_error") or {}).get("message_he") if isinstance(live.get("last_error"), dict) else live.get("last_error"),
                }
            except Exception as err:  # noqa: BLE001
                item["live_error"] = str(err)
        rows.append(item)
    print(json.dumps(rows, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
