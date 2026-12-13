"""Checks that the instruments and drivers behave the way the verification tests rely on."""

from __future__ import annotations

import pytest

from instest.bench import Bench
from instest.drivers import InstrumentError

pytestmark = pytest.mark.bench


def test_both_instruments_identify_themselves(bench: Bench) -> None:
    identities = bench.identities()

    assert identities["generator"].model == "SG-6000"
    assert identities["analyzer"].model == "SA-7000"


def test_reset_restores_factory_defaults(bench: Bench) -> None:
    gen = bench.generator
    gen.configure(2.5e9, 5.0, output=True)

    gen.reset()

    assert (gen.frequency, gen.level, gen.output_enabled) == (1e9, -30.0, False)


def test_out_of_range_setting_is_rejected_and_old_value_kept(bench: Bench) -> None:
    gen = bench.generator
    gen.frequency = 1e9

    with pytest.raises(InstrumentError) as error:
        gen.frequency = 7e9  # above the 6 GHz maximum

    assert error.value.errors[0][0] == -222  # SCPI "Data out of range"
    assert gen.frequency == 1e9


def test_unknown_command_raises_with_the_scpi_error(bench: Bench) -> None:
    with pytest.raises(InstrumentError, match="-113"):
        bench.generator.write("FREQ:BOGUS 1")


def test_long_and_short_scpi_forms_are_equivalent(bench: Bench) -> None:
    gen = bench.generator
    gen.write("SOURce:FREQuency:CW 2.5 GHz")
    gen.write("sour:pow:lev:imm:ampl -12.5")

    assert gen.frequency == 2.5e9
    assert gen.level == -12.5


def test_error_queue_returns_every_error_in_order(bench: Bench) -> None:
    raw = bench.generator.resource
    raw.write("NOT:A:COMMAND")
    raw.write("FREQ 99 GHz")
    raw.write("OUTP MAYBE")

    codes = [code for code, _ in bench.generator.errors()]

    assert codes == [-113, -222, -224]
    assert bench.generator.errors() == []  # reading the queue empties it


def test_marker_read_without_synchronisation_returns_a_stale_sweep(bench: Bench) -> None:
    """Why ``SpectrumAnalyzer.peak()`` waits with ``*OPC?``: skip it and you measure the previous sweep."""
    gen, sa = bench.generator, bench.analyzer
    sa.configure(1e9, 100e3, average_count=16)  # 16 averages -> a slow sweep
    noise_only = sa.peak()  # generator output is still off
    gen.configure(1e9, -10.0, output=True)

    sa.write("INIT")  # start a sweep but do not wait for it
    sa.write("CALC:MARK1:MAX")
    unsynchronised = sa.query_float("CALC:MARK1:Y?")
    synchronised = sa.peak()

    assert noise_only.level < -80
    assert unsynchronised < -80, "read before the sweep finished: still the old, empty trace"
    assert synchronised.level > -12
