"""TP-RF-001: verify the signal generator's RF output against the limits in the test plan.

Every result goes into the test protocol through ``verify``; settings and limits come from
testplans/rf_verification.yaml, so this file contains procedure only.
"""

from __future__ import annotations

import statistics

import pytest

from instest.bench import Bench
from instest.limits import Limit
from instest.pytest_plugin import Verify
from instest.testplan import (
    FREQUENCY_ACCURACY,
    LEVEL_ACCURACY,
    LEVEL_LINEARITY,
    OUTPUT_OFF,
    REPEATABILITY,
    TestPlan,
)
from instest.testplan import format_frequency as hz

pytestmark = pytest.mark.bench


def test_level_accuracy(
    bench: Bench, testplan: TestPlan, verify: Verify, level_point: tuple[float, float]
) -> None:
    frequency, level = level_point
    result = bench.measure_cw(frequency, level, testplan.analyzer_span, testplan.analyzer_averages)

    verify(
        LEVEL_ACCURACY,
        result.level - level,
        Limit.around(0, testplan.limit("level_accuracy_db"), "dB"),
        frequency=hz(frequency),
        level=f"{level:+g} dBm",
    )


def test_frequency_accuracy(bench: Bench, testplan: TestPlan, verify: Verify, frequency_point: float) -> None:
    result = bench.measure_cw(
        frequency_point, testplan.frequency_accuracy_level, testplan.analyzer_span, testplan.analyzer_averages
    )

    # The analyzer can only resolve one trace point, so that is added to the generator's own tolerance.
    tolerance = bench.analyzer.resolution + frequency_point * testplan.limit("frequency_accuracy_ppm") * 1e-6
    verify(
        FREQUENCY_ACCURACY,
        result.frequency - frequency_point,
        Limit.around(0, tolerance, "Hz"),
        frequency=hz(frequency_point),
    )


def test_level_linearity(bench: Bench, testplan: TestPlan, verify: Verify, linearity_level: float) -> None:
    """A level step must change the output by exactly the step. Cable loss cancels out of the difference."""
    frequency, reference, _ = testplan.linearity
    span, averages = testplan.analyzer_span, testplan.analyzer_averages
    at_reference = bench.measure_cw(frequency, reference, span, averages)
    at_level = bench.measure_cw(frequency, linearity_level, span, averages)

    step_error = (at_level.raw_level - at_reference.raw_level) - (linearity_level - reference)
    verify(
        LEVEL_LINEARITY,
        step_error,
        Limit.around(0, testplan.limit("level_linearity_db"), "dB"),
        frequency=hz(frequency),
        step=f"{reference:+g} -> {linearity_level:+g} dBm",
    )


def test_output_off_isolation(bench: Bench, testplan: TestPlan, verify: Verify) -> None:
    """With RF off, nothing should reach the analyzer even at the highest level setting."""
    bench.generator.configure(1e9, 10.0, output=False)
    bench.analyzer.configure(1e9, testplan.analyzer_span, testplan.analyzer_averages)
    peak = bench.analyzer.peak()

    verify(
        OUTPUT_OFF,
        peak.level,
        Limit.at_most(testplan.limit("output_off_max_dbm"), "dBm"),
        frequency="1 GHz",
        level="+10 dBm, output off",
    )


def test_level_repeatability(bench: Bench, testplan: TestPlan, verify: Verify) -> None:
    section = testplan.raw["repeatability"]
    frequency, level = float(section["frequency_hz"]), float(section["level_dbm"])
    readings = [
        bench.measure_cw(frequency, level, testplan.analyzer_span, int(section["average_count"])).level
        for _ in range(int(section["readings"]))
    ]

    verify(
        REPEATABILITY,
        statistics.stdev(readings),
        Limit.at_most(testplan.limit("repeatability_std_db"), "dB"),
        frequency=hz(frequency),
        level=f"{level:+g} dBm",
        readings=len(readings),
    )
