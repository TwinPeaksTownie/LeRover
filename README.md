# LeRover

Control software for **LeRover**: a mobile robotics platform combining an **Overlander-4** differential-drive rover, an **SO-101** 6-DOF robotic arm, a rotating pedestal servo, and a **LeSlider** linear gantry on a Raspberry Pi 4B.

The architecture follows a lesson learned from working with the **Reachy Mini** daemon and app model: a single hardware daemon brings the physical robot online into a safe idle state, and `AppManager` launches isolated custom apps one at a time to manifest whatever behavior you want.

*For the directory layout and service boundaries, see [architecture.md](architecture.md).*

---

## How It Works: Daemon & App Lifecycle

If every robot script opens the servo bus, drive motors, or microphone directly, scripts collide, crash, and force every new feature to re-implement motor safety and calibration. LeRover avoids this by splitting the software into one always-on **Hardware Daemon** and swappable **Behavior Apps**:

1. **Boot Once, Bring Everything Online (The Daemon):**
   When the Pi powers on, `backend.service` starts once and takes exclusive control of the physical robot—all 8 servos, both drive motor channels, audio, camera, and the web API. It loads calibration and limits from `config/*.json`, confirms live telemetry, moves the arm into a safe startup pose, and never hands raw serial ports to anything else.

2. **Wait in the Idle State:**
   Once initialized, the robot settles into an **Idle State**. Background idle stances keep the robot composed while `AppManager` listens for a launch command from either the onboard touchscreen or the Nintendo Switch Joy-Con.

3. **Run One Custom Behavior at a Time (The Apps):**
   Each behavior—driving with a Joy-Con, taking voice commands, dancing to music, or running SO-101 teleop—lives in its own standalone Python app. When you launch an app, `AppManager` transitions the arm to that app's starting pose and spawns it as an isolated process. The app simply sends high-level targets (arm poses, drive speeds, sound effects) over HTTP to the daemon, so building a new behavior means focusing purely on what the robot should *do* rather than low-level bus timing or safety checks.

4. **Clean Hand-Off & Instant Override:**
   Because only one app can drive the robot at a time, switching behaviors is predictable and safe. Closing an app, picking a new one on the touchscreen, or holding a universal Joy-Con interrupt immediately stops the running process, moves the arm back to a safe pose, and drops LeRover back into **Idle**—ready for the next behavior without rebooting.

---

## Modular Behavior Apps

| App | Folder | Purpose |
| :--- | :--- | :--- |
| **Joy-Con Drive** | `pi4b/apps/joycon_app` | Manually drive the rover, step arm postures, and move the pedestal and gantry with a Right Joy-Con. |
| **Voice Listener** | `pi4b/apps/listener_app` | Offline Vosk speech-to-intent router for postures, apps, and songs. |
| **SO-101 Teleop** | `pi4b/apps/teleop_app` | Low-latency ZMQ leader-follower teleoperation paired with an optional Mac Mini leader arm host. |
| **Beat Bandit** | `pi4b/apps/beat_bandit` | Audio-synchronized music choreography and RTT-synced duet playback with Reachy Mini. |
| **Piranha Pose** | `pi4b/apps/preset_app` | Multi-mode preset teaching, pose sequences, and acoustic clack / shake triggers. |
| **Scene Client** | `pi4b/apps/scene_client_app` | WebSocket actor client for multi-robot scene orchestration. |
| **Servo Studio** | `pi4b/apps/servo_studio` | Live single-servo torque toggles, sliders, and calibration diagnostics. |

---

## Touchscreen UI

The onboard 800x480 touchscreen (`touchscreen.service`, Port 8082) boots into a Chromium kiosk that acts as LeRover's onboard control panel and proxies `/api/*` calls straight to the hardware daemon:

- **App Launcher & Embedded Views:** Launches and stops any behavior app while dynamically serving each app's custom `view.html` and `ui.js` directly from `pi4b/apps/<app>/`.
- **Live Hardware Status Bar:** Displays daemon state, live 12V bus voltage, and local Vosk speech-server readiness at a glance.
- **Quick Controls Drawer:** Provides one-tap access to pedestal rotation, LeSlider gantry stepping and bounds, teleop toggles, and system settings (volume, speed, torque/power).
- **Remote Browser Access:** Because the UI server binds to `0.0.0.0:8082`, any phone or laptop on the same Wi-Fi opens the exact same interface.

---

## Actuator & Hardware Mapping

| Bus / Interface | Hardware | Details |
| :--- | :--- | :--- |
| **Feetech TTL Bus** | IDs 1-6 | SO-101 6-DOF follower arm (STS3215, Mode 0 position control) |
| **Feetech TTL Bus** | ID 7 | Rotating pedestal servo (STS3215, Mode 0 position control) |
| **Feetech TTL Bus** | ID 8 | LeSlider linear gantry carriage (STS3215, Mode 3 step mode, tracked with dead-reckoning) |
| **KB2040 UART PWM** | Drivetrain | Overlander-4 differential drive (1000-2000us RC PWM, 1500us neutral) |
| **Bluetooth HID** | Controller | Nintendo Switch Right Joy-Con via `joycon-service` |
| **HDMI + SPI Touch** | Kiosk UI | 800x480 ADS7846 touchscreen running Chromium kiosk |

> **Servo Operating Modes:** Servos 1-7 operate in Mode 0 (standard position mode), while Servo 8 (LeSlider gantry) runs in Mode 3 and tracks carriage position via dead-reckoning.

---

## Bill of Materials (BOM)

| Category | Part | Role | Link |
| :--- | :--- | :--- | :--- |
| **Chassis** | goBILDA Overlander-4 | 4-wheel differential-drive rover platform | [goBILDA](https://www.gobilda.com/overlander-4-all-terrain-robot-platform-25lb-payload-3-8mph/) |
| **Compute** | Raspberry Pi 4 Model B (2GB) | Onboard daemon, app host, and kiosk controller | [PiShop.us](https://www.pishop.us/product/raspberry-pi-4-model-b-2gb/) |
| **Control** | Adafruit KB2040 | UART-to-PWM drivetrain microcontroller | [Adafruit](https://www.adafruit.com/product/5302) |
| **Arm** | SO-101 Low-Cost AI Arm Kit Pro | 6-DOF robotic arm servo kit (IDs 1-6) | [Seeed Studio](https://www.seeedstudio.com/SO-101-Low-Cost-AI-Arm-Kit-Pro-p-6427.html) |
| **Actuators** | Feetech STS3215 30KG Serial Servos | Rotating pedestal (ID 7) and LeSlider gantry (ID 8) | [Seeed Studio](https://www.seeedstudio.com/STS3215-30KG-Serial-Servo-p-6340.html) |
| **Mechanics** | Slew Bearing | Rotating pedestal bearing | [Harfington](https://www.harfington.com/products/p-2110145?variant=67249660526841) |
| **Mechanics** | 2040 V-Channel Extrusion (250mm) | LeSlider linear gantry rail | [Harfington](https://www.harfington.com/products/p-1703246?variant=47068842918137) |
| **UI** | 800x480 HDMI/SPI Touchscreen | Onboard kiosk touchscreen display | [AliExpress](https://www.aliexpress.us/item/3256809032369732.html) |
| **Audio / Vision** | Seeed Studio X10 USB Webcam | Onboard camera and microphone | [Seeed Studio](https://www.seeedstudio.com/X10-USB-wired-camera-p-6506.html) |
| **Audio / Vision** | HDZero Eco Micro Camera | Micro camera (to be integrated) | [HDZero](https://hdzero.us/products/hdzero-eco-camera) |
| **Audio / Vision** | Raspberry Pi USB Speaker | Onboard audio and chime playback | [Amazon](https://www.amazon.com/dp/B075M7FHM1) |
| **Power** | DFRobot DFR0379 Adjustable Buck Converter | Regulated voltage rail step-down | [Newark](https://www.newark.com/dfrobot/dfr0379/buck-converter-module/dp/52AJ4998) |
| **Connectors** | 8-Pin Magnetic Pogo Connector | Quick-release modular electrical interface | [Amazon](https://www.amazon.com/dp/B0GY4VD5W9) |
| **Lighting** | LED String Lights | Chassis accent lighting | [Amazon](https://www.amazon.com/dp/B07S3R6MKJ) |
| **Filament** | Polymaker Fiberon PA612-CF15 | High-strength structural 3D-printed parts | [Polymaker](https://shop.polymaker.com/products/fiberon-pa612-cf?variant=43594432282681) |
| **Filament** | PLA | General 3D-printed brackets and enclosures | Various |
| **Filament** | ASA | Heat- and weather-resistant 3D-printed parts | Various |

---

## Configuration & Setup

1. Copy the example config templates and fill in your local network credentials:
   - `config/network_config.example.json` -> `config/network_config.json`
   - `config/wifi_networks.example.json` -> `config/wifi_networks.json`
2. All hardware limits, speeds, poses, and endpoints live in `config/*.json` (no hardcoded fallbacks in Python).
3. On the Pi 4B, install the unit files from `systemd_services/systemd/` (`backend.service`, `touchscreen.service`, `joycon-service.service`, `vosk-server.service`).
4. Deploy code changes from your dev machine using `python tools/deploy_to_pi.py`.
