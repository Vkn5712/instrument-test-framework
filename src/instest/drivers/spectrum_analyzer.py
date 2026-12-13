from __future__ import annotations

from dataclasses import dataclass

from instest.drivers.base import ScpiInstrument


@dataclass(frozen=True)
class Peak:
    frequency: float
    level: float


@dataclass
class SpectrumAnalyzer(ScpiInstrument):
    """Swept spectrum analyzer: tune, take one synchronized sweep, read the peak with marker 1."""

    name: str = "analyzer"

    @property
    def center(self) -> float:
        return self.query_float("FREQ:CENT?")

    @center.setter
    def center(self, hz: float) -> None:
        self.write(f"FREQ:CENT {hz:.0f}")

    @property
    def span(self) -> float:
        return self.query_float("FREQ:SPAN?")

    @span.setter
    def span(self, hz: float) -> None:
        self.write(f"FREQ:SPAN {hz:.0f}")

    @property
    def average_count(self) -> int:
        return int(self.query("AVER:COUN?"))

    @average_count.setter
    def average_count(self, count: int) -> None:
        self.write(f"AVER:COUN {count}")

    @property
    def resolution(self) -> float:
        """Frequency step between trace points: the best frequency accuracy one sweep can give."""
        return self.span / 1000

    def configure(self, center_hz: float, span_hz: float, average_count: int = 1) -> None:
        self.center = center_hz
        self.span = span_hz
        self.average_count = average_count

    def sweep(self) -> None:
        """Start one sweep and block until it has finished (``*OPC?``), so the trace is never stale."""
        self.write("INIT")
        self.wait_complete()

    def peak(self) -> Peak:
        """Sweep, place marker 1 on the highest point, and read its frequency and level."""
        self.sweep()
        self.write("CALC:MARK1:MAX")
        return Peak(self.query_float("CALC:MARK1:X?"), self.query_float("CALC:MARK1:Y?"))
