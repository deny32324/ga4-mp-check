"""Online validation against the GA4 Measurement Protocol *debug* endpoint only."""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

DEBUG_URL = "https://www.google-analytics.com/debug/mp/collect"


def validate_with_server(payload: dict, measurement_id: str, api_secret: str,
                         timeout: float = 10.0) -> list[dict]:
    """POST payload to the debug endpoint and return its validationMessages.

    Events sent to /debug/mp/collect are never recorded in reports.
    """
    query = urllib.parse.urlencode({"measurement_id": measurement_id, "api_secret": api_secret})
    req = urllib.request.Request(
        f"{DEBUG_URL}?{query}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8") or "{}"
    return json.loads(body).get("validationMessages", [])
