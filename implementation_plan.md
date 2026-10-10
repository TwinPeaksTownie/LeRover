# Refactored Rover Implementation Plan

## 1. Joy-Con App Overhaul (`pi4b/apps/joycon_app/controller.py`)
- **Debouncing:** Implement strict time-based debouncing for button polling (e.g., require a minimum delta of 0.2s between discrete press registrations).
- **HID Protocol Parsing:** Explicitly check the HID report ID. Parse byte structures conditionally for Standard Full Mode (`0x30`) and provide a fallback parser for Simple HID Mode (`0x3F`).
- **Dynamic Calibration:** Assign a button combination (e.g., the `-` button) to trigger a dynamic zero-angle calibration, capturing current stick values as the new center offsets.
- **Lock Management & Network Dispatch:** 
  - Stop continuous 60Hz HTTP spam. Only dispatch API requests when the analog stick states change beyond a noise threshold or when specific buttons are pressed.
  - Hold the daemon's AppManager lock only while active teleoperation (triggers/sticks) is engaged. Release the lock and zero out motors when returning to idle.

## 2. API Contract Alignment
- Rather than bloating the backend daemon with bespoke UI endpoints, we will refactor `pi4b/touchscreen/static/js/api.js` to match the new deterministic REST endpoints exposed by the daemon (e.g., adapting to `/api/apps/` and `/api/motors/`).

## 3. Configuration Hardening
- Audit `drivetrain_backend.py` and `servo_backend.py`. Ensure all hardware configuration accesses (e.g., bounds, pins, limits) use strict bracket indexing (`config["key"]`).
- Remove any `.get(key, default)` silent fallbacks for hardware constraints so the daemon crashes immediately (`KeyError`) if the JSON config is malformed or missing.
