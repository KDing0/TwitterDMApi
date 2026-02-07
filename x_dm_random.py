#!/usr/bin/env python3
"""
x_dm_random.py

Fetch Direct Message (DM) events for the authenticated user via X API v2,
pick one at random, and print its text.

Prereqs:
- You MUST use a *user* access token. App-only (client credentials) does not work for DMs.
  X recommends OAuth 2.0 Authorization Code with PKCE for DM endpoints.

Usage:
  1) Paste your OAuth2 user access token below (USER_ACCESS_TOKEN),
     OR pass --token on the command line.
  2) python x_dm_random.py

Notes:
- /2/dm_events returns DM events for the authenticated user and supports filtering by event type.
- DM endpoints require user authentication; app-only is not supported.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional


# =========================
# In-code configuration
# =========================
USER_ACCESS_TOKEN = ""  # <-- OAuth2 user token with dm.read (and often users.read)
API_BASE = "https://api.x.com/2"

# Request only message events (skip joins/leaves)
EVENT_TYPES = "MessageCreate"

# Fields to include (text is included by default; we add sender_id/created_at for context)
DM_EVENT_FIELDS = ["created_at", "sender_id", "text", "event_type", "id"]

# Max events to retrieve (X may cap; adjust as needed)
MAX_RESULTS = 100


class XApiError(RuntimeError):
    pass


def _http_get_json(url: str, bearer_token: str, timeout_s: int = 20) -> Dict[str, Any]:
    req = urllib.request.Request(
        url=url,
        headers={
            "Authorization": f"Bearer {bearer_token}",
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = resp.read().decode("utf-8", errors="replace")
            return json.loads(data) if data else {}
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise XApiError(f"HTTP {e.code} {e.reason}: {body}") from e
    except urllib.error.URLError as e:
        raise XApiError(f"Connection error: {e}") from e
    except json.JSONDecodeError as e:
        raise XApiError(f"Invalid JSON response: {e}") from e


def fetch_dm_events(
    bearer_token: str,
    max_results: int = MAX_RESULTS,
    event_types: str = EVENT_TYPES,
    dm_event_fields: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    params = {
        "event_types": event_types,
        "max_results": str(max_results),
    }
    if dm_event_fields:
        params["dm_event.fields"] = ",".join(dm_event_fields)

    url = f"{API_BASE}/dm_events?{urllib.parse.urlencode(params)}"
    payload = _http_get_json(url, bearer_token=bearer_token)

    data = payload.get("data") or []
    if not isinstance(data, list):
        return []
    return data


def pick_random_message_event(events: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    candidates = [
        e for e in events
        if isinstance(e, dict) and e.get("event_type") == "MessageCreate" and e.get("text")
    ]
    if not candidates:
        return None
    return random.choice(candidates)


def main() -> int:
    parser = argparse.ArgumentParser(description="Pick a random DM from X API v2 and print it.")
    parser.add_argument("--token", default=None, help="OAuth2 user access token (Bearer). Overrides USER_ACCESS_TOKEN.")
    parser.add_argument("--max-results", type=int, default=MAX_RESULTS, help="Max DM events to request (default 100).")
    args = parser.parse_args()

    token = (args.token or USER_ACCESS_TOKEN or "").strip()
    if not token:
        print("Missing USER_ACCESS_TOKEN. Set it in the file or pass --token.", file=sys.stderr)
        return 2

    try:
        events = fetch_dm_events(
            bearer_token=token,
            max_results=args.max_results,
            event_types=EVENT_TYPES,
            dm_event_fields=DM_EVENT_FIELDS,
        )
    except XApiError as e:
        print(f"[x api error] {e}", file=sys.stderr)
        return 1

    if not events:
        print("No DM events returned. Check: token scope, account access tier, and DM permissions.", file=sys.stderr)
        return 0

    picked = pick_random_message_event(events)
    if not picked:
        print("No MessageCreate events with text were found in the returned data.", file=sys.stderr)
        return 0

    print("Random DM event:")
    print(f"- id: {picked.get('id')}")
    print(f"- created_at: {picked.get('created_at')}")
    print(f"- sender_id: {picked.get('sender_id')}")
    print("- text:")
    print(picked.get("text"))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
