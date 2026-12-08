"""Pure scan-guided steering for the laser creep into the dock.

The docking controller's creep used to drive blind-straight.  With any
yaw error (SLAM drift after a long tour) it creeps *parallel* to the
dock face: front clearance stays constant (measured 0.43-0.44 m in the
12x8 m warehouse hall) and every attempt times out unseated.

This module computes a small steering command from one laser scan:
find the wall face in front of the robot, measure where the forward
axis sits relative to the face centre, and steer toward it.  Pure
Python (no ROS) so ``test_core.py`` covers it without a graph.

Scan convention: ``ranges`` with ``angle_min``/``angle_increment``
(base_scan frame, forward = angle 0), exactly as the docking
controller already consumes it.
"""

import math


def _norm(ang):
    return math.atan2(math.sin(ang), math.cos(ang))


def pick_face_rays(scan, sector_deg=45.0):
    """(angle, range) pairs for rays in the forward sector that hit a
    surface within a plausible dock distance (0.08-1.5 m), nearest first.
    """
    out = []
    sector = math.radians(sector_deg)
    for i, r in enumerate(scan.ranges):
        if not math.isfinite(r) or r < 0.08 or r > 1.5:
            continue
        ang = _norm(scan.angle_min + i * scan.angle_increment)
        if abs(ang) <= sector:
            out.append((ang, r))
    out.sort(key=lambda p: p[1])
    return out


def steer_toward_face(scan, deadband_deg=3.0, max_wz=0.15):
    """Angular velocity (rad/s) that centres the robot on the dock face.

    Strategy: take the nearest surface rays in the forward sector (the
    dock/wall face the robot is creeping toward), fit their mean angle,
    and turn proportionally toward that mean -- but only when the face
    is actually *in front* (mean |angle| within the sector).  Returns
    0.0 when no face is visible (caller keeps driving straight, the
    previous behaviour) or when already centred within the deadband.
    """
    rays = pick_face_rays(scan)
    if len(rays) < 3:
        return 0.0
    # Use the closest cluster: rays within 0.15 m range of the nearest.
    nearest = rays[0][1]
    cluster = [a for a, r in rays if r <= nearest + 0.15]
    mean_ang = sum(cluster) / len(cluster)
    deadband = math.radians(deadband_deg)
    if abs(mean_ang) <= deadband:
        return 0.0
    # Proportional, clamped.  Sign: positive angle = face to the left,
    # so positive wz (CCW) aims the nose at it.
    wz = mean_ang * 0.8
    return max(-max_wz, min(max_wz, wz))
