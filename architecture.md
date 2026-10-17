# Refactored Rover Architecture

## The Core Philosophy: Two-Process Boundary & Single Hardware Lock
1. **The Daemon**: `pi4b/daemon/backend.py` is the only file that touches `/dev/ttyACM0` and runs the deterministic 50 Hz loop.
2. **The Applications**: Any UI, Joy-Con logic, or audio processing (like `beat_bandit`) runs as a separate process and communicates strictly over REST/ZMQ.
3. **Configuration is Law**: No Python `.get()` fallbacks. All limits are loaded via `config/*.json`.

## Directory Structure
```text
├── config/                     # Configuration files (network, hardware limits)
│   └── network_config.json     # Single source of truth for deployment paths and ports
├── systemd_services/           # OS MANIFESTS (Previously misleadingly named 'deploy/')
│   ├── setup_joycond.sh        # Bash script to install joycond dependencies
│   └── systemd/                # The actual .service templates (MUST be manually copied to /etc/systemd/system)
│       ├── backend.service     # WorkingDirectory=/home/carson/refactored_rover/pi4b/daemon
│       ├── touchscreen.service 
│       ├── joycon-service.service
│       └── vosk-server.service # Standby ASR daemon (WorkingDirectory=/home/carson/refactored_rover)
├── firmware/                   # Firmware code for the rover chassis
├── tools/                      # Execution tools
│   ├── deploy_to_pi.py         # The deployment script CLI wrapper
│   └── pi_utils/               # Modularized utilities for SSH, SFTP, and Systemctl orchestration
├── tests/                      # Validation Suite
│   ├── test_app_manager.py
│   ├── test_audio_isolation.py # Verifies mutual exclusion in the A/V stack
│   ├── test_drivetrain_math.py
│   └── test_joycon_modes.py    # Verifies explicit HID mode parsing and debouncing
├── pi4b/                       # ON-ROBOT CODEBASE (Deployed to /home/carson/refactored_rover/pi4b)
│   ├── daemon/                 # THE HARDWARE DAEMON (Runs as backend.service on Port 8085)
│   │   ├── main.py             # Process entry point
│   │   ├── backend.py          # Unified RobotBackend: owns /dev/ttyACM0, runs 50 Hz loop
│   │   ├── app_manager.py      
│   │   ├── power_manager.py    # Manages hardware power states
│   │   ├── network_resolver.py # Handles connectivity logic
│   │   └── routers/            # FastAPI REST endpoints
│   │       ├── media.py        # Exposes /api/microphone/stream
│   │       ├── motors.py       # Exposes /api/motor/multi_servo
│   │       └── system.py       
│   ├── media/                  # ALSA/A/V Hardware Interfaces
│   │   ├── audio_capture.py
│   │   └── audio_player.py
│   ├── motion/                 # High-Level Choreography Synthesis
│   │   ├── compiler.py
│   │   ├── player.py
│   │   └── sequences/          # Pre-compiled JSON choreographies
│   ├── touchscreen/            # KIOSK UI (Runs as touchscreen.service on Port 8082)
│   │   └── server.py           # Web server serving HTML/JS/CSS to Chromium
│   └── apps/                   # CLIENT APPLICATIONS (Decoupled from hardware)
│       ├── beat_bandit/        # Audio-reactive choreography app
│       │   ├── app.py
│       │   └── api_client.py   # REST Client for /api/motor/multi_servo dispatch
│       ├── joycon_app/         # Bluetooth HID daemon (Runs as joycon_app.service)
│       ├── listener_app/
│       └── teleop_app/
```
