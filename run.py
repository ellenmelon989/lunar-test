import argparse
from pathlib import Path

from harness import report
from harness.plan import CAT_II, build_plan
from harness.runner import RealClock, Runner, SimClock, open_resource
from harness.sim import PROFILES, Bench

p = argparse.ArgumentParser(description="IEEE 1547 Cat II trip test suite")
p.add_argument("--dut", default="nominal", choices=PROFILES, help="simulated DUT firmware profile")
p.add_argument("--compare", nargs=2, metavar=("BASE", "CAND"), choices=PROFILES,
               help="run two sim profiles and write a regression report")
p.add_argument("--grid", default="SIM::GRID", help="grid simulator VISA address")
p.add_argument("--pa", default="SIM::PA", help="power analyzer VISA address")
p.add_argument("--only", nargs="*", help="test ids to run")
p.add_argument("--out", default="out")
a = p.parse_args()

tests = [t for t in build_plan() if not a.only or t.id in a.only]


def run(profile, grid_addr, pa_addr):
    sim = grid_addr.startswith("SIM::")
    bench = Bench(CAT_II, profile) if sim else None
    grid, pa = open_resource(grid_addr, bench), open_resource(pa_addr, bench)
    out = Path(a.out) / (profile if sim else "hw")
    out.mkdir(parents=True, exist_ok=True)
    meta = {"dut": f"sim inverter, fw profile '{profile}'" if sim else "hardware DUT",
            "profile": profile if sim else "hw",
            "bench": f"{grid.query('*IDN?').strip()} / {pa.query('*IDN?').strip()}"}
    print(f"== {meta['dut']}")
    report.write_plan(tests, out / "test_plan.csv")
    results = Runner(grid, pa, SimClock(bench) if sim else RealClock()).run_all(tests)
    report.write_results(results, out / "results.csv")
    report.write_summary(results, meta, out / "summary.md")
    report.write_pdf(results, meta, out / "report.pdf")
    print(f"{sum(r.verdict == 'PASS' for r in results)}/{len(results)} PASS -> {out}/\n")
    return results, meta


if a.compare:
    base, cand = (run(prof, "SIM::GRID", "SIM::PA") for prof in a.compare)
    out = Path(a.out) / "compare"
    out.mkdir(parents=True, exist_ok=True)
    report.write_compare_pdf(base, cand, out / "regression_report.pdf")
    print(f"regression report -> {out}/regression_report.pdf")
else:
    run(a.dut, a.grid, a.pa)
