import copy
import time

import pytest

from ga4_mp_check.checks import check_payload

NOW = 1_800_000_000_000_000  # fixed "now" in microseconds


def base():
    return {
        "client_id": "123.456",
        "events": [{"name": "sign_up", "params": {"method": "email", "engagement_time_msec": 1}}],
    }


def messages(payload, level="error"):
    return [i.message for i in check_payload(payload, now_us=NOW) if i.level == level]


def test_valid_payload_has_no_issues():
    assert check_payload(base(), now_us=NOW) == []


@pytest.mark.parametrize("name, fragment", [
    ("a" * 41, "max 40"),
    ("1signup", "must start with a letter"),
    ("sign-up", "must start with a letter"),
    ("ga_custom", "reserved prefix"),
    ("google_thing", "reserved prefix"),
    ("firebase_x", "reserved prefix"),
    ("session_start", "is reserved"),
    ("first_visit", "is reserved"),
    ("user_engagement", "is reserved"),
])
def test_bad_event_names(name, fragment):
    p = base()
    p["events"][0]["name"] = name
    assert any(fragment in m for m in messages(p))


def test_too_many_events_and_params():
    p = base()
    p["events"] = [copy.deepcopy(p["events"][0]) for _ in range(26)]
    p["events"][0]["params"] = {f"p{i}": i for i in range(26)}
    errs = messages(p)
    assert any("26 events (max 25" in m for m in errs)
    assert any("26 params (max 25" in m for m in errs)


def test_param_name_and_value_length():
    p = base()
    p["events"][0]["params"].update({"x" * 41: 1, "long": "v" * 101, "ok": "v" * 100})
    errs = messages(p)
    assert any("41 chars (max 40)" in m for m in errs)
    assert any("101 chars (max 100)" in m for m in errs)
    assert len(errs) == 2


def test_user_property_limits():
    p = base()
    p["user_properties"] = {
        "a" * 25: {"value": "x"},
        "tier": {"value": "y" * 37},
        "user_id": {"value": "1"},
        "plain": "not-an-object",
    }
    errs = messages(p)
    assert any("25 chars (max 24)" in m for m in errs)
    assert any("37 chars (max 36)" in m for m in errs)
    assert any("'user_id' is reserved" in m for m in errs)
    assert any('{"value": ...}' in m for m in errs)


def test_client_id_and_app_instance_id():
    p = base()
    del p["client_id"]
    assert any("is required" in m for m in messages(p))
    p["client_id"], p["app_instance_id"] = "1.2", "abc"
    assert any("not both" in m for m in messages(p))
    del p["client_id"]
    assert messages(p) == []


@pytest.mark.parametrize("offset_us, fragment", [
    (3600 * 1_000_000, "in the future"),
    (-73 * 3600 * 1_000_000, "older than 72 hours"),
])
def test_timestamp_bounds(offset_us, fragment):
    p = base()
    p["timestamp_micros"] = NOW + offset_us
    assert any(fragment in m for m in messages(p))
    p = base()
    p["events"][0]["timestamp_micros"] = NOW + offset_us
    assert any(fragment in m for m in messages(p))


def test_timestamp_within_window_ok_and_default_clock():
    p = base()
    p["timestamp_micros"] = NOW - 71 * 3600 * 1_000_000
    assert messages(p) == []
    p["timestamp_micros"] = int(time.time() * 1_000_000) - 1_000_000
    assert check_payload(p) == []  # uses real clock


def test_purchase_required_params_and_items():
    p = base()
    p["events"][0] = {"name": "purchase", "params": {
        "engagement_time_msec": 1, "items": [{"item_id": "A"}, {"price": 1}],
    }}
    errs = messages(p)
    for req in ("transaction_id", "currency", "value"):
        assert any(f"requires param '{req}'" in m for m in errs)
    assert any("items[1]" in i.path and "item_id or item_name" in i.message
               for i in check_payload(p, now_us=NOW))
    assert not any("items[0]" in i.path for i in check_payload(p, now_us=NOW))


def test_value_without_currency_and_non_numeric_value():
    p = base()
    p["events"][0] = {"name": "add_to_cart",
                      "params": {"value": "9.99", "engagement_time_msec": 1,
                                 "items": [{"item_name": "Hat"}]}}
    assert any("no 'currency'" in m for m in messages(p))
    assert any("should be a number" in m for m in messages(p, "warning"))


def test_missing_session_info_is_warning_only():
    p = base()
    p["events"][0]["params"] = {"method": "email"}
    assert messages(p) == []
    assert any("session_id" in m for m in messages(p, "warning"))


def test_non_object_payload_and_empty_events():
    assert messages([]) == ["payload must be a JSON object"]
    assert any("non-empty array" in m for m in messages({"client_id": "1", "events": []}))
