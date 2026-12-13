"""Bench configuration: which instruments to use and how the cable between them is calibrated."""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyvisa
import yaml

from instest.drivers import Identity, SignalGenerator, SpectrumAnalyzer
from instest.simulator.model import FAULTS
from instest.simulator.server import SimulatedBench


@dataclass(frozen=True)
class PathLoss:
    """Cable loss calibration table (frequency -> dB), linearly interpolated between points."""

    points: tuple[tuple[float, float], ...]

    @classmethod
    def from_mapping(cls, table: dict[Any, Any]) -> PathLoss:
        points = tuple(sorted((float(f), float(db)) for f, db in table.items()))
        if len(points) < 2:
            raise ValueError("path loss table needs at least two points")
        return cls(points)

    def at(self, frequency_hz: float) -> float:
        frequencies = [f for f, _ in self.points]
        if not frequencies[0] <= frequency_hz <= frequencies[-1]:
            raise ValueError(
                f"{frequency_hz:g} Hz is outside the calibrated range "
                f"{frequencies[0]:g}-{frequencies[-1]:g} Hz; recalibrate the cable"
            )
        i = bisect.bisect_left(frequencies, frequency_hz)
        if frequencies[i] == frequency_hz:
            return self.points[i][1]
        (f0, l0), (f1, l1) = self.points[i - 1], self.points[i]
        return l0 + (l1 - l0) * (frequency_hz - f0) / (f1 - f0)


@dataclass(frozen=True)
class BenchConfig:
    name: str
    generator_resource: str
    analyzer_resource: str
    visa_backend: str
    timeout_ms: int
    path_loss: PathLoss
    simulator_fault: str | None  # None = real instruments

    @classmethod
    def load(cls, path: Path, fault_override: str | None = None) -> BenchConfig:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        simulator = data.get("simulator")
        fault = None
        if simulator is not None:
            fault = fault_override or simulator.get("fault", "none")
            if fault not in FAULTS:
                raise ValueError(f"Unknown simulator fault {fault!r}; choose from {sorted(FAULTS)}")
        elif fault_override:
            raise ValueError("--sim-fault only works with a simulated bench")
        return cls(
            name=data["name"],
            generator_resource=data["instruments"]["generator"],
            analyzer_resource=data["instruments"]["analyzer"],
            visa_backend=data.get("visa_backend", ""),
            timeout_ms=int(data.get("timeout_ms", 5000)),
            path_loss=PathLoss.from_mapping(data["path_loss_db"]),
            simulator_fault=fault,
        )


@dataclass(frozen=True)
class CwResult:
    frequency: float  # where the analyzer found the peak
    raw_level: float  # as read at the analyzer input
    level: float  # corrected for cable loss: the level at the generator output


@dataclass
class Bench:
    """Connected instruments plus calibration: everything a test needs."""

    config: BenchConfig
    generator: SignalGenerator
    analyzer: SpectrumAnalyzer
    simulator: SimulatedBench | None = None

    @classmethod
    def connect(cls, config: BenchConfig) -> Bench:
        simulator = None
        generator_resource, analyzer_resource = config.generator_resource, config.analyzer_resource
        if config.simulator_fault is not None:
            simulator = SimulatedBench(faults=FAULTS[config.simulator_fault]).start()
            generator_resource, analyzer_resource = simulator.generator_resource, simulator.analyzer_resource
        rm = pyvisa.ResourceManager(config.visa_backend)
        generator = SignalGenerator.open(rm, generator_resource, config.timeout_ms)
        analyzer = SpectrumAnalyzer.open(rm, analyzer_resource, config.timeout_ms)
        return cls(config, generator, analyzer, simulator)

    def identities(self) -> dict[str, Identity]:
        return {"generator": self.generator.identify(), "analyzer": self.analyzer.identify()}

    def reset(self) -> None:
        self.generator.reset()
        self.analyzer.reset()
        self.generator.transcript.clear()
        self.analyzer.transcript.clear()

    def transcript(self) -> list[str]:
        return [*self.generator.transcript, *self.analyzer.transcript]

    def corrected_level(self, frequency_hz: float, measured_dbm: float) -> float:
        """Correct an analyzer reading for cable loss, giving the level at the generator output."""
        return measured_dbm + self.config.path_loss.at(frequency_hz)

    def measure_cw(self, frequency_hz: float, level_dbm: float, span_hz: float, averages: int) -> CwResult:
        """Generate a CW signal, measure it on the analyzer, and correct the level for the cable."""
        self.generator.configure(frequency_hz, level_dbm)
        self.analyzer.configure(frequency_hz, span_hz, averages)
        peak = self.analyzer.peak()
        return CwResult(peak.frequency, peak.level, self.corrected_level(frequency_hz, peak.level))

    def close(self) -> None:
        try:
            self.generator.output_enabled = False
        finally:
            self.generator.close()
            self.analyzer.close()
            if self.simulator is not None:
                self.simulator.stop()
