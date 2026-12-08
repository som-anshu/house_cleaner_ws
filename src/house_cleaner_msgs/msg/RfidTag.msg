# RfidTag.msg — one passive UHF RFID tag read.
#
# Published by the warehouse RFID reader (simulated in Gazebo via
# warehouse_rfid_sim, real hardware via a serial/Ethernet reader driver)
# on /rfid/readings.  The warehouse inspector subscribes and correlates
# each read with the robot pose to build the scan-to-inventory record.

std_msgs/Header header
string tag_id          # EPC hex, e.g. "E28069950000402A1B3C"
string station_id      # shelf/bay the tag belongs to, e.g. "A-01-03"
string expected_sku    # SKU the WMS expects at this location ("" if unknown)
string observed_sku    # SKU encoded on the tag itself ("" if undecodable)
int32  rssi_dbm        # received signal strength, dBm
float32 range_m        # estimated tag distance (m)
