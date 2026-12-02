"""Offline validation rules for GA4 Measurement Protocol payloads.

Limits follow the official GA4 Measurement Protocol documentation
(https://developers.google.com/analytics/devguides/collection/protocol/ga4).
"""
from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass

MAX_EVENTS = 25
MAX_EVENT_PARAMS = 25
MAX_USER_PROPERTIES = 25
MAX_EVENT_NAME_LEN = 40
MAX_PARAM_NAME_LEN = 40
MAX_PARAM_VALUE_LEN = 100
MAX_USER_PROP_NAME_LEN = 24
MAX_USER_PROP_VALUE_LEN = 36
MAX_TIMESTAMP_AGE_US = 72 * 3600 * 1_000_000
FUTURE_TOLERANCE_US = 60 * 1_000_000  # allow for small clock skew

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
RESERVED_PREFIXES = ("google_", "ga_", "firebase_")
RESERVED_EVENTS = frozenset("""
ad_activeview ad_click ad_exposure ad_impression ad_query ad_reward adunit_exposure
app_background app_clear_data app_exception app_remove app_store_refund
app_store_subscription_cancel app_store_subscription_convert app_store_subscription_renew
app_update app_upgrade dynamic_link_app_open dynamic_link_app_update dynamic_link_first_open
error firebase_campaign firebase_in_app_message_action firebase_in_app_message_dismiss
firebase_in_app_message_impression first_open first_visit in_app_purchase
notification_dismiss notification_foreground notification_open notification_receive
notification_send os_update screen_view session_start user_engagement
""".split())
RESERVED_PARAMS = frozenset({"firebase_conversion"})
RESERVED_USER_PROPS = frozenset({
    "first_open_time", "first_visit_time", "last_deep_link_referrer", "user_id",
    "first_open_after_install",
})
# Recommended e-commerce events whose value is counted only with currency.
VALUE_EVENTS = frozenset({
    "purchase", "refund", "add_to_cart", "remove_from_cart", "add_to_wishlist",
    "begin_checkout", "add_payment_info", "add_shipping_info", "view_cart", "view_item",
})
REQUIRED_PARAMS = {
    "purchase": ("transaction_id", "currency", "value"),
    "refund": ("transaction_id",),
}


@dataclass
class Issue:
    level: str  # "error" or "warning"
    path: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def _name_issues(name, path, kind, max_len, reserved=frozenset()) -> list[Issue]:
    if not isinstance(name, str) or not name:
        return [Issue("error", path, f"{kind} name must be a non-empty string")]
    out = []
    if len(name) > max_len:
        out.append(Issue("error", path, f"{kind} name '{name}' is {len(name)} chars (max {max_len})"))
    if not NAME_RE.match(name):
        out.append(Issue("error", path, f"{kind} name '{name}' must start with a letter and "
                                        "contain only letters, digits and underscores"))
    if name.lower().startswith(RESERVED_PREFIXES):
        out.append(Issue("error", path, f"{kind} name '{name}' uses a reserved prefix "
                                        f"({', '.join(RESERVED_PREFIXES)})"))
    if name in reserved:
        out.append(Issue("error", path, f"{kind} name '{name}' is reserved"))
    return out


def _check_params(params, path) -> list[Issue]:
    if not isinstance(params, dict):
        return [Issue("error", path, "params must be an object")]
    out = []
    if len(params) > MAX_EVENT_PARAMS:
        out.append(Issue("error", path, f"{len(params)} params (max {MAX_EVENT_PARAMS} per event)"))
    for key, value in params.items():
        p = f"{path}.{key}"
        out += _name_issues(key, p, "Param", MAX_PARAM_NAME_LEN, RESERVED_PARAMS)
        if isinstance(value, str) and len(value) > MAX_PARAM_VALUE_LEN:
            out.append(Issue("error", p, f"value is {len(value)} chars (max {MAX_PARAM_VALUE_LEN})"))
        elif isinstance(value, dict):
            out.append(Issue("warning", p, "nested objects are not supported as param values"))
        elif isinstance(value, list) and key != "items":
            out.append(Issue("warning", p, "arrays are only supported for the 'items' param"))
    return out


def _check_items(items, path) -> list[Issue]:
    if not isinstance(items, list):
        return [Issue("error", path, "items must be an array")]
    out = []
    for i, item in enumerate(items):
        ip = f"{path}[{i}]"
        if not isinstance(item, dict):
            out.append(Issue("error", ip, "item must be an object"))
        elif not (item.get("item_id") or item.get("item_name")):
            out.append(Issue("error", ip, "item requires item_id or item_name"))
    return out


def _check_event(event, path, now_us) -> list[Issue]:
    if not isinstance(event, dict):
        return [Issue("error", path, "event must be an object")]
    name = event.get("name")
    out = _name_issues(name, f"{path}.name", "Event", MAX_EVENT_NAME_LEN, RESERVED_EVENTS)
    params = event.get("params", {})
    out += _check_params(params, f"{path}.params")
    if not isinstance(params, dict):
        return out
    for req in REQUIRED_PARAMS.get(name, ()):
        if req not in params:
            out.append(Issue("error", f"{path}.params", f"'{name}' requires param '{req}'"))
    if (name in VALUE_EVENTS and "value" in params and "currency" not in params
            and "currency" not in REQUIRED_PARAMS.get(name, ())):
        out.append(Issue("error", f"{path}.params", f"'{name}' has 'value' but no 'currency'"))
    if "value" in params and not isinstance(params["value"], (int, float)):
        out.append(Issue("warning", f"{path}.params.value", "value should be a number"))
    if "items" in params:
        out += _check_items(params["items"], f"{path}.params.items")
    if "timestamp_micros" in event:
        out += _check_timestamp(event["timestamp_micros"], f"{path}.timestamp_micros", now_us)
    if "engagement_time_msec" not in params and "session_id" not in params:
        out.append(Issue("warning", f"{path}.params", "no session_id / engagement_time_msec; "
                                                      "event may not appear in realtime or session reports"))
    return out


def _check_timestamp(ts, path, now_us) -> list[Issue]:
    if isinstance(ts, str) and ts.isdigit():
        ts = int(ts)
    if not isinstance(ts, int) or isinstance(ts, bool):
        return [Issue("error", path, "timestamp_micros must be an integer (microseconds)")]
    if ts > now_us + FUTURE_TOLERANCE_US:
        return [Issue("error", path, "timestamp is in the future")]
    if now_us - ts > MAX_TIMESTAMP_AGE_US:
        return [Issue("error", path, "timestamp is older than 72 hours")]
    return []


def check_payload(payload, now_us: int | None = None) -> list[Issue]:
    """Return all issues found in a single Measurement Protocol payload."""
    now_us = int(time.time() * 1_000_000) if now_us is None else now_us
    if not isinstance(payload, dict):
        return [Issue("error", "$", "payload must be a JSON object")]
    out = []
    has_cid, has_aid = "client_id" in payload, "app_instance_id" in payload
    if has_cid and has_aid:
        out.append(Issue("error", "$", "use either client_id (web) or app_instance_id (app), not both"))
    elif not (has_cid or has_aid):
        out.append(Issue("error", "$", "client_id or app_instance_id is required"))
    for key in ("client_id", "app_instance_id"):
        if key in payload and (not isinstance(payload[key], str) or not payload[key]):
            out.append(Issue("error", f"$.{key}", f"{key} must be a non-empty string"))
    if "timestamp_micros" in payload:
        out += _check_timestamp(payload["timestamp_micros"], "$.timestamp_micros", now_us)

    events = payload.get("events")
    if not isinstance(events, list) or not events:
        out.append(Issue("error", "$.events", "events must be a non-empty array"))
    else:
        if len(events) > MAX_EVENTS:
            out.append(Issue("error", "$.events", f"{len(events)} events (max {MAX_EVENTS} per request)"))
        for i, ev in enumerate(events):
            out += _check_event(ev, f"$.events[{i}]", now_us)

    props = payload.get("user_properties", {})
    if not isinstance(props, dict):
        out.append(Issue("error", "$.user_properties", "user_properties must be an object"))
        props = {}
    if len(props) > MAX_USER_PROPERTIES:
        out.append(Issue("error", "$.user_properties",
                         f"{len(props)} user properties (max {MAX_USER_PROPERTIES})"))
    for key, prop in props.items():
        p = f"$.user_properties.{key}"
        out += _name_issues(key, p, "User property", MAX_USER_PROP_NAME_LEN, RESERVED_USER_PROPS)
        value = prop.get("value") if isinstance(prop, dict) else None
        if not isinstance(prop, dict) or "value" not in prop:
            out.append(Issue("error", p, 'user property must be an object like {"value": ...}'))
        elif isinstance(value, str) and len(value) > MAX_USER_PROP_VALUE_LEN:
            out.append(Issue("error", p, f"value is {len(value)} chars (max {MAX_USER_PROP_VALUE_LEN})"))
    return out
