"""The test plan: what to measure, at which settings, against which limits. Lives in YAML, not in code."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

LEVEL_ACCURACY = "Level accuracy"
FREQUENCY_ACCURACY = "Frequency accuracy"
LEVEL_LINEARITY = "Level linearity"
OUTPUT_OFF = "Output-off isolation"
REPEATABILITY = "Level repeatability"


def format_frequency(value: float) -> str:
    """10e6 -> '10 MHz'."""
    for unit, scale in (("GHz", 1e9), ("MHz", 1e6), ("kHz", 1e3)):
        if value >= scale:
            return f"{value / scale:g} {unit}"
    return f"{value:g} Hz"


def _floats(values: list[Any]) -> list[float]:
    return [float(v) for v in values]


@dataclass(frozen=True)
class TestPlan:
    __test__ = False  # not a pytest test class

    document: str
    title: str
    revision: str
    raw: dict[str, Any]

    @classmethod
    def load(cls, path: Path) -> TestPlan:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(data["document"], data["title"], str(data["revision"]), data)

    def limit(self, name: str) -> float:
        return float(self.raw["limits"][name])

    @property
    def analyzer_span(self) -> float:
        return float(self.raw["analyzer"]["span_hz"])

    @property
    def analyzer_averages(self) -> int:
        return int(self.raw["analyzer"]["average_count"])

    @property
    def level_accuracy_points(self) -> list[tuple[float, float]]:
        section = self.raw["level_accuracy"]
        return [
            (f, lvl) for f in _floats(section["frequencies_hz"]) for lvl in _floats(section["levels_dbm"])
        ]

    @property
    def frequency_accuracy_points(self) -> list[float]:
        return _floats(self.raw["frequency_accuracy"]["frequencies_hz"])

    @property
    def frequency_accuracy_level(self) -> float:
        return float(self.raw["frequency_accuracy"]["level_dbm"])

    @property
    def linearity(self) -> tuple[float, float, list[float]]:
        """(frequency, reference level, levels to compare with the reference)."""
        section = self.raw["linearity"]
        reference = float(section["reference_dbm"])
        levels = [lvl for lvl in _floats(section["levels_dbm"]) if lvl != reference]
        return float(section["frequency_hz"]), reference, levels

    def expected_measurements(self) -> dict[str, int]:
        """How many results each parameter must produce. The quality gate fails if any are missing."""
        return {
            LEVEL_ACCURACY: len(self.level_accuracy_points),
            FREQUENCY_ACCURACY: len(self.frequency_accuracy_points),
            LEVEL_LINEARITY: len(self.linearity[2]),
            OUTPUT_OFF: 1,
            REPEATABILITY: 1,
        }
