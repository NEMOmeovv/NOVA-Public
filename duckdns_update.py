#!/usr/bin/env python3
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from nova.instance_config import public_host

root = Path(__file__).resolve().parent
token = (root / ".secrets" / "duckdns_token").read_text(encoding="utf-8").strip()
host = public_host().strip().lower()
suffix = ".duckdns.org"

if not host.endswith(suffix):
    raise SystemExit(
        "NOVA public_host is not a DuckDNS hostname; DuckDNS update skipped."
    )

domain = host[: -len(suffix)].strip(".")
if not domain:
    raise SystemExit("DuckDNS subdomain is not configured.")

params = urlencode({"domains": domain, "token": token, "ip": ""})
with urlopen("https://www.duckdns.org/update?" + params, timeout=15) as response:
    result = response.read().decode("utf-8").strip()

print(result)
raise SystemExit(0 if result.startswith("OK") else 1)
