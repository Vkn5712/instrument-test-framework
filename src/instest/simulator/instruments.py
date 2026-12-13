"""Simulated signal generator and spectrum analyzer, each with a SCPI command table and error queue."""

from __future__ import annotations

import math
import random
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from instest.simulator.model import (
    LEVEL_NOISE_DB,
    NOISE_FLOOR_DBM,
    Faults,
    add_power_dbm,
    cable_loss_db,
)
from instest.simulator.scpi import (
    Command,
    Header,
    ScpiError,
    ScpiErrorCode,
    format_number,
    parse_bool,
    parse_number,
    split_message,
)

Handler = Callable[[Command], str | None]
ERROR_QUEUE_SIZE = 10


class SimulatedInstrument:
    """Common SCPI behaviour: IEEE 488.2 commands, error queue, command dispatch."""

    identity = "SIMULATED,GENERIC,000000,0.0"

    def __init__(self, lock: threading.RLock) -> None:
        self._lock = lock
        self._errors: deque[str] = deque()
        self._commands: list[tuple[Header, Handler]] = []
        self.register("*IDN", lambda cmd: self.identity)
        self.register("*RST", self._reset_command)
        self.register("*CLS", self._clear_status)
        self.register("*OPC", self._operation_complete)
        self.register("*WAI", lambda cmd: self.wait_until_idle())
        self.register("SYSTem:ERRor[:NEXT]", self._next_error)
        self.register("SYSTem:ERRor:COUNt", lambda cmd: str(len(self._errors)))
        self.reset()

    def register(self, pattern: str, handler: Handler) -> None:
        self._commands.append((Header.compile(pattern), handler))

    def handle(self, message: str) -> str | None:
        """Run every command in a message; return the joined query responses, or None if there are none."""
        responses = []
        with self._lock:
            for command in split_message(message):
                handler = self._find(command.header)
                if handler is None:
                    self._push_error(ScpiError(ScpiErrorCode.UNDEFINED_HEADER, command.header))
                    continue
                try:
                    response = handler(command)
                except ScpiError as error:
                    self._push_error(error)
                    continue
                if command.is_query and response is not None:
                    responses.append(response)
        return ";".join(responses) if responses else None

    def reset(self) -> None:
        """Instrument-specific defaults; overridden by subclasses."""

    def _find(self, header: str) -> Handler | None:
        for pattern, handler in self._commands:
            if pattern.matches(header):
                return handler
        return None

    def _push_error(self, error: ScpiError) -> None:
        if len(self._errors) >= ERROR_QUEUE_SIZE:
            self._errors[-1] = '-350,"Queue overflow"'
        else:
            self._errors.append(error.queue_entry())

    def _reset_command(self, cmd: Command) -> None:
        self.reset()

    def _clear_status(self, cmd: Command) -> None:
        self._errors.clear()

    def _operation_complete(self, cmd: Command) -> str | None:
        self.wait_until_idle()
        return "1" if cmd.is_query else None

    def wait_until_idle(self) -> None:
        """Block until pending operations finish; overridden by the analyzer."""

    def _next_error(self, cmd: Command) -> str:
        return self._errors.popleft() if self._errors else '0,"No error"'


class SimulatedSignalGenerator(SimulatedInstrument):
    identity = "SIMULATED,SG-6000,100245,2.4.1"
    MIN_FREQUENCY, MAX_FREQUENCY = 9e3, 6e9
    MIN_LEVEL, MAX_LEVEL = -120.0, 18.0

    def __init__(self, lock: threading.RLock, faults: Faults) -> None:
        self.faults = faults
        super().__init__(lock)
        self.register("[SOURce]:FREQuency[:CW]", self._frequency)
        self.register("[SOURce]:POWer[:LEVel][:IMMediate][:AMPLitude]", self._level)
        self.register("OUTPut[:STATe]", self._output)

    def reset(self) -> None:
        self.frequency = 1e9
        self.level = -30.0
        self.output = False

    # What actually leaves the RF connector, including any injected fault.
    def emitting(self) -> bool:
        return self.output and not self.faults.output_stuck_off

    def actual_frequency(self) -> float:
        return self.faults.actual_frequency(self.frequency)

    def actual_level(self) -> float:
        return self.faults.actual_level(self.frequency, self.level)

    def _frequency(self, cmd: Command) -> str | None:
        if cmd.is_query:
            return format_number(self.frequency)
        self.frequency = parse_number(cmd.argument, "HZ", self.MIN_FREQUENCY, self.MAX_FREQUENCY)
        return None

    def _level(self, cmd: Command) -> str | None:
        if cmd.is_query:
            return format_number(self.level)
        self.level = parse_number(cmd.argument, "DBM", self.MIN_LEVEL, self.MAX_LEVEL)
        return None

    def _output(self, cmd: Command) -> str | None:
        if cmd.is_query:
            return "1" if self.output else "0"
        self.output = parse_bool(cmd.argument)
        return None


@dataclass(frozen=True)
class Trace:
    """The part of a sweep the marker needs: where the highest point is and how high it is."""

    peak_frequency: float
    peak_level: float


class SimulatedSpectrumAnalyzer(SimulatedInstrument):
    identity = "SIMULATED,SA-7000,200117,3.1.0"
    TRACE_POINTS = 1001
    SWEEP_TIME_S = 0.02

    def __init__(
        self, lock: threading.RLock, generator: SimulatedSignalGenerator, rng: random.Random
    ) -> None:
        self._generator = generator
        self._rng = rng
        super().__init__(lock)
        self.register("[SENSe]:FREQuency:CENTer", self._center)
        self.register("[SENSe]:FREQuency:SPAN", self._span)
        self.register("[SENSe]:AVERage:COUNt", self._average_count)
        self.register("INITiate[:IMMediate]", self._start_sweep)
        self.register("CALCulate:MARKer:MAXimum[:PEAK]", self._peak_search)
        self.register("CALCulate:MARKer:X", self._marker_x)
        self.register("CALCulate:MARKer:Y", self._marker_y)

    def reset(self) -> None:
        self.center = 1e9
        self.span = 1e6
        self.average_count = 1
        self._trace = Trace(self.center, NOISE_FLOOR_DBM)
        self._pending: Trace | None = None
        self._sweep_done_at = 0.0
        self.marker_frequency = self.center
        self.marker_level = NOISE_FLOOR_DBM

    def _center(self, cmd: Command) -> str | None:
        if cmd.is_query:
            return format_number(self.center)
        self.center = parse_number(cmd.argument, "HZ", 0.0, 7e9)
        return None

    def _span(self, cmd: Command) -> str | None:
        if cmd.is_query:
            return format_number(self.span)
        self.span = parse_number(cmd.argument, "HZ", 10.0, 7e9)
        return None

    def _average_count(self, cmd: Command) -> str | None:
        if cmd.is_query:
            return str(self.average_count)
        value = parse_number(cmd.argument, "", 1, 1024)
        if value != int(value):
            raise ScpiError(ScpiErrorCode.DATA_TYPE_ERROR, "integer expected")
        self.average_count = int(value)
        return None

    def _start_sweep(self, cmd: Command) -> None:
        """A sweep takes time. Its result only becomes the trace once it is finished."""
        self._pending = self._measure()
        self._sweep_done_at = time.perf_counter() + self.SWEEP_TIME_S * self.average_count

    def wait_until_idle(self) -> None:
        remaining = self._sweep_done_at - time.perf_counter()
        if remaining > 0:
            time.sleep(remaining)
        # *OPC? / *WAI only return once the sweep has finished, so the result is now the trace.
        # Not re-checking the clock here: on coarse clocks (Windows, Python < 3.13) it can lag the sleep.
        if self._pending is not None:
            self._trace, self._pending = self._pending, None

    def _complete_sweep_if_done(self) -> None:
        if self._pending is not None and time.perf_counter() >= self._sweep_done_at:
            self._trace, self._pending = self._pending, None

    def _peak_search(self, cmd: Command) -> None:
        # Without *OPC? / *WAI after INIT this still sees the previous sweep: a classic automation bug.
        self._complete_sweep_if_done()
        self.marker_frequency = self._trace.peak_frequency
        self.marker_level = self._trace.peak_level

    def _marker_x(self, cmd: Command) -> str:
        return format_number(self.marker_frequency)

    def _marker_y(self, cmd: Command) -> str:
        return f"{self.marker_level:+.3f}"

    def _measure(self) -> Trace:
        start = self.center - self.span / 2
        step = self.span / (self.TRACE_POINTS - 1)
        noise = LEVEL_NOISE_DB / math.sqrt(self.average_count)
        gen = self._generator
        frequency = gen.actual_frequency()
        if gen.emitting() and start <= frequency <= start + self.span:
            peak_bin = round((frequency - start) / step)
            at_input = gen.actual_level() - cable_loss_db(frequency)
            level = add_power_dbm(at_input, NOISE_FLOOR_DBM) + self._rng.gauss(0, noise)
            return Trace(start + peak_bin * step, level)
        # No signal in span: the highest point is just noise somewhere on the trace.
        noise_bin = self._rng.randrange(self.TRACE_POINTS)
        return Trace(start + noise_bin * step, NOISE_FLOOR_DBM + abs(self._rng.gauss(0, 1.0)))
