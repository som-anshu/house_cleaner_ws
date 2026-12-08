"""Pure stall/abort decision logic for the mission supervisor.

Extracted from ``mission_supervisor.py`` so the abort rules can be
unit-tested without a ROS graph (same pattern as ``geometry.py`` /
``test_core.py``).  The supervisor feeds live values in on every spin
tick; this module only decides.

All times are monotonic seconds (``time.monotonic()``).  Thresholds
mirror the supervisor's ROS parameters so there is exactly one place
defining the semantics:

* ``battery_critical``  -- percentage at/below which the battery is empty
* ``low_threshold``     -- percentage that triggers a return to dock
* ``return_budget``     -- seconds allowed for the whole RETURNING phase
* ``stall_hold``        -- seconds ``/cmd_vel`` must be silent (while
                           ``/cmd_vel_nav`` is live) before VEL_STALL
* ``nav_silent``        -- seconds of MPPI stand-still before NAV_SILENT
"""

# Seconds MPPI may output stand-still (live topic, zero velocity) before
# NAV_SILENT fires.  Matches the supervisor's documented behaviour.
NAV_SILENT_HOLD_S = 15.0


def battery_empty(pct, critical, dock_seated):
    """True when the pack is at/below critical and we are not docked."""
    return pct <= critical and not dock_seated


def vel_chain_stalled(
    *,
    now,
    last_cmd_nav_rx=None,
    cmd_nav_speed=0.0,
    last_cmd_out_rx=None,
    speed=0.0,
    stall_hold=8.0,
    cmd_nav_fresh_s=1.5,
):
    """True when the controller asks for motion but /cmd_vel is silent.

    Detects the Sep 23 case: ``/cmd_vel_nav`` live with v>0 while
    collision_monitor/smoother never publishes ``/cmd_vel`` and the robot
    stays put.  ``stall_hold`` gates the /cmd_vel age so multi-second
    blips under host load do not cancel healthy goals.
    """
    if last_cmd_nav_rx is None:
        return False
    if now - last_cmd_nav_rx > cmd_nav_fresh_s:
        return False
    if cmd_nav_speed < 0.02:
        return False
    out_age = 1e9 if last_cmd_out_rx is None else now - last_cmd_out_rx
    return out_age > stall_hold and speed < 0.02


def nav_silent_stuck(
    *,
    now,
    last_cmd_nav_rx=None,
    nav_quiet_since=None,
    speed=0.0,
    hold_s=NAV_SILENT_HOLD_S,
    cmd_nav_fresh_s=1.5,
):
    """True when MPPI is alive but outputting stand-still for >= hold_s.

    Catches the deterministic trap-cell freeze: valid plan, free local
    costmap, controller publishing ~zero velocity, robot motionless.
    """
    if last_cmd_nav_rx is None:
        return False
    if now - last_cmd_nav_rx > cmd_nav_fresh_s:
        return False
    if nav_quiet_since is None:
        return False
    if now - nav_quiet_since < hold_s:
        return False
    return speed < 0.02


def return_budget_exceeded(now, deadline=None):
    """True when the RETURNING wall-clock budget has run out."""
    return deadline is not None and now > deadline


def nav_abort_reason(
    *,
    now,
    state,
    battery_pct,
    battery_critical,
    low_threshold,
    dock_seated,
    return_deadline=None,
    last_cmd_nav_rx=None,
    cmd_nav_speed=0.0,
    last_cmd_out_rx=None,
    speed=0.0,
    nav_quiet_since=None,
    stall_hold=8.0,
    low_battery_fired=False,
):
    """Canonical abort reason for an in-flight NavigateToPose, or None.

    Priority is deliberate and matches the supervisor: BATTERY_EMPTY
    (hard end) > LOW_BATTERY (return to dock) > RETURN_BUDGET >
    VEL_STALL > NAV_SILENT.  ``low_battery_fired`` latches the LOW_BATTERY
    reason so it fires once per dip below threshold, mirroring the
    supervisor's latch-and-clear behaviour.
    """
    if battery_empty(battery_pct, battery_critical, dock_seated) and state not in (
        "CHARGING",
        "DONE",
        "INIT",
    ):
        return "BATTERY_EMPTY"
    if (
        state == "CLEANING"
        and not dock_seated
        and battery_pct <= low_threshold
        and not low_battery_fired
    ):
        return "LOW_BATTERY"
    if return_budget_exceeded(now, return_deadline):
        return "RETURN_BUDGET"
    if vel_chain_stalled(
        now=now,
        last_cmd_nav_rx=last_cmd_nav_rx,
        cmd_nav_speed=cmd_nav_speed,
        last_cmd_out_rx=last_cmd_out_rx,
        speed=speed,
        stall_hold=stall_hold,
    ):
        return "VEL_STALL"
    if nav_silent_stuck(
        now=now,
        last_cmd_nav_rx=last_cmd_nav_rx,
        nav_quiet_since=nav_quiet_since,
        speed=speed,
    ):
        return "NAV_SILENT"
    return None
