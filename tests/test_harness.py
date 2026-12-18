import pytest

from harness.plan import CAT_II, build_plan
from harness.runner import Runner, SimClock, open_resource
from harness.sim import Bench


def runner(profile):
    b = Bench(CAT_II, profile)
    r = Runner(open_resource("SIM::GRID", b), open_resource("SIM::PA", b), SimClock(b))
    r.setup()
    return r


def pick(*ids):
    return [t for t in build_plan() if t.id in ids]


def test_every_test_traces_to_a_clause():
    for t in build_plan():
        assert t.clause.startswith("IEEE 1547-2018 §")


def test_must_trip_targets_are_beyond_pickup():
    by_name = {s.name: s for s in CAT_II}
    for t in build_plan():
        if t.expect_trip:
            s = by_name[t.id.split("-")[0]]
            assert (t.target > s.pickup) if s.op == ">" else (t.target < s.pickup)


@pytest.mark.parametrize("tid", ["OV2-MT-L1", "OV2-MT-L2", "UV2-MT-L1", "OF2-MT-both", "VHI-NMT"])
def test_nominal_fw_passes(tid):
    r = runner("nominal")
    assert r.run(pick(tid)[0]).verdict == "PASS"


def test_rc2_regression_caught_on_voltage_only():
    r = runner("fw-rc2")
    ov2, of2 = (r.run(t) for t in pick("OV2-MT-L1", "OF2-MT-both"))
    assert ov2.verdict == "FAIL" and ov2.clearing_s > 0.16
    assert of2.verdict == "PASS"


def test_abort_when_dut_not_exporting():
    r = runner("nominal")
    r.grid.write("OUTP OFF")
    r.settle_s = 1.0
    assert r.run(pick("OV2-MT-L1")[0]).verdict == "ABORT"
