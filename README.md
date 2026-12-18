# IEEE 1547 trip-test harness (split-phase residential inverter)

Automated must-trip / must-not-trip testing of a 120/240 V split-phase grid-tied inverter against the **IEEE 1547-2018 Category II default trip settings** (the requirements certified under UL 1741 SB). Each test traces to a clause, runs over SCPI, measures clearing time from captured waveforms, and produces a certification-style report.

The bench runs in simulation, with a grid simulator, a power analyzer and the DUT behind a SCPI interface, so the same test code can drive real instruments through PyVISA by changing two addresses.

```
python run.py --compare nominal fw-rc2   # baseline 14/14, candidate 8/14 -> regression report
python run.py --dut nominal              # single run
python run.py --grid TCPIP0::10.0.0.5::INSTR --pa TCPIP0::10.0.0.6::INSTR   # real bench
pytest -q
```

Outputs per run (`out/<profile>/`): `test_plan.csv` (traceability matrix), `results.csv`, `summary.md`, `report.pdf`. `--compare` also writes `out/compare/regression_report.pdf`: baseline vs candidate clearing times side by side, the shift per test, and waveform overlays.

## What's tested

| Element | Pickup | Clearing time | Tests |
|---|---|---|---|
| OV2 / OV1 | 1.20 / 1.10 pu | 0.16 / 2 s | must-trip; OV2 on L1 **and** L2 |
| UV1 / UV2 | 0.70 / 0.45 pu | 10 / 0.16 s | must-trip; UV2 on L1 **and** L2 |
| OF2 / OF1 | 62.0 / 61.2 Hz | 0.16 / 300 s | must-trip |
| UF1 / UF2 | 58.5 / 56.5 Hz | 300 / 0.16 s | must-trip |
| Continuous band | 0.88–1.10 pu, 58.8–61.2 Hz | — | must-not-trip, 30 s hold at each edge |

Fast elements are tested on each leg separately. On a split-phase system, a DUT that only watches L1-N can pass a balanced test and still miss a fault on a single leg.

Clearing time = time from when the stimulus crosses the midpoint of the step to when output current drops below 5% of its pre-step value. The analyzer captures at 1 kHz for elements with clearing times under 5 s and at 100 Hz for the 300 s frequency elements. Before each step, the runner checks that the DUT is exporting rated power and records ABORT rather than a false PASS if it isn't.

## The regression (`fw-rc2`)

The simulated RC2 firmware moves the RMS voltage measurement from a 1-cycle window to a 12-cycle (200 ms, IEC 61000-4-30 style) window, but the trip-delay compensation still assumes 1 cycle.

What the harness shows:
- **All 6 voltage must-trip tests fail, all 4 frequency must-trip tests pass.** That isolates the problem to the voltage measurement path.
- **The overshoot is roughly constant (139–165 ms) whether the clearing limit is 0.16 s or 10 s.** A wrong setpoint or timer would scale with clearing time; a constant offset means extra latency.
- Must-not-trip tests still pass, so the build looks healthy unless you measure timing.

The report's Findings section makes this classification automatically. Next step on real hardware: capture the DUT's internal RMS value next to the analyzer and measure the lag directly to confirm.

## Layout

```
harness/sim.py      grid sim, power analyzer, DUT model, SCPI parsing, virtual clock
harness/plan.py     Cat II settings and test generation (clause, requirement, pass criterion)
harness/runner.py   instrument-agnostic sequencer: setup, precondition, step, capture, verdict
harness/report.py   CSVs, markdown summary, PDF report, latency-vs-setpoint diagnosis
```

`Runner` corresponds to a TestStand sequence and `Result` to a step result. Swapping `SimClock` for `RealClock` and the `SIM::` addresses for VISA resources is the only change needed for hardware.

## Limits / next steps

- Clause references point to IEEE 1547-2018 §6.4 and §6.5. Check table numbers and 1547.1-2020 test procedure clauses against a licensed copy before using this for anything real.
- Implemented: step tests for clearing time. Not yet: ramp tests for pickup accuracy, ride-through profiles, unintentional islanding (resonant RLC load at Q = 1, cease to energize within 2 s), and measurement-uncertainty allowances.
- The simulated enter-service delay is 3 s for speed. The IEEE 1547 default is 300 s, so set `settle_s` accordingly on hardware.
- The DUT is an average/RMS model, not a switching model. It's a stand-in for exercising the harness, not a claim about inverter dynamics.
