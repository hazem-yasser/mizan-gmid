"""Small helpers that turn raw simulator output into numbers. No simulation needed."""
import numpy as np
import pytest

from mizan.ngspice import read_raw
from mizan.verify import _cross, _slope


def raw_plot(name, names, a):
    """Bytes of one plot, in ngspice's binary raw format."""
    cplx = np.iscomplexobj(a)
    head = ["Title: test", f"Plotname: {name}", f"Flags: {'complex' if cplx else 'real'}",
            f"No. Variables: {a.shape[1]}", f"No. Points: {a.shape[0]}", "Variables:"]
    head += [f"\t{i}\t{n}\tvoltage" for i, n in enumerate(names)] + ["Binary:"]
    return ("\n".join(head) + "\n").encode() + (a.astype("<c16") if cplx else a.astype("<f8")).tobytes()


def test_read_raw_real_complex_and_wrapped_names(tmp_path):
    a = np.arange(6.0).reshape(3, 2)
    b = np.array([[1 + 2j, 3 - 4j]])
    f = tmp_path / "x.raw"
    f.write_bytes(raw_plot("DC", ["v-sweep", "i(@m.x1.mfoo[id])"], a) + raw_plot("AC", ["frequency", "v(out)"], b))
    p, q = read_raw(f)
    assert p["_name"] == "DC" and q["_name"] == "AC"
    np.testing.assert_array_equal(p["@m.x1.mfoo[id]"], [1, 3, 5])        # ngspice's i(...) wrapper removed
    np.testing.assert_array_equal(q["v(out)"], [3 - 4j])


def test_slew_rate_ignores_feedthrough_and_settling():
    """0.2 to 1.0 V: a jump at the start, a 2 V/us ramp, then slow settling."""
    lo, hi, rate = 0.2, 1.0, 2e6
    t = np.linspace(0, 2e-6, 4001)
    ramp = lo + 0.1 + rate * t                                    # 0.1 V feedthrough step
    knee = 0.65
    t0 = (knee - lo - 0.1) / rate
    settle = hi - (hi - knee) * np.exp(-(t - t0) * rate / (hi - knee))
    v = np.where(t < t0, ramp, settle)
    assert _slope(t, v, lo, hi) == pytest.approx(rate, rel=0.01)
    # an output that never moves gives no number, not a wrong one
    assert np.isnan(_slope(t, np.full_like(t, lo), lo, hi))


def test_crossing_of_a_one_pole_response():
    f = np.logspace(3, 9, 241)
    mag = 100 / np.sqrt(1 + (f / 1e5) ** 2)
    assert _cross(f, mag, 1.0) == pytest.approx(1e5 * np.sqrt(100**2 - 1), rel=1e-3)
    assert np.isnan(_cross(f, mag, 1e-9))
