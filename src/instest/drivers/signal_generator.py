from __future__ import annotations

from dataclasses import dataclass

from instest.drivers.base import ScpiInstrument


@dataclass
class SignalGenerator(ScpiInstrument):
    """CW signal generator. Commands follow the common SCPI layout used by most vendors."""

    name: str = "generator"

    @property
    def frequency(self) -> float:
        return self.query_float("FREQ?")

    @frequency.setter
    def frequency(self, hz: float) -> None:
        self.write(f"FREQ {hz:.0f}")

    @property
    def level(self) -> float:
        return self.query_float("POW?")

    @level.setter
    def level(self, dbm: float) -> None:
        self.write(f"POW {dbm:.2f}")

    @property
    def output_enabled(self) -> bool:
        return self.query("OUTP?") == "1"

    @output_enabled.setter
    def output_enabled(self, enabled: bool) -> None:
        self.write(f"OUTP {1 if enabled else 0}")

    def configure(self, frequency_hz: float, level_dbm: float, output: bool = True) -> None:
        """Set frequency and level before switching the output on, so the DUT never sees a wrong signal."""
        self.frequency = frequency_hz
        self.level = level_dbm
        self.output_enabled = output
