"""LTP (Linux Test Project) on the target: every runtest entry becomes one pytest case.

LTP exit codes (new test API): 0 = TPASS, 1 = TFAIL, 2 = TBROK, 4 = TWARN, 32 = TCONF.
TCONF means "not applicable here" (missing kernel option, unsupported feature), so it
is reported as skipped, not as a failure. Known failures are listed with a reason in
tests/ltp/known-failures and reported as xfail.

The list to run is tests/ltp/syscalls-smoke by default, or RVCI_LTP_RUNTEST=<file>.
"""
import os
from pathlib import Path

import pytest

LTP_ROOT = "/usr/lib/ltp-testsuite"
LTP_DIR = Path(__file__).resolve().parent / "ltp"
RUNTEST = Path(os.environ.get("RVCI_LTP_RUNTEST", LTP_DIR / "syscalls-smoke"))
# Per-test console timeout; LTP has its own per-test timeout too (scaled below).
LTP_TIMEOUT = int(os.environ.get("RVCI_LTP_TIMEOUT", "600"))
TCONF = 32


def parse_list(path: Path) -> list[tuple[str, str]]:
    """Parse '<name> <rest>' lines, skipping comments and blank lines."""
    entries = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            name, _, rest = line.partition(" ")
            entries.append((name, rest.strip()))
    return entries


CASES = parse_list(RUNTEST)
KNOWN_FAILURES = dict(parse_list(LTP_DIR / "known-failures"))


@pytest.fixture(scope="module")
def ltp(console):
    out, rc = console.run(f"test -x {LTP_ROOT}/testcases/bin/fork01")
    if rc != 0:
        pytest.skip(f"LTP is not installed in the image ({LTP_ROOT})")
    # The same environment runltp/kirk set up. TCG emulation is ~10x slower than
    # hardware, so LTP's own timeouts are scaled. The full log of every test goes
    # to /tmp/ltp.out on the target; only its tail comes back over the console.
    console.run(
        f"export LTPROOT={LTP_ROOT} TMPDIR=/tmp LTP_TIMEOUT_MUL=10 LTP_COLORIZE_OUTPUT=0; "
        "ltp_run() { ( cd /tmp && PATH=$LTPROOT/testcases/bin:$PATH eval \"$1\" ) "
        "> /tmp/ltp.out 2>&1; rc=$?; tail -n 40 /tmp/ltp.out; return $rc; }"
    )
    return console


@pytest.mark.parametrize("name,cmd", CASES, ids=[name for name, _ in CASES])
def test_ltp(ltp, name, cmd, request):
    if name in KNOWN_FAILURES:
        request.applymarker(pytest.mark.xfail(reason=KNOWN_FAILURES[name], strict=False))

    quoted = cmd.replace("'", "'\\''")
    out, rc = ltp.run(f"ltp_run '{quoted}'", timeout=LTP_TIMEOUT)

    if rc == TCONF:
        reasons = [line for line in out.splitlines() if "TCONF" in line]
        pytest.skip(reasons[-1].strip() if reasons else "TCONF")
    assert rc == 0, f"{name} exited with {rc}:\n{out}"
