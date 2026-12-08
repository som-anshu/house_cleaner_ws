"""Self-check for the warehouse pure logic (run with python3, no ROS).

    PYTHONPATH=src/house_cleaner_warehouse:src/house_cleaner_core \
        python3 src/house_cleaner_warehouse/test_warehouse.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))

from house_cleaner_warehouse.inventory import correlate, summarize
from house_cleaner_warehouse.stations import (
    build_tour,
    in_station_keepout,
    validate_stations,
)


def _stations():
    return [
        {"name": "A-S1", "x": -2.0, "y": -2.4, "yaw": 1.57},
        {"name": "A-S2", "x": 0.0, "y": -2.4, "yaw": 1.57},
        {"name": "B-S1", "x": -2.0, "y": 0.0, "yaw": -1.57},
        {"name": "C-N1", "x": -2.0, "y": 2.4, "yaw": -1.57},
    ]


def test_validate_ok():
    assert validate_stations(_stations()) == _stations()


def test_validate_rejects_keepout():
    bad = [{"name": "X", "x": 0.0, "y": -1.2, "yaw": 0.0}]  # inside south shelf
    try:
        validate_stations(bad)
    except ValueError:
        return
    raise AssertionError("station inside shelf keep-out was accepted")


def test_validate_rejects_duplicate():
    dup = _stations() + [_stations()[0]]
    try:
        validate_stations(dup)
    except ValueError:
        return
    raise AssertionError("duplicate station name was accepted")


def test_keepout():
    assert in_station_keepout(0.0, -1.2) is True    # south shelf body
    assert in_station_keepout(0.0, 1.2) is True     # north shelf body
    assert in_station_keepout(5.0, 3.75) is True    # dock body
    assert in_station_keepout(0.0, 0.0) is False    # centre aisle
    assert in_station_keepout(-2.0, -2.4) is False  # south aisle station


def test_tour_nearest_first():
    tour = build_tour(_stations(), start=(0.0, 0.0))
    # B-S1 (-2,0) is closest to (0,0) at 2.0 m; A-S2 is 2.4 m away.
    assert tour[0][0] == "B-S1", tour
    names = [t[0] for t in tour]
    assert sorted(names) == ["A-S1", "A-S2", "B-S1", "C-N1"]


def test_tour_groups_same_stop_faces():
    stations = [
        {"name": "B-S1", "x": -2.0, "y": 0.0, "yaw": -1.57},
        {"name": "B-S2", "x": -2.0, "y": 0.0, "yaw": 1.57},
        {"name": "A-S2", "x": 0.0, "y": -2.4, "yaw": 1.57},
    ]
    tour = build_tour(stations, start=(0.0, 0.0))
    names = [t[0] for t in tour]
    # both faces at (-2, 0) come consecutively, before driving elsewhere
    assert names.index("B-S2") == names.index("B-S1") + 1, names


def test_correlate_match_and_mismatch():
    reads = [
        {"tag_id": "E1", "station_id": "A-S1",
         "expected_sku": "SKU-001", "observed_sku": "SKU-001"},
        {"tag_id": "E2", "station_id": "C-N2",
         "expected_sku": "SKU-001", "observed_sku": "SKU-999"},
    ]
    recs = correlate(reads, (1.0, 2.0, 0.5))
    assert len(recs) == 2
    assert recs[0]["sku_match"] is True
    assert recs[1]["sku_match"] is False  # mis-stocked tag flags
    assert recs[0]["pose_x"] == 1.0 and recs[0]["pose_yaw"] == 0.5
    s = summarize(recs)
    assert s == {"total": 2, "matched": 1, "mismatched": 1}, s


def test_correlate_dedupes_and_handles_missing_pose():
    reads = [
        {"tag_id": "E1", "station_id": "A-S1",
         "expected_sku": "SKU-001", "observed_sku": "SKU-001"},
        {"tag_id": "E1", "station_id": "A-S1",
         "expected_sku": "SKU-001", "observed_sku": "SKU-001"},
    ]
    recs = correlate(reads, None)
    assert len(recs) == 1  # one physical tag = one record
    import math
    assert math.isnan(recs[0]["pose_x"])  # pose still records (as NaN)


def test_correlate_defaults_observed_to_expected():
    reads = [{"tag_id": "E9", "station_id": "B-S1",
              "expected_sku": "SKU-007"}]
    recs = correlate(reads, (0.0, 0.0, 0.0))
    assert recs[0]["observed_sku"] == "SKU-007"
    assert recs[0]["sku_match"] is True


if __name__ == "__main__":
    test_validate_ok()
    test_validate_rejects_keepout()
    test_validate_rejects_duplicate()
    test_keepout()
    test_tour_nearest_first()
    test_tour_groups_same_stop_faces()
    test_correlate_match_and_mismatch()
    test_correlate_dedupes_and_handles_missing_pose()
    test_correlate_defaults_observed_to_expected()
    print("ok")
