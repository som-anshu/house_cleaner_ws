"""Tiny self-check for house_cleaner_core.geometry (run with python3)."""
import math

from house_cleaner_core.geometry import (
    cell_value,
    revalidate_goal,
    build_boustrophedon,
    coverage_bounds,
    clamp,
)
from house_cleaner_core.watchdog_decision import (
    battery_empty,
    nav_abort_reason,
    nav_silent_stuck,
    return_budget_exceeded,
    vel_chain_stalled,
)
from house_cleaner_core.dock_steer import steer_toward_face, pick_face_rays


class _Grid:
    def __init__(self, origin_x, origin_y, res, w, h, data):
        class Info:
            pass
        info = Info()
        info.origin = type("P", (), {})()
        info.origin.position = type("Pos", (), {"x": origin_x, "y": origin_y})()
        info.resolution = res
        info.width = w
        info.height = h
        self.info = info
        self.data = data


def test_cell_value_flooring():
    g = _Grid(-1.0, -1.0, 0.5, 4, 4, list(range(16)))
    # World (-1.0, -1.0) -> col 0, row 0
    assert cell_value(g, -1.0, -1.0) == 0
    # Truncation and flooring differ for negative-offset points.
    assert cell_value(g, -1.4, -1.4) is None  # would select col 0 under truncation
    assert cell_value(g, -0.4, -0.4) == 5  # col1,row1 => index 1 + width*1 = 5
    assert cell_value(g, 10, 10) is None


def test_clamp():
    assert clamp(5, 0, 10) == 5
    assert clamp(-1, 0, 10) == 0
    assert clamp(11, 0, 10) == 10


def test_build_callable():
    bounds = (-2.0, 2.0, -2.0, 2.0)
    goals = build_boustrophedon(bounds, 0.5)
    assert isinstance(goals, list)
    assert all(len(g) == 3 for g in goals)


def test_revalidate_drop_reason():
    g = _Grid(0, 0, 0.5, 4, 4, [100] * 16)
    x, y, reason = revalidate_goal(g, 0.5, 0.5, blocked=lambda gg, px, py: True)
    assert reason is not None


def test_battery_empty():
    assert battery_empty(0.5, 1.0, dock_seated=False) is True
    assert battery_empty(50.0, 1.0, dock_seated=False) is False
    assert battery_empty(0.5, 1.0, dock_seated=True) is False


def test_vel_chain_stalled():
    now = 100.0
    # controller live + asking for motion, /cmd_vel silent > stall_hold
    assert vel_chain_stalled(
        now=now, last_cmd_nav_rx=now - 0.1, cmd_nav_speed=0.3,
        last_cmd_out_rx=now - 20.0, speed=0.0, stall_hold=8.0,
    ) is True
    # controller not asking for motion -> not a stall
    assert vel_chain_stalled(
        now=now, last_cmd_nav_rx=now - 0.1, cmd_nav_speed=0.0,
        last_cmd_out_rx=now - 20.0, speed=0.0, stall_hold=8.0,
    ) is False
    # controller silent -> different failure, not VEL_STALL
    assert vel_chain_stalled(
        now=now, last_cmd_nav_rx=now - 5.0, cmd_nav_speed=0.3,
        last_cmd_out_rx=now - 20.0, speed=0.0, stall_hold=8.0,
    ) is False
    # robot actually moving -> not stalled
    assert vel_chain_stalled(
        now=now, last_cmd_nav_rx=now - 0.1, cmd_nav_speed=0.3,
        last_cmd_out_rx=now - 20.0, speed=0.2, stall_hold=8.0,
    ) is False


def test_nav_silent_stuck():
    now = 100.0
    assert nav_silent_stuck(
        now=now, last_cmd_nav_rx=now - 0.1,
        nav_quiet_since=now - 20.0, speed=0.0,
    ) is True
    assert nav_silent_stuck(
        now=now, last_cmd_nav_rx=now - 0.1,
        nav_quiet_since=now - 5.0, speed=0.0,
    ) is False
    assert nav_silent_stuck(
        now=now, last_cmd_nav_rx=now - 0.1,
        nav_quiet_since=None, speed=0.0,
    ) is False


def test_return_budget_exceeded():
    assert return_budget_exceeded(100.0, deadline=99.0) is True
    assert return_budget_exceeded(100.0, deadline=101.0) is False
    assert return_budget_exceeded(100.0, deadline=None) is False


def test_nav_abort_reason_priority():
    base = dict(
        now=100.0, state="CLEANING", battery_pct=90.0,
        battery_critical=1.0, low_threshold=40.0, dock_seated=False,
        return_deadline=None, last_cmd_nav_rx=99.9, cmd_nav_speed=0.3,
        last_cmd_out_rx=99.9, speed=0.2, nav_quiet_since=None,
        stall_hold=8.0, low_battery_fired=False,
    )
    assert nav_abort_reason(**base) is None
    # empty battery wins over everything
    assert nav_abort_reason(**{**base, "battery_pct": 0.5}) == "BATTERY_EMPTY"
    # low battery during cleaning, latched off
    assert nav_abort_reason(**{**base, "battery_pct": 35.0}) == "LOW_BATTERY"
    assert nav_abort_reason(
        **{**base, "battery_pct": 35.0, "low_battery_fired": True}
    ) is None
    # return budget
    assert nav_abort_reason(
        **{**base, "state": "RETURNING", "return_deadline": 99.0}
    ) == "RETURN_BUDGET"


class _Scan:
    """Minimal LaserScan double: 360 rays, 1 deg steps, angle_min=-pi."""

    def __init__(self, ranges):
        self.angle_min = -math.pi
        self.angle_increment = math.pi / 180.0
        self.ranges = ranges
        self.range_min = 0.12


def _wall_scan(face_center_deg, dist=0.5, half_width_deg=25):
    """Scan of a flat face `dist` m ahead, centred at bearing
    `face_center_deg` (0 = straight ahead).  Rays hitting the face get
    dist/cos(deviation); everything else reads far."""
    ranges = [10.0] * 360
    for i in range(360):
        ang_deg = -180 + i
        dev = math.radians(ang_deg - face_center_deg)
        if abs(ang_deg - face_center_deg) <= half_width_deg:
            ranges[i] = dist / math.cos(dev)
    return _Scan(ranges)


def test_steer_centred_is_zero():
    wz = steer_toward_face(_wall_scan(0))
    assert abs(wz) < 1e-9, wz


def test_steer_turns_toward_offset_face():
    assert steer_toward_face(_wall_scan(20)) > 0.05   # face left -> turn left
    assert steer_toward_face(_wall_scan(-20)) < -0.05  # face right -> turn right


def test_steer_no_face_is_zero():
    assert steer_toward_face(_Scan([10.0] * 360)) == 0.0
    assert steer_toward_face(_Scan([])) == 0.0


def test_steer_clamped():
    wz = steer_toward_face(_wall_scan(40))
    assert wz <= 0.15


def test_pick_face_rays_filters():
    rays = pick_face_rays(_wall_scan(0, dist=0.5))
    assert rays and rays[0][1] < 0.6
    assert all(0.08 <= r <= 1.5 for _, r in rays)


if __name__ == "__main__":
    test_cell_value_flooring()
    test_clamp()
    test_build_callable()
    test_revalidate_drop_reason()
    test_battery_empty()
    test_vel_chain_stalled()
    test_nav_silent_stuck()
    test_return_budget_exceeded()
    test_nav_abort_reason_priority()
    test_steer_centred_is_zero()
    test_steer_turns_toward_offset_face()
    test_steer_no_face_is_zero()
    test_steer_clamped()
    test_pick_face_rays_filters()
    print("ok")
