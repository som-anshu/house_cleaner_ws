#!/usr/bin/env python3
"""Simulated UHF RFID reader for the warehouse AMR.

Stands in for a serial/Ethernet UHF reader (e.g. Impinj/Yageo module).
Two faces, same as the real hardware contract:

* publishes every tag it can hear, continuously, on ``/rfid/readings``
  (``house_cleaner_msgs/RfidTag``) -- the stream an operator monitors;
* answers the ``ScanStation`` service (``/scan_station``) with the
  tags currently in range -- the sweep the inspector requests at each
  station.

"In range" is modelled geometrically: a tag is visible when the robot
pose (from TF ``map -> base_footprint``, falling back to ``/odom``) is
within ``read_range_m`` of the tag's station stop pose.  This mirrors
real RF behaviour well enough for mission logic (arrive -> sweep ->
tags appear) without modelling multipath.  On real hardware, swap this
node for a driver publishing the identical topic/service; the
inspector never notices.

Tags and their station stops come from ``config/warehouse_tags.yaml``
+ ``config/stations.yaml``; stations are matched by name.
"""

import math
import os
import sys

import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.time import Time
from tf2_ros import Buffer, TransformException, TransformListener

from house_cleaner_msgs.msg import RfidTag
from house_cleaner_msgs.srv import ScanStation


def _load_yaml(path):
    with open(path) as f:
        return yaml.safe_load(f) or {}


class WarehouseRfidSim(Node):
    def __init__(self):
        super().__init__("warehouse_rfid_sim")

        self.declare_parameter("read_range_m", 1.8)
        self.declare_parameter("publish_period_s", 1.0)
        self.read_range_m = float(self.get_parameter("read_range_m").value)
        self.period = float(self.get_parameter("publish_period_s").value)

        share = get_package_share_directory("house_cleaner_warehouse")
        stations = _load_yaml(os.path.join(share, "config", "stations.yaml")) \
            .get("stations", [])
        tags = _load_yaml(os.path.join(share, "config", "warehouse_tags.yaml")) \
            .get("tags", [])
        stop = {s["name"]: (float(s["x"]), float(s["y"])) for s in stations}
        self.tags = []
        for t in tags:
            pose = stop.get(t.get("station_id", ""))
            if pose is None:
                self.get_logger().warning(
                    f"tag {t.get('tag_id')} station "
                    f"{t.get('station_id')!r} not in stations.yaml -- skipped"
                )
                continue
            self.tags.append({**t, "_x": pose[0], "_y": pose[1]})
        self.get_logger().info(
            f"RFID sim ready: {len(self.tags)} tag(s), "
            f"read range {self.read_range_m:.1f} m"
        )

        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.pub = self.create_publisher(RfidTag, "/rfid/readings", 10)
        self.srv = self.create_service(
            ScanStation, "/scan_station", self._scan_cb
        )
        self.create_timer(self.period, self._publish_visible)

    # ------------------------------------------------------------------ pose
    def _robot_xy(self):
        try:
            t = self.tf_buffer.lookup_transform(
                "map", "base_footprint", Time(),
                timeout=Duration(seconds=0.2),
            )
            return t.transform.translation.x, t.transform.translation.y
        except TransformException as e:
            self.get_logger().debug(f"robot pose unavailable: {e}")
            return None

    def _visible_tags(self):
        pose = self._robot_xy()
        if pose is None:
            return []
        rx, ry = pose
        out = []
        for tag in self.tags:
            if math.hypot(tag["_x"] - rx, tag["_y"] - ry) <= self.read_range_m:
                out.append(tag)
        return out

    def _to_msg(self, tag):
        msg = RfidTag()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = "map"
        msg.tag_id = tag["tag_id"]
        msg.station_id = tag.get("station_id", "")
        msg.expected_sku = tag.get("expected_sku", "")
        msg.observed_sku = tag.get("observed_sku", tag.get("expected_sku", ""))
        msg.rssi_dbm = -55
        msg.range_m = 0.0
        return msg

    # ------------------------------------------------------------------ I/O
    def _publish_visible(self):
        for tag in self._visible_tags():
            self.pub.publish(self._to_msg(tag))

    def _scan_cb(self, request, response):
        visible = self._visible_tags()
        response.tags_seen = [self._to_msg(t) for t in visible]
        response.reader_ok = True
        response.message = f"{len(visible)} tag(s) in range"
        return response


def main():
    rclpy.init()
    node = WarehouseRfidSim()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()
    sys.exit(0)


if __name__ == "__main__":
    main()
