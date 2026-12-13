"""Turns the test plan into test cases: one pytest case per test point in the YAML."""

from __future__ import annotations

from pathlib import Path

import pytest

from instest.testplan import TestPlan
from instest.testplan import format_frequency as hz


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    option = Path(metafunc.config.getoption("--testplan"))
    plan = TestPlan.load(option if option.is_absolute() else metafunc.config.rootpath / option)

    if "level_point" in metafunc.fixturenames:
        points = plan.level_accuracy_points
        metafunc.parametrize("level_point", points, ids=[f"{hz(f)} {lvl:+g} dBm" for f, lvl in points])
    if "frequency_point" in metafunc.fixturenames:
        points = plan.frequency_accuracy_points
        metafunc.parametrize("frequency_point", points, ids=[hz(f) for f in points])
    if "linearity_level" in metafunc.fixturenames:
        levels = plan.linearity[2]
        metafunc.parametrize("linearity_level", levels, ids=[f"{lvl:+g} dBm" for lvl in levels])
