"""The physics of the simulated bench: generator -> coaxial cable -> analyzer input.

Deliberately simple, but with the effects a real RF verification has to deal with:
* cable loss rising with frequency (so results must be corrected with a path-loss calibration)
* a noise floor (so very low levels read high)
* measurement noise that shrinks with averaging
* optional hardware faults, so the test suite can prove it catches real defects
"""

from __future__ import annotations

import math
from dataclasses import dataclass

NOISE_FLOOR_DBM = -90.0
LEVEL_NOISE_DB = 0.1  # 1-sigma at averaging count 1


def cable_loss_db(frequency_hz: float) -> float:
    """Coax loss grows roughly with the square root of frequency."""
    return 0.5 + 0.35 * math.sqrt(frequency_hz / 1e9)


def add_power_dbm(a_dbm: float, b_dbm: float) -> float:
    """Sum of two uncorrelated powers (signal + noise floor), in dBm."""
    return 10 * math.log10(10 ** (a_dbm / 10) + 10 ** (b_dbm / 10))


@dataclass(frozen=True)
class Faults:
    """Hardware defects that can be injected into the simulated generator."""

    level_drift_db: float = 0.0  # output level too high above 3 GHz (e.g. a drifting amplifier)
    frequency_offset_ppm: float = 0.0  # reference oscillator off frequency
    output_stuck_off: bool = False  # RF output relay never closes

    def actual_level(self, frequency_hz: float, level_dbm: float) -> float:
        return level_dbm + (self.level_drift_db if frequency_hz > 3e9 else 0.0)

    def actual_frequency(self, frequency_hz: float) -> float:
        return frequency_hz * (1 + self.frequency_offset_ppm * 1e-6)


FAULTS: dict[str, Faults] = {
    "none": Faults(),
    "level-drift": Faults(level_drift_db=0.8),
    "freq-offset": Faults(frequency_offset_ppm=5.0),
    "output-stuck": Faults(output_stuck_off=True),
}
