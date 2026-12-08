"""Pure station/tour logic for the warehouse AMR (no ROS dependency).

A *station* is an inspection stop: a shelf/bay the AMR drives to, faces,
and polls its RFID reader at.  Stations are declared in
``config/stations.yaml``; this module validates them and builds the tour
order so it can be unit-tested without Gazebo, rclpy, or a map.

Layout (matches ``worlds/warehouse_room.world``):

* Room interior 12.0 x 8.0 m (x in [-6, 6], y in [-4, 4]).
* Three shelf rows run along x at y = -1.2, +1.2 (north/south faces are
  inspected from the aisles at y = -2.4 / 0.0 / +2.4 respectively... see
  stations.yaml for the exact inspection poses).
* Charging dock on the north-east wall, same pose convention as the
  house world: dock centre (5.0, 3.75), robot docks facing +y.
"""

import math


def station_keepout_boxes():
    """Axis-aligned keep-out boxes matching the warehouse world geometry.

    Returns ``(x_min, x_max, y_min, y_max)`` per shelf row + dock body, so
    tour goals are never planned inside racking.  Shelf bodies are
    6.0 x 0.8 m centred at (0, -1.2) and (0, +1.2); the dock body is
    1.0 x 0.25 m centred at (5.0, 3.75).
    """
    return (
        (-3.0, 3.0, -1.6, -0.8),   # south shelf row
        (-3.0, 3.0, 0.8, 1.6),     # north shelf row
        (4.5, 5.5, 3.625, 3.875),  # charging dock body
    )


def in_station_keepout(x, y, clearance=0.32):
    """True when (x, y) is inside a shelf/dock keep-out inflated by clearance."""
    for (x0, x1, y0, y1) in station_keepout_boxes():
        if (x0 - clearance) <= x <= (x1 + clearance) and (
            y0 - clearance
        ) <= y <= (y1 + clearance):
            return True
    return False


def validate_stations(stations):
    """Validate a station list; raise ValueError with a useful message.

    Each station must be a dict with ``name``, ``x``, ``y``, ``yaw``.
    Duplicate names and goals inside keep-outs are rejected here so a
    bad YAML fails loudly at startup instead of sending the AMR into a
    shelf at mission time.
    """
    if not stations:
        raise ValueError("stations list is empty")
    seen = set()
    for st in stations:
        for key in ("name", "x", "y", "yaw"):
            if key not in st:
                raise ValueError(f"station missing {key!r}: {st!r}")
        if st["name"] in seen:
            raise ValueError(f"duplicate station name: {st['name']!r}")
        seen.add(st["name"])
        if in_station_keepout(float(st["x"]), float(st["y"])):
            raise ValueError(
                f"station {st['name']!r} at ({st['x']}, {st['y']}) is inside "
                "a shelf/dock keep-out"
            )
    return stations


def build_tour(stations, start=(0.0, 0.0)):
    """Nearest-neighbour inspection tour from ``start`` (x, y).

    Returns a list of ``(name, x, y, yaw)`` in visit order.  One
    refinement over pure NN: stations sharing the same stop point
    (``(x, y)``) but facing different shelf faces -- the two faces of a
    shelf inspected from the centre aisle -- are visited consecutively,
    so the AMR scans a shelf from both sides in one stop instead of
    driving away and coming back.  Ties beyond that break by name for
    determinism.  (A future planner can replace this without touching
    the inspector.)
    """
    remaining = list(stations)
    tour = []
    cx, cy = start
    last_xy = None
    while remaining:
        # Default-arg binding snapshots the loop variables: a bare closure
        # over cx/cy/last_xy would late-bind if _key ever outlived the
        # iteration (B023).  Binding now makes the intent explicit.
        def _key(s, _cx=cx, _cy=cy, _last=last_xy):
            x, y = float(s["x"]), float(s["y"])
            same_stop = 0 if _last is not None and (x, y) == _last else 1
            return (same_stop, math.hypot(x - _cx, y - _cy), s["name"])

        nxt = min(remaining, key=_key)
        remaining.remove(nxt)
        last_xy = (float(nxt["x"]), float(nxt["y"]))
        tour.append(
            (nxt["name"], float(nxt["x"]), float(nxt["y"]), float(nxt["yaw"]))
        )
        cx, cy = float(nxt["x"]), float(nxt["y"])
    return tour
