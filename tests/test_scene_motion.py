import json
import os
import random
import tempfile
import threading
import unittest

from pi4b.daemon.scene_motion import SceneMotionController

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(REPO_ROOT, "config")


class FakeDrivetrain:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.max_speed_pct = 35
        self.accel_rate_us_per_sec = 50.0


class FakeBackend:
    def __init__(self) -> None:
        self.config_dir = CONFIG_DIR
        self.drivetrain = FakeDrivetrain()
        self.multi_calls = []
        self.multi_meta = []
        self.servo_calls = []
        self.drive_calls = []

    def set_multi_servo_targets(self, targets, duration=None, acc=None, speed=None):
        self.multi_calls.append((dict(targets), duration))
        self.multi_meta.append({"duration": duration, "acc": acc, "speed": speed})
        return True

    def set_servo_target(self, sid, norm_target, speed=None):
        self.servo_calls.append((int(sid), float(norm_target), speed))
        return True

    def set_drive(self, x, y, brake=False, armed=True):
        self.drive_calls.append((float(x), float(y), bool(brake), bool(armed)))


class FakeAppManager:
    def __init__(self, active_app="scene_client_app") -> None:
        self.active_app = active_app

    def has_control(self, app_name: str) -> bool:
        return self.active_app == app_name


class TestSceneMotionController(unittest.TestCase):
    def _make_ctrl(self, seed: int = 42):
        backend = FakeBackend()
        app_mgr = FakeAppManager()
        ctrl = SceneMotionController(
            backend=backend,
            app_manager=app_mgr,
            config_dir=CONFIG_DIR,
            rng=random.Random(seed),
        )
        return ctrl, backend, app_mgr

    def test_persistent_stance_holds_without_tuck(self):
        ctrl, backend, _ = self._make_ctrl()
        res = ctrl.set_stance("stand", duration=1.0)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(ctrl.current_stance, "stand")
        targets, dur = backend.multi_calls[-1]
        self.assertEqual(dur, 1.0)
        self.assertEqual(targets, {1: 50.0, 2: 26.0, 3: 46.0, 4: 70.0, 5: 50.0, 6: 1.0})

    def test_relative_gesture_returns_to_active_stance_not_tuck(self):
        ctrl, backend, _ = self._make_ctrl()
        ctrl.set_stance("stand", duration=0.5)
        backend.multi_calls.clear()

        ctrl.play_gesture("head_wiggle", duration_sec=0.5, repeat_to_fill=False, return_to_stance=True)
        ctrl._gesture_thread.join(timeout=3.0)

        self.assertGreaterEqual(len(backend.multi_calls), 2)
        for targets, _ in backend.multi_calls:
            self.assertEqual(set(targets.keys()), {5, 6})
        final_targets, _ = backend.multi_calls[-1]
        self.assertEqual(final_targets, {5: 50.0, 6: 1.0})

    def test_coupled_spine_math_uses_elbow_ratio(self):
        ctrl, _, _ = self._make_ctrl()
        ctrl.set_stance("stand", duration=0.5)
        coupled = ctrl.compute_coupled_spine_targets(ctrl.stance_targets, spine_delta=4.0)
        self.assertAlmostEqual(coupled[2], 30.0)
        self.assertAlmostEqual(coupled[3], 46.0 - 4.0 * 1.15)
        self.assertAlmostEqual(coupled[4], 70.0 + 4.0 * 0.25)

    def test_breathing_rotates_groups_and_isolates_servos(self):
        ctrl, backend, _ = self._make_ctrl(seed=7)
        ctrl.set_stance("stand", duration=0.2)
        ctrl._busy_until = 0.0
        ctrl.set_breathing(True)
        backend.multi_calls.clear()

        b1 = ctrl.execute_breathing_beat()
        b2 = ctrl.execute_breathing_beat()
        b3 = ctrl.execute_breathing_beat()

        self.assertEqual(b1["group"], "base_yaw")
        self.assertTrue(set(b1["targets"].keys()).issubset({1, 7}))
        self.assertEqual(len(b1["targets"]), 1)

        self.assertEqual(b2["group"], "wrist_roll_jaw")
        self.assertTrue(set(b2["targets"].keys()).issubset({5, 6}))

        self.assertEqual(b3["group"], "coupled_spine")
        self.assertEqual(set(b3["targets"].keys()), {2, 3, 4})

    def test_base_yaw_breathing_uses_both_servo_1_and_servo_7(self):
        ctrl, _, _ = self._make_ctrl(seed=42)
        ctrl.set_stance("stand", duration=0.2)
        ctrl._busy_until = 0.0
        ctrl.set_breathing(True)

        seen_sids = set()
        for _ in range(25):
            beat = ctrl.execute_breathing_beat(forced_group="base_yaw")
            self.assertIsNotNone(beat)
            seen_sids.update(beat["targets"].keys())
        self.assertEqual(seen_sids, {1, 7})

    def test_breathing_skips_spine_and_yaw_in_tuck(self):
        ctrl, _, _ = self._make_ctrl(seed=11)
        ctrl.set_stance("tuck", duration=0.2)
        ctrl._busy_until = 0.0
        ctrl.set_breathing(True)

        beat = ctrl.execute_breathing_beat()
        self.assertIsNotNone(beat)
        self.assertEqual(beat["group"], "wrist_roll_jaw")

    def test_breathing_preempts_when_busy_or_external_motion(self):
        ctrl, _, _ = self._make_ctrl()
        ctrl.set_stance("stand", duration=0.2)
        ctrl._busy_until = 0.0
        ctrl.set_breathing(True)
        ctrl.notify_external_motion(duration=1.0)
        self.assertIsNone(ctrl.execute_breathing_beat())

    def test_aux_control_does_not_overwrite_arm(self):
        ctrl, backend, _ = self._make_ctrl()
        ctrl.set_stance("stand", duration=0.2)
        backend.multi_calls.clear()
        backend.servo_calls.clear()

        res = ctrl.set_aux(pedestal_pct=75.0, gantry_pct=25.0, duration=0.8)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(backend.multi_calls, [({7: 75.0}, 0.8)])
        self.assertEqual(backend.servo_calls, [(8, 25.0, 400)])
        self.assertEqual(ctrl.stance_targets[7], 75.0)
        self.assertEqual(ctrl.stance_targets[8], 25.0)

    def test_wheel_nudge_clamps_speed_brakes_and_restores_limit(self):
        ctrl, backend, _ = self._make_ctrl()
        res = ctrl.drive_nudge(x=-0.75, y=0.0, duration_sec=0.2, speed_pct=150)
        self.assertEqual(res["speed_pct"], 100)
        ctrl._drive_thread.join(timeout=2.0)

        self.assertGreaterEqual(len(backend.drive_calls), 2)
        self.assertTrue(any(x == -0.75 and y == 0.0 and not brake for x, y, brake, _ in backend.drive_calls))
        # Ends with gentle coast (brake=False), never abrupt hard brake
        self.assertEqual(backend.drive_calls[-1], (0.0, 0.0, False, True))
        self.assertEqual(backend.drivetrain.max_speed_pct, 35)
        self.assertEqual(backend.drivetrain.accel_rate_us_per_sec, 50.0)

    def test_wheel_nudge_duration_safety_cap_without_unlock(self):
        ctrl, _, _ = self._make_ctrl()
        res_locked = ctrl.drive_nudge(x=-0.75, y=0.0, duration_sec=15.0, speed_pct=5, allow_long_duration=False)
        self.assertEqual(res_locked["duration_sec"], 4.0)
        self.assertEqual(res_locked["speed_pct"], 5)
        ctrl._cancel_drive_nudge()

        res_unlocked = ctrl.drive_nudge(x=-0.75, y=0.0, duration_sec=6.0, speed_pct=5, allow_long_duration=True)
        self.assertEqual(res_unlocked["duration_sec"], 6.0)
        ctrl._cancel_drive_nudge()

    def test_tracking_deadband_and_breathing_coexistence(self):
        ctrl, backend, _ = self._make_ctrl()
        ctrl.set_stance("stand", duration=0.2)
        ctrl._busy_until = 0.0
        ctrl.set_breathing(True)
        ctrl.set_tracking("arm_aim")
        backend.multi_calls.clear()

        r_dead = ctrl.update_tracking_target(0.02, -0.01, confidence=0.95)
        self.assertEqual(r_dead["status"], "deadband")
        self.assertEqual(backend.multi_calls, [])

        r_move = ctrl.update_tracking_target(0.5, -0.5, confidence=0.95)
        self.assertEqual(r_move["status"], "ok")
        self.assertEqual(set(r_move["targets"].keys()), {1, 4})
        self.assertAlmostEqual(r_move["targets"][1], 54.0)
        self.assertAlmostEqual(r_move["targets"][4], 66.0)

        beat = ctrl.execute_breathing_beat()
        self.assertIsNotNone(beat)
        self.assertNotEqual(beat["group"], "base_yaw")

    def test_scene_stance_reads_live_edits_from_piranha_pose_scene_file(self):
        ctrl, backend, _ = self._make_ctrl()
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_presets = os.path.join(tmpdir, "presets_scene.json")
            with open(temp_presets, "w", encoding="utf-8") as f:
                json.dump({
                    "stand": {
                        "normalized": {
                            "shoulder_pan": 50.0,
                            "shoulder_lift": 26.0,
                            "elbow_flex": 46.0,
                            "wrist_flex": 61.5,
                            "wrist_roll": 50.0,
                            "gripper": 1.0,
                        }
                    }
                }, f)
            ctrl.config["presets_file"] = temp_presets
            res = ctrl.set_stance("stand", duration=0.8)
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["targets"][4], 61.5)
            targets, _ = backend.multi_calls[-1]
            self.assertEqual(targets[4], 61.5)

    def test_balloon_strike_fires_immediately_from_live_preset_and_returns_to_ready(self):
        ctrl, backend, _ = self._make_ctrl()
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_presets = os.path.join(tmpdir, "presets_scene.json")
            with open(temp_presets, "w", encoding="utf-8") as f:
                json.dump({
                    "balloon_ready": {
                        "normalized": {
                            "shoulder_pan": 50.0,
                            "shoulder_lift": 4.0,
                            "elbow_flex": 69.0,
                            "wrist_flex": 54.0,
                            "wrist_roll": 49.0,
                            "gripper": 0.0,
                        }
                    },
                    "balloon_strike": {
                        "normalized": {
                            "shoulder_pan": 50.0,
                            "shoulder_lift": 42.0,
                            "elbow_flex": 21.0,
                            "wrist_flex": 44.0,
                            "wrist_roll": 49.0,
                            "gripper": 0.0,
                        }
                    },
                }, f)
            ctrl.config["presets_file"] = temp_presets
            ctrl.set_stance("balloon_ready", duration=0.5)
            backend.multi_calls.clear()
            backend.multi_meta.clear()

            # Step 0 must dispatch servo 3 synchronously before play_gesture returns
            # Even with a short duration_sec override, one-shot strike must not truncate step 1
            res = ctrl.play_gesture("balloon_strike", duration_sec=0.7, return_to_stance=True)
            self.assertEqual(res["status"], "started")
            self.assertGreaterEqual(len(backend.multi_calls), 1)
            lead_targets, lead_dur = backend.multi_calls[0]
            self.assertEqual(set(lead_targets.keys()), {3})
            self.assertEqual(lead_targets[3], 21.0)
            self.assertIsNone(lead_dur)
            self.assertEqual(backend.multi_meta[0]["speed"], 3400)
            self.assertEqual(backend.multi_meta[0]["acc"], 0)

            if ctrl._gesture_thread:
                ctrl._gesture_thread.join(timeout=2.5)
            self.assertEqual(len(backend.multi_calls), 3)

            punch_targets, punch_dur = backend.multi_calls[1]
            self.assertEqual(set(punch_targets.keys()), {1, 2, 4, 5, 6})
            self.assertEqual(punch_targets[2], 42.0)
            self.assertEqual(punch_targets[4], 44.0)
            self.assertAlmostEqual(punch_dur, 0.30)
            self.assertIsNone(backend.multi_meta[1]["speed"])
            self.assertEqual(backend.multi_meta[1]["acc"], 0)

            return_targets, return_dur = backend.multi_calls[2]
            self.assertEqual(set(return_targets.keys()), {1, 2, 3, 4, 5, 6})
            self.assertEqual(return_targets[2], 4.0)
            self.assertEqual(return_targets[3], 69.0)
            self.assertEqual(return_targets[4], 54.0)
            self.assertAlmostEqual(return_dur, 0.55)

    def test_joycon_plus_press_triggers_balloon_strike_and_skips_in_joycon_app(self):
        from pi4b.daemon.app_manager import AppManager
        ctrl, backend, _ = self._make_ctrl()
        mgr = AppManager.__new__(AppManager)
        mgr.active_app = "scene_client_app"
        mgr.scene_motion = ctrl
        mgr.btn_prev = {}
        mgr.press_start = {}
        mgr.hold_triggered = {}
        with open(os.path.join(CONFIG_DIR, "gestures_universal.json"), "r", encoding="utf-8") as f:
            mgr.universal_gestures = json.load(f)["gestures"]

        # Skip when driving with joycon_app
        mgr.active_app = "joycon_app"
        mgr._process_joycon_state({"buttons": {"plus": True}})
        self.assertEqual(len(backend.multi_calls), 0)
        mgr._process_joycon_state({"buttons": {"plus": False}})

        # Fire immediately on rising edge when scene_client_app is active
        mgr.active_app = "scene_client_app"
        mgr._process_joycon_state({"buttons": {"plus": True}})
        self.assertGreaterEqual(len(backend.multi_calls), 1)
        self.assertEqual(ctrl.current_stance, "balloon_ready")
        lead_targets, _ = backend.multi_calls[0]
        self.assertEqual(set(lead_targets.keys()), {3})

        # Holding plus must not re-fire
        count_after_press = len(backend.multi_calls)
        mgr._process_joycon_state({"buttons": {"plus": True}})
        self.assertEqual(len(backend.multi_calls), count_after_press)

        if ctrl._gesture_thread:
            ctrl._gesture_thread.join(timeout=2.5)


if __name__ == "__main__":
    unittest.main()
