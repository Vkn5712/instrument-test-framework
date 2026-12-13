"""Bench config, path-loss correction, limits, test plan, protocol and quality gate."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from instest import gate
from instest.bench import BenchConfig, PathLoss
from instest.limits import Limit
from instest.protocol import TestProtocol
from instest.testplan import FREQUENCY_ACCURACY, LEVEL_ACCURACY, TestPlan, format_frequency

ROOT = Path(__file__).parents[2]
PLAN = TestPlan.load(ROOT / "testplans" / "rf_verification.yaml")

# ---- path loss -----------------------------------------------------------------------------------

LOSS = PathLoss.from_mapping({1e9: 0.8, 2e9: 1.0, 3e9: 1.3})


@pytest.mark.parametrize(("frequency", "expected"), [(1e9, 0.8), (1.5e9, 0.9), (2.5e9, 1.15), (3e9, 1.3)])
def test_path_loss_interpolates_linearly(frequency: float, expected: float) -> None:
    assert LOSS.at(frequency) == pytest.approx(expected)


@pytest.mark.parametrize("frequency", [0.5e9, 3.5e9])
def test_path_loss_refuses_to_extrapolate(frequency: float) -> None:
    with pytest.raises(ValueError, match="recalibrate"):
        LOSS.at(frequency)


def test_path_loss_needs_two_points() -> None:
    with pytest.raises(ValueError, match="two points"):
        PathLoss.from_mapping({1e9: 0.8})


# ---- bench config --------------------------------------------------------------------------------


def test_simulated_bench_config_loads() -> None:
    config = BenchConfig.load(ROOT / "bench" / "simulated.yaml")
    assert config.simulator_fault == "none"
    assert config.path_loss.at(1e9) == 0.85


def test_fault_override_is_applied_and_validated() -> None:
    assert BenchConfig.load(ROOT / "bench" / "simulated.yaml", "level-drift").simulator_fault == "level-drift"
    with pytest.raises(ValueError, match="Unknown simulator fault"):
        BenchConfig.load(ROOT / "bench" / "simulated.yaml", "melted")


def test_fault_override_is_refused_for_real_instruments(tmp_path: Path) -> None:
    real = tmp_path / "lab.yaml"
    real.write_text(
        "name: Lab bench\ninstruments: {generator: 'TCPIP0::10.0.0.5::5025::SOCKET', "
        "analyzer: 'TCPIP0::10.0.0.6::5025::SOCKET'}\npath_loss_db: {1e9: 0.8, 2e9: 1.0}\n"
    )
    assert BenchConfig.load(real).simulator_fault is None
    with pytest.raises(ValueError, match="simulated bench"):
        BenchConfig.load(real, "level-drift")


# ---- limits and test plan ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "value", "passes"),
    [
        (Limit.around(0, 0.5, "dB"), 0.5, True),  # limits are inclusive
        (Limit.around(0, 0.5, "dB"), -0.51, False),
        (Limit.at_most(-70, "dBm"), -88.0, True),
        (Limit.at_most(-70, "dBm"), -69.9, False),
        (Limit(10, None, "dB"), 10.0, True),
    ],
)
def test_limits(limit: Limit, value: float, passes: bool) -> None:
    assert limit.passes(value) is passes


def test_limit_text() -> None:
    assert str(Limit.around(0, 0.5, "dB")) == "-0.5 .. 0.5 dB"
    assert str(Limit.at_most(-70, "dBm")) == "<= -70 dBm"
    assert str(Limit(1, None, "Hz")) == ">= 1 Hz"


def test_test_plan_expands_into_test_points() -> None:
    assert len(PLAN.level_accuracy_points) == 20
    assert PLAN.expected_measurements()[LEVEL_ACCURACY] == 20
    _, reference, levels = PLAN.linearity
    assert reference not in levels


@pytest.mark.parametrize(
    ("value", "text"), [(10e6, "10 MHz"), (2.4e9, "2.4 GHz"), (9e3, "9 kHz"), (50, "50 Hz")]
)
def test_frequency_formatting(value: float, text: str) -> None:
    assert format_frequency(value) == text


# ---- protocol ------------------------------------------------------------------------------------


def complete_protocol() -> TestProtocol:
    """A protocol with every measurement the test plan asks for, all passing."""
    protocol = TestProtocol(document=PLAN.document, title=PLAN.title, revision=PLAN.revision, bench="unit")
    for parameter, count in PLAN.expected_measurements().items():
        for i in range(count):
            protocol.record(f"test::{parameter}[{i}]", parameter, 0.1, Limit.around(0, 0.5, "dB"), point=i)
            protocol.outcomes[f"test::{parameter}[{i}]"] = "passed"
    return protocol


def test_protocol_verdict() -> None:
    protocol = complete_protocol()
    assert protocol.verdict == "PASS"
    protocol.record("test::x", LEVEL_ACCURACY, 0.9, Limit.around(0, 0.5, "dB"))
    assert protocol.verdict == "FAIL"
    assert TestProtocol().verdict == "FAIL"  # no measurements is never a pass


def test_protocol_files_are_written_and_json_round_trips(tmp_path: Path) -> None:
    protocol = complete_protocol()
    protocol.record("test::bad", FREQUENCY_ACCURACY, 900, Limit.around(0, 110, "Hz"), frequency="1 GHz")
    protocol.outcomes["test::bad"] = "failed"
    protocol.transcripts["test::bad"] = ["generator >> FREQ 1000000000"]

    paths = protocol.write(tmp_path)

    data = json.loads(paths["json"].read_text())
    assert data["verdict"] == "FAIL"
    assert TestProtocol.from_json(paths["json"]).measurements == protocol.measurements
    assert "frequency=1 GHz" in paths["csv"].read_text()
    page = paths["html"].read_text()
    assert "FAIL" in page
    assert "generator &gt;&gt; FREQ 1000000000" in page  # transcript of the failed test, HTML-escaped


# ---- quality gate --------------------------------------------------------------------------------


def test_gate_passes_a_complete_clean_protocol() -> None:
    assert gate.evaluate(complete_protocol(), PLAN).passed


def test_gate_fails_on_an_out_of_limit_measurement() -> None:
    protocol = complete_protocol()
    protocol.record("test::x", LEVEL_ACCURACY, 0.9, Limit.around(0, 0.5, "dB"), frequency="3.5 GHz")
    result = gate.evaluate(protocol, PLAN)
    assert any("FAIL Level accuracy [frequency=3.5 GHz]" in p for p in result.problems)


def test_gate_fails_when_results_are_missing_even_if_everything_recorded_passed() -> None:
    """The 'silently green' case: tests skipped or deselected, pytest exits 0, results are missing."""
    protocol = complete_protocol()
    protocol.measurements = [m for m in protocol.measurements if m.parameter != FREQUENCY_ACCURACY]
    result = gate.evaluate(protocol, PLAN)
    assert result.problems == ["missing results: Frequency accuracy has 0 of 5 required measurements"]


def test_gate_fails_on_skipped_tests_and_wrong_document() -> None:
    protocol = complete_protocol()
    protocol.document = "TP-OTHER"
    protocol.outcomes["test::skipped"] = "skipped"
    problems = gate.evaluate(protocol, PLAN).problems
    assert any("TP-OTHER" in p for p in problems)
    assert "test skipped: test::skipped" in problems


def test_gate_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    plan_path = str(ROOT / "testplans" / "rf_verification.yaml")
    assert gate.main([str(tmp_path / "missing.json"), plan_path]) == 1
    assert "no protocol" in capsys.readouterr().out

    paths = complete_protocol().write(tmp_path)
    assert gate.main([str(paths["json"]), plan_path]) == 0
    assert "GATE PASSED: 33 measurements" in capsys.readouterr().out
