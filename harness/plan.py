from dataclasses import dataclass, asdict

STD = "IEEE 1547-2018"
PROC = "IEEE 1547.1-2020 / UL 1741 SB"


@dataclass(frozen=True)
class Setting:
    name: str
    kind: str      # "volt" (pu) | "freq" (Hz)
    op: str        # ">" | "<"
    pickup: float
    clear_s: float
    clause: str


# Category II default trip settings
CAT_II = [
    Setting("OV2", "volt", ">", 1.20, 0.16, "6.4.1"),
    Setting("OV1", "volt", ">", 1.10, 2.0, "6.4.1"),
    Setting("UV1", "volt", "<", 0.70, 10.0, "6.4.1"),
    Setting("UV2", "volt", "<", 0.45, 0.16, "6.4.1"),
    Setting("OF2", "freq", ">", 62.0, 0.16, "6.5.1"),
    Setting("OF1", "freq", ">", 61.2, 300.0, "6.5.1"),
    Setting("UF1", "freq", "<", 58.5, 300.0, "6.5.1"),
    Setting("UF2", "freq", "<", 56.5, 0.16, "6.5.1"),
]

CONTINUOUS_V = (0.88, 1.10)
CONTINUOUS_F = (58.8, 61.2)


@dataclass(frozen=True)
class Test:
    id: str
    clause: str
    requirement: str
    kind: str
    phase: str      # "L1" | "L2" | "both"
    target: float   # pu or Hz
    expect_trip: bool
    limit_s: float  # max clearing time if expect_trip, else hold time
    pass_criterion: str


def build_plan(settings=CAT_II, dv=0.02, df=0.1, nmt_hold=30.0):
    tests = []
    for s in settings:
        d = (dv if s.kind == "volt" else df) * (1 if s.op == ">" else -1)
        unit = "pu" if s.kind == "volt" else "Hz"
        phases = ["L1", "L2"] if s.kind == "volt" and s.clear_s < 1 else ["L1"] if s.kind == "volt" else ["both"]
        for ph in phases:
            tests.append(Test(
                id=f"{s.name}-MT-{ph}",
                clause=f"{STD} §{s.clause}",
                requirement=f"{s.name}: cease to energize & trip within {s.clear_s:g} s when {unit} {s.op} {s.pickup:g}",
                kind=s.kind, phase=ph, target=round(s.pickup + d, 3), expect_trip=True, limit_s=s.clear_s,
                pass_criterion=f"clearing time <= {s.clear_s:g} s",
            ))
    for kind, (lo, hi), unit in (("volt", CONTINUOUS_V, "pu"), ("freq", CONTINUOUS_F, "Hz")):
        d = dv / 2 if kind == "volt" else df
        for tag, x in (("HI", hi - d), ("LO", lo + d)):
            tests.append(Test(
                id=f"{'V' if kind == 'volt' else 'F'}{tag}-NMT",
                clause=f"{STD} §{'6.4.2' if kind == 'volt' else '6.5.2'}",
                requirement=f"Continuous operation region {lo:g}-{hi:g} {unit}: shall not trip",
                kind=kind, phase="L1" if kind == "volt" else "both", target=round(x, 3), expect_trip=False,
                limit_s=nmt_hold, pass_criterion=f"no trip during {nmt_hold:g} s hold",
            ))
    return tests


def plan_rows(tests):
    return [asdict(t) | {"procedure": PROC} for t in tests]
