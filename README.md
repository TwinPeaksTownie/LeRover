# Refactored Rover: Core Operations

This repository contains the control software for the 4-wheeled rover. The architecture is explicitly designed around a Two-Process Boundary to decouple the fast, dumb motor control from the application logic.

*For the complete directory structure, file roles, and detailed component mapping, see [architecture.md](architecture.md).*

## The Primary Goal
To confidently drive the rover using the Nintendo Switch Joy-Con as the primary controller, while utilizing modular apps for core interactions (such as the ephemeral listener for voice commands). 

**The Processing Constraint:** 
The Pi 4B is a router and hardware dispatcher. Its *only* heavy onboard processing is local voice transcription via a VOSK server. **All inference-heavy tasks** (Face Tracking, Text-to-Speech, complex audio analysis, or remote teleoperation) are strictly offloaded to remote nodes like the Home PC or the Mac Mini. 

---

## How It Works: The Boot Sequence

The system operates on a very specific chronological boot sequence to ensure physical safety and controller priority:

### 1. Wake the Daemon & Load Memory
`backend.service` boots the daemon. It immediately reads `config/*.json` to load all port bindings, motor IDs, and joint calibration limits into memory before taking any physical action.

### 2. Take Control of Drivetrain & Servos
The daemon grabs exclusive locks on the dual serial architecture:
- **The PWM Bus:** For the rover's drivetrain (4 wheels). Controlled strictly by the `is_armed` state.
- **The Waveshare Bus:** For the physical servos.

### 3. Open Communication Lines
The daemon spins up its 50 Hz interpolation loop and opens its FastAPI (REST) and ZMQ sockets to listen for incoming targets from the outside world.

### 4. Connect to Joy-Con (High Priority)
Because the Joy-Con is the primary driver of the robot, establishing its Bluetooth HID connection, debouncing the 60 Hz input, and parsing its dynamic `0x30/0x3F` states is the immediate next priority to ensure the operator has manual override control.

### 5. Await Application Startup
With the motors locked, the network listening, and the Joy-Con ready, the daemon idles at 50 Hz. It waits for HTTP commands from the Touchscreen UI or for modular apps (like the ephemeral voice listener) to spin up and begin sending targets.

---

## Operational Rules
- **Precise Naming (No Ambiguity):** `is_armed` is the *only* state that controls the PWM. Do not claim, invent, or use generic unverified features (like hypothetical "emergency brakes") and misname them. This provides and encourages AI slop.
- **Respect the Dual Bus:** The daemon manages both the PWM drivetrain and the Waveshare servos. Code must explicitly target the correct bus.
- **Offload Inference:** Never write Face Tracking, TTS, or neural logic into the Pi's codebase. The Pi routes targets; it does not think.
