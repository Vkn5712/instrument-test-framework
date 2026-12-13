"""The simulator's behaviour, tested directly without sockets."""

from __future__ import annotations

import random
import threading

import pytest

from instest.simulator.instruments import SimulatedSignalGenerator, SimulatedSpectrumAnalyzer
from instest.simulator.model import FAULTS, NOISE_FLOOR_DBM, Faults, add_power_dbm, cable_loss_db


def make(faults: Faults = FAULTS["none"]) -> tuple[SimulatedSignalGenerator, SimulatedSpectrumAnalyzer]:
    lock = threading.RLock()
    generator = SimulatedSignalGenerator(lock, faults)
    return generator, SimulatedSpectrumAnalyzer(lock, generator, random.Random(1))


def measured_level(sa: SimulatedSpectrumAnalyzer) -> float:
    sa.handle("INIT;*WAI;CALC:MARK:MAX")
    return float(sa.handle("CALC:MARK:Y?") or "nan")


def test_settings_and_queries_in_one_message() -> None:
    gen, _ = make()
    assert (
        gen.handle("FREQ 2 GHz;POW -5;OUTP ON;FREQ?;POW?;OUTP?") == "+2.00000000000E+09;-5.00000000000E+00;1"
    )


def test_undefined_header_goes_to_the_error_queue_and_the_rest_still_runs() -> None:
    gen, _ = make()
    assert gen.handle("BOGUS 1;FREQ 3e9") is None
    assert gen.frequency == 3e9
    assert gen.handle("SYST:ERR:COUN?") == "1"
    assert gen.handle("SYST:ERR?") == '-113,"Undefined header;BOGUS"'
    assert gen.handle("SYST:ERR?") == '0,"No error"'


def test_error_queue_overflow_replaces_the_last_entry() -> None:
    gen, _ = make()
    gen.handle(";".join(["BOGUS"] * 15))
    errors = [gen.handle("SYST:ERR?") for _ in range(10)]
    assert errors[-1] == '-350,"Queue overflow"'
    assert gen.handle("SYST:ERR?") == '0,"No error"'


def test_cls_clears_errors_and_rst_restores_defaults() -> None:
    gen, _ = make()
    gen.handle("BOGUS;FREQ 2e9;OUTP ON")
    gen.handle("*RST;*CLS")
    assert (gen.frequency, gen.level, gen.output) == (1e9, -30.0, False)
    assert gen.handle("SYST:ERR?") == '0,"No error"'


def test_average_count_must_be_an_integer() -> None:
    _, sa = make()
    sa.handle("AVER:COUN 2.5")
    assert (sa.handle("SYST:ERR?") or "").startswith("-104")
    sa.handle("AVER:COUN 8")
    assert sa.handle("AVER:COUN?") == "8"


def test_analyzer_reads_generator_level_minus_cable_loss() -> None:
    gen, sa = make()
    gen.handle("FREQ 2e9;POW 0;OUTP ON")
    sa.handle("FREQ:CENT 2e9;FREQ:SPAN 100e3;AVER:COUN 64")
    assert measured_level(sa) == pytest.approx(-cable_loss_db(2e9), abs=0.05)


def test_signal_outside_the_span_is_not_seen() -> None:
    gen, sa = make()
    gen.handle("FREQ 2e9;POW 0;OUTP ON")
    sa.handle("FREQ:CENT 1e9;FREQ:SPAN 100e3")
    assert measured_level(sa) < NOISE_FLOOR_DBM + 5


def test_marker_without_waiting_sees_the_previous_sweep() -> None:
    gen, sa = make()
    sa.handle("FREQ:CENT 1e9;FREQ:SPAN 100e3;AVER:COUN 16")
    gen.handle("FREQ 1e9;POW 0;OUTP ON")
    sa.handle("INIT;CALC:MARK:MAX")  # no *WAI
    assert float(sa.handle("CALC:MARK:Y?") or "nan") < -80
    sa.handle("*OPC?;CALC:MARK:MAX")
    assert float(sa.handle("CALC:MARK:Y?") or "nan") > -2


@pytest.mark.parametrize(("frequency", "drift_expected"), [(2.9e9, False), (3.1e9, True)])
def test_level_drift_fault_only_affects_high_frequencies(frequency: float, drift_expected: bool) -> None:
    gen, _ = make(FAULTS["level-drift"])
    gen.handle(f"FREQ {frequency};POW 0")
    assert (gen.actual_level() != 0.0) is drift_expected


def test_stuck_output_never_emits() -> None:
    gen, _ = make(FAULTS["output-stuck"])
    gen.handle("OUTP ON")
    assert gen.handle("OUTP?") == "1"  # the instrument believes it is on...
    assert not gen.emitting()  # ...but nothing leaves the connector


def test_frequency_offset_fault() -> None:
    assert FAULTS["freq-offset"].actual_frequency(1e9) == pytest.approx(1e9 + 5e3)


def test_cable_loss_rises_with_frequency() -> None:
    losses = [cable_loss_db(f) for f in (10e6, 1e9, 3e9, 6e9)]
    assert losses == sorted(losses)


def test_power_addition() -> None:
    assert add_power_dbm(0, 0) == pytest.approx(3.0103, abs=1e-4)
    assert add_power_dbm(0, -90) == pytest.approx(0, abs=1e-6)
