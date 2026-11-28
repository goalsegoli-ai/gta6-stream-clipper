"""Probe: from THIS machine, list Gemini models and try a tiny generateContent
call on the shortlist, printing the HTTP status for each. Uses only the
GEMINI_API_KEY env var; the key itself is never printed."""

import json
import os
import urllib.error
import urllib.request

KEY = os.environ.get("GEMINI_API_KEY", "")
BASE = "https://generativelanguage.googleapis.com/v1beta"

CANDIDATES = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-flash-latest",
    "gemini-flash-lite-latest",
    "gemini-pro-latest",
    "gemini-3-flash-preview",
    "gemini-3.5-flash",
    "gemini-2.5-pro",
    "gemma-4-31b-it",
]


def call(method, url, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Content-Type": "application/json",
        "x-goog-api-key": KEY,
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            body = ""
        return exc.code, body
    except Exception as exc:  # noqa: BLE001
        return "ERR", str(exc)


def main():
    if not KEY:
        print("GEMINI_API_KEY is not set")
        return
    status, body = call("GET", f"{BASE}/models?pageSize=100")
    print(f"LIST MODELS -> HTTP {status}")
    if status == 200:
        try:
            names = [m.get("name", "") for m in json.loads(body).get("models", [])]
            print(f"  {len(names)} models listed from this machine")
            for cand in CANDIDATES:
                print(f"  listed: models/{cand}: {'YES' if 'models/' + cand in names else 'no'}")
        except Exception as exc:  # noqa: BLE001
            print("  (could not parse list)", exc)
    else:
        print("  ", " ".join(body.split())[:300])
    for cand in CANDIDATES:
        status, body = call("POST", f"{BASE}/models/{cand}:generateContent",
                            {"contents": [{"parts": [{"text": "Reply with just: OK"}]}]})
        snippet = " ".join(body.split())[:160]
        print(f"CALL {cand} -> HTTP {status}  {snippet}")


if __name__ == "__main__":
    main()
