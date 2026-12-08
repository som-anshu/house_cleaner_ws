#!/usr/bin/env python3
"""Warehouse inspector: station tour + RFID scan-to-inventory.

Replaces the coverage-cleaning mission on the warehouse branch.  The
loop is deliberately simple and synchronous (same pattern as
``mission_supervisor``):

    for each station (nearest-neighbour tour from the dock):
        NavigateToPose(station)          # Nav2, via /navigate_to_pose
        settle, face the shelf
        call /scan_station               # RFID sweep
        correlate reads with robot pose  # inventory.correlate
        publish /warehouse/inventory     # InventoryRecord per tag
    return to dock, creep, charge, park  # reuse the proven dock cycle

Battery safety mirrors the house supervisor: low battery mid-tour
aborts to the dock (``battery.low_threshold``), empty battery halts.
The dock/charge/undock sequence is the same contract
(``/dock/command``, ``/dock/state``, ``/creep_to_dock``, ``/undock``)
so ``battery_sim``/``battery_hw``/``docking_controller`` are reused
unchanged.  Abort/stall decisions reuse
``house_cleaner_core.watchdog_decision`` -- one source of truth.
"""

import math
import os
import sys
import time

import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import Point, Pose, PoseStamped, Quaternion, Twist
from house_cleaner_core.geometry import yaw_to_quat
from house_cleaner_core.watchdog_decision import (
    battery_empty,
    nav_abort_reason,
)
from lifecycle_msgs.srv import GetState
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.action import ActionClient
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import QoSDurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import BatteryState
from std_msgs.msg import Bool, Header
from std_srvs.srv import Trigger
from tf2_ros import Buffer, TransformException, TransformListener

from house_cleaner_msgs.msg import DockCommand, InventoryRecord
from house_cleaner_msgs.srv import CreepToDock, ScanStation
from house_cleaner_warehouse.inventory import correlate, summarize
from house_cleaner_warehouse.stations import build_tour, validate_stations


class WarehouseInspector(Node):
    def __init__(self):
        super().__init__("warehouse_inspector")

        self.declare_parameter("battery.low_threshold", 40.0)
        self.declare_parameter("battery.critical", 1.0)
        self.declare_parameter("battery.charge_target", 95.0)
        self.declare_parameter("mission.return_budget", 180.0)
        self.declare_parameter("mission.stall_hold", 8.0)
        self.declare_parameter("dock.x", 5.0)
        self.declare_parameter("dock.y", 3.75)
        self.declare_parameter("dock.yaw", math.pi / 2.0)
        self.declare_parameter("dock.approach_back", 0.88)
        self.declare_parameter("inspector.settle_s", 1.5)
        self.declare_parameter("inspector.loop", False)

        p = lambda n: self.get_parameter(n).value
        self.low_threshold = float(p("battery.low_threshold"))
        self.battery_critical = float(p("battery.critical"))
        self.charge_target = float(p("battery.charge_target"))
        self.return_budget = float(p("mission.return_budget"))
        self.stall_hold = float(p("mission.stall_hold"))
        self.dock = (float(p("dock.x")), float(p("dock.y")), float(p("dock.yaw")))
        self.approach_back = float(p("dock.approach_back"))
        self.settle = float(p("inspector.settle_s"))
        self.loop = bool(p("inspector.loop"))

        # ---- shared state (mirrors mission_supervisor's fields)
        self.battery_pct = 100.0
        self.dock_seated = False
        self.speed = 0.0
        self.state = "INIT"
        self.low_battery_fired = False
        self.return_deadline = None
        self.last_cmd_nav_rx = None
        self.last_cmd_out_rx = None
        self.cmd_nav_speed = 0.0
        self.nav_quiet_since = None
        self.records = []

        # ---- stations
        share = get_package_share_directory("house_cleaner_warehouse")
        with open(os.path.join(share, "config", "stations.yaml")) as f:
            stations = (yaml.safe_load(f) or {}).get("stations", [])
        self.stations = validate_stations(stations)

        # ---- pub / sub
        self.dock_cmd_pub = self.create_publisher(DockCommand, "/dock/command", 10)
        self.inv_pub = self.create_publisher(
            InventoryRecord, "/warehouse/inventory", 10
        )
        self.create_subscription(Odometry, "/odom", self._odom_cb, 10)
        self._map_seen = False
        self._last_map = None

        def _map_cb(msg):
            self._map_seen = True
            self._last_map = msg

        self.create_subscription(
            OccupancyGrid, "/map",
            _map_cb,
            QoSProfile(
                depth=1,
                durability=QoSDurabilityPolicy.TRANSIENT_LOCAL,
                reliability=ReliabilityPolicy.RELIABLE,
            ),
        )
        self.create_subscription(BatteryState, "/battery_state", self._battery_cb, 10)
        self.create_subscription(Twist, "/cmd_vel_nav", self._cmd_nav_cb, 10)
        self.create_subscription(Twist, "/cmd_vel", self._cmd_out_cb, 10)
        self.create_subscription(
            Bool, "/dock/seated", self._seated_cb,
            QoSProfile(
                depth=1,
                durability=QoSDurabilityPolicy.TRANSIENT_LOCAL,
                reliability=ReliabilityPolicy.RELIABLE,
            ),
        )
        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)

        # ---- clients
        self.nav = ActionClient(self, NavigateToPose, "/navigate_to_pose")
        self.creep_client = self.create_client(CreepToDock, "/creep_to_dock")
        self.undock_client = self.create_client(Trigger, "/undock")
        self.scan_client = self.create_client(ScanStation, "/scan_station")

        self.get_logger().info(
            f"Warehouse inspector ready: {len(self.stations)} station(s), "
            f"low={self.low_threshold:.0f}% target={self.charge_target:.0f}% "
            f"dock=({self.dock[0]:.2f}, {self.dock[1]:.2f})"
        )

    # ------------------------------------------------------------------ I/O
    def _odom_cb(self, msg):
        v = msg.twist.twist.linear
        self.speed = math.hypot(v.x, v.y)

    def _cmd_nav_cb(self, msg):
        now = time.monotonic()
        self.last_cmd_nav_rx = now
        self.cmd_nav_speed = math.hypot(msg.linear.x, msg.linear.y)
        if self.cmd_nav_speed < 0.02 and abs(msg.angular.z) < 0.02:
            if self.nav_quiet_since is None:
                self.nav_quiet_since = now
        else:
            self.nav_quiet_since = None

    def _cmd_out_cb(self, msg):
        self.last_cmd_out_rx = time.monotonic()

    def _battery_cb(self, msg):
        pct = msg.percentage
        if pct is None or not math.isfinite(pct) or pct < 0.0:
            return
        self.battery_pct = pct * 100.0 if 0.0 <= pct <= 1.0 else pct

    def _seated_cb(self, msg):
        self.dock_seated = bool(msg.data)

    def _battery_empty(self):
        return battery_empty(self.battery_pct, self.battery_critical,
                             self.dock_seated)

    def _abort_reason(self):
        return nav_abort_reason(
            now=time.monotonic(),
            state=self.state,
            battery_pct=self.battery_pct,
            battery_critical=self.battery_critical,
            low_threshold=self.low_threshold,
            dock_seated=self.dock_seated,
            return_deadline=self.return_deadline,
            last_cmd_nav_rx=self.last_cmd_nav_rx,
            cmd_nav_speed=self.cmd_nav_speed,
            last_cmd_out_rx=self.last_cmd_out_rx,
            speed=self.speed,
            nav_quiet_since=self.nav_quiet_since,
            stall_hold=self.stall_hold,
            low_battery_fired=self.low_battery_fired,
        )

    # ------------------------------------------------------------------ nav
    def _pose_msg(self, x, y, yaw):
        qz, qw = yaw_to_quat(yaw)[2], yaw_to_quat(yaw)[3]
        return PoseStamped(
            header=Header(frame_id="map"),
            pose=Pose(
                position=Point(x=x, y=y, z=0.0),
                orientation=Quaternion(x=0.0, y=0.0, z=qz, w=qw),
            ),
        )

    def _settle(self, seconds):
        deadline = self.get_clock().now() + Duration(seconds=seconds)
        while rclpy.ok() and self.get_clock().now() < deadline:
            rclpy.spin_once(self, timeout_sec=0.1)

    def robot_pose_map(self):
        try:
            t = self.tf_buffer.lookup_transform(
                "map", "base_footprint", rclpy.time.Time(),
                timeout=Duration(seconds=0.2),
            )
            q = t.transform.rotation
            yaw = math.atan2(
                2.0 * (q.w * q.z + q.x * q.y),
                1.0 - 2.0 * (q.y * q.y + q.z * q.z),
            )
            return (t.transform.translation.x, t.transform.translation.y, yaw)
        except TransformException as e:
            self.get_logger().debug(f"robot_pose_map: TF unavailable: {e}")
            return None

    def send_goal(self, x, y, yaw, timeout=90.0):
        """NavigateToPose with mid-goal abort checks (same pattern as the
        house supervisor: spin in 50 ms slices, cancel promptly)."""
        if self._battery_empty() and self.state != "CHARGING":
            return ("BATTERY_EMPTY", -1)
        if self.state == "RETURNING" and self.return_deadline is not None:
            remain = self.return_deadline - time.monotonic()
            if remain <= 1.0:
                return ("RETURN_BUDGET", -1)
            timeout = min(timeout, remain)

        self.get_logger().info(
            f"[{self.state}] goal ({x:.2f}, {y:.2f}, yaw={math.degrees(yaw):.0f}deg)"
        )
        goal = NavigateToPose.Goal()
        goal.pose = self._pose_msg(x, y, yaw)
        self.last_cmd_out_rx = time.monotonic()
        self.nav_quiet_since = None

        future = self.nav.send_goal_async(goal)
        accept_deadline = time.monotonic() + 15.0
        while rclpy.ok() and not future.done() \
                and time.monotonic() < accept_deadline:
            reason = self._abort_reason()
            if reason == "LOW_BATTERY":
                self.low_battery_fired = True
            if reason is not None and self.state != "CHARGING":
                self._settle(0.5)
                return (reason, -1)
            rclpy.spin_once(self, timeout_sec=0.05)
        if not future.done() or future.result() is None:
            self._settle(1.0)
            return ("NO_SERVER", -1)
        handle = future.result()
        if not handle.accepted:
            self._settle(1.0)
            return ("REJECTED", -1)

        result_future = handle.get_result_async()
        deadline = time.monotonic() + timeout
        while rclpy.ok() and not result_future.done():
            reason = self._abort_reason()
            if reason == "LOW_BATTERY":
                self.low_battery_fired = True
            if reason is not None:
                handle.cancel_goal_async()
                self._settle(2.0)
                return (reason, -1)
            if time.monotonic() >= deadline:
                handle.cancel_goal_async()
                self._settle(2.0)
                return ("TIMEOUT", -1)
            rclpy.spin_once(self, timeout_sec=0.05)
        if not result_future.done():
            self._settle(1.0)
            return ("TIMEOUT", -1)
        res = result_future.result()
        status_str = {4: "SUCCEEDED", 5: "CANCELED", 6: "ABORTED"}.get(
            res.status, f"STATUS_{res.status}"
        )
        if status_str != "SUCCEEDED":
            self._settle(1.5)
        return (status_str, res.result.error_code)

    # -------------------------------------------------------------- services
    def call_scan(self):
        """RFID sweep at the current pose; returns correlated records."""
        if not self.scan_client.wait_for_service(timeout_sec=5.0):
            self.get_logger().warning("RFID reader unavailable — scan skipped")
            return []
        future = self.scan_client.call_async(ScanStation.Request())
        rclpy.spin_until_future_complete(self, future, timeout_sec=15.0)
        if not future.done() or future.result() is None:
            self.get_logger().warning("RFID scan timed out — skipped")
            return []
        resp = future.result()
        # RfidTag carries both the WMS-expected SKU and the SKU actually
        # encoded on the tag (observed_sku) -- correlate() does the
        # matching.  Normalise message objects to dicts for it.
        reads = [{
            "tag_id": t.tag_id,
            "station_id": t.station_id,
            "expected_sku": t.expected_sku,
            "observed_sku": t.observed_sku,
        } for t in resp.tags_seen]
        # De-duplicate against the whole tour: paired stations share one
        # physical stop (B-S1/B-S2), so the second facing sweep re-reads
        # the same tags -- one physical tag = one record per tour.
        seen_ids = {r["tag_id"] for r in self.records}
        records = [r for r in correlate(reads, self.robot_pose_map())
                   if r["tag_id"] not in seen_ids]
        for rec in records:
            msg = InventoryRecord()
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.header.frame_id = "map"
            msg.tag_id = rec["tag_id"]
            msg.station_id = rec["station_id"]
            msg.expected_sku = rec["expected_sku"]
            msg.observed_sku = rec["observed_sku"]
            msg.sku_match = rec["sku_match"]
            msg.pose_x = rec["pose_x"]
            msg.pose_y = rec["pose_y"]
            msg.pose_yaw = rec["pose_yaw"]
            self.inv_pub.publish(msg)
            flag = "OK" if rec["sku_match"] else "MISMATCH"
            self.get_logger().info(
                f"[{flag}] {rec['station_id']} tag {rec['tag_id']} "
                f"expected={rec['expected_sku']} observed={rec['observed_sku']}"
            )
        self.records.extend(records)
        return records

    def call_creep(self):
        if not self.creep_client.wait_for_service(timeout_sec=10.0):
            self.get_logger().error("Docking controller (creep) unavailable")
            return False
        future = self.creep_client.call_async(CreepToDock.Request())
        rclpy.spin_until_future_complete(self, future, timeout_sec=120.0)
        if not future.done() or future.result() is None:
            return False
        return future.result().seated

    def call_undock(self):
        if not self.undock_client.wait_for_service(timeout_sec=10.0):
            self.get_logger().error("Docking controller (undock) unavailable")
            return False
        future = self.undock_client.call_async(Trigger.Request())
        rclpy.spin_until_future_complete(self, future, timeout_sec=60.0)
        if not future.done() or future.result() is None:
            return False
        return future.result().success

    def _goal_in_map_bounds(self, x, y):
        """True when (x, y) lies inside the current SLAM map window.

        Nav2's planner aborts with "Goal Coordinates ... outside bounds"
        (err=204) for goals beyond the mapped window, so touring before
        SLAM has grown to cover the aisles skips half the stations.  The
        window only grows as the robot explores, hence the tour waits.
        """
        grid = self._last_map
        if grid is None:
            return False
        info = grid.info
        return (
            info.origin.position.x <= x
            <= info.origin.position.x + info.width * info.resolution
            and info.origin.position.y <= y
            <= info.origin.position.y + info.height * info.resolution
        )

    def _targets_in_bounds(self):
        """All station stops plus every dock approach candidate in bounds?"""
        ax, ay = self.dock[0], self.dock[1] - self.approach_back
        targets = [(float(s["x"]), float(s["y"])) for s in self.stations]
        targets += [
            (ax, ay), (ax, ay + 0.30), (ax - 0.30, ay),
            (ax + 0.30, ay), (ax, ay - 0.40),
        ]
        return all(self._goal_in_map_bounds(x, y) for x, y in targets)

    def _wait_map_covers_tour(self, timeout=600.0):
        """Wait until the SLAM window covers every station + the dock.

        slam_toolbox sizes its window to the *scanned* area, and the
        window does not grow while the robot sits still (verified
        2026-12-08: after a full first tour the window was still
        119x34 cells / 6x1.7 m around the spawn because the tour only
        drove the centre aisle; the +/-2.4 m aisles and the dock stayed
        "outside bounds", err=204).  So this is not a passive wait: it
        drives the robot on a lawnmower exploration sweep (endpoints
        pulled inside the current window, replanned every leg) until
        every station + dock candidate is inside the mapped window or
        the timeout expires.  Exploration reuses the same goals +
        abort machinery as the tour proper.
        """
        start = time.monotonic()
        last_log = 0.0
        sweep_idx = 0
        # Lawnmower sweep over the hall interior (matches stations.yaml
        # aisle extents), pulled inside the live window each leg.
        sweep = [
            (0.0, -2.4), (2.0, -2.4), (2.0, 0.0), (2.0, 2.4),
            (0.0, 2.4), (-2.0, 2.4), (-2.0, 0.0), (-2.0, -2.4),
            (0.0, -2.4), (4.0, 2.4), (4.0, 0.0), (4.0, -1.0),
        ]
        while rclpy.ok() and (time.monotonic() - start) < timeout:
            if self._targets_in_bounds():
                self.get_logger().info("SLAM map covers tour + dock bounds.")
                return True
            if time.monotonic() - last_log > 15.0:
                last_log = time.monotonic()
                grid = self._last_map
                if grid is not None:
                    info = grid.info
                    self.get_logger().info(
                        f"Exploring to grow SLAM map to tour bounds "
                        f"(window x[{info.origin.position.x:.1f},"
                        f"{info.origin.position.x + info.width * info.resolution:.1f}] "
                        f"y[{info.origin.position.y:.1f},"
                        f"{info.origin.position.y + info.height * info.resolution:.1f}])"
                    )
            # Pick the next sweep waypoint; only send it when it lies
            # inside the current window (planner needs in-bounds goals),
            # otherwise advance -- driving toward a mapped edge is how
            # the window grows.
            sx, sy = sweep[sweep_idx % len(sweep)]
            sweep_idx += 1
            if not self._goal_in_map_bounds(sx, sy):
                rclpy.spin_once(self, timeout_sec=0.5)
                continue
            pose = self.robot_pose_map() or (0.0, 0.0)
            yaw = math.atan2(sy - pose[1], sx - pose[0])
            status, _err = self._drive_to(sx, sy, yaw, "explore", timeout=60.0)
            if status in ("BATTERY_EMPTY", "RETURN_BUDGET"):
                self.get_logger().error(f"Exploration aborted: {status}")
                return False
            rclpy.spin_once(self, timeout_sec=0.5)
        self.get_logger().error(
            f"SLAM map did not cover tour bounds within {timeout:.0f}s"
        )
        return False

    def _wait_nav2_active(self, timeout=120.0):
        """Gate the first goal on Nav2 lifecycle ACTIVE (id=3).

        wait_for_server() succeeds as soon as bt_navigator spawns, while
        it is still unconfigured -- the executor then REJECTs every goal
        (verified 2026-12-08: C-N3/C-N2/C-N1/B-S1 all REJECTED before
        activation, scans skipped).  Mirrors mission_supervisor: require
        bt_navigator AND the velocity chain ACTIVE, plus a live /map.
        """
        nodes = ("/bt_navigator", "/velocity_smoother", "/collision_monitor")
        clients = {}
        pending = set(nodes)
        deadline = self.get_clock().now() + Duration(seconds=timeout)
        while self.get_clock().now() < deadline and (pending or not self._map_seen):
            for name in list(pending):
                client = clients.get(name)
                if client is None:
                    client = self.create_client(GetState, f"{name}/get_state")
                    clients[name] = client
                if not client.wait_for_service(timeout_sec=0.5):
                    continue
                future = client.call_async(GetState.Request())
                rclpy.spin_until_future_complete(self, future, timeout_sec=5.0)
                if (future.done() and future.result() is not None
                        and future.result().current_state.id == 3):
                    pending.discard(name)
                    self.get_logger().info(f"{name} lifecycle ACTIVE.")
            rclpy.spin_once(self, timeout_sec=0.5)
        for client in clients.values():
            client.destroy()
        if not pending and self._map_seen:
            self.get_logger().info("Nav2 lifecycle ACTIVE, /map live.")
            return True
        self.get_logger().error(
            f"Still not ready after {timeout}s: pending={sorted(pending)} "
            f"map_seen={self._map_seen}"
        )
        return False

    def _drive_to(self, x, y, yaw, label, timeout=90.0):
        """Drive to one pose with the tour's retry/abort semantics.

        Shared by the exploration sweep and the station tour so both
        handle transient failures identically:
          * BATTERY_EMPTY / low-battery abort -> propagate immediately
            (caller decides whether that is fatal or a recharge cycle);
          * NAV_SILENT/TIMEOUT -> settle, retry exactly once;
          * anything else non-SUCCEEDED -> returned as-is.

        Returns ``(status, err)`` like ``send_goal``.  Callers own the
        policy for what a final failure means.
        """
        status, err = self.send_goal(x, y, yaw, timeout=timeout)
        if status == "BATTERY_EMPTY" or self.low_battery_fired:
            return status, err
        if status in ("NAV_SILENT", "TIMEOUT"):
            self.get_logger().warning(
                f"{label} ({status}) — settling, one retry"
            )
            self._settle(3.0)
            status, err = self.send_goal(x, y, yaw, timeout=timeout)
        return status, err

    # ---------------------------------------------------------------- tour
    def run_tour(self):
        self.get_logger().info("Initializing warehouse inspection tour...")
        start = time.monotonic()
        timeout = 180.0
        while rclpy.ok() and (time.monotonic() - start) < timeout:
            if self.nav.wait_for_server(timeout_sec=0.5):
                break
            rclpy.spin_once(self, timeout_sec=0.1)
        else:
            self.get_logger().error("No /navigate_to_pose server — aborting")
            return 1
        if not self._wait_nav2_active(timeout=120.0):
            self.get_logger().error("Nav2 never reached ACTIVE — aborting")
            return 1
        if not self._targets_in_bounds():
            self.get_logger().info(
                "SLAM window does not cover the tour yet — exploring first"
            )
            if not self._wait_map_covers_tour():
                return 1

        pose = self.robot_pose_map() or (self.dock[0],
                                         self.dock[1] - self.approach_back, 0.0)
        tour = build_tour(self.stations, start=(pose[0], pose[1]))
        self.get_logger().info(
            f"Tour planned: {len(tour)} station(s): "
            + ", ".join(n for n, *_ in tour)
        )

        self.state = "INSPECTING"
        visited = 0
        skipped = []
        for name, x, y, yaw in tour:
            if self._battery_empty() and not self.dock_seated:
                self.get_logger().error("Battery empty mid-tour — aborting")
                return 3
            if self.low_battery_fired or (
                self.battery_pct <= self.low_threshold
                and not self.dock_seated
            ):
                self.get_logger().info("Low battery — interrupting tour to recharge")
                self._recharge_cycle()
                self.low_battery_fired = False
                if self.battery_pct <= self.low_threshold \
                        and not self.dock_seated:
                    self.get_logger().error(
                        "Battery still low after recharge — aborting tour"
                    )
                    return 3

            # _drive_to owns the retry policy (NAV_SILENT/TIMEOUT get one
            # settle+retry); a required station is not an optional cell.
            status, err = self._drive_to(x, y, yaw, f"Station {name}")
            if status == "BATTERY_EMPTY":
                return 3
            if self.low_battery_fired:
                continue
            if status != "SUCCEEDED":
                self.get_logger().warning(
                    f"Station {name} ({status} err={err}) — skipping scan"
                )
                skipped.append(name)
                continue
            self._settle(self.settle)
            self.call_scan()
            visited += 1

        self.get_logger().info(
            f"--- TOUR COMPLETE ({visited}/{len(tour)} scanned) "
            f"{summarize(self.records)} — returning to dock ---"
        )
        if skipped:
            self.get_logger().error(
                f"Stations skipped (not scanned): {skipped}"
            )
        docked = self._recharge_cycle(final_park=not self.loop)
        if self._battery_empty():
            return 3
        if self.loop and docked:
            self.get_logger().info("Tour loop — undocking for next pass")
            self.call_undock()
            self.records = []
            return self.run_tour()
        # Partial tour or failed dock is a FAILURE, not success: exit 1 so
        # launch tooling/watchdogs see it (verified 2026-12-08: a tour that
        # skipped C-N1..3 and failed to seat still exited 2 while claiming
        # "TOUR COMPLETE" at INFO level).
        if skipped or not docked:
            self.get_logger().error(
                f"Tour FAILED (skipped={skipped} docked={docked})"
            )
            return 1
        return 0

    def _recharge_cycle(self, final_park=False):
        """Return to dock → creep → charge → undock/park (house contract)."""
        self.state = "RETURNING"
        self.return_deadline = time.monotonic() + self.return_budget
        self.get_logger().info(
            f"Battery {self.battery_pct:.1f}% — returning to dock "
            f"(budget {self.return_budget:.0f}s)"
        )
        ax, ay, ayaw = self.dock[0], self.dock[1] - self.approach_back, self.dock[2]
        candidates = [
            (ax, ay, ayaw),
            (ax, ay + 0.30, ayaw),
            (ax - 0.30, ay, ayaw),
            (ax + 0.30, ay, ayaw),
            (ax, ay - 0.40, ayaw),
        ]
        self._settle(2.0)
        status, _err = ("NOT_STARTED", -1)
        if not self._battery_empty():
            for (cx, cy, cyaw) in candidates:
                status, _err = self.send_goal(cx, cy, cyaw)
                if status == "SUCCEEDED":
                    break
                if status in ("BATTERY_EMPTY", "RETURN_BUDGET"):
                    break
                self._settle(1.5)

        dock_ok = False
        if status == "SUCCEEDED":
            self.state = "DOCKING"
            dock_ok = self.call_creep()

        if dock_ok:
            self.dock_cmd_pub.publish(DockCommand(command=DockCommand.CMD_START))
            self.state = "CHARGING"
            deadline = self.get_clock().now() + Duration(seconds=300.0)
            while self.battery_pct < self.charge_target and rclpy.ok() \
                    and self.get_clock().now() < deadline:
                rclpy.spin_once(self, timeout_sec=0.5)
                if not self.dock_seated:
                    break
            self.get_logger().info(
                f"CHARGED to {self.battery_pct:.1f}%"
                if self.battery_pct >= self.charge_target
                else f"Charge incomplete ({self.battery_pct:.1f}%)"
            )

        self.return_deadline = None
        if final_park:
            self.dock_cmd_pub.publish(DockCommand(command=DockCommand.CMD_STOP))
            self.state = "DONE"
            if dock_ok and not self.loop:
                while rclpy.ok():
                    rclpy.spin_once(self, timeout_sec=1.0)
            return dock_ok

        self.dock_cmd_pub.publish(DockCommand(command=DockCommand.CMD_STOP))
        if not dock_ok:
            self.state = "DONE" if self._battery_empty() else "INSPECTING"
            return not self._battery_empty()
        self.state = "UNDOCKING"
        self.call_undock()
        self.state = "INSPECTING"
        return True


def main():
    rclpy.init()
    node = WarehouseInspector()
    try:
        rc = node.run_tour()
    except KeyboardInterrupt:
        rc = 0
    finally:
        node.destroy_node()
        rclpy.shutdown()
    sys.exit(rc)


if __name__ == "__main__":
    main()
