# Refactored Rover Architecture

This document outlines the target decoupled architecture for the rover. It strictly adheres to the Two-Process Model (Hardware Daemon vs. UI/Apps) and relies on REST/ZMQ for inter-process communication.

```text
refactored_rover/               # Root Repository
├── config/                     # UNIVERSAL JSON STORAGE (Single source of truth on disk)
│   ├── audio_files.json        # Acoustic event-to-WAV mappings
│   ├── follower.json           # Joint calibration limits 
│   ├── network_config.json     # Port allocations
│   └── rover_config.json       # Wheel drive parameters
│
├── firmware/                   # MICROCONTROLLER CODE
│   └── kb2040/                 # CircuitPython/MicroPython logic for the aux board
│       ├── boot.py
│       └── code.py
│
├── pi4b/                       # FOLLOWER / MASTER CONTROLLER NODE
│   ├── daemon/                 # THE HARDWARE DAEMON (Runs as backend.service on Port 8085)
│   │   ├── main.py             # Process entry point
│   │   ├── backend.py          # RobotBackend: owns /dev/ttyACM0, runs 50 Hz loop
│   │   ├── app_manager.py      # Coordinates active/idle application exclusivity
│   │   └── routers/            # FastAPI REST endpoints
│   │       ├── motors.py       
│   │       ├── apps.py         
│   │       └── media.py       
│   │
│   ├── touchscreen/            # THE TOUCHSCREEN UI (Runs as touchscreen.service on Port 8082)
│   │   ├── server.py           # Pure HTTP reverse proxy server 
│   │   └── static/             # Kiosk web assets (HTML, CSS, JS)
│   │
│   ├── media/                  # LOW-LEVEL A/V HARDWARE & STREAMING
│   │   ├── audio_player.py     # paplay / ALSA playback engine 
│   │   ├── audio_capture.py    # parecord microphone engine & hardware lock
│   │   └── camera_streamer.py  # HTTP MJPEG streaming
│   │
│   ├── motion/                 # MOTION SYNTHESIS & PLAYBACK ENGINE
│   │   ├── compiler.py         # Choreography compiler
│   │   └── player.py           # 50 Hz trajectory dispatch
│   │
│   ├── utils/                  # SHARED MATH & ABSTRACTIONS
│   │   └── math.py             # Normalized percentage clamping & coordinate transforms
│   │
│   └── apps/                   # MODULAR ROBOT APPLICATIONS (Isolated from Daemon)
│       ├── teleop_app/         # ZMQ ingest -> 50 Hz follower dispatch
│       ├── beat_bandit/        # Live dance sync with audio playback
│       ├── joycon_app/         # Nintendo Switch handheld teleoperation
│       │   ├── joycon_driver.py# Bluetooth HID driver
│       │   └── controller.py   # Debouncer & Standard 0x30 / Simple 0x3F parser
│       └── listener_app/       # Acoustic clicker pose-teaching
│
├── mac_mini/                   # LEADER ARM & NEURAL PROCESSING NODE
│   ├── telemetry_host/         # Port 8086 API for leader arm
│   └── audio_analysis/         # Neural audio processing server
│
├── deploy/                     # DEPLOYMENT MANIFESTS
│   └── systemd/                # .service files (backend.service, touchscreen.service)
│
├── tests/                      # AUTOMATED VERIFICATION SUITE
│   ├── test_joycon_modes.py    # Isolated Pytest logic for HID parsing
│   └── test_audio_isolation.py # Verifies mutual exclusion lock logic
│
└── tools/                      # WORKSTATION UTILITIES
    ├── run_audit.py            # Local helper to trigger Gate 1/2 Code Auditor MCP
    └── deploy_to_pi.py         # Rsync & service reload automation
```

### Architectural Highlights:
1. **The Two-Process Boundary:** Applications (`joycon_app`, UI) never touch `/dev/ttyACM0` or hardware libraries. The hardware daemon never handles Bluetooth, UI, or HID events.
2. **The Single Hardware Lock:** Only `daemon/backend.py` is allowed to hold the serial port (`/dev/ttyACM0`) and execute the deterministic 50 Hz loop.
3. **Application Isolation:** Apps communicate their normalized targets to the daemon strictly via network requests (FastAPI REST for commands, ZMQ for high-speed telemetry).
4. **Configuration is Law:** All hardware limits, port numbers, and constraints are read from `config/*.json` on startup. Zero Python hardcoding.
