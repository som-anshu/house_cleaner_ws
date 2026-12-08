# InventoryRecord.msg — one verified inventory observation.
#
# Published by warehouse_inspector on /warehouse/inventory when a tag
# read is correlated with the robot pose at a station.  Forklift/WMS
# consumers can subscribe without parsing the inspector's log lines.

std_msgs/Header header
string tag_id
string station_id
string expected_sku
string observed_sku
bool   sku_match       # observed == expected (WMS reconciliation)
float32 pose_x         # robot pose (map frame) at read time
float32 pose_y
float32 pose_yaw
