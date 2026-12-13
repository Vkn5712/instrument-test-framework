"""pytest plugin: bench fixtures, limit checks that feed the test protocol, and failure diagnostics.

Options:
    --bench PATH        bench configuration (default bench/simulated.yaml)
    --testplan PATH     test plan with settings and limits (default testplans/rf_verification.yaml)
    --sim-fault NAME    inject a hardware fault into the simulated bench
    --protocol-dir DIR  where protocol.json/.csv/.html are written (default reports)
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest

from instest.bench import Bench, BenchConfig
from instest.limits import Limit
from instest.protocol import Measurement, TestProtocol
from instest.simulator.model import FAULTS
from instest.testplan import TestPlan

PROTOCOL_KEY = pytest.StashKey[TestProtocol]()
BENCH_KEY = pytest.StashKey[Bench]()
PATHS_KEY = pytest.StashKey[dict[str, Path]]()

Verify = Callable[..., Measurement]


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("instest", "instrument test bench")
    group.addoption("--bench", default="bench/simulated.yaml", help="bench configuration YAML")
    group.addoption("--testplan", default="testplans/rf_verification.yaml", help="test plan YAML")
    group.addoption("--sim-fault", choices=sorted(FAULTS), default=None, help="inject a simulated fault")
    group.addoption("--protocol-dir", default="reports", help="directory for the test protocol")


def pytest_configure(config: pytest.Config) -> None:
    config.stash[PROTOCOL_KEY] = TestProtocol()


def _path(config: pytest.Config, option: str) -> Path:
    path = Path(config.getoption(option))
    return path if path.is_absolute() else Path(config.rootpath) / path


@pytest.fixture(scope="session")
def testplan(pytestconfig: pytest.Config) -> TestPlan:
    plan = TestPlan.load(_path(pytestconfig, "--testplan"))
    protocol = pytestconfig.stash[PROTOCOL_KEY]
    protocol.document, protocol.title, protocol.revision = plan.document, plan.title, plan.revision
    return plan


@pytest.fixture(scope="session")
def _bench_session(pytestconfig: pytest.Config, testplan: TestPlan) -> Generator[Bench]:
    config = BenchConfig.load(_path(pytestconfig, "--bench"), pytestconfig.getoption("--sim-fault"))
    bench = Bench.connect(config)
    pytestconfig.stash[BENCH_KEY] = bench
    protocol = pytestconfig.stash[PROTOCOL_KEY]
    protocol.bench = config.name
    protocol.simulator_fault = config.simulator_fault
    protocol.instruments = {role: str(identity) for role, identity in bench.identities().items()}
    yield bench
    bench.close()


@pytest.fixture
def bench(_bench_session: Bench) -> Bench:
    """The connected bench, reset to factory defaults so every test starts from the same state."""
    _bench_session.reset()
    return _bench_session


@pytest.fixture
def verify(request: pytest.FixtureRequest) -> Verify:
    """Record a measurement in the protocol and fail the test if it is outside its limit.

    verify("Level accuracy", error_db, Limit.around(0, 0.5, "dB"), frequency="1 GHz")
    """
    protocol = request.config.stash[PROTOCOL_KEY]

    def _verify(parameter: str, value: float, limit: Limit, **conditions: Any) -> Measurement:
        measurement = protocol.record(request.node.nodeid, parameter, value, limit, **conditions)
        if not measurement.passed:
            where = ", ".join(f"{k}={v}" for k, v in conditions.items())
            pytest.fail(
                f"{parameter} [{where}]: measured {value:.4g} {limit.unit}, limit {limit}", pytrace=False
            )
        return measurement

    return _verify


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Generator[None, Any, Any]:
    report = yield
    protocol = item.config.stash[PROTOCOL_KEY]
    uses_bench = "_bench_session" in getattr(item, "fixturenames", ())
    if not uses_bench:
        return report
    if report.when == "call" or (report.when == "setup" and not report.passed):
        protocol.outcomes[item.nodeid] = report.outcome
    if report.failed and BENCH_KEY in item.config.stash:
        # The exact SCPI conversation of the failed test: usually the fastest way to the root cause.
        transcript = item.config.stash[BENCH_KEY].transcript()
        protocol.transcripts[item.nodeid] = transcript
        report.sections.append(("SCPI transcript", "\n".join(transcript[-40:])))
    return report


def pytest_sessionfinish(session: pytest.Session) -> None:
    protocol = session.config.stash[PROTOCOL_KEY]
    if not protocol.outcomes:
        return  # no bench tests ran (e.g. unit tests only): nothing to sign off
    session.config.stash[PATHS_KEY] = protocol.write(_path(session.config, "--protocol-dir"))


def pytest_terminal_summary(terminalreporter: Any, config: pytest.Config) -> None:
    if PATHS_KEY not in config.stash:
        return
    paths = config.stash[PATHS_KEY]
    protocol = config.stash[PROTOCOL_KEY]
    total = len(protocol.measurements)
    within = total - len(protocol.failed_measurements)
    terminalreporter.section("test protocol")
    terminalreporter.write_line(
        f"{protocol.verdict}: {within}/{total} measurements within limits -> {paths['html']}"
    )
