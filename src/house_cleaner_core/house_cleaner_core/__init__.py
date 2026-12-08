# core geometry + coverage helpers (no ROS2 dependency)

from house_cleaner_core.watchdog_decision import (  # noqa: E402
    NAV_SILENT_HOLD_S,
    battery_empty,
    nav_abort_reason,
    nav_silent_stuck,
    return_budget_exceeded,
    vel_chain_stalled,
)

__all__ = [
    "NAV_SILENT_HOLD_S",
    "battery_empty",
    "nav_abort_reason",
    "nav_silent_stuck",
    "return_budget_exceeded",
    "vel_chain_stalled",
]