from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Limit:
    """Inclusive pass band for one measured value. Either side may be open."""

    lower: float | None
    upper: float | None
    unit: str

    @classmethod
    def around(cls, nominal: float, tolerance: float, unit: str) -> Limit:
        return cls(nominal - tolerance, nominal + tolerance, unit)

    @classmethod
    def at_most(cls, upper: float, unit: str) -> Limit:
        return cls(None, upper, unit)

    def passes(self, value: float) -> bool:
        return (self.lower is None or value >= self.lower) and (self.upper is None or value <= self.upper)

    def __str__(self) -> str:
        if self.lower is None:
            return f"<= {self.upper:g} {self.unit}"
        if self.upper is None:
            return f">= {self.lower:g} {self.unit}"
        return f"{self.lower:g} .. {self.upper:g} {self.unit}"
