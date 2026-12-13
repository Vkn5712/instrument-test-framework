"""Just enough SCPI parsing to behave like a real instrument.

Supports what automation code actually relies on:
* short and long header forms, case-insensitive: ``FREQ``, ``frequency``, ``SOUR:FREQ:CW``
* optional nodes: ``[SOURce]:FREQuency[:CW]`` matches ``FREQ`` and ``SOURce:FREQuency:CW``
* numeric suffixes on nodes: ``CALC:MARK1:X?``
* several commands in one message separated by ``;``
* numbers with unit suffixes (``1.5 GHz``, ``-10 DBM``) and ``MIN``/``MAX``
* the standard SCPI error queue codes
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import IntEnum


class ScpiErrorCode(IntEnum):
    NO_ERROR = 0
    COMMAND_ERROR = -100
    DATA_TYPE_ERROR = -104
    MISSING_PARAMETER = -109
    UNDEFINED_HEADER = -113
    ILLEGAL_PARAMETER_VALUE = -224
    DATA_OUT_OF_RANGE = -222
    SETTINGS_CONFLICT = -221
    QUERY_INTERRUPTED = -410


ERROR_TEXT = {
    ScpiErrorCode.NO_ERROR: "No error",
    ScpiErrorCode.COMMAND_ERROR: "Command error",
    ScpiErrorCode.DATA_TYPE_ERROR: "Data type error",
    ScpiErrorCode.MISSING_PARAMETER: "Missing parameter",
    ScpiErrorCode.UNDEFINED_HEADER: "Undefined header",
    ScpiErrorCode.ILLEGAL_PARAMETER_VALUE: "Illegal parameter value",
    ScpiErrorCode.DATA_OUT_OF_RANGE: "Data out of range",
    ScpiErrorCode.SETTINGS_CONFLICT: "Settings conflict",
    ScpiErrorCode.QUERY_INTERRUPTED: "Query INTERRUPTED",
}


class ScpiError(Exception):
    """Raised by a command handler; the server puts it on the instrument's error queue."""

    def __init__(self, code: ScpiErrorCode, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(self.queue_entry())

    def queue_entry(self) -> str:
        text = ERROR_TEXT[self.code] + (f";{self.detail}" if self.detail else "")
        return f'{int(self.code)},"{text}"'


@dataclass(frozen=True)
class Node:
    short: str
    long: str
    optional: bool

    def matches(self, token: str) -> bool:
        token = re.sub(r"\d+$", "", token.upper())  # MARK1 -> MARK
        return token in (self.short, self.long)


@dataclass(frozen=True)
class Header:
    """A command header pattern in SCPI notation, e.g. ``[SENSe]:FREQuency:CENTer``."""

    pattern: str
    nodes: tuple[Node, ...]

    @classmethod
    def compile(cls, pattern: str) -> Header:
        if pattern.startswith("*"):
            return cls(pattern.upper(), (Node(pattern.upper(), pattern.upper(), False),))
        nodes = []
        for optional, name in re.findall(r"(\[)?:?([A-Za-z]+)\]?", pattern):
            short = "".join(ch for ch in name if ch.isupper())
            nodes.append(Node(short, name.upper(), bool(optional)))
        return cls(pattern, tuple(nodes))

    def matches(self, header: str) -> bool:
        if header.startswith("*"):
            return len(self.nodes) == 1 and self.nodes[0].long == header.upper()
        tokens = [t for t in header.lstrip(":").split(":") if t]
        return _match(self.nodes, tokens)


def _match(nodes: tuple[Node, ...], tokens: list[str]) -> bool:
    if not nodes:
        return not tokens
    head, rest = nodes[0], nodes[1:]
    if tokens and head.matches(tokens[0]) and _match(rest, tokens[1:]):
        return True
    return head.optional and _match(rest, tokens)


@dataclass(frozen=True)
class Command:
    header: str
    is_query: bool
    argument: str

    @classmethod
    def parse(cls, text: str) -> Command:
        text = text.strip()
        header, _, argument = text.partition(" ")
        is_query = header.endswith("?")
        return cls(header.rstrip("?"), is_query, argument.strip())


def split_message(message: str) -> list[Command]:
    """``FREQ 1GHz;POW -10;OUTP ON`` -> three commands."""
    return [Command.parse(part) for part in message.split(";") if part.strip()]


_UNIT_MULTIPLIERS = {
    "HZ": {"": 1.0, "HZ": 1.0, "KHZ": 1e3, "MHZ": 1e6, "GHZ": 1e9},  # SCPI: MHZ means mega, not milli
    "DBM": {"": 1.0, "DBM": 1.0},
    "DB": {"": 1.0, "DB": 1.0},
    "S": {"": 1.0, "S": 1.0, "MS": 1e-3, "US": 1e-6},
    "": {"": 1.0},
}
_NUMBER = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z]*)$")


def parse_number(argument: str, unit: str, minimum: float, maximum: float) -> float:
    """Parse a numeric parameter, apply the unit suffix and check the range (SCPI -222 if outside)."""
    if not argument:
        raise ScpiError(ScpiErrorCode.MISSING_PARAMETER)
    keyword = argument.strip().upper()
    if keyword in ("MIN", "MINIMUM"):
        return minimum
    if keyword in ("MAX", "MAXIMUM"):
        return maximum
    match = _NUMBER.match(argument.strip())
    if not match:
        raise ScpiError(ScpiErrorCode.DATA_TYPE_ERROR, argument)
    value, suffix = float(match.group(1)), match.group(2).upper()
    multipliers = _UNIT_MULTIPLIERS[unit]
    if suffix not in multipliers:
        raise ScpiError(ScpiErrorCode.ILLEGAL_PARAMETER_VALUE, f"unit {suffix}")
    value *= multipliers[suffix]
    if not minimum <= value <= maximum:
        raise ScpiError(ScpiErrorCode.DATA_OUT_OF_RANGE, f"{value:g} not in [{minimum:g}, {maximum:g}]")
    return value


def parse_bool(argument: str) -> bool:
    keyword = argument.strip().upper()
    if keyword in ("ON", "1"):
        return True
    if keyword in ("OFF", "0"):
        return False
    if not keyword:
        raise ScpiError(ScpiErrorCode.MISSING_PARAMETER)
    raise ScpiError(ScpiErrorCode.ILLEGAL_PARAMETER_VALUE, argument)


def format_number(value: float) -> str:
    """SCPI NR3 format, as most instruments return it: ``+1.00000000000E+09``."""
    return f"{value:+.11E}"
