import numpy as np

DT = 1e-3
F_NOM = 60.0
V_NOM = 120.0

PROFILES = {
    "nominal": dict(rms_cycles=1, freq_cycles=6),
    # RC2: RMS window moved to 12 cycles (IEC 61000-4-30 style 200 ms) but trip-delay
    # compensation still assumes the old 1-cycle window
    "fw-rc2": dict(rms_cycles=12, freq_cycles=6, comp_rms_cycles=1),
}

ENTER_SERVICE_V = (0.917, 1.05)
ENTER_SERVICE_F = (59.5, 60.1)


class MovingAvg:
    def __init__(self, n, init):
        self.buf = np.full(n, init)
        self.i = 0
        self.sum = init * n
        self.n = n

    def push(self, x):
        self.sum += x - self.buf[self.i]
        self.buf[self.i] = x
        self.i = (self.i + 1) % self.n
        return self.sum / self.n


class Inverter:
    """Split-phase 120/240 V grid-following inverter with IEEE 1547 trip elements."""

    def __init__(self, settings, profile="nominal", p_rated=7600.0, enter_service_s=3.0,
                 guard_s=0.010, relay_s=0.010, noise=0.001, seed=0):
        cfg = PROFILES[profile]
        self.settings = settings
        self.p_rated = p_rated
        self.enter_service_s = enter_service_s
        self.relay_s = relay_s
        self.noise = noise
        self.rng = np.random.default_rng(seed)
        n_v = round(cfg["rms_cycles"] / F_NOM / DT)
        n_f = round(cfg["freq_cycles"] / F_NOM / DT)
        self.vmeas = [MovingAvg(n_v, V_NOM), MovingAvg(n_v, V_NOM)]
        self.fmeas = MovingAvg(n_f, F_NOM)
        comp_v = cfg.get("comp_rms_cycles", cfg["rms_cycles"]) / F_NOM
        comp = {"volt": comp_v, "freq": n_f * DT}
        self.delay = {s.name: s.clear_s - comp[s.kind] - relay_s - guard_s for s in settings}
        self.timers = {s.name: 0.0 for s in settings}
        self.energized = True
        self.relay_countdown = None
        self.in_band = 0.0
        self.trips = []

    def step(self, t, v1, v2, f):
        n = self.rng.normal(0, self.noise, 3)
        vm = [self.vmeas[0].push(v1 * (1 + n[0])) / V_NOM, self.vmeas[1].push(v2 * (1 + n[1])) / V_NOM]
        fm = self.fmeas.push(f + n[2] * 0.01)

        if self.energized:
            if self.relay_countdown is not None:
                self.relay_countdown -= DT
                if self.relay_countdown <= 0:
                    self.energized = False
                    self.relay_countdown = None
            else:
                for s in self.settings:
                    x = fm if s.kind == "freq" else (max(vm) if s.op == ">" else min(vm))
                    hit = x > s.pickup if s.op == ">" else x < s.pickup
                    self.timers[s.name] = self.timers[s.name] + DT if hit else 0.0
                    if self.timers[s.name] >= self.delay[s.name]:
                        self.relay_countdown = self.relay_s
                        self.trips.append((t, s.name))
                        break
        else:
            ok = all(ENTER_SERVICE_V[0] <= v <= ENTER_SERVICE_V[1] for v in vm) and \
                ENTER_SERVICE_F[0] <= fm <= ENTER_SERVICE_F[1]
            self.in_band = self.in_band + DT if ok else 0.0
            if self.in_band >= self.enter_service_s:
                self.energized = True
                self.in_band = 0.0
                self.timers = dict.fromkeys(self.timers, 0.0)

        if not self.energized:
            return 0.0, 0.0
        i = self.p_rated / 2
        return i / max(v1, 1.0), i / max(v2, 1.0)


class GridSim:
    idn = "SIM,GRID-SIM-3P,0,1.0"

    def __init__(self):
        self.reset()

    def reset(self):
        self.v = [V_NOM, V_NOM]
        self.f = F_NOM
        self.on = False

    def handle(self, cmd):
        head, _, arg = cmd.strip().upper().partition(" ")
        if head == "*IDN?":
            return self.idn
        if head == "*RST":
            self.reset()
        elif head == "OUTP":
            self.on = arg in ("ON", "1")
        elif head == "OUTP?":
            return str(int(self.on))
        elif head == "VOLT":
            self.v = [float(arg)] * 2
        elif head in ("VOLT1", "VOLT2"):
            self.v[int(head[-1]) - 1] = float(arg)
        elif head in ("VOLT1?", "VOLT2?"):
            return f"{self.v[int(head[-2]) - 1]:.3f}"
        elif head == "FREQ":
            self.f = float(arg)
        elif head == "FREQ?":
            return f"{self.f:.3f}"
        else:
            raise ValueError(f"GridSim: unknown command {cmd!r}")


class PowerAnalyzer:
    idn = "SIM,POWER-ANALYZER,0,1.0"
    CHANNELS = ("TIME", "V1", "V2", "I1", "I2", "FREQ")

    def __init__(self):
        self.rate = 1000
        self.armed = False
        self.data = {c: [] for c in self.CHANNELS}
        self.last = dict.fromkeys(self.CHANNELS, 0.0)
        self._acc = 0.0

    def sample(self, t, v1, v2, i1, i2, f):
        self.last = dict(TIME=t, V1=v1, V2=v2, I1=i1, I2=i2, FREQ=f)
        if not self.armed:
            return
        self._acc += DT
        if self._acc + 1e-9 >= 1 / self.rate:
            self._acc = 0.0
            for c in self.CHANNELS:
                self.data[c].append(self.last[c])

    def handle(self, cmd):
        head, _, arg = cmd.strip().upper().partition(" ")
        if head == "*IDN?":
            return self.idn
        if head == "*RST":
            self.__init__()
        elif head == "ACQ:RATE":
            self.rate = int(float(arg))
        elif head == "ACQ:RATE?":
            return str(self.rate)
        elif head == "INIT":
            self.data = {c: [] for c in self.CHANNELS}
            self.armed, self._acc = True, 0.0
        elif head == "ABOR":
            self.armed = False
        elif head == "FETC:ARR?":
            return ",".join(f"{x:.5g}" for x in self.data[arg])
        elif head == "MEAS:POW?":
            l = self.last
            return f"{l['V1'] * l['I1'] + l['V2'] * l['I2']:.2f}"
        elif head.startswith("MEAS:") and head.endswith("?"):
            return f"{self.last[head[5:-1]]:.5g}"
        else:
            raise ValueError(f"PowerAnalyzer: unknown command {cmd!r}")


class SimResource:
    """Mimics the slice of pyvisa's Resource API the harness uses."""

    def __init__(self, inst):
        self.inst = inst
        self.timeout = 5000

    def write(self, cmd):
        self.inst.handle(cmd)

    def query(self, cmd):
        return self.inst.handle(cmd)

    def close(self):
        pass


class Bench:
    def __init__(self, settings, profile="nominal", **dut_kw):
        self.t = 0.0
        self.grid = GridSim()
        self.pa = PowerAnalyzer()
        self.dut = Inverter(settings, profile, **dut_kw)
        self.rng = np.random.default_rng(1)

    def resource(self, addr):
        return SimResource({"SIM::GRID": self.grid, "SIM::PA": self.pa}[addr])

    def advance(self, seconds):
        for _ in range(round(seconds / DT)):
            self.t += DT
            g = self.grid
            v1, v2 = (g.v if g.on else (0.0, 0.0))
            i1, i2 = self.dut.step(self.t, v1, v2, g.f)
            self.pa.sample(self.t, v1, v2, i1, i2, g.f)
