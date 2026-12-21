"""Analytic reference curves for QKD, so a simulated or measured result can be checked against published formulas.
Everything here is an IDEAL-MODEL bound (single photons, asymptotic key, no side channels): it says what the physics allows, not what a device achieves.
 - Shor-Preskill / one-way BB84 secret fraction:  r(Q) = 1 - h(Q) - f h(Q)   (f = reconciliation efficiency, f=1 is the Shannon limit, 2h(Q) total)
 - Per-pulse rate over loss:  R = (1/2) (eta + Y0) [1 - (1 + f) h(Q)]   (1/2 = basis sifting)
 - PLOB bound (Pirandola et al. 2017): repeaterless secret-key capacity of a pure-loss channel,  -log2(1 - eta)  bits per channel use."""
from __future__ import annotations
import math
import qkd_core as K

def secret_fraction(q: float, f: float = 1.16) -> float:
    return max(0.0, 1.0 - (1.0 + f) * K.h2(min(max(q, 0.0), 0.5)))

def max_tolerable_qber(f: float = 1.0) -> float:
    lo, hi = 0.0, 0.5
    for _ in range(60):
        mid = (lo + hi) / 2
        if secret_fraction(mid, f) > 0: lo = mid
        else: hi = mid
    return lo

def plob(eta: float) -> float:
    return -math.log2(1.0 - eta) if 0 < eta < 1 else (math.inf if eta >= 1 else 0.0)

def channel_transmittance(km: float, alpha_db_per_km: float = 0.2, detector_eff: float = 1.0) -> float:
    return detector_eff * 10 ** (-(alpha_db_per_km * km) / 10)

def rate_at(km: float, *, alpha=0.2, detector_eff=0.2, dark=1e-6, misalignment=0.01, f=1.16) -> dict:
    """Ideal single-photon BB84 with dark counts: Q = (e_d*eta + Y0/2)/(eta + Y0); R = (1/2)(eta+Y0)(1-(1+f)h(Q)). A weak-coherent source without decoy states does worse."""
    eta_ch = channel_transmittance(km, alpha); eta = eta_ch * detector_eff; y0 = 2 * dark
    q = (misalignment * eta + 0.5 * y0) / (eta + y0) if eta + y0 > 0 else 0.5
    r = 0.5 * (eta + y0) * secret_fraction(q, f)
    bound = plob(eta_ch) if eta_ch < 1 else None      # unbounded at zero distance; None keeps the JSON valid
    return dict(km=km, channel_transmittance=eta_ch, qber=q, bb84_rate_per_pulse=r, plob_bound_per_pulse=bound)

def rate_vs_distance(max_km: float = 200, step: float = 10, **kw) -> dict:
    if not (0 < step <= max_km <= 1000): raise ValueError("need 0 < step <= max_km <= 1000")
    rows = []; km = 0.0
    while km <= max_km + 1e-9: rows.append(rate_at(km, **kw)); km += step
    pos = [r["km"] for r in rows if r["bb84_rate_per_pulse"] > 0]
    return dict(rows=rows, max_positive_rate_km=max(pos) if pos else 0.0, params=kw,
                note="Ideal single-photon BB84 with dark counts versus the PLOB repeaterless bound. Real weak-coherent systems need decoy states and fall below the BB84 curve.")

def check_against_theory(observed_qber: float, n_tested: int, noise: float = 0.0, eve: float = 0.0, model: str = "depolarizing") -> dict:
    """Is a simulated/measured QBER consistent with the analytic expectation for the stated noise and interception fraction?"""
    if n_tested < 1: raise ValueError("n_tested must be positive")
    exp = K.theory_qber(noise, eve, model); k = int(round(observed_qber * n_tested)); ci = K.wilson(k, n_tested)
    ok = ci["low"] <= exp <= ci["high"]
    return dict(expected_qber=exp, observed_qber=observed_qber, observed_ci95=ci, consistent=ok, secret_fraction_expected=secret_fraction(exp), abort_threshold=K.QBER_ABORT,
                reading="observed QBER is consistent with the analytic prediction" if ok else "observed QBER differs from the prediction beyond the 95% interval: check the noise model, the sample size, or an unmodelled error source")
