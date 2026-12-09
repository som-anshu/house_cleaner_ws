# House Cleaner Robot + Warehouse AMR

[![ROS2 Jazzy](https://img.shields.io/badge/ROS2-Jazzy-blue.svg)](https://docs.ros.org/en/jazzy/)
[![Gazebo Harmonic](https://img.shields.io/badge/Gazebo-Harmonic-green.svg)](https://gazebosim.org/docs/harmonic/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Two missions on one proven ROS 2 Jazzy / TurtleBot3 Burger stack
(Gazebo Harmonic, SLAM Toolbox, Nav2, battery + laser-guided docking):

- **House cleaner** — maps a room with SLAM, plans a full-coverage
  (boustrophedon) cleaning path, avoids obstacles, tracks its battery,
  and docks itself to recharge when low.
- **Warehouse AMR** — the same stack in a 12×8 m hall with shelf rows:
  explores until SLAM covers the hall, then tours 12 inspection
  stations, polling a UHF RFID reader at each and publishing
  pose-correlated inventory records (including SKU mismatches).

---

## Table of Contents

- [Features](#features)
- [Quick Start](#quick-start)
- [Warehouse AMR](#warehouse-amr)
- [Docker Setup](#docker-setup)
- [Native Install](#native-install)
- [GUI Visualization](#gui-visualization)
- [Teleop Control](#teleop-control)
- [Battery and Docking](#battery-and-docking)
- [Mission Flow](#mission-flow)
- [World Geometry](#world-geometry)
- [Repository Layout](#repository-layout)
- [Development](#development)
- [Troubleshooting](#troubleshooting)
- [Real Robot Deployment](#real-robot-deployment)
- [Contributing](#contributing)
- [License](#license)

---

## Features

- **Autonomous coverage cleaning** — Boustrophedon (lawnmower) path planned from the live SLAM map
- **Warehouse RFID inspection** — station tour with UHF tag sweeps; publishes pose-correlated `InventoryRecord`s and flags SKU mismatches
- **Live SLAM mapping** — `slam_toolbox` builds the map on the fly; no prebuilt map required (the AMR first explores until the window covers the hall — see Warehouse AMR)
- **Battery simulation** — Drains while driving, published on `/battery_state`
- **Auto-docking** — Returns to dock at low battery, scan-guided laser creep onto the dock face, charges to target, resumes the mission
- **Obstacle avoidance** — furniture/shelving mapped and avoided via Nav2 costmaps; collision-monitor safety gate on the velocity chain
- **Stall watchdog** — detects dead velocity chains / frozen controllers and recovers them automatically
- **Foxglove visualization** — Web-based real-time visualization on port 8765
- **Docker containerized** — One-command setup, distro/UI/GPU auto-detected, works on any machine with Docker
- **TurtleBot3 Burger ready** — Designed for real TurtleBot3 Burger deployment

---

## Quick Start

### Option 1: Docker (Recommended)

**Prerequisites:**
- Docker installed ([Install Docker](https://docs.docker.com/get-docker/)) and your user in the `docker` group
- `xauth` on the host for the GUI cookie (`sudo apt install xauth` on Debian/Ubuntu, `sudo pacman -S xorg-xauth` on Arch) — without it Gazebo/RViz die with *"Authorization required"*
- A Linux desktop session (X11 or Wayland) for the GUI — auto-detected

**Steps:**

```bash
# Clone the repository
git clone git@github.com:som-anshu/house_cleaner_ws.git
cd house_cleaner_ws

# One command: kills stale instances, launches everything, verifies it came up
./run_all.sh
```

> **fish shell users:** `run_all.sh` and friends are bash scripts — run them
> as `./run_all.sh` (they re-exec in bash themselves). Do **not**
> `source ros-distro.sh`/`env.sh` in fish (they're bash), and do not paste
> `\`-continued multi-line commands into fish (it has no line continuation);
> use one long line or `bash -c '...'`.

`run_all.sh` is the recommended entry point. It first stops any stale
watchdog/battery-monitor processes and removes any previous container (in
that order — the watchdog would otherwise relaunch the container), then
starts the full stack and health-checks it: Gazebo, RViz, Nav2, the Foxglove
WebSocket handshake, `/battery_state`, watchdog and monitor. Related commands:

```bash
./run_all.sh --stop      # kill stale instances only
./run_all.sh --verify    # re-run the health checks
make launch              # same as ./run_all.sh
make stop / make verify  # same as the flags above
```

If your user is in the `docker` group but the current login session predates
it, `run_all.sh` re-executes itself through `sg docker` automatically.

### After a reboot

**Nothing extra is required — run `./run_all.sh`.** Configuration and launch
changes persist because:

| Change type | Why it survives a reboot | Rebuild needed? |
| --- | --- | --- |
| `config/*.yaml`, `launch/*.py` | `src/` is bind-mounted, and `install/` symlinks back into it | **No** — relaunch only |
| Robot nodes (`*.py` in a package) | same symlink-install path | **No** |
| Dockerfile, `entrypoint.sh`, new apt deps | baked into the image at build time | **Yes** — `./run_docker.sh --build` |
| A new console-script entry point | `install/` is baked into the image | **Yes** — `./run_docker.sh --build` |

The image also contains its own copy of `src/`, so after changing config you
should rebuild when convenient — that keeps the two sources of truth in step
and means the container is correct even if the bind mount ever fails. The
running stack always prefers the bind mount, so a stale image does **not**
break a normal `./run_all.sh` launch.

`./run_docker.sh` is the lower-level launcher `run_all.sh` builds on:

**That's it!** The simulation will start with:
- Gazebo GUI showing the house room
- TurtleBot3 Burger spawning at (0,0)
- SLAM building a map from laser scans
- Nav2 navigating autonomously
- Foxglove Bridge accessible at http://localhost:8765

`run_docker.sh` auto-detects your GUI backend (X11 or Wayland), forwards the
display socket + xauth cookie (no `xhost +` needed), passes through `/dev/dri`
when present for GPU rendering, and falls back to software rendering
(llvmpipe) otherwise.  No VNC is required.

### Option 2: Native Install

See [Native Install](#native-install) section below.

---

## Warehouse AMR

Same Docker image, warehouse world (`warehouse_room.world`, 12×8 m hall
with two shelf rows and a north-east charging dock), different mission:
explore → tour 12 stations → RFID sweep per station → dock/charge.

```bash
# Headless (bash; in fish use one long line, no backslash continuations):
docker run -d --name hc_wh --network host \
  -v "$PWD/src:/workspace/src:rw" \
  -e ROS_DISTRO=jazzy -e ROS_DOMAIN_ID=30 -e TURTLEBOT3_MODEL=burger \
  house_cleaner:jazzy --launch house_cleaner_bringup \
  warehouse_cleaning.launch.py mode:=sim headless:=true use_sim_time:=true

docker logs -f hc_wh        # watch [OK] / [MISMATCH] scan lines
docker rm -f hc_wh          # stop
```

What to expect (verified headless end-to-end):

1. **~5 min exploration** — `slam_toolbox`'s window starts ~6×1.7 m around
   the spawn and only grows by driving; the inspector lawnmowers the
   aisles until every station + the dock approach are inside the mapped
   window (goals outside it abort with *"outside bounds"*).
2. **12-station tour** — nearest-neighbour order, both faces of a shelf
   scanned in one stop. Each sweep publishes `InventoryRecord`s on
   `/warehouse/inventory` and logs `[OK]`/`[MISMATCH]`.
3. **Deliberate tripwire** — tag `E280008` at `C-N2` reads `SKU-999`
   against a manifest expecting `SKU-001`, so every run exercises the
   mismatch path: `[MISMATCH] C-N2 tag E280008 …`.
4. **Low battery** interrupts the tour (40% default) → steered creep
   docks → charges to 95% → tour resumes. A partial tour or failed dock
   exits **1** with a `Tour FAILED` line — never a silent success.

The RFID reader is simulated geometrically (`warehouse_rfid_sim`:
`/rfid/readings` + `/scan_station`); swap in a real reader driver on the
same contract and the inspector needs no changes. Stations/tags live in
`src/house_cleaner_warehouse/config/{stations,warehouse_tags}.yaml` and
are validated at startup (duplicate names and goals inside shelf
keep-outs are rejected).

---

## Docker Setup

### Building the Image

```bash
# Build the Docker image
docker build -t house_cleaner:jazzy .

# Or force rebuild
./run_docker.sh --build
```

### Running the Simulation

```bash
# GUI mode (default)
./run_docker.sh

# Headless mode (no GUI, server only — Foxglove still available)
./run_docker.sh --headless

# Interactive shell inside the container
./run_docker.sh --shell

# Custom launch file
docker run -it --rm \
  -e DISPLAY=$DISPLAY \
  -v /tmp/.X11-unix:/tmp/.X11-unix \
  house_cleaner:jazzy \
  --launch house_cleaner_bringup gazebo_house_cleaning.launch.py
```

### Docker Commands

The container is named `house_cleaner_<distro>` (e.g. `house_cleaner_lyrical`).
Get it into your shell with `source ros-distro.sh`, then use `$CONTAINER_NAME`.
Substitute the literal name if you prefer.

```bash
# View logs
docker logs -f $CONTAINER_NAME

# Enter container shell
docker exec -it $CONTAINER_NAME bash

# Stop the simulation
docker stop $CONTAINER_NAME

# Remove the container
docker rm $CONTAINER_NAME
```

### Docker Configuration

The Docker container includes:
- ROS2 Jazzy
- Gazebo Harmonic
- Nav2 Navigation Stack
- SLAM Toolbox
- TurtleBot3 Burger
- Foxglove Bridge
- RViz2
- Teleop Twist Keyboard

---

## Native Install

### Prerequisites

```bash
# Ubuntu 24.04 with ROS2 Jazzy
sudo apt update && sudo apt install ros-jazzy-desktop

# Additional packages
sudo apt install \
  ros-jazzy-turtlebot3-gazebo \
  ros-jazzy-turtlebot3-description \
  ros-jazzy-slam-toolbox \
  ros-jazzy-nav2 \
  ros-jazzy-foxglove-bridge \
  ros-jazzy-teleop-twist-keyboard \
  python3-colcon-common-extensions
```

### Clone and Build

```bash
# Clone the repository
git clone git@github.com:som-anshu/house_cleaner_ws.git
cd house_cleaner_ws

# Build the workspace
colcon build --symlink-install

# Source the workspace
source env.sh
```

### Run the Simulation

```bash
# Terminal 1: Launch the full simulation (GUI)
ros2 launch house_cleaner_bringup house_cleaning.launch.py mode:=sim

# Server-only Gazebo (no GUI)
ros2 launch house_cleaner_bringup house_cleaning.launch.py mode:=sim headless:=true

# Terminal 2: Battery monitor (optional)
python3 src/house_cleaner_bringup/scripts/battery_monitor.py

# Terminal 3: Teleop control (optional)
ros2 launch house_cleaner_bringup teleop.launch.py
```

The single `house_cleaning.launch.py` drives both sim and real hardware
(`mode:=sim|real`); see [Real Robot Deployment](#real-robot-deployment).

---

## GUI Visualization

### Foxglove (Web-Based)

Foxglove provides web-based visualization accessible from any device on your network.

**Any-device access — one command:** `./foxglove_remote.sh` verifies the
bridge on localhost + LAN, starts a Cloudflare quick tunnel publishing a
`wss://<random>.trycloudflare.com` endpoint for it, and prints links + a
phone QR code. `./foxglove_remote.sh --status` re-checks without restarting
anything; `--stop` kills the tunnel. The tunnel URL changes on every restart.

**Access:**
1. **Browser, anywhere:** open the deep link the script prints —
   `https://app.foxglove.dev/?ds=foxglove-websocket&ds.url=wss%3A%2F%2F<random>.trycloudflare.com`.
   Foxglove asks for a one-time free sign-in per browser (Google/Microsoft/
   email); the link survives it via `returnTo=` and connects automatically.
2. **Same Wi-Fi, Foxglove app:** Open connection → Foxglove WebSocket →
   `ws://<host-LAN-IP>:8765` (the script prints this host's LAN IP).
3. **This host only:** `ws://localhost:8765`.
4. **Persistent/private (optional):** after `tailscale up`, publish with
   `sudo tailscale serve --bg --https=443 http://localhost:8765` and use
   `wss://<host>.<tailnet>.ts.net` from tailnet devices instead of the tunnel.
   First time, the serve command prints an *enable Serve* link — open it once
   (tailnet-owner toggle for that node), then re-run the command. On networks
   with TLS interception (e.g. Sophos), tailscaled may also need that MITM CA
   in the system trust store or its control-plane TLS/Serve provisioning hangs;
   see CONTEXT.md 2026-12-09.

> **Read-only remotely, by design:** all launch files set the bridge
> `capabilities` to `[connectionGraph, assets]` and deny-all
> (`(?!)`) publish/service/param whitelists (these params are read-only at
> runtime, so they live in the launch files). Anonymous remote clients can
> view every topic in the layout but cannot publish to ROS topics, call
> services, or write parameters. Local teleop/tools are unaffected.

The bridge is a **WebSocket server, not a web page** — navigating directly to
`http://localhost:8765` returns an HTTP error by design. A plain page load also
cannot complete the handshake, because the server requires the
`foxglove.sdk.v1` subprotocol.

**Panels in the provided layout** (`config/foxglove_layout.json`, import via
*Layouts → Import from file…*):

| Panel | Topic / field path | What it shows |
| --- | --- | --- |
| 3D Scene | `/scan`, `/map`, costmaps, `/plan` | Robot model, lidar points, live map, global + local costmaps, planned path |
| Occupancy Map | `/map` | SLAM occupancy grid in 2D |
| Battery | `/battery_state.percentage` | Live battery trace |
| Robot Velocity | `/cmd_vel_smoothed.linear.x`, `.angular.z`, `/cmd_vel.linear.x`, `/odom.twist.twist.linear.x` | Commanded speed, post-collision-monitor value, and measured odometry |
| Lidar Range Sectors | `/scan.ranges[0]`, `[90]`, `[180]`, `[270]` | Front / left / rear / right range traces |
| Battery Raw | `/battery_state` | percentage / voltage / current fields |
| Lidar Raw | `/scan` | Full `LaserScan` message fields |
| Dock State | `/dock/state` | Seated / charging / fault state |

> **Battery units:** `/battery_state.percentage` follows the ROS convention of a
> **0–1 fraction** (0.95 = 95%), so the plot's Y axis reads 0–1. The label says
> so explicitly to avoid it being misread as a percentage.

> **Layout schema:** the import format uses `configById` (panels keyed
> `Type!id`) plus a mosaic `layout` of `first`/`second`/`direction`/
> `splitPercentage`. Plot paths are a single `value` string of the form
> `/topic.field.path`, not separate `topic`/`value` fields. A file using the
> older `panels` + `children` shape fails to import with
> `TypeError: n.split is not a function`.

**Features:**
- 3D robot model view with lidar point cloud
- Map and costmap visualization
- Laser scan display (3D points + front/left/right range traces)
- Battery state monitoring with live plot
- Robot velocity plotting (commanded vs post-safety-filter)
- Raw message inspection for any topic

### RViz2 (Local)

RViz2 provides local 3D visualization.

**Launch:**
```bash
# In Docker
docker exec -it $CONTAINER_NAME ros2 launch house_cleaner_bringup rviz2.launch.py

# Native
ros2 launch house_cleaner_bringup rviz2.launch.py
```

**Displays:**
- Robot model (TF frames)
- Laser scan
- Map and costmap
- Navigation goals and paths
- Battery state

---

## Teleop Control

Manually control the robot in Gazebo for testing.

**Launch:**
```bash
# In Docker
docker exec -it $CONTAINER_NAME ros2 launch house_cleaner_bringup teleop.launch.py

# Native
ros2 launch house_cleaner_bringup teleop.launch.py
```

**Controls:**
| Key | Action |
|-----|--------|
| `i` | Move forward |
| `k` | Stop |
| `j` | Turn left |
| `l` | Turn right |
| `u` | Forward + turn left |
| `o` | Forward + turn right |
| `,` | Move backward |
| `.` | Increase speed |
| `-` | Decrease speed |
| `q` | Quit |

---

## Battery and Docking

### Battery Simulation

The battery drains while driving and charges while docked.

**Parameters:**
| Parameter | Default | Description |
|-----------|---------|-------------|
| `battery.drain_rate` | 0.20 %/s | Drain while driving |
| `battery.charge_rate` | 0.80 %/s | Charge while docked |
| `battery.low_threshold` | 40.0 % | Return to dock at this level |
| `battery.charge_target` | 95.0 % | Resume cleaning after charging |

**Customize:**
```bash
ros2 launch house_cleaner_bringup house_cleaning.launch.py mode:=sim \
  battery_drain_rate:=0.3 \
  battery_charge_rate:=1.0 \
  battery_low_threshold:=45.0 \
  mission_return_budget:=180.0
```

### Docking Process

1. **Low battery detected** — Current goal cancelled (watchdog timer)
2. **Return to dock** — Navigate to approach pose (0.0, 1.87)
3. **Laser-guided creep** — `docking_controller` creeps via the Nav2 velocity
   chain (`/cmd_vel_nav` -> velocity_smoother -> collision_monitor);
   the front polygon stop or stall/flat-window latch seats the robot
4. **Charging** — Battery recharges to target level
5. **Undocking** — Back out 0.48m, resume cleaning

---

## Mission Flow

```
CLEANING -> (battery low) -> RETURNING -> DOCKING -> CHARGING -> UNDOCKING -> RESUME
```

1. **Cleaning** — Boustrophedon waypoints sent one-by-one via `/navigate_to_pose`
2. **Battery drain** — Simulated while the robot is moving (0.20%/s default)
3. **Low battery** — Current goal cancelled at 40%, navigation returns to dock
4. **Returning** — Navigate to a dock approach candidate (dock (0.0, 2.75), approach ~0.88 m out)
5. **Docking** — Scan-guided creep until the front laser reads < 0.13m; the controller steers onto the dock face so yaw drift doesn't parallel it forever
6. **Charging** — Recharge to 95% (0.80%/s default)
7. **Undocking** — Reverse 0.48m, resume cleaning
8. **Complete** — All waypoints visited, robot parks at dock

Warehouse variant (`warehouse_inspector`): explore until SLAM covers
the hall → 12-station tour with an RFID sweep per station → same
return/creep/charge cycle; low battery mid-tour interrupts to recharge
and resumes. Partial tours and failed docks exit **1**.

---

## World Geometry

| Item | House room | Warehouse hall |
|------|-----------|----------------|
| Interior | 4.65 × 5.75 m | 12.0 × 8.0 m |
| Wall bounds | x ∈ [-2.325, 2.325], y ∈ [-2.875, 2.875] | x ∈ [-6, 6], y ∈ [-4, 4] |
| Obstacles | Sofa, coffee table, plant, wooden crates | Two 6×0.8 m shelf rows, pallet stacks |
| Dock center | (0.0, 2.75) | (5.0, 3.75) |
| Stations | — (coverage) | 12 inspection stops (see `stations.yaml`) |

---

## Documentation

- **`DOCUMENTATION.md`** — full engineering reference (architecture, node
  graph, interface contracts, algorithms, pseudocode, config reference).
- **`docs/RVIZ_GAZEBO_TROUBLESHOOTING.md`** — RViz/Gazebo display and
  rendering failures (X auth, GPU vs software rendering, map tearing).
- **`CONTEXT.md`** — session ledger: environment facts, measured root
  causes, and what has been verified headless. Read this first if you are
  picking the project up cold; `AGENTS.md` summarises the working rules.

### Presentations

- **`docs/House_Cleaner_Robot.pptx`** — 16-slide, non-technical presentation:
  what the robot does, the 5-step mission loop, how it maps/drives/docks,
  why it never gets stuck, plus speaker notes on every slide.
- **`docs/House_Cleaner_Robot_Technical.pptx`** — 16-slide *technical* deck:
  the same story told in real ROS 2 / Nav2 vocabulary — node graph, topic
  contracts, QoS, the velocity chain, MPPI critics, costmap layers, fault
  detectors, watchdog tiers. Speaker notes on every slide.
- Regenerate either deck with `tools/make_ppt.py` (intro) or
  `tools/make_ppt_technical.py` (technical); verify layout with
  `tools/check_ppt.py` (geometry) and `tools/check_rendered.py` (rendered
  PDF text positions).

---

## Repository Layout

```
house_cleaner_ws/
├── Dockerfile                    # Docker image (ROS2 distro via build-arg, default jazzy)
├── docker-compose.yml            # Compose alternative (run_docker.sh is primary)
├── run_all.sh                    # One-command GUI launch + verify/stop
├── run_docker.sh                 # Docker launcher (display/GPU auto-detection)
├── entrypoint.sh                 # Container entrypoint (baked into the image)
├── env.sh / ros-distro.sh        # Host env detection (bash; sourced by scripts)
├── ruff.toml                     # Lint config (bug classes, not formatting)
├── Makefile                      # launch/stop/verify + lint/test targets
├── README.md                     # This file
├── LICENSE                       # MIT License
└── src/
    ├── house_cleaner_msgs/       # DockCommand/State, CreepToDock, RfidTag, InventoryRecord, ScanStation
    ├── house_cleaner_core/       # Pure-Python helpers (no ROS): geometry, watchdog decisions, dock steering
    ├── house_cleaner_battery/    # battery_sim + battery_hw backends (same contract)
    ├── house_cleaner_docking/    # Scan-guided docking controller + /undock
    ├── house_cleaner_mission/    # House mission supervisor (coverage + battery + dock)
    ├── house_cleaner_warehouse/  # Warehouse AMR: stations/inventory (pure) + inspector + RFID sim
    └── house_cleaner_bringup/    # Launch files + config + worlds + models + scripts
        ├── CMakeLists.txt        # Install launch/config/worlds/models/scripts
        ├── package.xml           # Package dependencies
        ├── config/
        │   ├── nav2_params.yaml           # Nav2 + collision_monitor params
        │   ├── slam_toolbox_gazebo_params.yaml  # SLAM parameters
        │   ├── burger_bridge.yaml         # Gazebo-ROS bridge config
        │   └── house_cleaning.rviz       # RViz2 display config
        ├── launch/
        │   ├── house_cleaning.launch.py  # House stack (mode:=sim|real)
        │   ├── warehouse_cleaning.launch.py  # Warehouse AMR stack (same core, swapped mission)
        │   ├── gazebo_house_cleaning.launch.py  # Gazebo world + burger + bridge
        │   ├── foxglove_bridge.launch.py   # Foxglove bridge
        │   ├── rviz2.launch.py            # RViz2 visualization
        │   └── teleop.launch.py           # Teleop control
        ├── worlds/
        │   └── house_room.world           # Gazebo world
        ├── models/
        │   └── wall/                      # Wall model
        └── scripts/
            ├── battery_monitor.py        # Terminal battery display
            └── kill_house_cleaner.sh     # Cleanup script
```

---

## Troubleshooting

### Common Issues

| Symptom | Cause | Fix |
|---------|-------|-----|
| `qt.qpa.xcb: could not connect to display` | Display socket/xauth not forwarded | Use `./run_docker.sh` (auto X11/Wayland forwarding, no `xhost +`) |
| `OpenGL 3.3 is not supported` | GPU driver issue in container | `LIBGL_ALWAYS_SOFTWARE=1` is set by default in run_docker.sh |
| `controller_server crashes` | MPPI visualization | Set `visualize: false` in nav2_params.yaml (already default) |
| `ros2 command not found` | Environment not sourced | Run `source env.sh` |
| `Supervisor times out on /map` | SLAM slow to initialize | Wait up to 120s for first map |
| Foxglove won't connect | Port 8765 blocked | Check `docker ps` for port mapping |

### Debug Commands

```bash
# Check topic list
ros2 topic list | grep -E '/(cmd_vel|map|scan|odom|tf|battery_state)'

# Check lifecycle states
ros2 lifecycle get /slam_toolbox        # expect "active"
ros2 lifecycle get /controller_server   # expect "active"

# View node graph
ros2 node list

# Check TF tree
ros2 run tf2_tools view_frames
```

### Logs

```bash
# Docker logs
docker logs -f $CONTAINER_NAME

# Enter container for debugging
docker exec -it $CONTAINER_NAME bash
```

---

## Real Robot Deployment

The stack is structured for a real TurtleBot3 Burger out of the box.  The
same `house_cleaning.launch.py` drives it with `mode:=real` — SLAM / Nav2
are replaced by map_server + AMCL localization, and the battery backend swaps
from `battery_sim` to `battery_hw`.

> **Note:** `mode:=real` expects the TurtleBot3 bringup driver (OpenCR, LDS)
> to publish `/odom`, `/scan`, `/joint_states`, etc. on the robot, or via the
> host `turtlebot3_bringup` package (add it to the Dockerfile when you go
> physical).  Custom dock wiring: see below.

1. **Save the SLAM map from the sim:**
   ```bash
   ros2 run nav2_map_server map_saver_cli -f /tmp/house_map
   ```

2. **Run on hardware (localize on the saved map):**
   ```bash
   # Not yet implemented: real-mode substitution of map_server/AMCL and the
   # TurtleBot3 driver nodes is stubbed in house_cleaning.launch.py (mode:=real).
   ros2 launch house_cleaner_bringup house_cleaning.launch.py mode:=real
   ```

**Custom dock (hardware) contract** used by `battery_hw` and the mission
supervisor:

| Topic | Type | Description |
|-------|------|-------------|
| `/dock/seated` (in) | std_msgs/Bool | Robot physically seated (also published by docking_controller) |
| `/dock/current` (in) | std_msgs/Float64 | Analog charge-current input (A) |
| `/dock/fault` (in) | std_msgs/Bool | Dock fault detection |
| `/battery_state_opencr` (in) | sensor_msgs/BatteryState | Raw OpenCR/BMS battery stream |
| `/battery_state` (out) | sensor_msgs/BatteryState | Supervisor-facing battery telemetry |
| `/dock/state` (out) | house_cleaner_msgs/DockState | seat + charge + fault state machine |
| `/dock/command` (in) | house_cleaner_msgs/DockCommand | `CMD_START/STOP/FAULT` from supervisor |

Wire these into whatever dock hardware you use (GPIO expander, I2C bridge,
or the OpenCR); the supervisor only ever reads `/battery_state`, sends
`/dock/command`, and waits on `/creep_to_dock` + `/undock`.

---

## Development

Host-side checks (no ROS/Gazebo needed; tooling via `uv`, config in
`ruff.toml`):

```bash
make lint     # ruff: bug classes (dead imports, blind excepts, ...)
make test     # pure-logic suites (house_cleaner_core, warehouse) + py_compile on all .py
```

Rules that keep this codebase testable:

- **Pure logic in `house_cleaner_core`** (geometry, watchdog/abort
  decisions, dock steering) — ROS-free and unit-tested without a graph;
  nodes stay thin wrappers that gather state and act.
- **One contract per backend**: `battery_sim`/`battery_hw` publish the
  same topics; the RFID reader (sim now, hardware later) the same
  service — supervisors never branch on sim-vs-real.
- **Honest exit codes**: partial missions/failures exit non-zero with a
  `FAILED` log line; never report success on a skipped dock/station.
- **Portability by construction**: nothing hardcodes a distro, username,
  or absolute path — `ros-distro.sh` is the single source of truth
  (export `ROS_DISTRO` to override); `src/` is bind-mounted so
  config/launch/Python edits need no rebuild.

See `AGENTS.md` for the full working conventions and `CONTEXT.md` for the
measured session ledger (root causes, what was verified and how).

---

## Contributing

Contributions are welcome! Please follow these steps:

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

### Development Guidelines

- Follow ROS2 coding standards
- Add comments to all code
- Test in Docker before pushing
- Update documentation for new features

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

## Acknowledgments

- [ROS2](https://docs.ros.org/) - Robot Operating System
- [Nav2](https://docs.nav2.org/) - Navigation2 Stack
- [Gazebo](https://gazebosim.org/) - Robotics Simulator
- [Foxglove](https://foxglove.dev/) - Robotics Visualization
- [TurtleBot3](https://www.robotis.us/turtlebot-3/) - Robot Platform
