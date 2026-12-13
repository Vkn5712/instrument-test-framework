"""Quality gate: decides from the test protocol whether a run may be signed off.

A green pytest run is not enough on its own. If tests were skipped, deselected or never collected,
pytest can still exit 0, and the protocol is missing results. The gate catches that by comparing
the protocol against what the test plan says must be measured.

    instest-gate reports/protocol.json testplans/rf_verification.yaml
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from instest.protocol import TestProtocol
from instest.testplan import TestPlan


@dataclass
class GateResult:
    problems: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.problems


def evaluate(protocol: TestProtocol, plan: TestPlan) -> GateResult:
    result = GateResult()
    if protocol.document != plan.document:
        result.problems.append(f"protocol is for {protocol.document!r}, test plan is {plan.document!r}")

    for m in protocol.failed_measurements:
        conditions = ", ".join(f"{k}={v}" for k, v in m.conditions.items())
        result.problems.append(f"FAIL {m.parameter} [{conditions}]: {m.value:g} {m.unit} outside limits")

    for test, outcome in protocol.outcomes.items():
        if outcome != "passed":
            result.problems.append(f"test {outcome}: {test}")

    counts = Counter(m.parameter for m in protocol.measurements)
    for parameter, expected in plan.expected_measurements().items():
        if counts[parameter] < expected:
            result.problems.append(
                f"missing results: {parameter} has {counts[parameter]} of {expected} required measurements"
            )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a test protocol against its test plan")
    parser.add_argument("protocol", type=Path)
    parser.add_argument("testplan", type=Path)
    args = parser.parse_args(argv)

    if not args.protocol.exists():
        print(f"GATE FAILED: no protocol at {args.protocol}; did the bench tests run?")
        return 1
    protocol = TestProtocol.from_json(args.protocol)
    result = evaluate(protocol, TestPlan.load(args.testplan))
    total = len(protocol.measurements)
    if result.passed:
        print(f"GATE PASSED: {total} measurements, all within limits, none missing.")
        return 0
    print(f"GATE FAILED ({len(result.problems)} problems):")
    for problem in result.problems:
        print(f"  - {problem}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
