#!/usr/bin/env python3
"""Check the provisioned Grafana dashboard against the loaded data.

Usage: grafana-check.py [GRAFANA_URL]   (default http://localhost:3000)

Takes the dashboard as Grafana serves it (so provisioning is checked too), runs
every panel query through Grafana's /api/ds/query exactly as the browser would,
and fails if a query errors or returns no rows. Catches broken SQL, a wrong
data source uid and an empty database, which a 'container is healthy' check does not.
"""
import base64
import json
import sys
import urllib.request

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3000"
AUTH = "Basic " + base64.b64encode(b"admin:admin").decode()
ARCH = "'riscv64','aarch64'"  # what the 'All' value of $arch expands to


def call(path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(URL + path, method="POST" if body else "GET",
                                 data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": AUTH, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def rows(result: dict) -> int:
    return sum(len(frame["data"]["values"][0]) if frame["data"]["values"] else 0
               for frame in result.get("frames", []))


def main() -> int:
    health = call("/api/datasources/uid/rvci-pg/health")
    print(f"data source: {health['status']} ({health['message']})")
    dash = call("/api/dashboards/uid/rvci-metrics")["dashboard"]
    failed = 0
    for panel in dash["panels"]:
        for target in panel["targets"]:
            query = dict(target, rawSql=target["rawSql"].replace("$arch", ARCH),
                         intervalMs=60000, maxDataPoints=500)
            try:
                res = call("/api/ds/query", {"from": "now-90d", "to": "now", "queries": [query]})
                result = res["results"][target["refId"]]
                error, n = result.get("error"), rows(result)
            except urllib.error.HTTPError as e:
                error, n = f"HTTP {e.code}: {e.read().decode()[:300]}", 0
            ok = not error and n > 0
            failed += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {panel['title']}: {error or f'{n} rows'}")
    print(f"{len(dash['panels'])} panels, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
