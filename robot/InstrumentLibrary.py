"""Robot Framework keywords on top of the same drivers and bench the pytest suite uses."""

from __future__ import annotations

from pathlib import Path

from robot.api.deco import keyword, library

from instest.bench import Bench, BenchConfig

ROOT = Path(__file__).resolve().parents[1]


@library(scope="SUITE")
class InstrumentLibrary:
    def __init__(self) -> None:
        self._bench: Bench | None = None

    @property
    def bench(self) -> Bench:
        if self._bench is None:
            raise RuntimeError("Call 'Connect To Bench' first")
        return self._bench

    @keyword
    def connect_to_bench(self, config: str = "bench/simulated.yaml", fault: str | None = None) -> str:
        """Connect to the bench (starting the simulator if the config says so); returns the instruments."""
        path = Path(config) if Path(config).is_absolute() else ROOT / config
        self._bench = Bench.connect(BenchConfig.load(path, fault or None))
        return ", ".join(str(identity) for identity in self._bench.identities().values())

    @keyword
    def reset_instruments(self) -> None:
        self.bench.reset()

    @keyword
    def disconnect_from_bench(self) -> None:
        if self._bench is not None:
            self._bench.close()
            self._bench = None

    @keyword
    def generator_model_should_be(self, model: str) -> None:
        actual = self.bench.generator.identify().model
        if actual != model:
            raise AssertionError(f"Generator model is {actual}, expected {model}")

    @keyword
    def measure_output_level(self, frequency_hz: float, level_dbm: float, span_hz: float = 100e3) -> float:
        """Set the generator and return the level at its output, corrected for the cable."""
        result = self.bench.measure_cw(float(frequency_hz), float(level_dbm), float(span_hz), 4)
        return round(result.level, 3)

    @keyword
    def level_should_be_within(self, measured: float, expected: float, tolerance: float) -> None:
        error = float(measured) - float(expected)
        if abs(error) > float(tolerance):
            raise AssertionError(
                f"Level {float(measured):.3f} dBm is {error:+.3f} dB from {float(expected):g} dBm "
                f"(limit +/-{float(tolerance):g} dB)"
            )

    @keyword
    def switch_output_off(self) -> None:
        self.bench.generator.output_enabled = False
