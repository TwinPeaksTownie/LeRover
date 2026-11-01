import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, os.path.join(REPO_ROOT, "pi4b"))
sys.path.insert(0, os.path.join(REPO_ROOT, "pi4b", "services", "joycon_service"))

from joycon_driver import JoyConDriver, load_driver_config
from pair_bluez import _extract_live_discovery_mac, _is_pair_output_successful
from pi4b.apps.joycon_app.app import TeleopApp
from pi4b.daemon.backend import RobotBackend

_DRIVER_CFG = load_driver_config()
_DEFAULT_STICK_CENTER = int(_DRIVER_CFG["control"]["stick_center_default"])


def _make_report_30(
    stick_x: int = _DEFAULT_STICK_CENTER,
    stick_y: int = _DEFAULT_STICK_CENTER,
    b3: int = 0,
    b4: int = 0
) -> bytes:
    raw = bytearray(49)
    raw[0] = 0x30
    raw[3] = b3
    raw[4] = b4
    raw[9] = stick_x & 0xFF
    raw[10] = ((stick_x >> 8) & 0x0F) | ((stick_y & 0x0F) << 4)
    raw[11] = (stick_y >> 4) & 0xFF
    return bytes(raw)


def test_driver_clamps_stick_to_zero_until_calibrated():
    driver = JoyConDriver()
    total_cal_frames = driver.warmup_frames_target + driver.auto_zero_samples

    # Deflected raw stick during warmup/calibration must output 0.0 until calibration finishes
    for _ in range(total_cal_frames - 1):
        res = driver.parse_report_30(_make_report_30(stick_x=2400, stick_y=1900))
        assert driver.zero_calibrated is False
        assert res["stick"]["norm_x"] == 0.0
        assert res["stick"]["norm_y"] == 0.0

    # Final calibration sample locks center at 2400 and outputs 0.0 at that resting position
    res = driver.parse_report_30(_make_report_30(stick_x=2400, stick_y=1900))
    assert driver.zero_calibrated is True
    assert driver.center_x == 2400
    assert res["stick"]["norm_x"] == 0.0

    # Deflecting right from calibrated center (2400 + 700 = 3100) outputs +0.5
    res_deflected = driver.parse_report_30(_make_report_30(stick_x=3100, stick_y=1900))
    assert res_deflected["stick"]["norm_x"] == 0.5


def test_recalibration_has_no_double_offset():
    driver = JoyConDriver()
    app = TeleopApp()
    posted = []
    app._post = lambda ep, data: posted.append((ep, data))

    try:
        total_cal_frames = driver.warmup_frames_target + driver.auto_zero_samples
        for _ in range(total_cal_frames):
            driver.parse_report_30(_make_report_30(stick_x=2000, stick_y=2000))
        assert driver.zero_calibrated is True

        # Simulate stick drifted to 2300 and operator presses Plus (b4=0x02)
        report_plus = driver.parse_report_30(_make_report_30(stick_x=2300, stick_y=2000, b4=0x02))
        app.process_report(report_plus)

        # Complete the 20-sample recalibration at resting position 2300
        for _ in range(driver.auto_zero_samples):
            rep = driver.parse_report_30(_make_report_30(stick_x=2300, stick_y=2000, b4=0x00))
            app.process_report(rep)

        assert driver.zero_calibrated is True
        assert driver.center_x == 2300
        assert app.current_x == 0.0
    finally:
        app.shutdown()


def test_aux_mode_gantry_discrete_step_no_midstep_halt():
    app = TeleopApp()
    posted = []
    app._post = lambda ep, data: posted.append((ep, data))
    base_buttons = JoyConDriver.neutral_report()["buttons"]

    try:
        # Switch to AUX mode
        app.on_mode_switch()
        assert app.mode == "AUX"

        # Deflect stick right -> sends /gantry_step right once per aux_lock_duration_sec
        app.last_aux_action_time = 0.0
        app.process_report({"stick": {"norm_x": 0.8, "norm_y": 0.0}, "buttons": dict(base_buttons)})
        gantry_cmds = [d for ep, d in posted if ep == "/gantry_step"]
        assert len(gantry_cmds) == 1
        assert gantry_cmds[0]["direction"] == "right"

        # Immediate next frame within aux_lock_duration_sec does not spam another step
        app.process_report({"stick": {"norm_x": 0.8, "norm_y": 0.0}, "buttons": dict(base_buttons)})
        gantry_cmds = [d for ep, d in posted if ep == "/gantry_step"]
        assert len(gantry_cmds) == 1

        # Releasing stick to 0.0 must NOT dispatch a mid-step halt that corrupts dead reckoning
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.0}, "buttons": dict(base_buttons)})
        gantry_cmds = [d for ep, d in posted if ep == "/gantry_step"]
        assert len(gantry_cmds) == 1
    finally:
        app.shutdown()


def test_backend_gantry_and_pedestal_limits():
    backend = RobotBackend(config_dir=os.path.join(REPO_ROOT, "config"))
    orig_gantry_pos = backend.get_current_gantry_pos()
    try:
        # Gantry step clamps strictly to [range_min, range_max]
        rmin = int(backend.follower_config["gantry_8"]["range_min"])
        rmax = int(backend.follower_config["gantry_8"]["range_max"])

        backend.sync_gantry_position(rmax)
        ok, moved, msg, target, at_limit = backend.step_gantry("right")
        assert ok is True
        assert moved is False
        assert target == rmax
        assert at_limit is True

        backend.sync_gantry_position(rmin)
        ok, moved, msg, target, at_limit = backend.step_gantry("left")
        assert ok is True
        assert moved is False
        assert target == rmin
        assert at_limit is True

        # Pedestal step locks out overlapping steps while is_pedestal_moving() is active
        import time
        rmin_7 = int(backend.follower_config["aux_7"]["range_min"])
        rmax_7 = int(backend.follower_config["aux_7"]["range_max"])
        backend.servos[7]["normalized"] = 50.0
        backend.servos[7]["raw"] = (rmin_7 + rmax_7) // 2
        backend._pedestal_motion_start_pos = rmin_7
        backend._pedestal_motion_target_pos = rmax_7
        backend._pedestal_motion_start_time = time.monotonic()
        assert backend.is_pedestal_moving() is True
        ok_p, moved_p, msg_p, target_p, at_limit_p = backend.step_pedestal_preset("right")
        assert ok_p is True
        assert moved_p is False
        assert at_limit_p is False
        backend._pedestal_motion_start_time = 0.0
        assert backend.is_pedestal_moving() is False
    finally:
        backend.sync_gantry_position(orig_gantry_pos)


def test_drivetrain_direct_drive_and_config_sync():
    backend = RobotBackend(config_dir=os.path.join(REPO_ROOT, "config"))
    orig_speed = backend.max_speed_pct
    try:
        # 0. Disarmed mode outputs (0, 0) for 0 duty cycle
        assert backend._step_drivetrain_values(0.0, 0.0, brake=False, armed=False) == (0, 0)

        # 1. Verify constant 50 us/sec acceleration rate (10s to reach 100% / 500 us offset)
        #    and verify raising max_speed_pct does NOT increase acceleration slope
        backend.update_system_config({"rover_max_speed_pct": 35})
        backend._current_left_val = 0.0
        backend._current_right_val = 0.0
        for _ in range(30):  # 1.0 second at 30 Hz -> +50 us offset (0.10 of full 500 us span)
            left_1s_35, right_1s_35 = backend._step_drivetrain_values(0.0, 1.0, brake=False, armed=True)
        assert abs(backend._current_left_val - 0.10) < 1e-6
        assert left_1s_35 == backend.neutral_pulse_us + 50
        assert right_1s_35 == backend.neutral_pulse_us - 50

        backend.update_system_config({"rover_max_speed_pct": 100})
        backend._current_left_val = 0.0
        backend._current_right_val = 0.0
        for _ in range(30):  # 1.0 second at 100% speed cap must produce the exact same +50 us offset
            left_1s_100, right_1s_100 = backend._step_drivetrain_values(0.0, 1.0, brake=False, armed=True)
        assert left_1s_100 == left_1s_35
        assert right_1s_100 == right_1s_35

        # Continue holding for remaining 9.0 seconds (270 frames) to reach full 100% speed (2000 us / 1000 us)
        for _ in range(270):
            left_full, right_full = backend._step_drivetrain_values(0.0, 1.0, brake=False, armed=True)
        assert backend._current_left_val == 1.0
        assert left_full == backend.max_pulse_us

        # Restore 35% speed cap and verify ceiling clamp at 35% (175 us offset after 3.5s = 105 frames)
        backend.update_system_config({"rover_max_speed_pct": 35})
        backend._current_left_val = 0.0
        backend._current_right_val = 0.0
        full_offset = int(round((backend.max_pulse_us - backend.neutral_pulse_us) * (backend.max_speed_pct / 100.0)))
        for _ in range(110):
            left_p, right_p = backend._step_drivetrain_values(0.0, 1.0, brake=False, armed=True)
        cap_norm = backend.max_speed_pct / 100.0
        assert abs(backend._current_left_val - min(1.0, 1.0 + backend.steering_trim) * cap_norm) < 1e-6
        assert abs(backend._current_right_val - max(-1.0, 1.0 - backend.steering_trim) * cap_norm) < 1e-6
        assert left_p == backend.neutral_pulse_us + full_offset

        # 2a. Verify releasing to 0.0 with brake=False glides smoothly across the 1.5s full-scale coast_decel_time_sec cushion
        for _ in range(5):
            left_coast, right_coast = backend._step_drivetrain_values(0.0, 0.0, brake=False, armed=True)
        assert backend._current_left_val > 0.2
        for _ in range(45):
            left_coast, right_coast = backend._step_drivetrain_values(0.0, 0.0, brake=False, armed=True)
        assert backend._current_left_val == 0.0
        assert backend._current_right_val == 0.0
        assert left_coast == backend.neutral_pulse_us
        assert right_coast == backend.neutral_pulse_us

        # 2b. Verify holding B (brake=True) ramps back to neutral (1500 us) across the fast 0.25s braking cushion
        for _ in range(110):
            backend._step_drivetrain_values(0.0, 1.0, brake=False, armed=True)
        for _ in range(10):
            left_dec, right_dec = backend._step_drivetrain_values(0.0, 0.0, brake=True, armed=True)
        assert backend._current_left_val == 0.0
        assert backend._current_right_val == 0.0
        assert left_dec == backend.neutral_pulse_us
        assert right_dec == backend.neutral_pulse_us

        # 3. Verify stationary turn in place uses the same 50 us/sec ramp up to active_offset
        for _ in range(30):  # 1.0 second of turning in place -> 50 us offset on both wheels
            left_t1, right_t1 = backend._step_drivetrain_values(-1.0, 0.0, brake=False, armed=True)
        assert left_t1 == backend.neutral_pulse_us - 50
        assert right_t1 == backend.neutral_pulse_us - 50
        for _ in range(80):  # Reach full 35% cap (175 us offset) after 3.5s total
            left_t, right_t = backend._step_drivetrain_values(-1.0, 0.0, brake=False, armed=True)
        assert abs(backend._current_left_val - (-cap_norm)) < 1e-6
        assert abs(backend._current_right_val - cap_norm) < 1e-6
        assert left_t == backend.neutral_pulse_us - full_offset
        assert right_t == backend.neutral_pulse_us - full_offset

        # 4. Verify Joy-Con ZR=forward (+1.0), R=reverse (-1.0), B=brake, and X click=mode switch
        app = TeleopApp()
        posted = []
        app._post = lambda ep, data: posted.append((ep, data))
        base_buttons = JoyConDriver.neutral_report()["buttons"]
        try:
            # ZR -> Forward (+1.0)
            btn_zr = dict(base_buttons, zr=True)
            app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.0}, "buttons": btn_zr})
            drive_cmds = [d for ep, d in posted if ep == "/motor/drive"]
            assert drive_cmds[-1]["y"] == 1.0
            assert drive_cmds[-1]["brake"] is False
            assert drive_cmds[-1]["armed"] is True

            # R -> Reverse (-1.0)
            btn_r = dict(base_buttons, r=True)
            app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.0}, "buttons": btn_r})
            drive_cmds = [d for ep, d in posted if ep == "/motor/drive"]
            assert drive_cmds[-1]["y"] == -1.0
            assert drive_cmds[-1]["brake"] is False

            # B -> Brake (y=0.0, brake=True)
            btn_b = dict(base_buttons, b=True)
            app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.0}, "buttons": btn_b})
            drive_cmds = [d for ep, d in posted if ep == "/motor/drive"]
            assert drive_cmds[-1]["y"] == 0.0
            assert drive_cmds[-1]["brake"] is True

            # X click -> Switch to AUX (armed=False)
            btn_x = dict(base_buttons, x=True)
            app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.0}, "buttons": btn_x})
            app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.0}, "buttons": dict(base_buttons)})
            assert app.mode == "AUX"
            drive_cmds = [d for ep, d in posted if ep == "/motor/drive"]
            assert drive_cmds[-1]["armed"] is False
        finally:
            app.shutdown()

        # 5. Verify system config update persists and synchronizes through DrivetrainController
        updated = backend.update_system_config({"rover_max_speed_pct": 30})
        assert updated["rover_max_speed_pct"] == 30
        assert backend.max_speed_pct == 30
    finally:
        backend.update_system_config({"rover_max_speed_pct": orig_speed})


def test_honest_connection_statuses_and_disconnect_disarm():
    backend = RobotBackend(config_dir=os.path.join(REPO_ROOT, "config"))

    # 1. Drivetrain starts DISCONNECTED and only becomes CONNECTED upon receiving a STAT: line within stat_timeout_sec
    assert backend.get_drivetrain_telemetry()["connected"] is False
    backend.drivetrain._ingest_serial_chunk("STAT:WEB,0,0,0,0,992,992,992,0,0\n", 100.0)
    assert backend.get_drivetrain_telemetry()["connected"] is True
    backend.drivetrain._update_connection_mode(100.0 + backend.drivetrain.stat_timeout_sec + 0.1)
    assert backend.get_drivetrain_telemetry()["connected"] is False

    # 2. Unplugged Gantry Servo 8 (connected=False) returns None for raw/pos/normalized
    backend.feetech.servos[8]["connected"] = False
    s_tel_unplugged = backend.get_servo_telemetry()
    assert s_tel_unplugged["servos"][8]["raw"] is None
    assert s_tel_unplugged["servos"][8]["pos"] is None
    assert s_tel_unplugged["servos"][8]["normalized"] is None

    # 3. BusPowerManager starts DISCONNECTED and uses min_bus_voltage from power_config.json
    assert backend.power_manager.state == "DISCONNECTED"
    assert backend.power_manager.pogo_connected is False
    p_unplugged = backend.power_manager.evaluate_servo_telemetry(s_tel_unplugged)
    assert p_unplugged["servos_powered"] is False
    assert p_unplugged["power_mode"] == "NO_12V"

    # 4. TeleopApp starts with joycon_connected=False and handle_disconnect() disarms drivetrain
    app = TeleopApp()
    posted = []
    app._post = lambda ep, data: posted.append((ep, data))
    base_buttons = JoyConDriver.neutral_report()["buttons"]
    try:
        assert app.joycon_connected is False
        btn_zr = dict(base_buttons, zr=True)
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.0}, "buttons": btn_zr})
        assert app.joycon_connected is True
        app.handle_disconnect()
        assert app.joycon_connected is False
        assert app.btn_zr is False
        drive_cmds = [d for ep, d in posted if ep == "/motor/drive"]
        assert drive_cmds[-1]["armed"] is False
        assert drive_cmds[-1]["y"] == 0.0
    finally:
        app.shutdown()

    # 5. BlueZ pairing checks reject [DEL] events, non-target MACs, and failed pair outputs
    assert _extract_live_discovery_mac("[DEL] Device 5C:52:1E:1C:53:82 Joy-Con (R)", "5C:52:1E:1C:53:82") is None
    assert _extract_live_discovery_mac("[CHG] Device 5C:52:1E:1C:53:82 Connected: no", "5C:52:1E:1C:53:82") is None
    assert _extract_live_discovery_mac("[NEW] Device E0:F6:B5:80:10:BD Joy-Con (R)", "5C:52:1E:1C:53:82") is None
    assert _extract_live_discovery_mac("\x1b[0;92m[NEW]\x1b[0m Device 5C:52:1E:1C:53:82 Joy-Con (R)", "5C:52:1E:1C:53:82") == "5C:52:1E:1C:53:82"
    assert _extract_live_discovery_mac("[CHG] Device 5C:52:1E:1C:53:82 RSSI: -50", "5C:52:1E:1C:53:82") == "5C:52:1E:1C:53:82"
    assert _is_pair_output_successful("Attempting to pair\nFailed to pair: org.bluez.Error.Failed", "00:00:00:00:00:00") is False
    assert _is_pair_output_successful("Attempting to pair\nFailed to pair: org.bluez.Error.AlreadyExists", "00:00:00:00:00:00") is True
    assert _is_pair_output_successful("Attempting to pair\nPairing successful", "00:00:00:00:00:00") is True

    # 6. JoyConDriver parse_report_3F increments counter and triggers 0x30 mode switch
    drv = JoyConDriver()
    mode_requests = []
    drv._enable_sensors_and_full_reports = lambda: (mode_requests.append(1) or True)
    raw_3f = bytes([0x3F, 0x01, 0x00, 0x08, 0x00, 0x80, 0x00, 0x80, 0x00, 0x00, 0x00, 0x00])
    rep_3f = drv.parse_report_3F(raw_3f)
    assert rep_3f is not None
    assert rep_3f["buttons"]["a"] is True
    assert rep_3f["buttons"]["y"] is False
    assert len(mode_requests) == 1


def test_rover_mode_posture_stepping():
    driver = JoyConDriver()
    total_cal_frames = driver.warmup_frames_target + driver.auto_zero_samples
    # Simulate a Joy-Con whose resting Y axis is drifted near the bottom rail (e.g. 460)
    for _ in range(total_cal_frames):
        driver.parse_report_30(_make_report_30(stick_x=2193, stick_y=460, b4=0x00))
    assert driver.zero_calibrated is True
    assert driver.center_x == 2193
    assert driver.center_y == driver.stick_center_default

    rep_click = driver.parse_report_30(_make_report_30(stick_x=2193, stick_y=700, b4=0x04))
    assert rep_click["buttons"]["stick_click"] is True
    assert rep_click["stick"]["norm_y"] < 0.0
    rep_no_click = driver.parse_report_30(_make_report_30(stick_x=2193, stick_y=_DEFAULT_STICK_CENTER, b4=0x00))
    assert rep_no_click["buttons"]["stick_click"] is False

    app = TeleopApp()
    posted = []
    app._post = lambda ep, data: posted.append((ep, data))
    base_buttons = JoyConDriver.neutral_report()["buttons"]

    try:
        assert app.mode == "ROVER"
        assert app.posture_order[app.posture_index] == "tuck"

        # 1. Vertical deflection WITHOUT stick_click must NOT trigger posture step
        app.last_posture_step_time = 0.0
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.8}, "buttons": dict(base_buttons)})
        assert len([d for ep, d in posted if ep == "/motor/multi_servo"]) == 0

        # 2. Stick click + vertical deflection WHILE turning (norm_x outside deadzone) must NOT trigger posture step
        btn_click = dict(base_buttons, stick_click=True)
        app.process_report({"stick": {"norm_x": 0.5, "norm_y": 0.8}, "buttons": btn_click})
        assert len([d for ep, d in posted if ep == "/motor/multi_servo"]) == 0

        # 3. Stick click + UP with centered steering steps tuck -> sit (arm servos 1-6 only)
        app.last_posture_step_time = 0.0
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.8}, "buttons": btn_click})
        multi_cmds = [d for ep, d in posted if ep == "/motor/multi_servo"]
        assert len(multi_cmds) == 1
        assert app.posture_order[app.posture_index] == "sit"
        assert set(multi_cmds[-1]["targets"].keys()) == {"1", "2", "3", "4", "5", "6"}
        assert multi_cmds[-1]["targets"]["2"] == float(app.poses["sit"]["2"])

        # Holding stick_click + UP remains latched and does not double-step to stand
        app.last_posture_step_time = 0.0
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.8}, "buttons": btn_click})
        assert len([d for ep, d in posted if ep == "/motor/multi_servo"]) == 1
        assert app.posture_order[app.posture_index] == "sit"

        # Release click -> unlatches; next click + UP steps sit -> stand
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.8}, "buttons": dict(base_buttons)})
        app.last_posture_step_time = 0.0
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.8}, "buttons": btn_click})
        multi_cmds = [d for ep, d in posted if ep == "/motor/multi_servo"]
        assert len(multi_cmds) == 2
        assert app.posture_order[app.posture_index] == "stand"
        assert multi_cmds[-1]["targets"]["2"] == float(app.poses["stand"]["2"])

        # Release and click + UP again at stand clamps at stand and plays limit chime
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.0}, "buttons": dict(base_buttons)})
        app.last_posture_step_time = 0.0
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.8}, "buttons": btn_click})
        assert len([d for ep, d in posted if ep == "/motor/multi_servo"]) == 2
        assert app.posture_order[app.posture_index] == "stand"
        sound_cmds = [d for ep, d in posted if ep == "/play_sound"]
        assert sound_cmds[-1]["event"] == app.config["chimes"]["posture_limit"]

        # Return to center, then click + DOWN steps stand -> sit -> tuck
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.0}, "buttons": dict(base_buttons)})
        app.last_posture_step_time = 0.0
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": -0.8}, "buttons": btn_click})
        assert app.posture_order[app.posture_index] == "sit"

        app.process_report({"stick": {"norm_x": 0.0, "norm_y": 0.0}, "buttons": dict(base_buttons)})
        app.last_posture_step_time = 0.0
        app.process_report({"stick": {"norm_x": 0.0, "norm_y": -0.8}, "buttons": btn_click})
        assert app.posture_order[app.posture_index] == "tuck"
    finally:
        app.shutdown()


if __name__ == "__main__":
    test_driver_clamps_stick_to_zero_until_calibrated()
    test_recalibration_has_no_double_offset()
    test_aux_mode_gantry_discrete_step_no_midstep_halt()
    test_backend_gantry_and_pedestal_limits()
    test_drivetrain_direct_drive_and_config_sync()
    test_honest_connection_statuses_and_disconnect_disarm()
    test_rover_mode_posture_stepping()
    print("ALL TESTS PASSED")
