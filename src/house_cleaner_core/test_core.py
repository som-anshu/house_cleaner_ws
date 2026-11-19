"""Tiny self-check for house_cleaner_core.geometry (run with python3)."""
import math

from house_cleaner_core.geometry import (
    cell_value,
    revalidate_goal,
    build_boustrophedon,
    coverage_bounds,
    clamp,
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


if __name__ == "__main__":
    test_cell_value_flooring()
    test_clamp()
    test_build_callable()
    test_revalidate_drop_reason()
    print("ok")
