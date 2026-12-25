#!/usr/bin/env python3
"""Pre-deployment environment, TCP, HTTP health, and disk capacity checker."""

import argparse
import json
import os
import shutil
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prevent automatic redirects so health checks validate exact status codes."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_env_vars(required_vars: list[str]) -> list[dict]:
    results = []
    for var_name in required_vars:
        value = os.environ.get(var_name)
        passed = bool(value and value.strip())
        results.append(
            {
                "check": f"env:{var_name}",
                "passed": passed,
                "detail": "set" if passed else "missing or empty",
            }
        )
    return results


def check_tcp_targets(targets: list[dict], timeout: float) -> list[dict]:
    results = []
    for index, target in enumerate(targets):
        host = target.get("host")
        raw_port = target.get("port")
        if not isinstance(host, str) or not host.strip():
            results.append(
                {
                    "check": f"tcp:index-{index}",
                    "passed": False,
                    "detail": "missing or empty 'host' field in config",
                }
            )
            continue

        try:
            port = int(raw_port)
            if not (1 <= port <= 65535):
                raise ValueError("port out of range")
        except (TypeError, ValueError):
            results.append(
                {
                    "check": f"tcp:{host.strip()}:{raw_port}",
                    "passed": False,
                    "detail": "invalid port (must be an integer between 1 and 65535)",
                }
            )
            continue

        host = host.strip()
        label = f"tcp:{host}:{port}"
        try:
            with socket.create_connection((host, port), timeout=timeout):
                results.append(
                    {"check": label, "passed": True, "detail": "reachable"}
                )
        except OSError as exc:
            results.append(
                {"check": label, "passed": False, "detail": str(exc)}
            )
    return results


def check_http_endpoints(endpoints: list[dict], timeout: float) -> list[dict]:
    results = []
    opener = urllib.request.build_opener(NoRedirectHandler())
    for index, endpoint in enumerate(endpoints):
        url = endpoint.get("url")
        if not isinstance(url, str) or not url.strip():
            results.append(
                {
                    "check": f"http:index-{index}",
                    "passed": False,
                    "detail": "missing or empty 'url' field in config",
                }
            )
            continue

        url = url.strip()
        label = f"http:{url}"
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            results.append(
                {
                    "check": label,
                    "passed": False,
                    "detail": "invalid URL (must include http:// or https:// and host)",
                }
            )
            continue

        try:
            expected_status = int(endpoint.get("expected_status", 200))
        except (TypeError, ValueError):
            results.append(
                {
                    "check": label,
                    "passed": False,
                    "detail": "invalid 'expected_status' (must be an integer)",
                }
            )
            continue

        req = urllib.request.Request(
            url,
            headers={"User-Agent": "deploy-preflight-check/1.0"},
            method="GET",
        )
        try:
            with opener.open(req, timeout=timeout) as resp:
                status = resp.getcode()
                passed = status == expected_status
                results.append(
                    {
                        "check": label,
                        "passed": passed,
                        "detail": f"HTTP {status} (expected {expected_status})",
                    }
                )
        except urllib.error.HTTPError as exc:
            passed = exc.code == expected_status
            results.append(
                {
                    "check": label,
                    "passed": passed,
                    "detail": f"HTTP {exc.code} (expected {expected_status})",
                }
            )
        except (urllib.error.URLError, OSError) as exc:
            results.append(
                {"check": label, "passed": False, "detail": str(exc)}
            )
    return results


def check_disk_space(path: str, min_free_mb: int) -> dict:
    try:
        usage = shutil.disk_usage(path)
    except OSError as exc:
        return {"check": f"disk:{path}", "passed": False, "detail": str(exc)}

    free_mb = usage.free // (1024 * 1024)
    passed = free_mb >= min_free_mb
    return {
        "check": f"disk:{path}",
        "passed": passed,
        "detail": f"{free_mb} MB free (minimum {min_free_mb} MB)",
    }


def load_config(config_path: Path) -> dict:
    with config_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("Configuration root must be a JSON object.")
    return data


def run_preflight(config: dict, timeout: float) -> list[dict]:
    results = []
    results.extend(check_env_vars(config.get("required_env", [])))
    results.extend(check_tcp_targets(config.get("tcp_targets", []), timeout))
    results.extend(
        check_http_endpoints(config.get("http_endpoints", []), timeout)
    )
    disk_cfg = config.get("disk", {})
    if disk_cfg:
        results.append(
            check_disk_space(
                disk_cfg.get("path", "/"),
                int(disk_cfg.get("min_free_mb", 512)),
            )
        )
    return results


def run_self_test() -> int:
    """Validate error-handling test cases without external network dependencies."""
    cases = [
        (
            "missing env var fails cleanly",
            check_env_vars(["__PREFLIGHT_MISSING_VAR__"])[0]["passed"] is False,
        ),
        (
            "missing TCP host fails cleanly",
            check_tcp_targets([{"port": 80}], 1.0)[0]["passed"] is False,
        ),
        (
            "out-of-range TCP port fails cleanly",
            check_tcp_targets([{"host": "127.0.0.1", "port": 70000}], 1.0)[0][
                "passed"
            ]
            is False,
        ),
        (
            "missing HTTP url field fails cleanly",
            check_http_endpoints([{}], 1.0)[0]["passed"] is False,
        ),
        (
            "disallowed file:// URL scheme rejected",
            check_http_endpoints([{"url": "file:///etc/passwd"}], 1.0)[0][
                "passed"
            ]
            is False,
        ),
        (
            "non-integer expected_status rejected",
            check_http_endpoints(
                [{"url": "https://example.com", "expected_status": "ok"}], 1.0
            )[0]["passed"]
            is False,
        ),
        (
            "invalid disk mount path fails cleanly",
            check_disk_space("/nonexistent-preflight-mount", 10)["passed"]
            is False,
        ),
    ]

    failed = 0
    for name, ok in cases:
        status = "PASS" if ok else "FAIL"
        if not ok:
            failed += 1
        print(f"[SELF-TEST {status}] {name}")

    print(f"Self-test summary: {len(cases) - failed}/{len(cases)} passed.")
    return 1 if failed else 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run pre-deployment checks from a JSON manifest."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.json"),
        help="Path to the preflight JSON configuration file.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=3.0,
        help="Network timeout in seconds for TCP and HTTP checks (must be > 0).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit check results as JSON for CI/CD pipelines.",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run built-in error validation test cases and exit.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.self_test:
        return run_self_test()

    if args.timeout <= 0:
        print("ERROR: --timeout must be greater than 0.", file=sys.stderr)
        return 2

    if not args.config.is_file():
        print(f"ERROR: Config file not found: {args.config}", file=sys.stderr)
        return 2

    try:
        config = load_config(args.config)
    except (json.JSONDecodeError, ValueError, OSError) as exc:
        print(f"ERROR: Invalid configuration file: {exc}", file=sys.stderr)
        return 2

    results = run_preflight(config, args.timeout)
    failed = sum(1 for item in results if not item["passed"])

    if args.json:
        payload = {
            "service": config.get("service", "unknown"),
            "passed": failed == 0,
            "failed_count": failed,
            "results": results,
        }
        print(json.dumps(payload, indent=2))
    else:
        for item in results:
            status = "PASS" if item["passed"] else "FAIL"
            print(f"[{status}] {item['check']} - {item['detail']}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
