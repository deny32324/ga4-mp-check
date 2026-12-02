# ga4-mp-check

Validate Google Analytics 4 **Measurement Protocol** payloads *before* you send them.

GA4's `/mp/collect` endpoint answers `204 No Content` to almost anything, even when it
silently drops your events. `ga4-mp-check` catches the common mistakes offline (reserved
names, length limits, missing IDs, stale timestamps, incomplete e-commerce events) and can
optionally ask Google's **debug** endpoint for a second opinion.

- Pure Python 3.10+, standard library only, no dependencies
- Works on a single payload, a list of payloads, or stdin
- Human-readable report or `--json` for CI pipelines
- Non-zero exit code on errors, so it drops straight into tests and pre-commit hooks

## Install

```bash
pip install git+https://github.com/deny32324/ga4-mp-check
```

## Usage

```bash
# check a file (one payload object or a JSON array of payloads)
ga4-mp-check payload.json

# read from stdin
cat payload.json | ga4-mp-check -

# machine-readable output; treat warnings as failures
ga4-mp-check payload.json --json --strict

# also validate against Google's debug endpoint
export GA4_API_SECRET=your-api-secret
ga4-mp-check payload.json --validate-server --measurement-id G-XXXXXXX
```

Exit codes: `0` no errors, `1` errors found (or warnings with `--strict`, or server
validation messages), `2` bad input or missing options.

### Online mode

`--validate-server` POSTs each payload to
`https://www.google-analytics.com/debug/mp/collect` and prints the returned
`validationMessages`. The debug endpoint never records data, and this tool **never** sends
to the real `/mp/collect` endpoint. The API secret can be passed with `--api-secret` or the
`GA4_API_SECRET` environment variable (preferred, keeps it out of shell history). It is never
printed in the output.

## What is checked

| Check | Rule |
| --- | --- |
| Identity | `client_id` (web) or `app_instance_id` (app) is required, not both |
| Events per request | at most 25 |
| Event name | at most 40 chars, starts with a letter, only letters/digits/underscores |
| Reserved names | prefixes `ga_`, `google_`, `firebase_`; reserved events such as `session_start`, `first_visit`, `user_engagement`, `screen_view`, `first_open`, ... |
| Params per event | at most 25 |
| Param name / value | name at most 40 chars, string value at most 100 chars |
| User properties | at most 25; name at most 24 chars, value at most 36 chars; reserved names such as `user_id`, `first_open_time` |
| `timestamp_micros` | request and event level; not in the future, not older than 72 hours |
| Recommended events | `purchase` needs `transaction_id`, `currency`, `value`; `refund` needs `transaction_id`; `value` without `currency` on e-commerce events |
| Items | every entry in `items` needs `item_id` or `item_name` |
| Warnings | non-numeric `value`, nested objects as params, missing `session_id`/`engagement_time_msec` (events may not show in realtime or session reports) |

## Example output

```text
$ ga4-mp-check examples/invalid.json
Payload #1
  ERROR   $: use either client_id (web) or app_instance_id (app), not both
  ERROR   $.events[0].name: Event name 'session_start' is reserved
  ERROR   $.events[1].name: Event name 'ga_custom_event' uses a reserved prefix (google_, ga_, firebase_)
  ERROR   $.events[2].name: Event name '1st-signup' must start with a letter and contain only letters, digits and underscores
  ERROR   $.events[3].params: 'purchase' requires param 'transaction_id'
  ERROR   $.events[3].params: 'purchase' requires param 'currency'
  WARNING $.events[3].params.value: value should be a number
  ERROR   $.events[3].params.items[0]: item requires item_id or item_name
  ERROR   $.user_properties.favourite_product_category_name: User property name 'favourite_product_category_name' is 31 chars (max 24)
  ERROR   $.user_properties.favourite_store: value is 38 chars (max 36)
  ERROR   $.user_properties.user_id: User property name 'user_id' is reserved
Payload #2
  ERROR   $: client_id or app_instance_id is required
  ERROR   $.events[0].timestamp_micros: timestamp is older than 72 hours
  WARNING $.events[0].params: no session_id / engagement_time_msec; event may not appear in realtime or session reports

2 payload(s): 12 error(s), 2 warning(s)
```

## Use as a library

```python
from ga4_mp_check import check_payload

for issue in check_payload(payload):
    print(issue.level, issue.path, issue.message)
```

## Where the limits come from

All limits and reserved names come from the official Google documentation:

- [Measurement Protocol (GA4) overview](https://developers.google.com/analytics/devguides/collection/protocol/ga4)
- [Measurement Protocol reference: limitations and reserved names](https://developers.google.com/analytics/devguides/collection/protocol/ga4/reference)
- [Validating events](https://developers.google.com/analytics/devguides/collection/protocol/ga4/validating-events)
- [Recommended events](https://developers.google.com/analytics/devguides/collection/ga4/reference/events)

Google can change these limits at any time (GA4 360 properties, for example, allow longer
parameter values). If you spot a rule that is out of date, please open an issue or PR with a
link to the docs.

## Contributing

Contributions are welcome.

1. Fork the repository and create a branch.
2. Install in editable mode: `pip install -e . pytest`
3. Add a test for your change and run `pytest -q`.
4. Keep the tool dependency-free (standard library only) and tests offline: mock any network call.
5. Open a pull request describing the change and, for new rules, linking the official GA4 docs.

## License

[MIT](LICENSE)
