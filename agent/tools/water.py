"""Liquid water properties for the quick line check (no value is asked from the engineer for water).

Formulations (coefficients transcribed from the IAPWS releases):
  density           IAPWS-IF97 region 1, Eq. 7 (IAPWS R7-97(2012)); IF97 reproduces IAPWS-95 within its
                    stated tolerance in this range
  vapour pressure   IAPWS-IF97 region 4, saturation-pressure equation, Eq. 30
  viscosity         IAPWS 2008 viscosity formulation (IAPWS R12-08), Eq. 10-12, without the critical
                    enhancement (mu2 = 1, valid far from the critical point)
Check values from the releases are in agent/tests/test_part_a.py.
"""
from __future__ import annotations

import math
from typing import Optional

R = 0.461526          # kJ/(kg K), IAPWS-IF97 specific gas constant
TC, RHOC = 647.096, 322.0
REF_RHO = "IAPWS-IF97 region 1 (IAPWS R7-97, consistent with IAPWS-95)"
REF_PSAT = "IAPWS-IF97 saturation-pressure equation (IAPWS R7-97, Eq. 30)"
REF_MU = "IAPWS 2008 viscosity formulation (IAPWS R12-08)"

_I1 = (0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 3, 3, 3, 4, 4, 4, 5, 8, 8, 21, 23, 29, 30, 31, 32)
_J1 = (-2, -1, 0, 1, 2, 3, 4, 5, -9, -7, -1, 0, 1, 3, -3, 0, 1, 3, 17, -4, 0, 6, -5, -2, 10, -8, -11, -6, -29,
       -31, -38, -39, -40, -41)
_N1 = (0.14632971213167, -0.84548187169114, -3.756360367204, 0.33855169168385e1, -0.95791963387872,
       0.15772038513228, -0.16616417199501e-1, 0.81214629983568e-3, 0.28319080123804e-3, -0.60706301565874e-3,
       -0.18990068218419e-1, -0.32529748770505e-1, -0.21841717175414e-1, -0.52838357969930e-4,
       -0.47184321073267e-3, -0.30001780793026e-3, 0.47661393906987e-4, -0.44141845330846e-5,
       -0.72694996297594e-15, -0.31679644845054e-4, -0.28270797985312e-5, -0.85205128120103e-9,
       -0.22425281908000e-5, -0.65171222895601e-6, -0.14341729937924e-12, -0.40516996860117e-6,
       -0.12734301741641e-8, -0.17424871230634e-9, -0.68762131295531e-18, 0.14478307828521e-19,
       0.26335781662795e-22, -0.11947622640071e-22, 0.18228094581404e-23, -0.93537087292458e-25)
_N4 = (0.11670521452767e4, -0.72421316703206e6, -0.17073846940092e2, 0.12020824702470e5, -0.32325550322333e7,
       0.14915108613530e2, -0.48232657361591e4, 0.40511340542057e6, -0.23855557567849, 0.65017534844798e3)
_H0 = (1.67752, 2.20462, 0.6366564, -0.241605)
_HIJ = ((0, 0, 0.520094), (1, 0, 0.0850895), (2, 0, -1.08374), (3, 0, -0.289555), (0, 1, 0.222531),
        (1, 1, 0.999115), (2, 1, 1.88797), (3, 1, 1.26613), (5, 1, 0.120573), (0, 2, -0.281378),
        (1, 2, -0.906851), (2, 2, -0.772479), (3, 2, -0.489837), (4, 2, -0.257040), (0, 3, 0.161913),
        (1, 3, 0.257399), (0, 4, -0.0325372), (3, 4, 0.0698452), (4, 5, 0.00872102), (3, 6, -0.00435673),
        (5, 6, -0.000593264))


def specific_volume_region1(t_k: float, p_mpa: float) -> float:
    """IF97 region 1: v = pi * gamma_pi * R T / p   [m3/kg]."""
    pi, tau = p_mpa / 16.53, 1386.0 / t_k
    g_pi = -sum(n * i * (7.1 - pi) ** (i - 1) * (tau - 1.222) ** j for n, i, j in zip(_N1, _I1, _J1))
    return pi * g_pi * R * t_k / p_mpa / 1000.0


def saturation_pressure_mpa(t_k: float) -> float:
    """IF97 Eq. 30, 273.15 K <= T <= 647.096 K."""
    n = _N4
    th = t_k + n[8] / (t_k - n[9])
    a = th * th + n[0] * th + n[1]
    b = n[2] * th * th + n[3] * th + n[4]
    c = n[5] * th * th + n[6] * th + n[7]
    return (2 * c / (-b + math.sqrt(b * b - 4 * a * c))) ** 4


def viscosity_pa_s(rho: float, t_k: float) -> float:
    """IAPWS 2008, mu = mu0(T) mu1(T, rho), critical enhancement mu2 = 1."""
    tr, dr = t_k / TC, rho / RHOC
    mu0 = 100 * math.sqrt(tr) / sum(h / tr ** i for i, h in enumerate(_H0))
    mu1 = math.exp(dr * sum(h * (1 / tr - 1) ** i * (dr - 1) ** j for i, j, h in _HIJ))
    return mu0 * mu1 * 1e-6


def water_properties(t_degc: float, p_bara: float = 1.01325) -> Optional[dict]:
    """Liquid water at t (0.1 .. 99 degC) and p: density kg/m3, viscosity mPa.s, vapour pressure bara."""
    if not (0.1 <= t_degc <= 99.0):
        return None
    t = t_degc + 273.15
    psat = saturation_pressure_mpa(t)
    p = max(p_bara / 10.0, psat * 1.0001)
    rho = 1.0 / specific_volume_region1(t, p)
    return {"density_kg_m3": round(rho, 2), "viscosity_mPa_s": round(viscosity_pa_s(rho, t) * 1e3, 4),
            "vapour_pressure_bara": round(psat * 10.0, 5)}


# ------------------------------------------------------------------ fluid list shown on the card

FLUID_TEMPS_C = (5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 70, 80, 90)
FLUID_CHOICES = tuple(f"water {t} degC" for t in FLUID_TEMPS_C)


def parse_fluid(choice: str) -> Optional[tuple[str, float]]:
    parts = choice.split()
    if len(parts) == 3 and parts[0] == "water" and parts[2] == "degC":
        try:
            return "water", float(parts[1])
        except ValueError:
            return None
    return None


def fluid_properties(choice: str) -> Optional[dict]:
    """Properties of a fluid list entry with their sources (for the check inputs)."""
    f = parse_fluid(choice)
    if f is None:
        return None
    props = water_properties(f[1])
    if props is None:
        return None
    return {**props, "temperature_degC": f[1],
            "sources": {"density": REF_RHO, "viscosity": REF_MU, "vapour_pressure": REF_PSAT}}
