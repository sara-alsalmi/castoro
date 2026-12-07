"""M1: physics tools against hand-calculated reference values."""
import math

import pytest

from agent.tools import heat, instruments, pipes, pumps, relief, tanks, valves
from agent.tools.common import FAIL, NEEDS_DATA, PASS, G
from agent.tools.units import convert, to_si


def test_units():
    assert to_si(3600, "m3/h") == pytest.approx(1.0)
    assert convert(1, "bar", "kPa") == pytest.approx(100.0)
    assert to_si(4, "in") == pytest.approx(0.1016)
    assert to_si(1, "cP") == pytest.approx(1e-3)
    assert to_si(300, "K") == pytest.approx(26.85)


def test_velocity_reynolds_darcy():
    # Q = 0.05 m3/s in D = 0.1 m: A = 0.0078540 m2 -> v = 6.3662 m/s
    assert pipes.velocity(0.05, 0.1) == pytest.approx(6.3662, rel=1e-4)
    assert pipes.reynolds(1000, 2.0, 0.1, 1e-3) == pytest.approx(2.0e5)
    # dp = 0.02 * (100/0.1) * 1000 * 2^2 / 2 = 40 000 Pa
    assert pipes.darcy_dp(0.02, 100, 0.1, 1000, 2.0) == pytest.approx(40000.0)


def test_swamee_jain_against_hand_value_and_colebrook():
    # eps/3.7D = 1.2162e-4, 5.74/Re^0.9 = 9.740e-5 -> log10(2.190e-4) = -3.6595 -> f = 0.25/13.392 = 0.01867
    f, regime = pipes.friction_factor(2e5, 4.5e-5, 0.1)
    assert "Swamee" in regime
    assert f == pytest.approx(0.01867, rel=2e-3)
    # Colebrook-White by fixed-point iteration: Swamee-Jain is within ~1 %
    x = 0.02
    for _ in range(50):
        x = (-2 * math.log10(4.5e-5 / (3.7 * 0.1) + 2.51 / (2e5 * math.sqrt(x)))) ** -2
    assert f == pytest.approx(x, rel=0.02)
    assert pipes.friction_factor(1000, 4.5e-5, 0.1)[0] == pytest.approx(0.064)


def test_line_hydraulics_pass_fail_needs():
    r = pipes.line_hydraulics(0.02, 0.1023, 50, 4.5e-5, 998.0, 1e-3, 3.0, 1e5 * 1.0 / 100)
    assert r.verdict == PASS and r.outputs["velocity_m_s"] == pytest.approx(2.433, rel=5e-3)
    r = pipes.line_hydraulics(0.05, 0.1023, 50, 4.5e-5, 998.0, 1e-3, 3.0, 1e5 * 1.0 / 100)
    assert r.verdict == FAIL
    r = pipes.line_hydraulics(0.02, None, None, 4.5e-5, 998.0, 1e-3, 3.0, 1000.0)
    assert r.verdict == NEEDS_DATA and r.missing == ["inside_diameter", "length"]


def test_flange_rating_and_design_pressure():
    assert pipes.flange_rating_bar("1.1", 150, 38) == pytest.approx(19.6)
    # linear between 100 degC (17.7) and 150 degC (15.8)
    assert pipes.flange_rating_bar("1.1", 150, 125) == pytest.approx(16.75)
    assert pipes.design_pressure_check(10.0, 150, 60, "1.1").verdict == PASS
    assert pipes.design_pressure_check(18.0, 150, 200, "1.1").verdict == FAIL
    assert pipes.design_pressure_check(10.0, None, 60, "1.1").verdict == NEEDS_DATA
    assert pipes.design_pressure_check(10.0, 2500, 60, "1.1").verdict == NEEDS_DATA


def test_material_screening():
    assert pipes.material_compatibility("carbon steel", "treated cooling water").verdict == PASS
    assert pipes.material_compatibility("carbon steel", "seawater").verdict == FAIL
    assert pipes.material_compatibility("titanium", "seawater").verdict == NEEDS_DATA


CURVE = [(0.0, 60.0), (0.05, 50.0), (0.1, 30.0)]


def test_curve_interpolation():
    assert pumps.interp_curve(CURVE, 0.025) == pytest.approx(55.0)
    assert pumps.interp_curve(CURVE, 0.075) == pytest.approx(40.0)
    assert pumps.interp_curve(CURVE, 0.2) is None


def test_operating_point_same_diameter_returns_design_point():
    r = pumps.pump_operating_point(CURVE, 0.05, 20.0, 0.1541, 0.1541, 80.0, 4.5e-5, 998.0, 1e-3, 0.01, 0.02)
    assert r.verdict == PASS
    assert r.outputs["new_flow_m3h"] == pytest.approx(180.0, rel=1e-4)
    assert r.outputs["new_head_m"] == pytest.approx(50.0, rel=1e-4)


def test_operating_point_smaller_line_moves_left_and_balances():
    args = dict(curve=CURVE, q0_m3s=0.05, h_static_m=20.0, d_old_m=0.1541, length_m=80.0, eps_m=4.5e-5,
                rho=998.0, mu=1e-3, q_min_continuous_m3s=0.01, q_required_m3s=0.02)
    r = pumps.pump_operating_point(d_new_m=0.1023, **args)
    q1 = r.outputs["new_flow_m3h"] / 3600
    assert q1 < 0.05
    # balance: pump head = static + K_rest q^2 + new line loss
    h0 = 50.0
    k = (h0 - 20.0 - pipes.line_head_loss(0.05, 0.1541, 80, 4.5e-5, 998, 1e-3)) / 0.05 ** 2
    hs = 20.0 + k * q1 ** 2 + pipes.line_head_loss(q1, 0.1023, 80, 4.5e-5, 998, 1e-3)
    assert pumps.interp_curve(CURVE, q1) == pytest.approx(hs, rel=1e-3)
    r2 = pumps.pump_operating_point(d_new_m=0.0525, **{**args, "q_required_m3s": 0.045})
    assert r2.verdict == FAIL


def test_npsh():
    # (101325 - 2339)/(998.2 g) + 2 - 0.5 = 10.112 + 1.5 = 11.612 m
    assert pumps.npsh_available(101325, 2339, 998.2, 2.0, 0.5) == pytest.approx(11.612, abs=2e-3)
    npshr = [(0.0, 2.0), (0.1, 6.0)]
    r = pumps.npsh_check(0.05, 0.05, 101325, 2339, 998.2, 2.0, 0.5, npshr, 1.0)
    assert r.verdict == PASS and r.outputs["npshr_m"] == pytest.approx(4.0)
    r = pumps.npsh_check(0.05, 0.05, 101325, 2339, 998.2, -6.0, 0.5, npshr, 1.0)
    assert r.verdict == FAIL


def test_min_flow_and_shutoff():
    assert pumps.min_flow_check(0.0, 0.01).verdict == FAIL
    assert pumps.min_flow_check(0.012, 0.01).verdict == PASS
    assert pumps.min_flow_check(None, 0.01).verdict == NEEDS_DATA
    # 1 bar + 998 * g * 60 m / 1e5 = 1 + 5.872 = 6.872 bar g
    assert pumps.shutoff_pressure_bar(1.0, 998.0, 60.0) == pytest.approx(1 + 998 * G * 60 / 1e5)


def test_cv():
    # Cv = 1.156 * 50 * sqrt(1/1) = 57.8
    assert valves.cv_required(50, 1.0, 1.0) == pytest.approx(57.8)
    assert valves.control_valve_capacity(50, 1.0, 999.1, 100).verdict == PASS
    assert valves.control_valve_capacity(50, 1.0, 999.1, 40).verdict == FAIL
    assert valves.control_valve_capacity(50, None, 999.1, 40).verdict == NEEDS_DATA


def test_check_valve_and_fail_position():
    assert valves.check_valve_presence({"A": ["gate", "check"], "B": ["check"]}).verdict == PASS
    assert valves.check_valve_presence({"A": ["gate"]}).verdict == FAIL
    assert valves.check_valve_presence({"A": ["unknown"]}).verdict == NEEDS_DATA
    assert valves.fail_position_check("fail closed", "Fail Closed").verdict == PASS
    assert valves.fail_position_check("fail open", "fail closed").verdict == FAIL
    assert valves.fail_position_check(None, "fail closed").verdict == NEEDS_DATA


def test_tank_level_and_vent():
    # net 0.005 m3/s, 30 m3 to overflow -> 6000 s = 100 min
    r = tanks.level_time(50, 80, 5, 0.01, 0.005, 1800)
    assert r.verdict == PASS and r.outputs["time_min"] == pytest.approx(100.0) and r.outputs["event"] == "overflow"
    r = tanks.level_time(10, 80, 5, 0.0, 0.01, 1800)
    assert r.verdict == FAIL and r.outputs["time_min"] == pytest.approx(500 / 60, rel=1e-3)
    assert tanks.vent_capacity(0.01, 0.01, 0.02, 0.005).verdict == FAIL
    assert tanks.vent_capacity(None, 0.01, 0.02, 0.005).verdict == NEEDS_DATA


def test_air_cooler():
    # T_out = 35 + 25 exp(-20000/41800) = 35 + 25 * 0.61973 = 50.49 degC
    assert heat.outlet_temp_c(10, 4180, 60, 35, 20000) == pytest.approx(50.493, abs=2e-3)
    ua = heat.ua_from_design(10, 4180, 60, 50.493, 35)
    assert ua == pytest.approx(20000, rel=1e-3)
    r = heat.air_cooler_check(8, 4180, 60, 35, 50, ua_w_k=20000)
    assert r.verdict == PASS
    r = heat.air_cooler_check(8, 4180, 60, 35, 50)
    assert r.verdict == NEEDS_DATA and "design_mass_flow" in r.missing
    assert heat.duty_w(10, 4180, 60, 50) == pytest.approx(418000)


def test_instruments():
    assert instruments.range_check(6.0, 0, 10).verdict == PASS
    assert instruments.range_check(12.0, 0, 10).verdict == FAIL
    assert instruments.parse_setpoints("PAL=2.0, PAH=9") == {"PAL": 2.0, "PAH": 9.0}
    assert instruments.setpoint_check(5.0, {"PAL": 2.0, "PAH": 9.0}).verdict == PASS
    assert instruments.setpoint_check(1.5, {"PAL": 2.0, "PAH": 9.0}).verdict == FAIL
    with pytest.raises(ValueError):
        instruments.parse_setpoints("PAL 2")


def test_orifice():
    # beta = 0.05/0.1 = 0.5; a = 1.9635e-3 m2; Q/(C a) = 0.01/(0.6*1.9635e-3) = 8.4883
    # dp = 500 * (1 - 0.0625) * 72.05 = 33 774 Pa
    r = instruments.orifice_check(0.01, 0.05, 0.1, 0.6, 1000, 50000)
    assert r.verdict == PASS and r.outputs["beta"] == pytest.approx(0.5)
    assert r.outputs["dp_mbar"] == pytest.approx(337.7, rel=1e-3)
    assert instruments.orifice_check(0.01, 0.08, 0.1, 0.6, 1000, 1e6).verdict == FAIL


def test_relief():
    assert relief.relief_capacity(1000, 1200).verdict == PASS
    assert relief.relief_capacity(1000, 800).verdict == FAIL
    assert relief.thermal_relief(True, "yes", "solar", "no").verdict == FAIL
    assert relief.thermal_relief(True, "yes", "none", "no").verdict == PASS
    assert relief.thermal_relief(None, "yes", "solar", "no").verdict == NEEDS_DATA
