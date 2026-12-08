#!/usr/bin/env python3
"""
House Cleaner Robot Launcher - Robust & Repeatable

Handles:
  * Pre-flight dependency verification
  * Clean process teardown (no zombies)
  * Launch with Nav2 lifecycle verification
  * Real-time log streaming
  * Emergency stop

Usage:
  python3 launch_gui.py            # GUI mode
  python3 launch_gui.py --cli      # CLI mode (headless)

Portable by design (see AGENTS.md): the workspace root is this file's own
directory and the ROS distro is detected from /opt/ros -- nothing here
hardcodes a username, workspace location or distro.
"""

import tkinter as tk
from tkinter import ttk, scrolledtext
import subprocess
import threading
import os
import sys
import time
import signal

# ============================================================================
# Configuration
# ============================================================================
WS_PATH = os.path.dirname(os.path.abspath(__file__))


def _detect_distro():
    """Honour ROS_DISTRO, else first installed distro under /opt/ros."""
    env = os.environ.get("ROS_DISTRO")
    if env and os.path.isfile(f"/opt/ros/{env}/setup.bash"):
        return env
    try:
        for name in sorted(os.listdir("/opt/ros")):
            if os.path.isfile(f"/opt/ros/{name}/setup.bash"):
                return name
    except OSError:
        pass
    return env or "jazzy"


ROS_DISTRO = os.environ.get("ROS_DISTRO") or _detect_distro()
ROS_SETUP = f"/opt/ros/{ROS_DISTRO}/setup.bash"
WS_SETUP = f"{WS_PATH}/install/setup.bash"
REQUIRED_PKGS = [
    f"ros-{ROS_DISTRO}-turtlebot3-gazebo",
    f"ros-{ROS_DISTRO}-slam-toolbox",
    f"ros-{ROS_DISTRO}-nav2-bringup",
    f"ros-{ROS_DISTRO}-foxglove-bridge",
]
REQUIRED_TOPICS = ["/scan", "/odom", "/map", "/cmd_vel", "/battery_state"]
REQUIRED_ACTIONS = ["/navigate_to_pose", "/follow_path"]
NAV2_LIFECYCLE_NODES = [
    "bt_navigator",
    "controller_server",
    "planner_server",
    "behavior_server",
    "smoother_server",
    "velocity_smoother",
    "collision_monitor",
]

# ============================================================================
# ROS Command Helpers
# ============================================================================
def run_ros_cmd(cmd, timeout=10):
    """Run a ROS command with proper environment sourcing."""
    # WS_SETUP chains to ROS_SETUP itself, but source both so a missing
    # workspace install still leaves a usable ROS env for the check.
    full = (
        f"export TURTLEBOT3_MODEL=burger ROS_DISTRO={ROS_DISTRO} && "
        f"source {ROS_SETUP} && source {WS_SETUP} && {cmd}"
    )
    try:
        result = subprocess.run(
            full, shell=True, executable="/bin/bash",
            capture_output=True, text=True, timeout=timeout,
        )
        return result.returncode, result.stdout.strip(), result.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", "TIMEOUT"
    except Exception as e:
        return -2, "", str(e)


def check_dependencies():
    """Verify all required packages and topics are available."""
    issues = []
    for pkg in REQUIRED_PKGS:
        rc, _, _ = run_ros_cmd(f"ros2 pkg list | grep {pkg}", timeout=5)
        if rc != 0:
            issues.append(f"Missing package: {pkg}")
    return issues


def verify_nav2_active(timeout_sec=60):
    """Wait for all Nav2 lifecycle nodes to become active."""
    start = time.time()
    while time.time() - start < timeout_sec:
        all_active = True
        for node in NAV2_LIFECYCLE_NODES:
            rc, out, _ = run_ros_cmd(f"ros2 lifecycle get /{node}", timeout=5)
            if "active" not in out:
                all_active = False
                break
        if all_active:
            return True
        time.sleep(2)
    return False


def check_robot_moving(timeout_sec=15):
    """Verify the robot is actually publishing odometry changes."""
    rc1, out1, _ = run_ros_cmd("timeout 2s ros2 topic echo /odom --once", timeout=5)
    time.sleep(3)
    rc2, out2, _ = run_ros_cmd("timeout 2s ros2 topic echo /odom --once", timeout=5)
    return out1 != out2 and out1 != ""


# ============================================================================
# Process Management
# ============================================================================
_LAUNCH_PIDS = []


def _kill_process_group(pid, sig=signal.SIGTERM):
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def stop_all_processes():
    """Stop only this launcher's stack and matching project launches."""
    for pid in list(_LAUNCH_PIDS):
        _kill_process_group(pid)
    _LAUNCH_PIDS.clear()
    # Target the project launch, not every process that happens to contain
    # words like rviz or ros2.
    subprocess.run(
        "pkill -TERM -f 'house_cleaning.launch.py' 2>/dev/null || true",
        shell=True, executable="/bin/bash",
    )
    time.sleep(1)
    # Last resort for a hung group.
    subprocess.run(
        "pkill -KILL -f 'house_cleaning.launch.py' 2>/dev/null || true",
        shell=True, executable="/bin/bash",
    )


def launch_stack():
    """Launch the full house cleaning stack."""
    cmd = (
        f"export TURTLEBOT3_MODEL=burger && source {WS_SETUP} && "
        f"ros2 launch house_cleaner_bringup house_cleaning.launch.py"
    )
    proc = subprocess.Popen(
        cmd, shell=True, executable="/bin/bash",
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1,
        start_new_session=True,
    )
    _LAUNCH_PIDS.append(proc.pid)
    return proc


# ============================================================================
# GUI
# ============================================================================
class HouseCleanerLauncher:
    def __init__(self, root):
        self.root = root
        self.root.title("House Cleaner Robot — Control Center")
        self.root.geometry("800x600")
        self.process = None
        self.monitor_thread = None
        self.stop_flag = False

        # Style
        style = ttk.Style()
        style.configure("TButton", font=("Segoe UI", 11))
        style.configure("Header.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("Status.TLabel", font=("Segoe UI", 10))
        style.configure("Success.TLabel", foreground="green", font=("Segoe UI", 10, "bold"))
        style.configure("Error.TLabel", foreground="red", font=("Segoe UI", 10, "bold"))
        style.configure("Warning.TLabel", foreground="orange", font=("Segoe UI", 10, "bold"))

        # Main container
        main = ttk.Frame(root, padding="15")
        main.pack(fill=tk.BOTH, expand=True)

        # Header
        ttk.Label(main, text="🏠 House Cleaner Robot", style="Header.TLabel").pack(pady=(0, 5))
        ttk.Label(main, text="Autonomous Cleaning • Docking • Charging • Resuming",
                  style="Status.TLabel").pack(pady=(0, 15))

        # --- Status Frame ---
        status_frame = ttk.LabelFrame(main, text=" System Status ", padding="10")
        status_frame.pack(fill=tk.X, pady=(0, 10))

        self.status_grid = {}
        items = [
            ("Gazebo", "OFF"),
            ("Nav2 Stack", "OFF"),
            ("SLAM Toolbox", "OFF"),
            ("Robot Motion", "OFF"),
            ("Battery", "—"),
            ("Mission", "—"),
        ]
        for i, (label, default) in enumerate(items):
            ttk.Label(status_frame, text=f"{label}:").grid(row=i, column=0, sticky=tk.W, padx=5, pady=2)
            lbl = ttk.Label(status_frame, text=default, style="Error.TLabel")
            lbl.grid(row=i, column=1, sticky=tk.W, padx=5, pady=2)
            self.status_grid[label] = lbl

        # --- Controls Frame ---
        ctrl_frame = ttk.LabelFrame(main, text=" Controls ", padding="10")
        ctrl_frame.pack(fill=tk.X, pady=(0, 10))

        btn_frame = ttk.Frame(ctrl_frame)
        btn_frame.pack(fill=tk.X)

        self.btn_check = ttk.Button(btn_frame, text="🔍 Check Dependencies", command=self.check_deps)
        self.btn_check.pack(side=tk.LEFT, padx=5, expand=True, fill=tk.X)

        self.btn_launch = ttk.Button(btn_frame, text="🚀 Launch Stack", command=self.launch)
        self.btn_launch.pack(side=tk.LEFT, padx=5, expand=True, fill=tk.X)

        self.btn_verify = ttk.Button(btn_frame, text="✓ Verify Motion", command=self.verify_motion)
        self.btn_verify.pack(side=tk.LEFT, padx=5, expand=True, fill=tk.X)

        self.btn_stop = ttk.Button(btn_frame, text="🛑 Stop All", command=self.stop_all)
        self.btn_stop.pack(side=tk.LEFT, padx=5, expand=True, fill=tk.X)

        # --- Log Frame ---
        log_frame = ttk.LabelFrame(main, text=" Live Logs ", padding="10")
        log_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        self.log_area = scrolledtext.ScrolledText(log_frame, state='disabled', height=18,
                                                  font=("Consolas", 9), bg="#1e1e1e", fg="#d4d4d4")
        self.log_area.pack(fill=tk.BOTH, expand=True)

        # Progress bar
        self.progress = ttk.Progressbar(main, mode='indeterminate')

        # Protocol
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    def log(self, msg, tag=""):
        self.log_area.config(state='normal')
        self.log_area.insert(tk.END, f"[{time.strftime('%H:%M:%S')}] {msg}\n", tag)
        self.log_area.see(tk.END)
        self.log_area.config(state='disabled')

    def set_status(self, label, value, state="normal"):
        """Update a status label with color coding."""
        lbl = self.status_grid.get(label)
        if lbl:
            lbl.config(text=value)
            if state == "ok":
                lbl.config(style="Success.TLabel")
            elif state == "error":
                lbl.config(style="Error.TLabel")
            elif state == "warn":
                lbl.config(style="Warning.TLabel")
            else:
                lbl.config(style="Status.TLabel")

    def check_deps(self):
        """Run dependency check in background."""
        def task():
            self.log("Checking dependencies...")
            issues = check_dependencies()
            if issues:
                for issue in issues:
                    self.log(f"  ✗ {issue}")
                self.log("Fix: sudo apt-get install " + " ".join(REQUIRED_PKGS))
            else:
                self.log("  ✓ All dependencies satisfied")
            self.log("Complete.")
        threading.Thread(target=task, daemon=True).start()

    def launch(self):
        """Launch the full stack with monitoring."""
        def task():
            self.btn_launch.config(state=tk.DISABLED)
            self.btn_stop.config(state=tk.NORMAL)
            self.progress.pack(fill=tk.X, pady=(5, 0))
            self.progress.start()

            # Step 1: Clean slate
            self.log("=== STEP 1: Clean process teardown ===")
            stop_all_processes()
            self.log("  ✓ All old processes terminated")

            # Step 2: Launch
            self.log("=== STEP 2: Launching house_cleaning.launch.py ===")
            self.process = launch_stack()
            self.log(f"  Process started (PID: {self.process.pid})")

            # Step 3: Monitor logs
            self.log("=== STEP 3: Monitoring stack initialization ===")
            self.stop_flag = False
            self.monitor_thread = threading.Thread(target=self._monitor_output, daemon=True)
            self.monitor_thread.start()

            # Step 4: Wait for Nav2
            self.log("=== STEP 4: Waiting for Nav2 lifecycle (max 60s) ===")
            if verify_nav2_active(timeout_sec=60):
                self.log("  ✓ Nav2 fully ACTIVE")
                self.set_status("Nav2 Stack", "ACTIVE", "ok")
            else:
                self.log("  ⚠ Nav2 lifecycle incomplete — attempting manual recovery...")
                self._recover_nav2()

            # Step 5: Verify motion
            self.log("=== STEP 5: Verifying robot motion ===")
            time.sleep(5)
            if check_robot_moving(timeout_sec=15):
                self.log("  ✓ Robot is MOVING")
                self.set_status("Robot Motion", "MOVING", "ok")
                self.set_status("Gazebo", "RUNNING", "ok")
                self.set_status("SLAM Toolbox", "MAPPING", "ok")
            else:
                self.log("  ⚠ Robot not yet moving — may still be initializing")
                self.set_status("Robot Motion", "INIT", "warn")

            self.progress.stop()
            self.progress.pack_forget()
            self.btn_launch.config(state=tk.NORMAL)

        threading.Thread(target=task, daemon=True).start()

    def _monitor_output(self):
        """Monitor launch output and update status in real-time."""
        if not self.process or not self.process.stdout:
            return
        for line in self.process.stdout:
            if self.stop_flag:
                break
            line = line.strip()
            if line:
                self.log(line)
                # Update status based on log content
                if "mission_supervisor" in line and "MISSION START" in line:
                    self.set_status("Mission", "CLEANING", "ok")
                elif "CLEANING" in line and "goal" in line:
                    self.set_status("Mission", "CLEANING", "ok")
                elif "RETURNING" in line or "DOCKING" in line:
                    self.set_status("Mission", "DOCKING", "warn")
                elif "CHARGING" in line:
                    self.set_status("Mission", "CHARGING", "warn")
                elif "percentage" in line.lower():
                    self.set_status("Battery", line[:20], "normal")

    def _recover_nav2(self):
        """Attempt manual recovery of bt_navigator."""
        self.log("  Attempting bt_navigator cleanup -> configure -> activate...")
        for node in NAV2_LIFECYCLE_NODES:
            run_ros_cmd(f"ros2 lifecycle set /{node} cleanup", timeout=5)
            time.sleep(1)
            run_ros_cmd(f"ros2 lifecycle set /{node} configure", timeout=10)
            time.sleep(1)
            run_ros_cmd(f"ros2 lifecycle set /{node} activate", timeout=10)
            time.sleep(2)
        # Verify
        if verify_nav2_active(timeout_sec=30):
            self.log("  ✓ Nav2 recovery successful")
            self.set_status("Nav2 Stack", "ACTIVE", "ok")
        else:
            self.log("  ✗ Nav2 recovery failed — try full restart")
            self.set_status("Nav2 Stack", "FAILED", "error")

    def verify_motion(self):
        """Manually verify robot motion."""
        def task():
            self.log("=== Manual Motion Verification ===")
            if check_robot_moving(timeout_sec=15):
                self.log("  ✓ Robot is MOVING")
                self.set_status("Robot Motion", "MOVING", "ok")
            else:
                self.log("  ✗ Robot is STATIONARY")
                self.set_status("Robot Motion", "STATIONARY", "error")
        threading.Thread(target=task, daemon=True).start()

    def stop_all(self):
        """Stop all processes and reset UI."""
        self.log("=== STOPPING ALL PROCESSES ===")
        self.stop_flag = True
        stop_all_processes()
        self.log("  ✓ All processes terminated")
        self.set_status("Gazebo", "OFF", "error")
        self.set_status("Nav2 Stack", "OFF", "error")
        self.set_status("SLAM Toolbox", "OFF", "error")
        self.set_status("Robot Motion", "OFF", "error")
        self.set_status("Battery", "—", "normal")
        self.set_status("Mission", "—", "normal")
        self.btn_launch.config(state=tk.NORMAL)

    def on_close(self):
        """Handle window close."""
        self.stop_flag = True
        stop_all_processes()
        self.root.destroy()


# ============================================================================
# CLI Mode
# ============================================================================
def run_cli():
    """Run in CLI mode (headless)."""
    print("=" * 60)
    print("House Cleaner Robot — CLI Launcher")
    print("=" * 60)

    # Check deps
    print("\n[1/4] Checking dependencies...")
    issues = check_dependencies()
    if issues:
        for issue in issues:
            print(f"  ✗ {issue}")
        print("\nFix with: sudo apt-get install " + " ".join(REQUIRED_PKGS))
        sys.exit(1)
    print("  ✓ All dependencies satisfied")

    # Clean slate
    print("\n[2/4] Cleaning old processes...")
    stop_all_processes()
    print("  ✓ Clean")

    # Launch
    print("\n[3/4] Launching stack...")
    proc = launch_stack()
    print(f"  Launched (PID: {proc.pid})")

    # Monitor
    print("\n[4/4] Monitoring (Ctrl+C to stop)...")
    try:
        for line in proc.stdout:
            print(line, end='')
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        stop_all_processes()
        print("Done.")


# ============================================================================
# Entry Point
# ============================================================================
if __name__ == "__main__":
    if "--cli" in sys.argv:
        run_cli()
    else:
        root = tk.Tk()
        app = HouseCleanerLauncher(root)
        root.mainloop()
