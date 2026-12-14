<div align="center">

# 🪴 LeRover

**A Super Mario Piranha Plant on wheels — combining an SO-101 6-DOF arm, a rotating Warp Pipe pedestal, a LeSlider linear gantry, and a glowing `?`-Block Overlander-4 rover on a Raspberry Pi 4B.**

[![Platform](https://img.shields.io/badge/Compute-Raspberry%20Pi%204B-C51A4A?logo=raspberrypi&logoColor=white)](https://www.raspberrypi.com/)
[![Arm](https://img.shields.io/badge/Arm-SO--101%206--DOF-2EA44F)](https://www.seeedstudio.com/SO-101-Low-Cost-AI-Arm-Kit-Pro-p-6427.html)
[![Architecture](https://img.shields.io/badge/Architecture-Daemon%20%2B%20Apps-1F6FEB)](architecture.md)
[![Apps](https://img.shields.io/badge/Behavior%20Apps-8%20Modular%20Apps-8957E5)](#-behavior-apps)

<br />

<img src="assets/lerover_demo.gif" alt="LeRover Piranha Plant animatronic rover demo" width="340" />

<br />

[How It Works](#-how-it-works) •
[Behavior Apps](#-behavior-apps) •
[Touchscreen UI](#-touchscreen-ui) •
[Hardware Map](#-actuator--hardware-mapping) •
[BOM](#-bill-of-materials-bom) •
[Setup](#-configuration--setup)

</div>

---

## ✨ What Is LeRover?

LeRover is an expressive, modular mobile robotics platform built for driving, teleoperation, music choreography, voice interaction, and multi-robot scenes.

Its software follows a lesson learned from working with the **Reachy Mini** daemon and app model: one always-on **Hardware Daemon** brings the physical robot online into a safe idle state, and `AppManager` launches isolated **Behavior Apps** one at a time to bring the character to life.

> [!TIP]
> Looking for directory boundaries, systemd services, and internal APIs? See [architecture.md](architecture.md).

---

## ⚙️ How It Works

If every script opens the servo bus, drive motors, or microphone directly, scripts collide and every new feature has to re-implement safety and calibration. LeRover avoids this by enforcing a clean split between hardware ownership and behavior logic:

```mermaid
flowchart LR
    UI["🖥️ 800x480 Touchscreen\n(Chromium Kiosk :8082)"] --> API["⚡ Hardware Daemon\n(backend.service :8085)"]
    JC["🎮 Switch Joy-Con\n(joycon-service)"] --> API
    API --> AM["🎛️ AppManager\n(1 Active App at a Time)"]
    AM --> APP["🪴 Active Behavior App\n(Isolated Python Process)"]
    APP -->|HTTP Targets| API
    API --> HW["🤖 Physical Robot\n8x STS3215 • Overlander-4 • Audio • Cam"]
```

1. **Boot Once, Bring Everything Online (The Daemon):**
   When the Pi powers on, `backend.service` starts once and takes exclusive ownership of all 8 Feetech servos, both drive channels, audio, camera, and the web API. It loads calibration and limits from `config/*.json`, verifies live telemetry, moves the arm to a safe startup pose, and never exposes raw serial ports to other processes.
2. **Wait in Idle State:**
   Once initialized, LeRover settles into an idle stance while `AppManager` listens for a launch trigger from the onboard touchscreen or the Nintendo Switch Joy-Con.
3. **Run One Behavior App at a Time:**
   Launching an app moves the arm to that app's starting pose and spawns it as an isolated process. Apps send high-level targets (poses, drive speeds, audio cues) over HTTP to the daemon, keeping new behaviors focused on character and logic instead of bus timing.
4. **Clean Hand-Off & Instant Override:**
   Stopping an app, tapping a new one on the touchscreen, or triggering a universal Joy-Con interrupt immediately terminates the running process, returns the arm to a safe pose, and drops LeRover back into idle without rebooting.

---

## 🪴 Behavior Apps

Each behavior lives in its own self-contained folder under `pi4b/apps/` with its own `config.json` and optional touchscreen UI (`view.html` + `ui.js`).

### At a Glance

| App | Control / Trigger | What It Does | Folder |
| :--- | :--- | :--- | :--- |
| 🎮 **Joy-Con Driver** | Switch Right Joy-Con | Drive the rover, adjust speed, step arm postures, and control the Warp Pipe pedestal and LeSlider gantry. | [`joycon_app`](pi4b/apps/joycon_app) |
| 🪴 **Piranha Pose** | Touchscreen, Acoustic Clack, IMU Shake | Teach poses, play saved sequences, and trigger reactive character attacks and modes. | [`preset_app`](pi4b/apps/preset_app) |
| 🎵 **Beat Bandit** | Touchscreen / Beat Studio | 50 Hz audio-synced music choreography and RTT-synced duets with Reachy Mini. | [`beat_bandit`](pi4b/apps/beat_bandit) |
| 👂 **Voice Listener** | Push-to-Talk (Button B) | Offline Vosk speech-to-intent router for postures, app switching, and songs. | [`listener_app`](pi4b/apps/listener_app) |
| 🦾 **SO-101 Teleop** | Remote Leader Arm (ZMQ) | 60 Hz low-latency leader-follower teleoperation paired with a Mac Mini host. | [`teleop_app`](pi4b/apps/teleop_app) |
| 🎬 **Scene Client** | WebSocket Hub | Multi-robot theatrical actor syncing dialogue, Bowser/Piranha SFX, and 6-DOF expressions. | [`scene_client_app`](pi4b/apps/scene_client_app) |
| 🌬️ **Idle Breathing** | Joy-Con HOME Hold (2s) / UI | Ambient breathing animation with periodic Bowser vocalizations and a 10-minute stationary roar. | [`breathing_app`](pi4b/apps/breathing_app) |
| 🔧 **Servo Studio** | Touchscreen / Web UI | Live single-servo torque toggles, sliders, and calibration diagnostics. | [`servo_studio`](pi4b/apps/servo_studio) |

---

### App Deep Dives

#### 🎮 Joy-Con Driver — [`pi4b/apps/joycon_app`](pi4b/apps/joycon_app)
Full handheld teleoperation using a Bluetooth Nintendo Switch Right Joy-Con polled at 60 Hz.
- **Rover & Aux Modes:** Drive the Overlander-4 chassis smoothly with stick auto-zeroing, deadzone filtering, and braking (`B` hold), or tap `X` to toggle Aux mode for rotating the Warp Pipe pedestal and stepping the LeSlider gantry.
- **On-the-Fly Tuning:** Step max drive speed up or down (`SR` / `SL`), cycle arm postures (`tuck` → `sit` → `stand`), and recalibrate stick center (`-`) with chime feedback for every action.

#### 🪴 Piranha Pose — [`pi4b/apps/preset_app`](pi4b/apps/preset_app)
Character posing workbench and reactive performance app tailored to the Piranha Plant persona.
- **Teach & Replay:** Capture live arm positions into named JSON presets and chain them into multi-step motion sequences from the touchscreen.
- **Reactive Triggers:** Switch between `normal`, `demo`, `angry`, and `dance` modes, with real-time **acoustic clack detection** (microphone) and **IMU shake detection** (Joy-Con) to trigger bite/attack choreography.

#### 🎵 Beat Bandit — [`pi4b/apps/beat_bandit`](pi4b/apps/beat_bandit)
Audio-synchronized music choreographer running a 50 Hz master-clock motion loop.
- **Beat Studio:** Author, preview, and play back choreographed songs directly from the embedded touchscreen interface.
- **Multi-Robot Duets:** Coordinates RTT-compensated duet playback over the LAN with a companion **Reachy Mini** robot.

#### 👂 Voice Listener — [`pi4b/apps/listener_app`](pi4b/apps/listener_app)
Completely offline push-to-talk voice control with no cloud dependencies.
- **Local Pipeline:** Pressing `B` plays a wake chime, streams microphone audio through local Voice Activity Detection (VAD) into a local **Vosk** ASR server, and fuzzy-matches spoken intents.
- **Hands-Free Control:** Switch between apps by name, command postures (`stand`, `sit`, `tiptoes`, `play dead`), or launch songs with spoken cues.

#### 🦾 SO-101 Teleop — [`pi4b/apps/teleop_app`](pi4b/apps/teleop_app)
High-frequency remote leader-follower manipulation over ZeroMQ.
- **60 Hz Control Loop:** Streams joint targets on ZMQ command/observation sockets (`5555` / `5556`) from an optional Mac Mini leader arm host.
- **Built-In Safety:** Enforces joint bounds and a 500 ms watchdog timeout while holding the `AppManager` control lock.

#### 🎬 Scene Client — [`pi4b/apps/scene_client_app`](pi4b/apps/scene_client_app)
Turns LeRover into a networked actor inside multi-robot scripted or LLM-driven scenes.
- **WebSocket Orchestration:** Connects to a central Scene Manager hub, stages incoming dialogue/SFX turns, and streams live status telemetry back to the touchscreen.
- **Expressive Moods:** Pairs Bowser, Piranha, and Mario sound pools with 6-DOF arm expressions (`curious`, `question`, `scheming`, `sad`, `defeat`, `neutral`, and more).

#### 🌬️ Idle Breathing — [`pi4b/apps/breathing_app`](pi4b/apps/breathing_app)
Standalone ambient life mode when LeRover is parked on display.
- **Living Character:** Moves into `stand` posture and runs continuous subtle breathing motion with occasional Bowser vocalizations and a 10-minute stationary roar.
- **Instant Entry/Exit:** Launch directly from idle with a 2-second Joy-Con `HOME` hold (or via touchscreen) and exit cleanly on `Y` click.

#### 🔧 Servo Studio — [`pi4b/apps/servo_studio`](pi4b/apps/servo_studio)
Onboard hardware maintenance and calibration panel.
- **Direct Diagnostics:** Toggle torque per servo, scrub live position sliders across IDs 1–8, and inspect calibration without dropping to a terminal.

---

## 🖥️ Touchscreen UI

The onboard 800x480 touchscreen (`touchscreen.service`, Port `8082`) boots into a Chromium kiosk embedded right in the top of the yellow `?`-Block and proxies `/api/*` straight to the hardware daemon:

- **App Launcher & Embedded Views:** Starts and stops any behavior app while dynamically serving each app's custom `view.html` and `ui.js` directly from `pi4b/apps/<app>/`.
- **Live Hardware Status Bar:** Displays daemon state, live 12V bus voltage, and local Vosk speech-server readiness at a glance.
- **Quick Controls Drawer:** One-tap access to pedestal rotation, LeSlider gantry stepping and bounds, teleop toggles, and system settings (volume, speed, torque/power).
- **Remote Browser Access:** Binds to `0.0.0.0:8082`, so any phone or laptop on the same Wi-Fi opens the exact same control panel.

---

## 🔌 Actuator & Hardware Mapping

| Bus / Interface | Hardware | Details |
| :--- | :--- | :--- |
| **Feetech TTL Bus** | IDs 1–6 | SO-101 6-DOF follower arm (STS3215, Mode 0 position control) |
| **Feetech TTL Bus** | ID 7 | Rotating Warp Pipe pedestal servo (STS3215, Mode 0 position control) |
| **Feetech TTL Bus** | ID 8 | LeSlider linear gantry carriage (STS3215, Mode 3 step mode, dead-reckoned) |
| **KB2040 UART PWM** | Drivetrain | Overlander-4 differential drive (1000–2000us RC PWM, 1500us neutral) |
| **Bluetooth HID** | Controller | Nintendo Switch Right Joy-Con via `joycon-service` |
| **HDMI + SPI Touch** | Kiosk UI | 800x480 ADS7846 touchscreen running Chromium kiosk |

> [!NOTE]
> **Servo Operating Modes:** Servos 1–7 operate in Mode 0 (standard position control), while Servo 8 (LeSlider gantry) runs in Mode 3 and tracks carriage position via dead-reckoning.

---

## 🧾 Bill of Materials (BOM)

| Category | Part | Role | Link |
| :--- | :--- | :--- | :--- |
| **Chassis** | goBILDA Overlander-4 | 4-wheel differential-drive rover platform | [goBILDA](https://www.gobilda.com/overlander-4-all-terrain-robot-platform-25lb-payload-3-8mph/) |
| **Compute** | Raspberry Pi 4 Model B (2GB) | Onboard daemon, app host, and kiosk controller | [PiShop.us](https://www.pishop.us/product/raspberry-pi-4-model-b-2gb/) |
| **Control** | Adafruit KB2040 | UART-to-PWM drivetrain microcontroller | [Adafruit](https://www.adafruit.com/product/5302) |
| **Arm** | SO-101 Low-Cost AI Arm Kit Pro | 6-DOF robotic arm servo kit (IDs 1–6) | [Seeed Studio](https://www.seeedstudio.com/SO-101-Low-Cost-AI-Arm-Kit-Pro-p-6427.html) |
| **Actuators** | Feetech STS3215 30KG Serial Servos | Rotating pedestal (ID 7) and LeSlider gantry (ID 8) | [Seeed Studio](https://www.seeedstudio.com/STS3215-30KG-Serial-Servo-p-6340.html) |
| **Mechanics** | Slew Bearing | Rotating pedestal bearing | [Harfington](https://www.harfington.com/products/p-2110145?variant=67249660526841) |
| **Mechanics** | 2040 V-Channel Extrusion (250mm) | LeSlider linear gantry rail | [Harfington](https://www.harfington.com/products/p-1703246?variant=47068842918137) |
| **UI** | 800x480 HDMI/SPI Touchscreen | Onboard kiosk touchscreen display | [AliExpress](https://www.aliexpress.us/item/3256809032369732.html) |
| **Audio / Vision** | Seeed Studio X10 USB Webcam | Onboard camera and microphone | [Seeed Studio](https://www.seeedstudio.com/X10-USB-wired-camera-p-6506.html) |
| **Audio / Vision** | HDZero Eco Micro Camera | Micro camera (to be integrated) | [HDZero](https://hdzero.us/products/hdzero-eco-camera) |
| **Audio / Vision** | Raspberry Pi USB Speaker | Onboard audio and chime playback | [Amazon](https://www.amazon.com/dp/B075M7FHM1) |
| **Power** | DFRobot DFR0379 Adjustable Buck Converter | Regulated voltage rail step-down | [Newark](https://www.newark.com/dfrobot/dfr0379/buck-converter-module/dp/52AJ4998) |
| **Connectors** | 8-Pin Magnetic Pogo Connector | Quick-release modular electrical interface | [Amazon](https://www.amazon.com/dp/B0GY4VD5W9) |
| **Lighting** | LED String Lights | `?`-Block chassis accent lighting | [Amazon](https://www.amazon.com/dp/B07S3R6MKJ) |
| **Filament** | Polymaker Fiberon PA612-CF15 | High-strength structural 3D-printed parts | [Polymaker](https://shop.polymaker.com/products/fiberon-pa612-cf?variant=43594432282681) |
| **Filament** | PLA | General 3D-printed brackets and enclosures | Various |
| **Filament** | ASA | Heat- and weather-resistant 3D-printed parts | Various |

---

## 🚀 Configuration & Setup

1. **Create local network configs** from the example templates:
   ```bash
   cp config/network_config.example.json config/network_config.json
   cp config/wifi_networks.example.json config/wifi_networks.json
   ```
2. **Keep hardware configuration in JSON:** All limits, speeds, poses, and endpoints live in `config/*.json` with strict fail-fast indexing (no hardcoded fallbacks in Python).
3. **Install systemd services on the Pi 4B:** Copy the unit files from `systemd_services/systemd/` (`backend.service`, `touchscreen.service`, `joycon-service.service`, `vosk-server.service`).
4. **Deploy from your dev machine:**
   ```bash
   python tools/deploy_to_pi.py
   ```
