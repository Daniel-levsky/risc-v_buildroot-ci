#!/usr/bin/env python3
"""Print a Markdown table from a JUnit XML report (for $GITHUB_STEP_SUMMARY)."""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

path = Path(sys.argv[1] if len(sys.argv) > 1 else "reports/junit.xml")
if not path.is_file():
    print(f"### Tests\n\nNo report at `{path}`: tests did not run.")
    sys.exit(0)

root = ET.parse(path).getroot()
rows = []
for case in root.iter("testcase"):
    if case.find("failure") is not None or case.find("error") is not None:
        status = "❌ failed"
    elif case.find("skipped") is not None:
        status = "⏭ skipped"
    else:
        status = "✅ passed"
    rows.append(f"| `{case.get('name')}` | {status} | {float(case.get('time', 0)):.1f} s |")

failed = sum("failed" in r for r in rows)
print(f"### Boot tests: {len(rows) - failed}/{len(rows)} passed\n")
print("| Test | Result | Time |\n|---|---|---|")
print("\n".join(rows))
