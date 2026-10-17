# Servo 7 (Pedestal / `aux_7`) — Immutable Engineering Specification

This document defines the physical, electrical, serial protocol, register map, and architectural requirements for operating Servo 7 (`aux_7` / azimuth pedestal) on the rover. Any implementation that violates these rules will cause physical lockups, bus poisoning, brownouts, or silent motor stalls.

---

## 1. Hardware & Electrical Identity

| Parameter | Specification | Source of Truth |
| :--- | :--- | :--- |
| **Model** | Feetech STS3215 Magnetic Encoder Smart Serial Servo | Physical Hardware |
| **Servo ID** | `7` | [`config/follower.json`](file:///i:/refactored_rover/config/follower.json) |
| **Mechanical Role** | Azimuth base pedestal (rotates entire 6-DOF arm assembly) | Physical Hardware |
| **Serial Port** | `/dev/serial/by-id/usb-1a86_USB_Single_Serial_5B41532189-if00` (`/dev/ttyACM0`) | [`config/network_config.json`](file:///i:/refactored_rover/config/network_config.json) |
| **Baud Rate** | `1,000,000` baud (8-N-1) | [`config/network_config.json`](file:///i:/refactored_rover/config/network_config.json) |
| **Bus Topology** | 3-wire half-duplex daisy chain (Pin 1: GND, Pin 2: 12V, Pin 3: DATA) | Physical Hardware |
| **Operating Voltage** | `10.5V – 12.6V` (Nominal `12.0V`) | Power Rail |
| **Tick Range** | `172` (0.0%) to `3924` (100.0%), Center: `~2048` (50.0%) | [`config/follower.json`](file:///i:/refactored_rover/config/follower.json) |
| **Default Speed** | `400` ticks/sec | [`config/follower.json`](file:///i:/refactored_rover/config/follower.json) |

> [!CAUTION]
> **The Power LED False-Positive Trap**:
> Feetech servo LEDs illuminate purely from power continuity between **Pin 1 (GND)** and **Pin 2 (12V)**. **Illuminated LEDs do NOT indicate that the DATA line (Pin 3) is connected.** If Pin 3 is open or unseated (e.g. at the pogo pin contact block or base harness), the servo will stay lit but return `COMM_RX_TIMEOUT` (`res = -6`) to all serial queries.

---

## 2. Serial Bus Protocol Rules (Half-Duplex Single-Wire UART)

The STS3215 bus is a half-duplex single-wire UART driven by a hardware direction-switching transceiver (Waveshare USB-to-UART bridge).

### Rule 1: Broadcast `GroupSyncWrite` is Mandatory for All Writes
- **Requirement**: All motion and torque writes to Servo 7 **MUST** use `GroupSyncWrite` (`INST_SYNC_WRITE`, target ID `0xFE`).
- **Why**: Servo 7 has EEPROM Register 8 (`Response_Status_Level`) set to `1` or `2`. Any unicast write (`INST_WRITE` `0x03` via `writeTxOnly` or `write1ByteTxOnly`) causes Servo 7 to transmit a 6-byte status packet (`0xFF 0xFF 0x07 0x02 <ERR> <CHK>`).
- **Failure Mechanism**: If unicast writes are used without draining those 6 bytes immediately from the UART buffer, those unread bytes sit in the Linux RX queue. The next `readTxRx` in the 50 Hz background telemetry loop (`_servo_loop`) reads those orphaned bytes, resulting in corrupted telemetry headers and broken state tracking. `GroupSyncWrite` tells all servos to suppress status return packets, keeping the bus completely clean.

### Rule 2: Single-Process Exclusivity on `/dev/ttyACM0`
- **Requirement**: Exactly one operating system process may open `/dev/ttyACM0` at any time (`backend.service`).
- **Failure Mechanism**: Running standalone diagnostic scripts, testing tools, or multiple background daemons that open `/dev/ttyACM0` concurrently creates dual file descriptors. Incoming bytes get split randomly between the two processes, causing frame collisions, invalid checksums, and silent packet loss.

### Rule 3: Command Quiet Window (`_cmd_quiet_until`)
- **Requirement**: `_servo_loop` constantly polls Registers 56–62 across IDs 1–8. Whenever a write command is sent to Servo 7, `_servo_loop` must yield the serial bus for at least `max(0.25, est_duration)` seconds.
- **Implementation**: The backend must assert a quiet window and break immediately out of any in-progress telemetry polling loop so write packets never collide with read request packets.

---

## 3. Register Control Table & Write Sequences

### Volatile RAM Register Mapping

```
Address   Parameter             Length   Valid Values      Function
--------------------------------------------------------------------------------------
Reg 40    Torque_Enable         1 byte   0 or 1            Energizes motor drive H-bridge
Reg 41    Acceleration          1 byte   0 to 254          Trapezoidal acceleration factor
Reg 42-43 Goal_Position         2 bytes  172 to 3924       Target encoder tick coordinate
Reg 44-45 Goal_Time             2 bytes  0 to 65535        Target transit time (0 = speed-governed)
Reg 46-47 Goal_Speed            2 bytes  0 to 3400         Velocity setpoint (ticks/sec)
Reg 48-49 Torque_Limit          2 bytes  0 to 1000         Maximum allowable PWM output
```

### The Torque Limit Zeroing Bug (`Reg 48`)
- **Failure Mechanism**: At boot, EEPROM `Max_Torque` copies into SRAM Register 48 (`Torque_Limit = 1000`). If code attempts to disable torque by writing `0` to Register 48, subsequent writes of `1` to Register 40 (`Torque_Enable`) leave the motor energized with **0% torque capacity**.
- **Requirement**:
  1. Never write `0` to Register 48 to disable torque; disable torque strictly by writing `0` to Register 40.
  2. Before enabling torque (`Reg 40 = 1`), explicitly assert Register 48 to `1000` via `GroupSyncWrite`:
     ```python
     tl_sync = GroupSyncWrite(self.port_handler, self.packet_handler, 48, 2)
     tl_sync.addParam(7, [1000 & 0xFF, (1000 >> 8) & 0xFF])
     tl_sync.txPacket()
     ```

### Motion Command Write Structure
To command motion on Servo 7, execute a `GroupSyncWrite` starting at **Register 41 with length 7**:

```python
servo_acc = 50   # Configured default acceleration from follower.json
data_write = [
    servo_acc & 0xFF,                           # Reg 41: ACC
    raw_target & 0xFF, (raw_target >> 8) & 0xFF, # Reg 42-43: Goal_Position
    0, 0,                                       # Reg 44-45: Goal_Time (0)
    target_speed & 0xFF, (target_speed >> 8) & 0xFF  # Reg 46-47: Goal_Speed
]
s_sync = GroupSyncWrite(self.port_handler, self.packet_handler, 41, 7)
s_sync.addParam(7, data_write)
s_sync.txPacket()
```

### Duplicate Goal Position Trap
- **Behavior**: When an STS3215 reaches its `Goal_Position` (or stalls against mechanical resistance), its internal trajectory setpoint ramps down and `Reg 66 (Moving)` drops to `0`.
- **Requirement**: If code commands the exact same tick value that `Reg 42-43` already holds, the internal trajectory generator **will not re-trigger motion**. To re-trigger an obstructed or stationary servo, toggle `Reg 40 (Torque_Enable)` or command a different position setpoint.

---

## 4. Preset Kinematics & Octant Snapping

Servo 7 is governed by 9 discrete octant presets defined in [`pi4b/daemon/backend.py`](file:///i:/refactored_rover/pi4b/daemon/backend.py):

$$\text{PEDESTAL\_PRESETS} = [0.0,\, 12.5,\, 25.0,\, 37.5,\, 50.0,\, 62.5,\, 75.0,\, 87.5,\, 100.0]$$

### Kinematic Formulae
1. **Raw to Normalized Percentage**:
   $$\text{curr\_pct} = \text{round}\left(\max\left(0.0, \min\left(100.0, \frac{\text{raw} - \text{range\_min}}{\text{range\_max} - \text{range\_min}} \times 100.0\right)\right), 2\right)$$
   where $\text{range\_min} = 172$ and $\text{range\_max} = 3924$.

2. **Normalized Percentage to Raw Ticks**:
   $$\text{raw\_target} = \text{int}\left(\text{range\_min} + \left(\frac{\text{target\_pct}}{100.0}\right) \times (\text{range\_max} - \text{range\_min})\right)$$

3. **Step Selection (`calc_next_s7_preset`)**:
   - `tolerance = 1.5%`
   - **Right / CW**: Selects the smallest preset where $\text{candidate} > \text{clamped\_curr} + 1.5$.
   - **Left / CCW**: Selects the largest preset where $\text{candidate} < \text{clamped\_curr} - 1.5$.
   - Bumper stops clamp cleanly at `0.0%` and `100.0%`.

---

## 5. API Contracts & Endpoint Routing

All clients (Touchscreen UI, Joy-Con App, Teleop) communicate with Servo 7 through the unified backend on port `8085`:

1. **Step Preset Endpoint**:
   - `POST http://127.0.0.1:8085/api/pedestal_step`
   - Payload: `{"direction": "left" | "right", "app_name": "ui"}`
   - Behavior: Reads live position from `servos[7]["raw"]`, calculates next preset, dispatches motion, and plays status audio.

2. **Direct Coordinate Endpoint**:
   - `POST http://127.0.0.1:8085/api/motor/servo`
   - Payload: `{"app_name": "ui", "servo_id": 7, "target": 50.0}`

3. **Live Telemetry Stream**:
   - `GET http://127.0.0.1:8085/api/motor/telemetry`
   - Key: `data["hardware_telemetry"]["servos"]["servos"]["7"]`
   - Telemetry must report: `{"id": 7, "raw": <int>, "pos": <int>, "normalized": <float>, "torque": <bool>, "voltage": <float>, "connected": true}`

---

## 6. Prohibited Actions & Anti-Surrender Invariants

1. **Never Blame Internal Hardware Without Diagnostic Proof**: Never claim Servo 7's internal DC motor, gearbox, or H-bridge is burned out, open-circuit, or broken. Every historical failure on this servo has traced to software register bugs, UART buffer collisions, or unseated harness connectors.
2. **Never Zero Out Register 48**: Never write `0` to Register 48 during startup, shutdown, or error recovery.
3. **Never Use Standalone Scripts While Backend is Running**: Never execute scripts that open `/dev/ttyACM0` directly unless `backend.service` is explicitly stopped first via `sudo systemctl stop backend.service`.
4. **Never Commit Code Without Bi-Directional Transit**: Any code touching Servo 7 must complete the 4-state verification cycle ($Origin \rightarrow Target\,A \rightarrow Target\,B \rightarrow Origin$) under live application conditions before creating a git commit.
