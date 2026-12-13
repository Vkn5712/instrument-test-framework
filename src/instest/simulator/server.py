"""Serves the simulated instruments over raw TCP sockets, the way real instruments do on port 5025.

instest-sim                         # generator on 5025, analyzer on 5026
instest-sim --fault level-drift     # same, with a hardware defect injected
"""

from __future__ import annotations

import argparse
import logging
import random
import socketserver
import threading
from dataclasses import dataclass, field

from instest.simulator.instruments import (
    SimulatedInstrument,
    SimulatedSignalGenerator,
    SimulatedSpectrumAnalyzer,
)
from instest.simulator.model import FAULTS, Faults

log = logging.getLogger(__name__)


class _ScpiHandler(socketserver.StreamRequestHandler):
    """One connection: read newline-terminated messages, answer queries with newline-terminated replies."""

    server: _InstrumentServer

    def handle(self) -> None:
        for raw in self.rfile:
            message = raw.decode("ascii", errors="replace").strip()
            if not message:
                continue
            response = self.server.instrument.handle(message)
            if response is not None:
                self.wfile.write(response.encode("ascii") + b"\n")


class _InstrumentServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], instrument: SimulatedInstrument) -> None:
        self.instrument = instrument
        super().__init__(address, _ScpiHandler)


@dataclass
class SimulatedBench:
    """Generator and analyzer sharing one physical model, each on its own TCP port.

    Port 0 picks a free port, so parallel test runs never collide.
    """

    host: str = "127.0.0.1"
    generator_port: int = 0
    analyzer_port: int = 0
    faults: Faults = field(default_factory=Faults)
    seed: int = 1

    def __post_init__(self) -> None:
        lock = threading.RLock()
        self.generator = SimulatedSignalGenerator(lock, self.faults)
        self.analyzer = SimulatedSpectrumAnalyzer(lock, self.generator, random.Random(self.seed))
        self._servers: list[_InstrumentServer] = []

    def start(self) -> SimulatedBench:
        for instrument, port in ((self.generator, self.generator_port), (self.analyzer, self.analyzer_port)):
            server = _InstrumentServer((self.host, port), instrument)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self._servers.append(server)
        self.generator_port = self._servers[0].server_address[1]
        self.analyzer_port = self._servers[1].server_address[1]
        log.info("Simulated bench: generator :%s, analyzer :%s", self.generator_port, self.analyzer_port)
        return self

    def stop(self) -> None:
        for server in self._servers:
            server.shutdown()
            server.server_close()
        self._servers.clear()

    @property
    def generator_resource(self) -> str:
        return f"TCPIP0::{self.host}::{self.generator_port}::SOCKET"

    @property
    def analyzer_resource(self) -> str:
        return f"TCPIP0::{self.host}::{self.analyzer_port}::SOCKET"

    def __enter__(self) -> SimulatedBench:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the simulated RF bench")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--generator-port", type=int, default=5025)
    parser.add_argument("--analyzer-port", type=int, default=5026)
    parser.add_argument("--fault", choices=sorted(FAULTS), default="none")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    bench = SimulatedBench(args.host, args.generator_port, args.analyzer_port, FAULTS[args.fault], args.seed)
    bench.start()
    print(f"Generator: {bench.generator_resource}")
    print(f"Analyzer:  {bench.analyzer_resource}")
    print(f"Fault:     {args.fault}.  Ctrl+C to stop.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        bench.stop()


if __name__ == "__main__":
    main()
