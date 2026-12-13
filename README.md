# Instrument Test Framework

Python test automation for SCPI test & measurement instruments. It verifies a signal generator's RF output with a spectrum analyzer, writes a signed-off-style test protocol, and gates CI on the result.

No hardware is needed. A built-in simulator acts as both instruments over raw TCP sockets (port 5025, like real LAN instruments). Point the bench file at real VISA addresses and the same tests run against hardware.

**Stack:** Python 3.11+ · pytest (custom plugin) · PyVISA / PyVISA-py · pyvisa-sim · Robot Framework · GitHub Actions · ruff · mypy (strict)

![CI](../../actions/workflows/ci.yml/badge.svg)

```mermaid
flowchart LR
    plan[testplans/*.yaml<br/>test points + limits] --> tests
    tests[pytest suite<br/>+ Robot Framework] --> drivers[Drivers<br/>SignalGenerator, SpectrumAnalyzer]
    drivers -- SCPI over PyVISA --> sg[Signal generator]
    sg -- coax cable --> sa[Spectrum analyzer]
    sa -- SCPI --> drivers
    tests --> protocol[Test protocol<br/>HTML / JSON / CSV]
    protocol --> gate{Quality gate}
```

## What's in it

| Part | What it does |
|---|---|
| **Drivers** (`src/instest/drivers`) | PyVISA drivers. After every setting they read the instrument's error queue (`SYST:ERR?`), so a rejected command fails loudly instead of the test measuring with the old value. Every SCPI exchange is kept in a transcript. |
| **Test plan** (`testplans/rf_verification.yaml`) | Test points and limits live in YAML, not code. pytest generates one test case per point: 20 level-accuracy points, 5 frequency points and 6 linearity steps, plus output-off isolation and repeatability. |
| **pytest plugin** (`src/instest/pytest_plugin.py`) | Fixtures that connect the bench once and reset the instruments before every test. A `verify()` check records each result in the protocol. Options `--bench`, `--testplan`, `--sim-fault` and `--protocol-dir`. When a test fails, its SCPI transcript is attached to the report. |
| **Test protocol** (`reports/protocol.html/.json/.csv`) | Every measurement with its conditions, limits and PASS/FAIL, plus instrument identities (`*IDN?`), bench name, timestamps and commit. Failed tests include their SCPI transcript. |
| **Quality gate** (`instest-gate`) | Signs off a run only if every measurement is within limits *and* every test point the plan requires is present. Deselected, skipped or uncollected tests let pytest exit 0; the gate still fails. |
| **Fault detection** (`tools/check_fault_detection.py`) | Tests for the tests. It injects simulated hardware faults (level drift above 3 GHz, a 5 ppm reference offset, a stuck output relay). It then checks that each fault is caught by the right parameter, with no false alarms on the others. |
| **Robot Framework** (`robot/`) | A data-driven smoke suite that reuses the same drivers through a keyword library, for people who prefer readable test tables. |
| **Simulator** (`src/instest/simulator`) | A SCPI parser (short/long forms, optional nodes, `;`-chained commands, unit suffixes, standard error codes), two instruments, and a bench model with frequency-dependent cable loss, a noise floor and averaging. |

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

pytest                                                 # 130 tests: unit + bench (simulator starts itself)
instest-gate reports/protocol.json testplans/rf_verification.yaml
python tools/check_fault_detection.py                  # prove the suite catches injected faults
robot --outputdir reports/robot robot/                 # Robot Framework smoke suite
```

Open `reports/protocol.html` for the test protocol.

Try a broken instrument:

```bash
pytest tests/system --sim-fault level-drift
```
```
_________________ test_level_accuracy[3.5 GHz -40 dBm] _________________
Level accuracy [frequency=3.5 GHz, level=-40 dBm]: measured 0.865 dB, limit -0.5 .. 0.5 dB
--------------------------- SCPI transcript ----------------------------
generator >> FREQ 3500000000
generator >> POW -40.00
...
============================ test protocol =============================
FAIL: 25/33 measurements within limits -> reports/protocol.html
8 failed, 32 passed
```

Run the simulator on its own and talk to it like a real instrument:

```bash
instest-sim                       # generator on :5025, analyzer on :5026
```
```python
import pyvisa

sg = pyvisa.ResourceManager("@py").open_resource(
    "TCPIP0::127.0.0.1::5025::SOCKET", read_termination="\n", write_termination="\n"
)
sg.write("FREQ 2.4 GHz;POW -10;OUTP ON")
sg.query("*IDN?")  # 'SIMULATED,SG-6000,100245,2.4.1'
```

### Real instruments

Copy `bench/simulated.yaml`, delete the `simulator:` block, fill in the VISA addresses and your cable calibration, then run `pytest --bench bench/lab.yaml`. Set `visa_backend: ""` to use an installed VISA library (NI-VISA, R&S VISA, Keysight).

## Test results at a glance

| Suite | Count | What it covers |
|---|---|---|
| Unit: SCPI parser | 37 | header matching, numbers and units, errors |
| Unit: simulator | 14 | error queue, cable loss, sweep timing, faults |
| Unit: drivers (pyvisa-sim) | 11 | command formatting, error checking, sweep synchronisation |
| Unit: framework | 28 | path-loss interpolation, limits, test plan, protocol, gate |
| Bench: RF verification | 33 | the TP-RF-001 test plan |
| Bench: instrument behaviour | 7 | reset, range errors, SCPI forms, error queue, stale-sweep trap |

CI runs on Ubuntu and Windows with Python 3.11 and 3.13. It enforces a 90% coverage floor (currently 95%), the quality gate and fault detection, and uploads the protocol and the Robot log as artifacts.

## Design decisions

- **Check the error queue after every setting.** SCPI instruments don't reply to a rejected command; they just queue an error. Without the check, `FREQ 7 GHz` on a 6 GHz generator "succeeds" and every later measurement is at the wrong frequency. The check costs one round trip, and `check_errors=False` turns it off when speed matters.
- **Synchronise with `*OPC?` after starting a sweep.** Reading the marker before the sweep finishes returns the *previous* sweep. The simulator reproduces this, and `test_marker_read_without_synchronisation_returns_a_stale_sweep` shows it.
- **Correct for the cable.** The analyzer sees generator level minus cable loss, and the loss rises with frequency. Results are corrected with a calibration table, interpolated between points. The table refuses to extrapolate outside its calibrated range. Linearity uses level *differences*, so the cable cancels out.
- **Frequency limit = analyzer resolution + generator tolerance.** A 100 kHz span over 1001 points can't resolve better than 100 Hz, so that is added to the 1 ppm spec. The 5 ppm fault is therefore invisible at 10 MHz (50 Hz) but caught from 100 MHz up. That is what the fault check expects.
- **Limits in YAML, procedure in Python.** A test engineer can add a test point or tighten a limit without touching code, and the change is reviewed as a diff.
- **Reset before every test.** Each test starts from `*RST` defaults, so results don't depend on test order.
- **The gate counts results, not just failures.** It is built to catch a run that is green only because something didn't run.

## Layout

```
src/instest/
  drivers/          ScpiInstrument base, SignalGenerator, SpectrumAnalyzer
  simulator/        SCPI parser, simulated instruments, TCP server, bench physics + faults
  bench.py          bench config, cable calibration, measure_cw()
  testplan.py       test plan loader
  protocol.py       test protocol (JSON / CSV / HTML)
  gate.py           quality gate CLI
  pytest_plugin.py  fixtures, options, verify(), transcripts on failure
bench/              bench configurations
testplans/          test plans with limits
tests/unit/         parser, simulator, drivers (pyvisa-sim), framework
tests/system/       bench tests
robot/              Robot Framework keyword library + smoke suite
tools/              fault-detection check
```
