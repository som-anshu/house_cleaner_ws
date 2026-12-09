#!/usr/bin/env bash
# =============================================================================
# launch_container_terminal.sh - open a NEW TERMINAL inside the running stack
# =============================================================================
# Opens a fresh terminal window whose shell is already `docker exec`'d INTO
# the running house_cleaner container, with the ROS environment sourced and
# the working directory at /workspace -- so `ros2 topic echo`, `ros2 param`,
# lifecycle checks etc. just work, no copy-pasting docker commands.
#
# Usage:
#   ./launch_container_terminal.sh              # interactive shell in container
#   ./launch_container_terminal.sh <cmd...>     # run <cmd> in the container, then shell
#       e.g. ./launch_container_terminal.sh ros2 topic list
#       e.g. ./launch_container_terminal.sh ros2 lifecycle get /bt_navigator
#   ./launch_container_terminal.sh --check      # verify the setup, don't open anything
#
# The container name/distro come from ros-distro.sh (same as every other
# script here): export ROS_DISTRO to target a different stack.
#
# Terminal selection: $TERMINAL if set, else first found of
#   gnome-terminal kgx kitty alacritty wezterm konsole xfce4-terminal xterm
# If none exists (SSH/headless), the exec runs in the CURRENT terminal.
# =============================================================================
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$DIR/ros-distro.sh"

NAME="${CONTAINER_NAME:-house_cleaner_${ROS_DISTRO}}"

# --- Preflight ---------------------------------------------------------------
fail() { echo "ERROR: $*" >&2; exit 1; }

command -v docker >/dev/null 2>&1 || fail "docker not found in PATH"
docker info >/dev/null 2>&1 || fail "Docker daemon not reachable (start it: sudo systemctl start docker)"

if ! docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$NAME"; then
  echo "Container '$NAME' is not running. Looking for any house_cleaner container..." >&2
  ALT="$(docker ps --format '{{.Names}}' 2>/dev/null | grep '^house_cleaner' | head -1 || true)"
  if [ -n "${ALT:-}" ]; then
    NAME="$ALT"
    echo "  -> using running container '$NAME' instead (export CONTAINER_NAME to pin one)" >&2
  else
    fail "no running house_cleaner container. Start the stack first: ./run_all.sh"
  fi
fi

# --- Modes -------------------------------------------------------------------
if [ "${1:-}" = "--check" ]; then
  echo "container:  $NAME (running)"
  echo "distro:     $ROS_DISTRO"
  echo "terminal:   ${TERMINAL:-<auto-detect>}"
  docker exec "$NAME" bash -lc '. /opt/ros/'"$ROS_DISTRO"'/setup.bash >/dev/null 2>&1; . /workspace/install/setup.bash >/dev/null 2>&1; echo "ros2:       $(command -v ros2 || echo MISSING)"; echo "workspace:  $(pwd)"'
  exit 0
fi

# Optional first argument(s): a command to run before dropping to the shell
# (e.g. `./launch_container_terminal.sh ros2 topic list`). Everything after
# the script name is passed through verbatim.
EXTRA=""
if [ $# -gt 0 ]; then
  EXTRA=" $*;"
fi

DOCKER_FLAGS="-it"
# No TTY on stdin (piped/CI): -t would fail, and in a GUI terminal there
# is always a TTY. The fallback path below drops -t when needed.
if [ ! -t 0 ]; then DOCKER_FLAGS="-i"; fi

EXEC_CMD="docker exec $DOCKER_FLAGS -w /workspace $NAME bash -lc '. /opt/ros/${ROS_DISTRO}/setup.bash >/dev/null 2>&1; . /workspace/install/setup.bash >/dev/null 2>&1; echo \"=== inside container $NAME (ROS_DISTRO=${ROS_DISTRO}) ===\";${EXTRA} PS1=\"[container] \\\\w\\\\\$ \" exec bash -l'"

pick_terminal() {
  if [ -n "${TERMINAL:-}" ] && command -v "$TERMINAL" >/dev/null 2>&1; then
    echo "$TERMINAL"; return 0
  fi
  for t in gnome-terminal kgx kitty alacritty wezterm konsole xfce4-terminal xterm; do
    if command -v "$t" >/dev/null 2>&1; then echo "$t"; return 0; fi
  done
  return 1
}

TERM_BIN="$(pick_terminal || true)"

if [ -n "$TERM_BIN" ]; then
  case "$TERM_BIN" in
    gnome-terminal|kgx)
      exec "$TERM_BIN" --title="container: $NAME" -- bash -lc "$EXEC_CMD; echo; echo '[shell exited]'; read -r -n1 -p 'Press any key to close...' || true" ;;
    kitty)
      exec "$TERM_BIN" --title="container: $NAME" bash -lc "$EXEC_CMD; echo; echo '[shell exited]'; read -r -n1 -p 'Press any key to close...' || true" ;;
    alacritty)
      exec "$TERM_BIN" --title "container: $NAME" -e bash -lc "$EXEC_CMD; echo; echo '[shell exited]'; read -r -n1 -p 'Press any key to close...' || true" ;;
    wezterm)
      exec "$TERM_BIN" start --title="container: $NAME" bash -lc "$EXEC_CMD" ;;
    konsole|xfce4-terminal)
      exec "$TERM_BIN" --hold -e bash -lc "$EXEC_CMD" ;;
    xterm)
      exec "$TERM_BIN" -T "container: $NAME" -e bash -lc "$EXEC_CMD; echo; echo '[shell exited]'; read -r -n1 -p 'Press any key to close...' || true" ;;
    *)
      exec "$TERM_BIN" bash -lc "$EXEC_CMD" ;;
  esac
else
  echo "No GUI terminal found ($TERMINAL unset, none of gnome-terminal/kitty/alacritty/wezterm/konsole/xterm present)." >&2
  echo "Running in the current terminal instead." >&2
  # shellcheck disable=SC2086  # word-splitting intentional: $EXEC_CMD is a command string
  exec bash -lc "$EXEC_CMD"
fi
