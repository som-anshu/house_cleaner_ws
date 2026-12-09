#!/usr/bin/env bash
# foxglove_remote.sh -- make the Foxglove bridge reachable from any device.
#
# The bridge is a WebSocket server on port 8765 (not a web page). Three ways in:
#   LAN      ws://<host-LAN-IP>:8765          same Wi-Fi/LAN, Foxglove app
#   Browser  https://app.foxglove.dev/?ds=foxglove-websocket&ds.url=wss://...
#            any device, any network (one-time free Foxglove sign-in per
#            browser; the deep link survives it via returnTo=)
#   Private  wss://<host>.<tailnet>.ts.net   persistent, tailnet devices only,
#            after `tailscale up` + `tailscale serve` (see footer this prints)
#
# The first two need no account on this host: a Cloudflare quick tunnel
# (cloudflared, no login) publishes wss://<random>.trycloudflare.com ->
# http://localhost:8765. The URL changes every restart. The bridge itself
# is read-only (launch files set capabilities=[connectionGraph, assets]
# and deny-all publish/service/param whitelists), so an anonymous remote
# client can view topics but cannot publish or call services.
#
# Usage: ./foxglove_remote.sh [--status | --stop]
#   --status  only verify handshakes + print current links
#   --stop    stop the cloudflared tunnel

set -u
cd "$(dirname "$0")"
MODE="${1:---run}"
LOG=/tmp/opencode/foxglove_tunnel.log
mkdir -p "$(dirname "$LOG")"

handshake() {  # $1 = http(s)://host[:port] of the bridge endpoint
  curl --http1.1 -s -m 8 -o /dev/null -w '%{http_code}' "$1" \
    -H 'Connection: Upgrade' -H 'Upgrade: websocket' \
    -H 'Sec-WebSocket-Version: 13' \
    -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' \
    -H 'Sec-WebSocket-Protocol: foxglove.sdk.v1' 2>/dev/null
}

lan_ip() { ip -4 route get 1.1.1.1 2>/dev/null | grep -oE 'src [0-9.]+' | awk '{print $2}'; }

if [ "$MODE" = "--stop" ]; then
  pkill -x cloudflared && echo "tunnel stopped" || echo "no tunnel running"
  exit 0
fi

# --- 0. bridge reachable locally / on LAN? ---------------------------------
code_local="$(handshake http://localhost:8765)"
if [ "$code_local" != 101 ]; then
  echo "!! bridge not answering on localhost:8765 (HTTP $code_local)."
  echo "   Start the stack first:  ./run_all.sh"
  exit 1
fi
echo "[OK] bridge handshake on ws://localhost:8765 (HTTP 101)"
LAN_IP="$(lan_ip)"
[ -n "$LAN_IP" ] && [ "$(handshake "http://$LAN_IP:8765")" = 101 ] \
  && echo "[OK] bridge handshake on ws://$LAN_IP:8765 (LAN)"

# --- 1. cloudflare quick tunnel -> wss:// -----------------------------------
CF="$(command -v cloudflared || true)"
[ -z "$CF" ] && [ -x "$HOME/.local/bin/cloudflared" ] && CF="$HOME/.local/bin/cloudflared"
if [ -z "$CF" ]; then
  echo "==> downloading cloudflared to ~/.local/bin (no sudo, no account)"
  mkdir -p "$HOME/.local/bin"
  curl -sL -m 180 https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 \
    -o "$HOME/.local/bin/cloudflared" && chmod +x "$HOME/.local/bin/cloudflared"
  CF="$HOME/.local/bin/cloudflared"
fi

tunnel_url() { grep -oE 'https://[a-z0-9.-]+\.trycloudflare\.com' "$LOG" 2>/dev/null | head -n1; }

if ! pgrep -x cloudflared >/dev/null 2>&1; then
  if [ "$MODE" = "--status" ]; then echo "!! no tunnel running (run without --status)"; exit 1; fi
  echo "==> starting cloudflared quick tunnel -> http://localhost:8765"
  nohup "$CF" tunnel --url http://localhost:8765 --no-autoupdate > "$LOG" 2>&1 &
  for _ in $(seq 1 30); do [ -n "$(tunnel_url)" ] && break; sleep 2; done
fi
TURL="$(tunnel_url)"
[ -z "$TURL" ] && { echo "!! tunnel gave no URL; see $LOG"; exit 1; }
WSS="wss://${TURL#https://}"

if [ "$(handshake "$TURL")" = 101 ]; then
  echo "[OK] tunnel handshake on $WSS (HTTP 101 via Cloudflare edge)"
else
  echo "!! tunnel not answering yet ($WSS) -- retry in a few seconds"
fi

# --- 2. links + QR -----------------------------------------------------------
ENC="$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1],safe=""))' "$WSS")"
BROWSER_LINK="https://app.foxglove.dev/?ds=foxglove-websocket&ds.url=$ENC"
cat <<EOF

Any-device access (bridge is READ-ONLY to remote clients):
  Same Wi-Fi, Foxglove app : ws://$LAN_IP:8765
  Browser, anywhere        : $BROWSER_LINK
  Direct wss (app/manual)  : $WSS

  1. Open the browser link on the device (phone/laptop/tablet).
  2. Foxglove asks for a one-time free sign-in (Google/Microsoft/email);
     the link survives it and connects automatically afterwards.
  3. Import src/house_cleaner_bringup/config/foxglove_layout.json via
     Layouts -> Import from file (layout may already be remembered
     per browser account).
EOF
if command -v qrencode >/dev/null 2>&1; then
  echo "Scan to open the browser link on a phone:"
  qrencode -t ANSIUTF8 "$BROWSER_LINK"
fi

# --- 3. persistent private option: Tailscale Serve --------------------------
if command -v tailscale >/dev/null 2>&1; then
  if tailscale status >/dev/null 2>&1; then
    fqdn="$(tailscale status --json 2>/dev/null | python3 -c 'import sys,json;print(json.load(sys.stdin).get("Self",{}).get("DNSName","").rstrip("."))' 2>/dev/null)"
    if [ -n "$fqdn" ]; then
      if tailscale serve status 2>/dev/null | grep -q "https"; then
        ts_enc="$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1],safe=""))' "wss://$fqdn")"
        echo "Tailscale Serve ACTIVE (persistent, tailnet devices only):"
        echo "  wss://$fqdn"
        echo "  Browser (device must be on your tailnet): https://app.foxglove.dev/?ds=foxglove-websocket&ds.url=$ts_enc"
      else
        echo "Tailscale logged in, Serve not published yet:"
        echo "  sudo tailscale serve --bg --https=443 http://localhost:8765  # then wss://$fqdn"
        echo "  First time only, the serve command prints an enable-Serve link:"
        echo "  open it once (admin console toggle for this node), then re-run."
      fi
    fi
  else
    login_url="$(tailscale status 2>&1 | grep -oE 'https://login\.tailscale\.com/[A-Za-z0-9/]+' | head -n1)"
    echo "Tailscale not logged in. Persistent private access:"
    echo "  1. Sign in:  $login_url   (or: sudo tailscale up --hostname=sayu)"
    echo "  2. Publish:  sudo tailscale serve --bg --https=443 http://localhost:8765"
    echo "  3. Devices on your tailnet then use wss://<this-host>.<tailnet>.ts.net"
  fi
fi
echo "Tunnel log: $LOG   Stop tunnel: ./foxglove_remote.sh --stop"
