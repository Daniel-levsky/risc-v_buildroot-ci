#!/usr/bin/env python3
"""Collect build metrics of one Buildroot output directory into JSON.

Usage: build-metrics.py OUTPUT_DIR ARCH JSON_OUT

Sources (all written by Buildroot itself):
  build/build-time.log          per-package step timestamps (pkg-generic.mk, step_time)
  graphs/package-size-stats.csv installed size per package ('make graph-size')
  images/                       final artifacts
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

TOP = 10
IMAGES = ("Image", "u-boot.bin", "fw_jump.bin", "rootfs.ext2")


def build_times(log: Path) -> tuple[float, dict[str, float]]:
    """Total wall time and per-package time from build-time.log.

    Lines look like '1765480000.123456789:start:build               : busybox'.
    """
    starts: dict[tuple[str, str], float] = {}
    per_pkg: dict[str, float] = defaultdict(float)
    first = last = None
    for line in log.read_text().splitlines():
        ts, edge, step, pkg = (part.strip() for part in line.split(":", 3))
        t = float(ts)
        first = t if first is None else min(first, t)
        last = t if last is None else max(last, t)
        if edge == "start":
            starts[(pkg, step)] = t
        elif edge == "end" and (pkg, step) in starts:
            per_pkg[pkg] += t - starts.pop((pkg, step))
    total = (last - first) if first is not None else 0.0
    return total, per_pkg


def package_sizes(csv_path: Path) -> dict[str, int]:
    with csv_path.open() as f:
        rows = list(csv.reader(f))
    return {row[0]: int(row[1]) for row in rows[1:] if len(row) >= 2}


def top(items: dict, n: int = TOP) -> list[dict]:
    return [{"name": k, "value": round(v, 1) if isinstance(v, float) else v}
            for k, v in sorted(items.items(), key=lambda kv: kv[1], reverse=True)[:n]]


def main() -> int:
    out_dir, arch, json_out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    total_s, per_pkg = build_times(out_dir / "build" / "build-time.log")
    sizes = package_sizes(out_dir / "graphs" / "package-size-stats.csv")
    images = {name: (out_dir / "images" / name).stat().st_size
              for name in IMAGES if (out_dir / "images" / name).is_file()}

    metrics = {
        "arch": arch,
        "build": {
            # Depends on ccache and download cache hits: informative, not a gate.
            "total_s": round(total_s, 1),
            "top_packages_s": top(per_pkg),
        },
        "size": {
            "rootfs_content_bytes": sum(sizes.values()),
            "top_packages_bytes": top(sizes),
            "images_bytes": images,
        },
    }
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(metrics, indent=2) + "\n")
    print(f"{arch}: build {total_s / 60:.1f} min, rootfs content "
          f"{metrics['size']['rootfs_content_bytes'] / 2**20:.1f} MiB -> {json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
