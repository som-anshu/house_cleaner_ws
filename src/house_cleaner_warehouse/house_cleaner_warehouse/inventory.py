"""Pure scan-to-inventory correlation for the warehouse AMR (no ROS).

The inspector calls the RFID reader at a station, gets back the tags in
range, and correlates each read with the robot pose at read time.  All
of that correlation -- de-duplication, SKU matching, mismatch flagging
-- is pure logic here so it is unit-testable without rclpy/Gazebo.

A *tag* may be a dict or any object with ``tag_id`` / ``station_id`` /
``expected_sku`` / ``observed_sku`` attributes (the ROS ``RfidTag``
message carries no observed SKU separate from the tag's own identity;
the sim reader fills ``expected_sku`` from the WMS manifest and the
inspector derives ``observed_sku`` from the tag table).
"""


def correlate(reads, pose):
    """Correlate RFID reads with the robot pose at read time.

    ``reads``: iterable of tag dicts/objects (see module docstring).
    ``pose``: ``(x, y, yaw)`` in the map frame, or ``None`` when TF is
    unavailable (records then carry NaN pose and still publish -- a
    missing pose must never silently drop an inventory observation).

    Returns a list of record dicts, de-duplicated by ``tag_id`` (a UHF
    reader polls many times per sweep; one physical tag = one record).
    """
    x, y, yaw = pose if pose is not None else (float("nan"),) * 3

    def _get(tag, key, default=""):
        if isinstance(tag, dict):
            return tag.get(key, default)
        return getattr(tag, key, default)

    seen = {}
    for tag in reads:
        tag_id = _get(tag, "tag_id", "")
        if not tag_id or tag_id in seen:
            continue
        expected = _get(tag, "expected_sku", "")
        observed = _get(tag, "observed_sku", "") or expected
        seen[tag_id] = {
            "tag_id": tag_id,
            "station_id": _get(tag, "station_id", ""),
            "expected_sku": expected,
            "observed_sku": observed,
            "sku_match": bool(expected) and observed == expected,
            "pose_x": float(x),
            "pose_y": float(y),
            "pose_yaw": float(yaw),
        }
    return list(seen.values())


def summarize(records):
    """Counts for the end-of-tour report: total / matched / mismatched."""
    total = len(records)
    matched = sum(1 for r in records if r.get("sku_match"))
    return {"total": total, "matched": matched, "mismatched": total - matched}
