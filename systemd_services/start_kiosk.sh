#!/bin/bash
export XDG_RUNTIME_DIR=/run/user/1000
export WAYLAND_DISPLAY=wayland-0
export DISPLAY=:0
export XCURSOR_THEME=PiXtrix
export XCURSOR_SIZE=24

wlr-randr --output HDMI-A-1 --transform 90 2>/dev/null || true

pkill -9 -f wf-panel-pi 2>/dev/null || true
pkill -9 -f chromium 2>/dev/null || true
sleep 1

TOUCH_URL=$(python3 -c 'import json; cfg = json.load(open("/home/carson/refactored_rover/config/network_config.json"))["endpoints"]["touch_ui"]; print("http://" + str(cfg["host"]) + ":" + str(cfg["port"]) + "/")')
BROWSER_BIN=$(command -v chromium || command -v chromium-browser)
exec "$BROWSER_BIN" --password-store=basic --no-first-run --ozone-platform=wayland --touch-events=enabled --kiosk --start-fullscreen --start-maximized --noerrdialogs --disable-infobars --disable-pinch --overscroll-history-navigation=0 --check-for-update-interval=31536000 "$TOUCH_URL"
