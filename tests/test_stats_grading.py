import numpy as np
import pytest

from mirage.fidelity import stats as FS
from mirage.fidelity import suite as S


def test_acf_white_noise_and_ar1():
    rng = np.random.default_rng(0)
    x = rng.normal(size=20000)
    assert np.all(np.abs(FS.acf(x, 10)) < 0.03)
    y = np.zeros(20000)
    for i in range(1, y.size):
        y[i] = 0.6 * y[i - 1] + rng.normal()
    assert FS.acf(y, 1)[0] == pytest.approx(0.6, abs=0.03)
    assert np.isnan(FS.acf(np.ones(3), 5)).all()


def test_pooled_acf_and_sign_exponent():
    rng = np.random.default_rng(1)
    s = [np.sign(rng.normal(size=5000)) for _ in range(3)]
    a = FS.pooled_acf(s, 10)
    assert a.shape == (10,) and np.nanmax(np.abs(a)) < 0.05
    g, acf = FS.sign_acf_exponent([np.ones(10)])
    assert np.isnan(g)


def test_tail_statistics():
    rng = np.random.default_rng(2)
    t3 = rng.standard_t(3, size=200000)
    assert FS.hill_alpha(t3) == pytest.approx(3.0, abs=0.6)
    assert FS.excess_kurtosis(rng.normal(size=100000)) == pytest.approx(0.0, abs=0.1)
    assert np.isnan(FS.excess_kurtosis(np.zeros(3)))


def test_takers_from_prints_groups_and_excludes_own():
    pr = {"ts": np.array([1, 1, 2, 3, 3]), "aggressor": np.array([0, 0, 1, 0, 0]), "qty": np.array([5, 7, 1, 2, 3]),
          "taker_cls": np.array([0, 0, 0, 2, 2])}
    ts, sign, q = FS.takers_from_prints(pr)
    assert ts.tolist() == [1, 2] and sign.tolist() == [1, -1] and q.tolist() == [12, 1]


def test_grading_boundaries_match_design_note():
    assert S.grade_fat_tails(2.0, 2.0, 3.0, 3.5) == "pass"
    assert S.grade_fat_tails(6.0, 2.0, 3.0, 3.0) == "warn"
    assert S.grade_fat_tails(10.0, 2.0, 3.0, 3.0) == "fail"
    assert S.grade_fat_tails(2.0, 2.0, 3.0, 4.5) == "warn"
    assert S.grade_vol_clustering(0.15, 0.10) == "pass"
    assert S.grade_vol_clustering(-0.01, 0.05) == "warn"
    assert S.grade_vol_clustering(0.5, 0.1) == "fail"
    assert S.grade_no_linear_acf(0.04, 0.01) == "pass"
    assert S.grade_no_linear_acf(0.08, 0.01) == "warn"
    assert S.grade_no_linear_acf(0.2, 0.01) == "fail"
    assert S.grade_sign_memory(0.5, 0.3) == "pass"
    assert S.grade_sign_memory(0.9, 0.5) == "warn"
    assert S.grade_sign_memory(1.2, 0.5) == "fail"
    assert [S.grade_sqrt_impact(x) for x in (0.5, 0.8, 0.9, float("nan"))] == ["pass", "warn", "fail", "fail"]
    assert [S.grade_spread(x) for x in (0.4, 1.0, 2.0)] == ["pass", "warn", "fail"]
    assert [S.grade_depth(x) for x in (0.2, 0.4, 0.6)] == ["pass", "warn", "fail"]
    assert [S.grade_seasonality(a, b) for a, b in ((0.9, 0.85), (0.9, 0.6), (0.9, 0.1))] == ["pass", "warn", "fail"]


def test_certified_only_fails_on_critical():
    card = {"spread": {"critical": True, "status": "warn"}, "depth": {"critical": False, "status": "fail"}}
    assert S.certified(card)
    card["spread"]["status"] = "fail"
    assert not S.certified(card)


def test_smm_moments_on_synthetic_record():
    rng = np.random.default_rng(3)
    n = 3600
    mid = 700000 + np.cumsum(rng.normal(0, 3, n))
    rec = FS.MarketRecord(0, n * FS.NS, mid, np.ones(n), np.full(n, 1000.0), np.arange(0, n * FS.NS, FS.NS // 2),
                          np.where(rng.random(2 * n) < 0.5, 1, -1), rng.integers(1, 100, 2 * n))
    m = FS.smm_moments([rec])
    assert m["spread_mean"] == 1.0
    assert m["taker_rate"] == pytest.approx(2.0)
    assert m["vol_1s_bps"] > 0
