import time
from dataclasses import dataclass, field

import numpy as np

V_NOM, F_NOM = 120.0, 60.0


class RealClock:
    def sleep(self, s):
        time.sleep(s)


class SimClock:
    def __init__(self, bench):
        self.bench = bench

    def sleep(self, s):
        self.bench.advance(s)


def open_resource(addr, bench=None):
    if addr.startswith("SIM::"):
        return bench.resource(addr)
    import pyvisa
    return pyvisa.ResourceManager().open_resource(addr)


@dataclass
class Result:
    test: object
    verdict: str
    clearing_s: float | None
    margin_s: float | None
    note: str = ""
    wave: dict = field(default_factory=dict, repr=False)


class Runner:
    def __init__(self, grid, pa, clock, p_rated=7600.0, settle_s=5.0, pre_s=0.5, trip_frac=0.05):
        self.grid, self.pa, self.clock = grid, pa, clock
        self.p_rated, self.settle_s, self.pre_s, self.trip_frac = p_rated, settle_s, pre_s, trip_frac

    def setup(self):
        for r in (self.grid, self.pa):
            r.write("*RST")
        self.grid.write(f"VOLT {V_NOM}")
        self.grid.write(f"FREQ {F_NOM}")
        self.grid.write("OUTP ON")

    def nominal(self):
        self.grid.write(f"VOLT {V_NOM}")
        self.grid.write(f"FREQ {F_NOM}")
        self.clock.sleep(self.settle_s)
        return float(self.pa.query("MEAS:POW?"))

    def apply(self, t):
        if t.kind == "freq":
            self.grid.write(f"FREQ {t.target}")
        else:
            v = t.target * V_NOM
            cmds = {"L1": ["VOLT1"], "L2": ["VOLT2"], "both": ["VOLT1", "VOLT2"]}[t.phase]
            for c in cmds:
                self.grid.write(f"{c} {v:.3f}")

    def fetch(self):
        return {c: np.array([float(x) for x in self.pa.query(f"FETC:ARR? {c}").split(",") if x])
                for c in ("TIME", "V1", "V2", "I1", "I2", "FREQ")}

    def run(self, t):
        p0 = self.nominal()
        if p0 < 0.9 * self.p_rated:
            return Result(t, "ABORT", None, None, f"DUT not exporting before step ({p0:.0f} W)")

        hold = t.limit_s * 1.25 + 0.5 if t.expect_trip else t.limit_s
        self.pa.write(f"ACQ:RATE {1000 if hold < 5 else 100}")
        self.pa.write("INIT")
        self.clock.sleep(self.pre_s)
        self.apply(t)
        self.clock.sleep(hold)
        self.pa.write("ABOR")
        w = self.fetch()

        stim = w["FREQ"] if t.kind == "freq" else w["V1" if t.phase != "L2" else "V2"]
        nom = F_NOM if t.kind == "freq" else V_NOM
        goal = t.target if t.kind == "freq" else t.target * V_NOM
        k_step = np.argmax(np.abs(stim - nom) > abs(goal - nom) / 2)
        i = np.maximum(w["I1"], w["I2"])
        i_pre = i[:k_step].mean()
        if (i[:k_step] < self.trip_frac * i_pre).any():
            return Result(t, "FAIL", None, None, "tripped before stimulus", w)
        dead = np.nonzero(i[k_step:] < self.trip_frac * i_pre)[0]
        tripped = dead.size > 0
        clearing = w["TIME"][k_step + dead[0]] - w["TIME"][k_step] if tripped else None

        if t.expect_trip:
            if not tripped:
                return Result(t, "FAIL", None, None, f"no trip within {hold:g} s", w)
            margin = t.limit_s - clearing
            return Result(t, "PASS" if margin >= 0 else "FAIL", clearing, margin, "", w)
        if tripped:
            return Result(t, "FAIL", clearing, None, f"tripped at {clearing:.3f} s in no-trip region", w)
        return Result(t, "PASS", None, None, "", w)

    def run_all(self, tests, log=print):
        self.setup()
        out = []
        for t in tests:
            r = self.run(t)
            cl = f"{r.clearing_s:.3f} s" if r.clearing_s is not None else "-"
            log(f"{t.id:<12} {r.verdict:<5} clearing={cl:<9} {r.note}")
            out.append(r)
        self.nominal()
        return out
