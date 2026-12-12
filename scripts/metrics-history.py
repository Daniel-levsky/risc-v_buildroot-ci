#!/usr/bin/env python3
"""Metrics history for Grafana: collect the 'metrics' artifacts of main runs
and turn them into SQL for the PostgreSQL behind the dashboard.

Usage:
  metrics-history.py fetch DIR [--repo OWNER/NAME] [--limit N]
      Download the 'metrics' artifact of the last N finished ci.yml runs on main
      into DIR/<run_id>/ next to run.json (run id, commit, time, conclusion).
      Red runs are kept: the metrics job runs whenever the build passed, so a run
      that failed in tests still has metrics, and its failed tests belong in the
      history. Runs already in DIR are skipped, runs without the artifact (build
      failed, artifact expired) are skipped too.
  metrics-history.py sql DIR
      Print SQL (schema + upserts) for every DIR/<run_id>/ to stdout:
        metrics-history.py sql DIR | psql -v ON_ERROR_STOP=1 ...
      Loading is idempotent: a run already in the database is left as it is, so
      history older than the artifact retention (90 days) stays.

Each DIR/<run_id>/metrics-<arch>.json is what scripts/metrics-report.py writes.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

SCHEMA = """\
SET client_min_messages = warning;
CREATE TABLE IF NOT EXISTS runs (
    run_id        bigint      NOT NULL,
    arch          text        NOT NULL,
    created_at    timestamptz NOT NULL,
    sha           text        NOT NULL,
    conclusion    text        NOT NULL,  -- of the whole CI run: success / failure
    build_min     real,
    rootfs_mib    real,
    kernel_mib    real,
    boot_s        real,
    tests_passed  integer,
    tests_failed  integer,
    tests_skipped integer,
    PRIMARY KEY (run_id, arch)
);
CREATE TABLE IF NOT EXISTS boot_stages (
    run_id bigint  NOT NULL,
    arch   text    NOT NULL,
    ord    integer NOT NULL,
    stage  text    NOT NULL,
    t_s    real    NOT NULL,
    PRIMARY KEY (run_id, arch, stage)
);
CREATE TABLE IF NOT EXISTS packages (
    run_id bigint           NOT NULL,
    arch   text             NOT NULL,
    kind   text             NOT NULL,  -- 'build_s' or 'size_bytes'
    name   text             NOT NULL,
    value  double precision NOT NULL,
    PRIMARY KEY (run_id, arch, kind, name)
);
"""

# Console markers from tests/conftest.py -> short names for the dashboard.
STAGE_LABELS = {"U-Boot 20": "U-Boot", "RVCI: loading /boot/Image": "load Image",
                "Linux version": "Linux", "Run /sbin/init": "init", "login:": "login"}


def gh_json(*args: str):
    out = subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def fetch(dest: Path, repo: str, limit: int) -> int:
    runs = gh_json("api", "-X", "GET", f"repos/{repo}/actions/workflows/ci.yml/runs",
                   "-f", "branch=main", "-f", "status=completed", "-f", f"per_page={limit}")
    dest.mkdir(parents=True, exist_ok=True)
    got = 0
    for run in runs["workflow_runs"]:
        run_dir = dest / str(run["id"])
        if (run_dir / "run.json").is_file():
            got += 1
            continue
        dl = subprocess.run(["gh", "run", "download", str(run["id"]), "--repo", repo,
                             "--name", "metrics", "--dir", str(run_dir)],
                            capture_output=True, text=True)
        if dl.returncode != 0:
            reason = (dl.stderr.strip().splitlines() or ["?"])[-1]
            print(f"run {run['id']}: skipped, {reason[:200]}", file=sys.stderr)
            continue
        (run_dir / "run.json").write_text(json.dumps({
            "run_id": run["id"], "sha": run["head_sha"], "created_at": run["created_at"],
            "conclusion": run["conclusion"],
        }) + "\n")
        got += 1
    print(f"{got} runs with metrics in {dest}", file=sys.stderr)
    return 0


def lit(value) -> str:
    """SQL literal. Values come from our own CI artifacts, quoting is still done right."""
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


def insert(table: str, row: dict, key: str) -> str:
    cols = ", ".join(row)
    vals = ", ".join(lit(v) for v in row.values())
    return f"INSERT INTO {table} ({cols}) VALUES ({vals}) ON CONFLICT ({key}) DO NOTHING;"


def run_sql(run_dir: Path) -> list[str]:
    meta = json.loads((run_dir / "run.json").read_text())
    rid = meta["run_id"]
    lines = []
    for path in sorted(run_dir.glob("metrics-*.json")):
        m = json.loads(path.read_text())
        arch, s, tests = m["arch"], m.get("summary", {}), m.get("tests", {})
        lines.append(insert("runs", {
            "run_id": rid, "arch": arch, "created_at": meta["created_at"], "sha": meta["sha"],
            "conclusion": meta.get("conclusion", "success"),
            "build_min": s.get("build_min"), "rootfs_mib": s.get("rootfs_mib"),
            "kernel_mib": s.get("kernel_mib"), "boot_s": s.get("boot_s"),
            "tests_passed": tests.get("passed"), "tests_failed": tests.get("failed"),
            "tests_skipped": tests.get("skipped"),
        }, "run_id, arch"))
        for ord_, (stage, t) in enumerate((m.get("boot_stages_s") or {}).items()):
            lines.append(insert("boot_stages", {
                "run_id": rid, "arch": arch, "ord": ord_,
                "stage": STAGE_LABELS.get(stage, stage), "t_s": t,
            }, "run_id, arch, stage"))
        for kind, items in (("build_s", m.get("build", {}).get("top_packages_s", [])),
                            ("size_bytes", m.get("size", {}).get("top_packages_bytes", []))):
            for item in items:
                lines.append(insert("packages", {
                    "run_id": rid, "arch": arch, "kind": kind,
                    "name": item["name"], "value": item["value"],
                }, "run_id, arch, kind, name"))
    return lines


def sql(src: Path) -> int:
    run_dirs = sorted(p.parent for p in src.glob("*/run.json"))
    out = [SCHEMA, "BEGIN;"]
    for run_dir in run_dirs:
        out += run_sql(run_dir)
    out.append("COMMIT;")
    print("\n".join(out))
    print(f"SQL for {len(run_dirs)} runs", file=sys.stderr)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("dir", type=Path)
    f.add_argument("--repo", default="Daniel-levsky/risc-v_buildroot-ci")
    f.add_argument("--limit", type=int, default=30)
    s = sub.add_parser("sql")
    s.add_argument("dir", type=Path)
    args = ap.parse_args()
    if args.cmd == "fetch":
        return fetch(args.dir, args.repo, args.limit)
    return sql(args.dir)


if __name__ == "__main__":
    sys.exit(main())
