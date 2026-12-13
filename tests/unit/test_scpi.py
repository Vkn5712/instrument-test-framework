from __future__ import annotations

import pytest

from instest.simulator.scpi import (
    Command,
    Header,
    ScpiError,
    ScpiErrorCode,
    format_number,
    parse_bool,
    parse_number,
    split_message,
)

FREQUENCY = Header.compile("[SOURce]:FREQuency[:CW]")


@pytest.mark.parametrize(
    "header",
    ["FREQ", "freq", "FREQuency", "SOUR:FREQ", ":SOURCE:FREQUENCY:CW", "frequency:cw", "SOUR:FREQ:CW"],
)
def test_header_accepts_short_long_and_optional_forms(header: str) -> None:
    assert FREQUENCY.matches(header)


@pytest.mark.parametrize("header", ["FRE", "FREQU", "SOUR", "POW", "SOUR:FREQ:CW:EXTRA", "CW"])
def test_header_rejects_partial_and_wrong_forms(header: str) -> None:
    assert not FREQUENCY.matches(header)


def test_numeric_suffix_on_a_node_is_accepted() -> None:
    assert Header.compile("CALCulate:MARKer:X").matches("CALC:MARK1:X")


def test_common_commands_match_exactly() -> None:
    idn = Header.compile("*IDN")
    assert idn.matches("*idn")
    assert not idn.matches("*RST")


def test_message_is_split_into_commands_and_queries() -> None:
    assert split_message("FREQ 1 GHz;POW?; OUTP ON") == [
        Command("FREQ", False, "1 GHz"),
        Command("POW", True, ""),
        Command("OUTP", False, "ON"),
    ]


@pytest.mark.parametrize(
    ("argument", "unit", "expected"),
    [
        ("1e9", "HZ", 1e9),
        ("1.5 GHz", "HZ", 1.5e9),
        ("250MHZ", "HZ", 250e6),  # SCPI: MHZ is mega
        ("10 kHz", "HZ", 10e3),
        ("-10.5", "DBM", -10.5),
        ("-10 dBm", "DBM", -10.0),
        ("MIN", "HZ", 9e3),
        ("max", "HZ", 6e9),
    ],
)
def test_numbers_with_units_and_keywords(argument: str, unit: str, expected: float) -> None:
    minimum, maximum = (9e3, 6e9) if unit == "HZ" else (-120, 18)
    assert parse_number(argument, unit, minimum, maximum) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("argument", "code"),
    [
        ("", ScpiErrorCode.MISSING_PARAMETER),
        ("abc", ScpiErrorCode.DATA_TYPE_ERROR),
        ("7 GHz", ScpiErrorCode.DATA_OUT_OF_RANGE),
        ("1 dBm", ScpiErrorCode.ILLEGAL_PARAMETER_VALUE),  # wrong unit for a frequency
    ],
)
def test_bad_numbers_raise_the_right_scpi_error(argument: str, code: ScpiErrorCode) -> None:
    with pytest.raises(ScpiError) as error:
        parse_number(argument, "HZ", 9e3, 6e9)
    assert error.value.code == code


@pytest.mark.parametrize(("argument", "expected"), [("ON", True), ("1", True), ("off", False), ("0", False)])
def test_booleans(argument: str, expected: bool) -> None:
    assert parse_bool(argument) is expected


@pytest.mark.parametrize("argument", ["", "MAYBE", "2"])
def test_bad_booleans_raise(argument: str) -> None:
    with pytest.raises(ScpiError):
        parse_bool(argument)


def test_error_queue_entry_format() -> None:
    entry = ScpiError(ScpiErrorCode.DATA_OUT_OF_RANGE, "7e+09").queue_entry()
    assert entry == '-222,"Data out of range;7e+09"'


def test_numbers_are_returned_in_nr3_format() -> None:
    assert format_number(1e9) == "+1.00000000000E+09"
