"""Base driver for any SCPI instrument reachable through PyVISA (LAN, USB, GPIB or simulated)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Self

import pyvisa
from pyvisa.resources import MessageBasedResource

log = logging.getLogger(__name__)
_ERROR_ENTRY = re.compile(r'^\s*([+-]?\d+)\s*,\s*"?(.*?)"?\s*$')
MAX_ERRORS_TO_DRAIN = 50


class InstrumentError(Exception):
    """The instrument reported an error for a command we sent."""

    def __init__(self, instrument: str, command: str, errors: list[tuple[int, str]]) -> None:
        self.instrument = instrument
        self.command = command
        self.errors = errors
        details = "; ".join(f"{code} {text}" for code, text in errors)
        super().__init__(f"{instrument} rejected {command!r}: {details}")


@dataclass(frozen=True)
class Identity:
    manufacturer: str
    model: str
    serial: str
    firmware: str

    @classmethod
    def parse(cls, idn: str) -> Identity:
        parts = [p.strip() for p in idn.split(",")]
        if len(parts) != 4:
            raise ValueError(f"Unexpected *IDN? response: {idn!r}")
        return cls(*parts)

    def __str__(self) -> str:
        return f"{self.manufacturer} {self.model} (SN {self.serial}, FW {self.firmware})"


@dataclass
class ScpiInstrument:
    """Wraps a VISA resource with the habits that keep instrument automation reliable.

    * After every setting command the error queue is read (``SYST:ERR?``). A rejected setting
      raises :class:`InstrumentError` immediately, instead of a test silently measuring with
      the old value.
    * Every exchange is kept in ``transcript``, so a failed test shows exactly what was sent.
    """

    resource: MessageBasedResource
    name: str = "instrument"
    check_errors: bool = True
    transcript: list[str] = field(default_factory=list)

    @classmethod
    def open(
        cls,
        resource_manager: pyvisa.ResourceManager,
        resource_name: str,
        timeout_ms: int = 5000,
        **kwargs: Any,
    ) -> Self:
        resource = resource_manager.open_resource(resource_name)
        if not isinstance(resource, MessageBasedResource):
            raise TypeError(f"{resource_name} is not a message-based instrument")
        resource.timeout = timeout_ms
        resource.read_termination = "\n"
        resource.write_termination = "\n"
        return cls(resource, **kwargs)

    # ---- raw I/O ------------------------------------------------------------------------------

    def write(self, command: str) -> None:
        self._log(">>", command)
        self.resource.write(command)
        if self.check_errors:
            self.raise_on_error(command)

    def query(self, command: str) -> str:
        self._log(">>", command)
        response = self.resource.query(command).strip()
        self._log("<<", response)
        return response

    def query_float(self, command: str) -> float:
        return float(self.query(command))

    # ---- IEEE 488.2 / SCPI common ---------------------------------------------------------------

    def identify(self) -> Identity:
        return Identity.parse(self.query("*IDN?"))

    def reset(self) -> None:
        """Factory defaults, empty error queue, and wait until the instrument is ready."""
        self.resource.write("*RST;*CLS")
        self._log(">>", "*RST;*CLS")
        self.wait_complete()

    def wait_complete(self) -> None:
        """``*OPC?`` blocks until all pending operations are finished, then returns 1."""
        if self.query("*OPC?") != "1":
            raise InstrumentError(self.name, "*OPC?", [(0, "unexpected *OPC? response")])

    def errors(self) -> list[tuple[int, str]]:
        """Drain the error queue. Empty list means no errors."""
        found = []
        for _ in range(MAX_ERRORS_TO_DRAIN):
            entry = self.resource.query("SYST:ERR?").strip()
            match = _ERROR_ENTRY.match(entry)
            if not match:
                raise InstrumentError(self.name, "SYST:ERR?", [(0, f"unparseable error entry {entry!r}")])
            code, text = int(match.group(1)), match.group(2)
            if code == 0:
                break
            found.append((code, text))
        return found

    def raise_on_error(self, command: str) -> None:
        errors = self.errors()
        if errors:
            self._log("!!", f"{command} -> {errors}")
            raise InstrumentError(self.name, command, errors)

    def close(self) -> None:
        self.resource.close()

    def _log(self, direction: str, text: str) -> None:
        line = f"{self.name} {direction} {text}"
        self.transcript.append(line)
        log.debug(line)
