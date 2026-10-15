# User Requirements: JoyCon Control Architecture

## 1. JoyCon as Universal Controller
* The Right Joy-Con fully replaces the Pokeball Plus as the primary physical interface for the system.

## 2. Strict Separation of Concerns (Service vs. App Manager)
* **JoyCon Service**: Binds directly to the Pi 4B hardware. It is strictly a poller/publisher that reads raw HID inputs and drops them onto the ZMQ bus. It contains zero application logic, zero motor math, and zero gesture math.
* **App Manager (Daemon)**: Subscribes to the JoyCon bus. It monitors the JoyCon Service heartbeat and has the authority to restart the service to repair a hung controller. The daemon does *not* act as an intermediary for app-specific inputs.

## 3. Universal Interrupts (Clean Teardown vs. Force-Kill)
The system relies on a universal "Keyboard Interrupt" (SIGINT) equivalent to gracefully tear down an active application. A clean interrupt ensures that motors come to a damped stop and torque is safely maintained, whereas a force-kill risks hardware damage or unpredictable states.

* **Y Button Click (The Universal Interrupt)**: Acts directly as the global SIGINT. It tells the App Manager to cleanly tear down the active app and return the system to idle. It is *never* to be used as a hard-coded drivetrain emergency brake.
* **A Button Hold (2s)**: Triggers the universal interrupt (SIGINT) on the current app, then immediately launches `joycon_app` in Rover mode (`is_armed=True`).
* **B Button Hold (2s)**: Triggers the universal interrupt (SIGINT) on the current app, then immediately launches `listener_app`.

## 4. App-Specific Gestures and Scoped Configurations
* Gestures specific to an app must be evaluated by the app itself, not the daemon.
* Configuration files defining these gestures (e.g., `gestures.json`) must reside exclusively inside the specific app's directory (e.g., `apps/joycon_app/`), not in a global config folder.
* **joycon_app**: "B Click" drops the `is_armed` flag to False, triggering a damped stop and entering AUX mode (Stick X controls Gantry travel, R and ZR control Pedestal rotation; Stick Y is completely disabled across all modes for Joy-Con drift immunity).
* **listener_app**: D-pad commands map to menu selection and voice posture execution.

## 5. Encapsulated App Logic (The Piranha Pose UX)
* Apps must process their own telemetry and maintain their own state machines without relying on external wrappers.
* `preset_app` must subscribe directly to the JoyCon ZMQ bus, read its own configuration, and run the time-windowed accumulator internally to map gestures:
  * 1 Shake = Limp mode (torque off).
  * 2 Shakes = Save pose (capture encoder coordinates, lock torque).
  * 3 Shakes = Resume pose.
  * 4 Shakes = Execute attack sequence.

## 6. Eradication of "Slop" and Hacks
* The codebase must be purged of tri-state e-brakes, bloatware slew limiters, and throttle gates that were hacked in to mask physical bugs (stale frames).
* The UI/audio/hardware logic must not be tightly coupled into a single monolithic file.
* **App Modularization**: `app.py` must serve strictly as a distribution point (router/entrypoint) for the rest of the app's logic. It must not become a monolithic slop tower containing all implementation details. Complex logic should be modularized into discrete files within the app's folder.

## 7. Correct Deployment Pathing
* Systemd services and daemons must be explicitly configured to target the `refactored_rover` tree.
* No daemons should accidentally execute legacy files from `/touch_ui/` or `/aux_servo_interface/`.
