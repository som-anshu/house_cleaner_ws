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
    print("ok")
