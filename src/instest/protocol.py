"""The test protocol: every measurement with its settings, limits and verdict, written as JSON, CSV and HTML.

JSON is for machines (the quality gate), CSV for spreadsheets, HTML for the person who signs off the run.
"""

from __future__ import annotations

import csv
import html
import json
import os
import platform
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from instest import __version__
from instest.limits import Limit


@dataclass(frozen=True)
class Measurement:
    test_id: str
    parameter: str
    conditions: dict[str, str]
    value: float
    lower: float | None
    upper: float | None
    unit: str
    passed: bool


@dataclass
class TestProtocol:
    __test__ = False  # not a pytest test class

    document: str = ""
    title: str = ""
    revision: str = ""
    bench: str = ""
    simulator_fault: str | None = None
    instruments: dict[str, str] = field(default_factory=dict)
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))
    finished_at: str = ""
    outcomes: dict[str, str] = field(default_factory=dict)
    transcripts: dict[str, list[str]] = field(default_factory=dict)
    measurements: list[Measurement] = field(default_factory=list)

    def record(
        self, test_id: str, parameter: str, value: float, limit: Limit, **conditions: Any
    ) -> Measurement:
        measurement = Measurement(
            test_id=test_id,
            parameter=parameter,
            conditions={k: str(v) for k, v in conditions.items()},
            value=round(value, 6),
            lower=limit.lower,
            upper=limit.upper,
            unit=limit.unit,
            passed=limit.passes(value),
        )
        self.measurements.append(measurement)
        return measurement

    @property
    def failed_measurements(self) -> list[Measurement]:
        return [m for m in self.measurements if not m.passed]

    @property
    def verdict(self) -> str:
        tests_ok = all(o == "passed" for o in self.outcomes.values())
        return "PASS" if tests_ok and not self.failed_measurements and self.measurements else "FAIL"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["verdict"] = self.verdict
        data["environment"] = {
            "framework_version": __version__,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "commit": os.environ.get("GITHUB_SHA", "local"),
        }
        return data

    @classmethod
    def from_json(cls, path: Path) -> TestProtocol:
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop("verdict", None)
        data.pop("environment", None)
        data["measurements"] = [Measurement(**m) for m in data["measurements"]]
        return cls(**data)

    def write(self, directory: Path) -> dict[str, Path]:
        self.finished_at = datetime.now(UTC).isoformat(timespec="seconds")
        directory.mkdir(parents=True, exist_ok=True)
        paths = {
            "json": directory / "protocol.json",
            "csv": directory / "protocol.csv",
            "html": directory / "protocol.html",
        }
        paths["json"].write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        self._write_csv(paths["csv"])
        paths["html"].write_text(self._html(), encoding="utf-8")
        return paths

    def _write_csv(self, path: Path) -> None:
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["parameter", "conditions", "value", "lower", "upper", "unit", "result", "test"])
            for m in self.measurements:
                conditions = "; ".join(f"{k}={v}" for k, v in m.conditions.items())
                writer.writerow(
                    [
                        m.parameter,
                        conditions,
                        m.value,
                        m.lower,
                        m.upper,
                        m.unit,
                        "PASS" if m.passed else "FAIL",
                        m.test_id,
                    ]
                )

    def _html(self) -> str:
        e = html.escape
        passed = sum(m.passed for m in self.measurements)
        rows = "\n".join(
            f"<tr class='{'pass' if m.passed else 'fail'}'><td>{e(m.parameter)}</td>"
            f"<td>{e(', '.join(f'{k} {v}' for k, v in m.conditions.items()))}</td>"
            f"<td class='num'>{m.value:.3f}</td>"
            f"<td class='num'>{'' if m.lower is None else f'{m.lower:g}'}</td>"
            f"<td class='num'>{'' if m.upper is None else f'{m.upper:g}'}</td><td>{e(m.unit)}</td>"
            f"<td>{'PASS' if m.passed else 'FAIL'}</td></tr>"
            for m in self.measurements
        )
        failed_tests = [t for t, o in self.outcomes.items() if o != "passed"]
        failures = "".join(
            f"<details><summary>{e(t)} ({e(self.outcomes[t])})</summary>"
            f"<pre>{e(chr(10).join(self.transcripts.get(t, [])))}</pre></details>"
            for t in failed_tests
        )
        instruments = "".join(f"<li><b>{e(k)}</b>: {e(v)}</li>" for k, v in self.instruments.items())
        fault = (
            f" &middot; injected fault: <b>{e(self.simulator_fault)}</b>"
            if self.simulator_fault not in (None, "none")
            else ""
        )
        return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{e(self.document)} test protocol</title>
<style>
body{{font-family:system-ui,sans-serif;margin:2rem;color:#1a1a1a;max-width:70rem}}
h1{{margin-bottom:.2rem}} .meta{{color:#555}}
.verdict{{display:inline-block;padding:.3rem .8rem;border-radius:4px;font-weight:700;color:#fff;
background:{"#1b7f3b" if self.verdict == "PASS" else "#b3261e"}}}
table{{border-collapse:collapse;width:100%;margin-top:1rem;font-size:.9rem}}
th,td{{border-bottom:1px solid #ddd;padding:.35rem .5rem;text-align:left}} th{{background:#f4f4f4}}
td.num{{text-align:right;font-variant-numeric:tabular-nums}} tr.fail td{{background:#fdecea}}
pre{{background:#f6f6f6;padding:.5rem;overflow:auto}}
</style></head><body>
<h1>{e(self.title)}</h1>
<p class="meta">{e(self.document)} rev {e(self.revision)} &middot; bench: {e(self.bench)}{fault}<br>
Started {e(self.started_at)} &middot; finished {e(self.finished_at)} UTC</p>
<p><span class="verdict">{self.verdict}</span> &nbsp; {passed} of {len(self.measurements)} measurements within
limits &middot; {len(self.outcomes) - len(failed_tests)} of {len(self.outcomes)} tests passed</p>
<h2>Instruments</h2><ul>{instruments}</ul>
<h2>Results</h2>
<table><thead><tr><th>Parameter</th><th>Conditions</th><th>Measured</th><th>Lower</th><th>Upper</th>
<th>Unit</th><th>Result</th></tr></thead><tbody>
{rows}
</tbody></table>
{"<h2>Failed tests: SCPI transcripts</h2>" + failures if failures else ""}
</body></html>
"""
