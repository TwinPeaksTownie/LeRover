import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, os.path.join(REPO_ROOT, "pi4b"))
sys.path.insert(0, os.path.join(REPO_ROOT, "pi4b", "services", "joycon_service"))

from joycon_driver import JoyConDriver, load_driver_config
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


def test_backend_runaway_reset_and_gantry_limits():
    backend = RobotBackend(config_dir=os.path.join(REPO_ROOT, "config"))
    orig_gantry_pos = backend.get_current_gantry_pos()
    try:
        backend.runaway_triggered = True
        backend.drivetrain_telemetry["runaway_triggered"] = True

        # Sending neutral drive command clears runaway latch
        backend.set_drive(0.0, 0.0)
        assert backend.runaway_triggered is False
        assert backend.drivetrain_telemetry["runaway_triggered"] is False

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
        backend._pedestal_motion_start_time = time.time()
        assert backend.is_pedestal_moving() is True
        ok_p, moved_p, msg_p, target_p, at_limit_p = backend.step_pedestal_preset("right")
        assert ok_p is True
        assert moved_p is False
        assert at_limit_p is False
        backend._pedestal_motion_start_time = 0.0
        assert backend.is_pedestal_moving() is False
    finally:
        backend.sync_gantry_position(orig_gantry_pos)


def test_drivetrain_slew_and_config_sync():
    backend = RobotBackend(config_dir=os.path.join(REPO_ROOT, "config"))
    orig_speed = backend.max_speed_pct
    try:
        # 1. Verify single R click frame gently ramps via apply_asymmetric_slew instead of jumping to full pulse offset
        left_p, right_p = backend._step_drivetrain_values(0.0, 1.0)
        full_offset = int((backend.max_pulse_us - backend.neutral_pulse_us) * (backend.max_speed_pct / 100.0))
        assert 0 < (left_p - backend.neutral_pulse_us) < full_offset
        assert 0 < (backend.neutral_pulse_us - right_p) < full_offset

        # 2. Verify releasing to 0.0 smoothly decelerates rather than snapping in 1 frame from full speed
        backend._current_left_val = 1.0
        backend._current_right_val = 1.0
        left_dec, right_dec = backend._step_drivetrain_values(0.0, 0.0)
        assert 0.0 < backend._current_left_val < 1.0
        assert 0.0 < backend._current_right_val < 1.0
        assert left_dec > backend.neutral_pulse_us
        assert right_dec < backend.neutral_pulse_us

        # 3. Verify stationary turn scales by turn_scale and ramps smoothly
        backend._current_left_val = 0.0
        backend._current_right_val = 0.0
        backend._step_drivetrain_values(-1.0, 0.0)
        assert backend._current_left_val < 0.0
        assert backend._current_right_val > 0.0
        assert abs(backend._current_left_val) <= backend.turn_scale

        # 4. Verify system config update persists and synchronizes
        updated = backend.update_system_config({"rover_max_speed_pct": 30})
        assert updated["rover_max_speed_pct"] == 30
        assert backend.max_speed_pct == 30
    finally:
        backend.update_system_config({"rover_max_speed_pct": orig_speed})


if __name__ == "__main__":
    test_driver_clamps_stick_to_zero_until_calibrated()
    test_recalibration_has_no_double_offset()
    test_aux_mode_gantry_discrete_step_no_midstep_halt()
    test_backend_runaway_reset_and_gantry_limits()
    test_drivetrain_slew_and_config_sync()
    print("ALL TESTS PASSED")
