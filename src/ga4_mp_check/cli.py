"""Command-line interface for ga4-mp-check."""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error

from . import __version__
from .checks import check_payload
from .server import validate_with_server


def _load(path: str):
    if path == "-":
        return json.load(sys.stdin)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _redact(text: str, secret: str | None) -> str:
    return text.replace(secret, "***") if secret else text


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ga4-mp-check",
        description="Validate GA4 Measurement Protocol payloads before sending them.")
    p.add_argument("file", nargs="?", default="-",
                   help="JSON file with one payload or a list of payloads ('-' = stdin)")
    p.add_argument("--json", action="store_true", help="print machine-readable JSON")
    p.add_argument("--strict", action="store_true", help="treat warnings as failures")
    p.add_argument("--validate-server", action="store_true",
                   help="also POST to the GA4 debug endpoint (/debug/mp/collect)")
    p.add_argument("--measurement-id", help="GA4 measurement ID, e.g. G-XXXXXXX")
    p.add_argument("--api-secret", help="Measurement Protocol API secret (or env GA4_API_SECRET)")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    secret = args.api_secret or os.environ.get("GA4_API_SECRET")
    if args.validate_server and not (args.measurement_id and secret):
        print("error: --validate-server needs --measurement-id and --api-secret "
              "(or GA4_API_SECRET)", file=sys.stderr)
        return 2
    try:
        data = _load(args.file)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: cannot read input: {exc}", file=sys.stderr)
        return 2
    payloads = data if isinstance(data, list) else [data]

    results = []
    for payload in payloads:
        entry = {"issues": [i.to_dict() for i in check_payload(payload)]}
        if args.validate_server:
            try:
                entry["server"] = validate_with_server(payload, args.measurement_id, secret)
            except (urllib.error.URLError, OSError, ValueError) as exc:
                entry["server_error"] = _redact(str(exc), secret)
        results.append(entry)

    errors = sum(1 for r in results for i in r["issues"] if i["level"] == "error")
    warnings = sum(1 for r in results for i in r["issues"] if i["level"] == "warning")
    server_msgs = sum(len(r.get("server", [])) + ("server_error" in r) for r in results)

    if args.json:
        print(json.dumps({"payloads": results, "errors": errors, "warnings": warnings,
                          "server_messages": server_msgs}, indent=2))
    else:
        for n, r in enumerate(results, 1):
            print(f"Payload #{n}")
            if not r["issues"]:
                print("  OK  no offline issues")
            for i in r["issues"]:
                print(f"  {i['level'].upper():7} {i['path']}: {i['message']}")
            if "server" in r:
                if not r["server"]:
                    print("  SERVER  debug endpoint: no validation messages")
                for m in r["server"]:
                    print(f"  SERVER  {m.get('fieldPath', '')}: {m.get('description', m)}")
            if "server_error" in r:
                print(f"  SERVER  request failed: {r['server_error']}")
        print(f"\n{len(results)} payload(s): {errors} error(s), {warnings} warning(s)"
              + (f", {server_msgs} server message(s)" if args.validate_server else ""))

    failed = errors or server_msgs or (args.strict and warnings)
    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
