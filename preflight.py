#!/usr/bin/env python3
"""Pre-deployment environment, TCP connectivity, and disk capacity checker."""

import argparse
import json
import os
import shutil
import socket
import sys
from pathlib import Path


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
    for target in targets:
        host = target["host"]
        port = int(target["port"])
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


def check_disk_space(path: str, min_free_mb: int) -> dict:
    usage = shutil.disk_usage(path)
    free_mb = usage.free // (1024 * 1024)
    passed = free_mb >= min_free_mb
    return {
        "check": f"disk:{path}",
        "passed": passed,
        "detail": f"{free_mb} MB free (minimum {min_free_mb} MB)",
    }


def load_config(config_path: Path) -> dict:
    with config_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def run_preflight(config: dict, timeout: float) -> list[dict]:
    results = []
    results.extend(check_env_vars(config.get("required_env", [])))
    results.extend(check_tcp_targets(config.get("tcp_targets", []), timeout))
    disk_cfg = config.get("disk", {})
    if disk_cfg:
        results.append(
            check_disk_space(
                disk_cfg.get("path", "/"),
                int(disk_cfg.get("min_free_mb", 512)),
            )
        )
    return results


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
        help="Socket timeout in seconds for TCP checks.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.config.is_file():
        print(f"ERROR: Config file not found: {args.config}", file=sys.stderr)
        return 2

    config = load_config(args.config)
    results = run_preflight(config, args.timeout)

    failed = 0
    for item in results:
        status = "PASS" if item["passed"] else "FAIL"
        if not item["passed"]:
            failed += 1
        print(f"[{status}] {item['check']} - {item['detail']}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
