#!/usr/bin/env python3
"""Print a Markdown table from a JUnit XML report (for $GITHUB_STEP_SUMMARY).

Usage: junit-summary.py REPORT.xml [TITLE]
"""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

path = Path(sys.argv[1] if len(sys.argv) > 1 else "reports/junit.xml")
title = sys.argv[2] if len(sys.argv) > 2 else "Tests"
if not path.is_file():
    print(f"### {title}\n\nNo report at `{path}`: tests did not run.")
    sys.exit(0)

root = ET.parse(path).getroot()
counts = {"passed": 0, "failed": 0, "skipped": 0, "xfail": 0}
rows = []
for case in root.iter("testcase"):
    skipped = case.find("skipped")
    if case.find("failure") is not None or case.find("error") is not None:
        status, key = "❌ failed", "failed"
    elif skipped is not None and skipped.get("type") == "pytest.xfail":
        status, key = "⚠️ known failure", "xfail"
    elif skipped is not None:
        status, key = "⏭ skipped", "skipped"
    else:
        status, key = "✅ passed", "passed"
    counts[key] += 1
    rows.append(f"| `{case.get('name')}` | {status} | {float(case.get('time', 0)):.1f} s |")

summary = ", ".join(f"{v} {k}" for k, v in counts.items() if v or k in ("passed", "failed"))
print(f"### {title}: {summary}\n")
table = "| Test | Result | Time |\n|---|---|---|\n" + "\n".join(rows)
if len(rows) > 30:
    # Long reports (LTP) go under a spoiler, failures stay visible above it.
    for row in rows:
        if "failed" in row:
            print(row)
    print(f"\n<details><summary>All {len(rows)} tests</summary>\n\n{table}\n\n</details>")
else:
    print(table)
