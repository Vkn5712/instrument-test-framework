"""Tests for the tests: inject each hardware fault into the simulator and check the suite reacts correctly.

A verification suite can be green because the hardware is fine, or because the tests cannot see the
problem. This script tells the two apart. For every fault it runs the bench tests and checks:

* sensitivity: the parameter the fault breaks is reported as FAIL
* specificity: parameters the fault does not affect still PASS (no false alarms)

    python tools/check_fault_detection.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from instest.protocol import TestProtocol
from instest.testplan import (
    FREQUENCY_ACCURACY,
    LEVEL_ACCURACY,
    LEVEL_LINEARITY,
    OUTPUT_OFF,
    REPEATABILITY,
)

ROOT = Path(__file__).resolve().parents[1]

# fault -> (parameters that must fail, parameters that must still pass)
EXPECTATIONS: dict[str, tuple[set[str], set[str]]] = {
    "level-drift": ({LEVEL_ACCURACY}, {FREQUENCY_ACCURACY, LEVEL_LINEARITY, OUTPUT_OFF, REPEATABILITY}),
    "freq-offset": ({FREQUENCY_ACCURACY}, {LEVEL_ACCURACY, LEVEL_LINEARITY, OUTPUT_OFF, REPEATABILITY}),
    "output-stuck": ({LEVEL_ACCURACY, FREQUENCY_ACCURACY, LEVEL_LINEARITY}, {OUTPUT_OFF}),
}


def run_with_fault(fault: str, protocol_dir: Path) -> TestProtocol:
    command = [sys.executable, "-m", "pytest", "tests/system/test_rf_verification.py", "-q"]
    command += ["-p", "no:cacheprovider", "--sim-fault", fault, "--protocol-dir", str(protocol_dir)]
    subprocess.run(command, cwd=ROOT, capture_output=True, check=False)
    return TestProtocol.from_json(protocol_dir / "protocol.json")


def main() -> int:
    problems = []
    print(f"{'fault':<14} {'failed parameters':<75} result")
    with tempfile.TemporaryDirectory() as tmp:
        for fault, (must_fail, must_pass) in EXPECTATIONS.items():
            protocol = run_with_fault(fault, Path(tmp) / fault)
            failed = {m.parameter for m in protocol.failed_measurements}
            missed = must_fail - failed
            false_alarms = must_pass & failed
            ok = not missed and not false_alarms
            print(f"{fault:<14} {', '.join(sorted(failed)) or '(none)':<75} {'OK' if ok else 'PROBLEM'}")
            if missed:
                problems.append(f"{fault}: not detected by {sorted(missed)}")
            if false_alarms:
                problems.append(f"{fault}: false alarm in {sorted(false_alarms)}")

    if problems:
        print("\nFault detection FAILED:")
        print("\n".join(f"  - {p}" for p in problems))
        return 1
    print(f"\nAll {len(EXPECTATIONS)} injected faults detected, with no false alarms.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
