#!/usr/bin/env python3
"""Merge per-arch CI metrics, compare them with the last main run, print Markdown.

Usage: metrics-report.py IN_DIR OUT_DIR [BASELINE_DIR]

IN_DIR holds the downloaded artifacts, one directory each:
  build-metrics-<arch>/build-metrics.json   (make metrics, build job)
  test-reports-<arch>/boot-metrics.json     (tests/conftest.py, test job)
  test-reports-<arch>/junit.xml
OUT_DIR gets metrics-<arch>.json (uploaded as the 'metrics' artifact, the next
run's baseline) and summary.md (for $GITHUB_STEP_SUMMARY). BASELINE_DIR holds the same files from the last green main run.

Regressions above the thresholds print a GitHub '::warning::' annotation. They do
not fail the run: TCG timings are noisy, and a bigger image can be intended.
"""
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ARCHES = ("riscv64", "aarch64")
# metric key -> (label, unit divisor, unit, warn if it grows by more than this)
ROWS = {
    "build_min": ("Build time", 1, "min", None),         # depends on cache hits
    "rootfs_mib": ("Rootfs content", 1, "MiB", 0.05),
    "kernel_mib": ("Kernel Image", 1, "MiB", 0.05),
    "boot_s": ("Boot to login (TCG)", 1, "s", 0.25),
    "tests_passed": ("Tests passed", 1, "", None),
}


STAGE_LABELS = {"U-Boot 20": "U-Boot", "RVCI: loading /boot/Image": "load Image",
                "Linux version": "Linux", "Run /sbin/init": "init", "login:": "login"}


def load(path: Path):
    return json.loads(path.read_text()) if path.is_file() else None


def junit_counts(path: Path) -> dict:
    counts = {"passed": 0, "failed": 0, "skipped": 0}
    if not path.is_file():
        return counts
    for case in ET.parse(path).getroot().iter("testcase"):
        if case.find("failure") is not None or case.find("error") is not None:
            counts["failed"] += 1
        elif case.find("skipped") is not None:
            counts["skipped"] += 1
        else:
            counts["passed"] += 1
    return counts


def find(directory: Path, name: str) -> Path:
    """The file anywhere under directory. upload-artifact with several paths keeps
    them relative to their common root, so build-metrics.json arrives as
    build-metrics-<arch>/reports/<arch>/build-metrics.json, not at the top."""
    return next(directory.rglob(name), directory / name)


def merge(in_dir: Path, arch: str) -> dict | None:
    build = load(find(in_dir / f"build-metrics-{arch}", "build-metrics.json"))
    boot = load(in_dir / f"test-reports-{arch}" / "boot-metrics.json")
    if not build and not boot:
        return None
    tests = junit_counts(in_dir / f"test-reports-{arch}" / "junit.xml")
    summary = {}
    if build:
        summary["build_min"] = round(build["build"]["total_s"] / 60, 1)
        summary["rootfs_mib"] = round(build["size"]["rootfs_content_bytes"] / 2**20, 1)
        if "Image" in build["size"]["images_bytes"]:
            summary["kernel_mib"] = round(build["size"]["images_bytes"]["Image"] / 2**20, 2)
    if boot and boot.get("boot_to_login_s") is not None:
        summary["boot_s"] = boot["boot_to_login_s"]
    summary["tests_passed"] = tests["passed"]
    return {"arch": arch, "summary": summary, "tests": tests,
            "boot_stages_s": (boot or {}).get("stages_s", {}),
            "build": (build or {}).get("build", {}), "size": (build or {}).get("size", {})}


def fmt(value) -> str:
    return "–" if value is None else f"{value:g}"


def report(cur: dict, base: dict | None) -> list[str]:
    arch = cur["arch"]
    lines = [f"#### {arch}", "", "| Metric | This run | main | Change |", "|---|---|---|---|"]
    for key, (label, _, unit, limit) in ROWS.items():
        now = cur["summary"].get(key)
        old = (base or {}).get("summary", {}).get(key)
        change = ""
        if now is not None and old:
            delta = (now - old) / old
            change = f"{delta:+.0%}"
            if limit is not None and delta > limit:
                change += " ⚠️"
                print(f"::warning title=Metrics ({arch})::{label} grew {delta:+.0%}: "
                      f"{old:g} -> {now:g} {unit}")
        name = f"{label}, {unit}" if unit else label
        lines.append(f"| {name} | {fmt(now)} | {fmt(old)} | {change} |")

    stages = cur.get("boot_stages_s") or {}
    if stages:
        lines += ["", "Boot timeline, s from QEMU start: " +
                  " → ".join(f"{STAGE_LABELS.get(name, name)} {t:g}" for name, t in stages.items())]
    top_time = cur.get("build", {}).get("top_packages_s", [])[:5]
    top_size = cur.get("size", {}).get("top_packages_bytes", [])[:5]
    if top_time or top_size:
        lines += ["", "<details><summary>Top packages</summary>", "",
                  "| By build time | min | By installed size | MiB |", "|---|---|---|---|"]
        for i in range(max(len(top_time), len(top_size))):
            t = top_time[i] if i < len(top_time) else None
            s = top_size[i] if i < len(top_size) else None
            lines.append(
                f"| {t['name'] if t else ''} | {round(t['value'] / 60, 1) if t else ''} "
                f"| {s['name'] if s else ''} | {round(s['value'] / 2**20, 1) if s else ''} |")
        lines += ["", "</details>"]
    return lines + [""]


def main() -> int:
    in_dir, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
    base_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    out_dir.mkdir(parents=True, exist_ok=True)

    lines = ["### Build and boot metrics", ""]
    if base_dir is None or not any(base_dir.glob("metrics-*.json")):
        lines += ["No baseline from main yet: showing this run only.", ""]
    for arch in ARCHES:
        cur = merge(in_dir, arch)
        if cur is None:
            continue
        (out_dir / f"metrics-{arch}.json").write_text(json.dumps(cur, indent=2) + "\n")
        base = load(base_dir / f"metrics-{arch}.json") if base_dir else None
        lines += report(cur, base)
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n")
    print(f"metrics: {out_dir}/summary.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
