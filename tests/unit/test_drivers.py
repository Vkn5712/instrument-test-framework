"""Driver unit tests against pyvisa-sim: no instrument, no network, runs in milliseconds."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import pyvisa

from instest.drivers import Identity, InstrumentError, Peak, SignalGenerator, SpectrumAnalyzer

SIM_CONFIG = Path(__file__).with_name("pyvisa_sim_instruments.yaml")


@pytest.fixture
def rm() -> Iterator[pyvisa.ResourceManager]:
    manager = pyvisa.ResourceManager(f"{SIM_CONFIG.as_posix()}@sim")
    yield manager
    manager.close()


@pytest.fixture
def generator(rm: pyvisa.ResourceManager) -> SignalGenerator:
    return SignalGenerator.open(rm, "TCPIP0::sg.sim::5025::SOCKET")


@pytest.fixture
def analyzer(rm: pyvisa.ResourceManager) -> SpectrumAnalyzer:
    return SpectrumAnalyzer.open(rm, "TCPIP0::sa.sim::5025::SOCKET")


def test_identify_parses_the_idn_string(generator: SignalGenerator) -> None:
    assert generator.identify() == Identity("SIMULATED", "SG-6000", "100245", "2.4.1")


def test_settings_round_trip(generator: SignalGenerator) -> None:
    generator.configure(2.4e9, -12.5, output=True)

    assert generator.frequency == 2.4e9
    assert generator.level == -12.5
    assert generator.output_enabled is True


def test_rejected_setting_raises_with_the_instrument_error(generator: SignalGenerator) -> None:
    with pytest.raises(InstrumentError) as error:
        generator.frequency = 7e9

    assert error.value.command == "FREQ 7000000000"
    assert error.value.errors == [(-222, "Data out of range")]
    assert generator.frequency == 1e9


def test_error_checking_can_be_switched_off_for_speed(rm: pyvisa.ResourceManager) -> None:
    fast = SignalGenerator.open(rm, "TCPIP0::sg.sim::5025::SOCKET", check_errors=False)

    fast.frequency = 7e9  # no exception: nobody asked the error queue

    assert fast.errors() == [(-222, "Data out of range")]


def test_transcript_records_every_exchange_in_order(generator: SignalGenerator) -> None:
    generator.frequency = 1.5e9
    _ = generator.frequency

    assert generator.transcript == [
        "generator >> FREQ 1500000000",
        "generator >> FREQ?",
        "generator << +1.50000000000E+09",
    ]


def test_peak_starts_a_sweep_and_waits_before_reading_the_marker(analyzer: SpectrumAnalyzer) -> None:
    peak = analyzer.peak()

    assert peak == Peak(2.4e9, -11.02)
    sent = [line.split(">> ")[1] for line in analyzer.transcript if ">>" in line]
    assert sent == ["INIT", "*OPC?", "CALC:MARK1:MAX", "CALC:MARK1:X?", "CALC:MARK1:Y?"]


def test_analyzer_configure_and_resolution(analyzer: SpectrumAnalyzer) -> None:
    analyzer.configure(1e9, 100e3, average_count=8)

    assert (analyzer.center, analyzer.span, analyzer.average_count) == (1e9, 100e3, 8)
    assert analyzer.resolution == 100.0


def test_reset_waits_for_the_instrument(generator: SignalGenerator) -> None:
    generator.reset()

    assert generator.transcript[-3:] == ["generator >> *RST;*CLS", "generator >> *OPC?", "generator << 1"]


@pytest.mark.parametrize("idn", ["", "ONLY,THREE,PARTS", "A,B,C,D,E"])
def test_malformed_idn_is_rejected(idn: str) -> None:
    with pytest.raises(ValueError, match="Unexpected"):
        Identity.parse(idn)
