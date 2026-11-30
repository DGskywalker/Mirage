import numpy as np
import pytest

from mirage import _core as C
from mirage.calibrate import hawkes as H


def simulate_hawkes(mu, alpha, beta, T, seed):
    """Ogata thinning for a multivariate exponential Hawkes process (SYNTHETIC test data)."""
    rng = np.random.default_rng(seed)
    D = mu.size
    t, ts, ks = 0.0, [], []
    state = np.zeros((D, D))  # state[i, j]: excitation of i from j at time t
    while True:
        lam_bar = float(np.sum(mu + (alpha * beta[:, None] * state).sum(axis=1)))
        w = rng.exponential(1.0 / lam_bar)
        state *= np.exp(-beta[:, None] * w)
        t += w
        if t >= T:
            break
        lam = mu + (alpha * beta[:, None] * state).sum(axis=1)
        if rng.uniform() * lam_bar <= lam.sum():
            k = int(rng.choice(D, p=lam / lam.sum()))
            ts.append(t)
            ks.append(k)
            state[:, k] += 1.0
    return np.array(ts), np.array(ks, dtype=np.int32)


MU = np.array([0.5, 0.4])
AL = np.array([[0.3, 0.1], [0.2, 0.25]])
BE = np.array([3.0, 5.0])


def test_cpp_loglik_matches_numpy_reference():
    t, k = simulate_hawkes(MU, AL, BE, 200.0, 1)
    T = 200.0
    v = C.hawkes_loglik(t, k, 2, T, MU, AL.ravel(), BE, False)
    v = v[0] if isinstance(v, tuple) else v
    assert v == pytest.approx(H.loglik_np(t, k, 2, T, MU, AL, BE), rel=1e-10)


def test_cpp_gradient_matches_finite_differences():
    t, k = simulate_hawkes(MU, AL, BE, 100.0, 2)
    T = 100.0
    _, gm, ga, gb = C.hawkes_loglik(t, k, 2, T, MU, AL.ravel(), BE, True)
    g = np.concatenate([gm, ga, gb])
    x0 = np.concatenate([MU, AL.ravel(), BE])
    eps = 1e-6
    for i in range(x0.size):
        xp, xm = x0.copy(), x0.copy()
        xp[i] += eps
        xm[i] -= eps

        def f(x):
            r = C.hawkes_loglik(t, k, 2, T, x[:2], x[2:6], x[6:], False)
            return r[0] if isinstance(r, tuple) else r

        assert g[i] == pytest.approx((f(xp) - f(xm)) / (2 * eps), rel=1e-4, abs=1e-5)


def test_fit_recovers_parameters_and_beats_poisson():
    streams = [simulate_hawkes(MU, AL, BE, 1500.0, s) + (1500.0,) for s in range(3)]
    f = H.fit(streams, D=2, starts=2, seed=0)
    assert f.converged
    assert np.allclose(f.mu, MU, rtol=0.35)
    assert f.branching_ratio == pytest.approx(np.max(np.abs(np.linalg.eigvals(AL))), abs=0.12)
    assert f.loglik > H.poisson_loglik(streams, 2)
    gof = H.goodness_of_fit(f, streams)
    for d in gof["dims"].values():
        assert d["ks_hawkes"] < d["ks_poisson"]
    out = H.to_dict(f)
    assert out["names"] == ["buy_market", "sell_market"]
    assert np.all(np.asarray(f.stationary_rates()) > f.mu)
