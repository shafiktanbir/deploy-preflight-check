# deploy-preflight-check

Lightweight Python 3 CLI that verifies runtime prerequisites before a service deployment starts.

## What it checks

- **Environment variables:** Confirms every key listed in `required_env` is present and non-empty.
- **TCP connectivity:** Opens a socket connection to each `host` and `port` in `tcp_targets`.
- **Disk free space:** Verifies the configured mount path has at least `min_free_mb` available.

## Usage

```bash
python3 preflight.py --config config.json --timeout 3.0
```

## Configuration (`config.json`)

```json
{
  "service": "orders-api",
  "required_env": ["HOME", "PATH"],
  "tcp_targets": [{ "host": "1.1.1.1", "port": 443 }],
  "disk": { "path": "/", "min_free_mb": 256 }
}
```

## Exit codes

- `0`: All checks passed.
- `1`: One or more checks failed.
- `2`: Configuration file was missing or unreadable.
