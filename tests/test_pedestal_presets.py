import unittest
from unittest.mock import MagicMock, patch

from pi4b.daemon.backend import RobotBackend, PEDESTAL_PRESETS

class TestPedestalPresets(unittest.TestCase):
    def test_pedestal_presets_definition(self):
        """Verify discrete 8-slot octant grid [0.0, 12.5, ..., 100.0]"""
        expected = [0.0, 12.5, 25.0, 37.5, 50.0, 62.5, 75.0, 87.5, 100.0]
        self.assertEqual(PEDESTAL_PRESETS, expected)
        self.assertEqual(len(PEDESTAL_PRESETS), 9)

    def test_calc_next_s7_preset_right_full_cycle(self):
        """Verify rightward stepping through all octants to 100% stop"""
        backend = RobotBackend()
        pos = 0.0
        for expected in [12.5, 25.0, 37.5, 50.0, 62.5, 75.0, 87.5]:
            target, at_limit = backend.calc_next_s7_preset(pos, "right")
            self.assertEqual(target, expected)
            self.assertFalse(at_limit)
            pos = target

        # Step to 100%
        target, at_limit = backend.calc_next_s7_preset(pos, "right")
        self.assertEqual(target, 100.0)
        self.assertTrue(at_limit)

        # At 100% bumper stop
        target, at_limit = backend.calc_next_s7_preset(100.0, "right")
        self.assertEqual(target, 100.0)
        self.assertTrue(at_limit)

    def test_calc_next_s7_preset_left_full_cycle(self):
        """Verify leftward stepping through all octants to 0% stop"""
        backend = RobotBackend()
        pos = 100.0
        for expected in [87.5, 75.0, 62.5, 50.0, 37.5, 25.0, 12.5]:
            target, at_limit = backend.calc_next_s7_preset(pos, "left")
            self.assertEqual(target, expected)
            self.assertFalse(at_limit)
            pos = target

        # Step to 0%
        target, at_limit = backend.calc_next_s7_preset(pos, "left")
        self.assertEqual(target, 0.0)
        self.assertTrue(at_limit)

        # At 0% bumper stop
        target, at_limit = backend.calc_next_s7_preset(0.0, "left")
        self.assertEqual(target, 0.0)
        self.assertTrue(at_limit)

    def test_calc_next_s7_preset_off_grid_position(self):
        """Verify snapping from live physical position (e.g. 43.87%)"""
        backend = RobotBackend()
        curr_pos = 43.87

        # Right from 43.87% should snap up to 50.0%
        target_r, at_limit_r = backend.calc_next_s7_preset(curr_pos, "right")
        self.assertEqual(target_r, 50.0)
        self.assertFalse(at_limit_r)

        # Left from 43.87% should snap down to 37.5%
        target_l, at_limit_l = backend.calc_next_s7_preset(curr_pos, "left")
        self.assertEqual(target_l, 37.5)
        self.assertFalse(at_limit_l)

    def test_calc_next_s7_preset_backlash_tolerance(self):
        """Verify +/- 0.5% resting sensor error does not cause double steps or reverse steps"""
        backend = RobotBackend()

        # Sitting at 49.5% (commanded 50.0%, slightly under)
        target_r, _ = backend.calc_next_s7_preset(49.5, "right")
        self.assertEqual(target_r, 62.5)
        target_l, _ = backend.calc_next_s7_preset(49.5, "left")
        self.assertEqual(target_l, 37.5)

        # Sitting at 50.5% (commanded 50.0%, slightly over)
        target_r, _ = backend.calc_next_s7_preset(50.5, "right")
        self.assertEqual(target_r, 62.5)
        target_l, _ = backend.calc_next_s7_preset(50.5, "left")
        self.assertEqual(target_l, 37.5)

    def test_calc_next_s7_preset_invalid_direction(self):
        backend = RobotBackend()
        with self.assertRaises(ValueError):
            backend.calc_next_s7_preset(50.0, "up")

    def test_step_pedestal_preset_execution(self):
        """Verify step_pedestal_preset queries live position and calls set_servo_target"""
        backend = RobotBackend()
        backend.servos[7]["normalized"] = 50.0
        backend.set_servo_target = MagicMock(return_value=True)

        ok, moved, msg, target_pct, at_limit = backend.step_pedestal_preset("right")
        self.assertTrue(ok)
        self.assertTrue(moved)
        self.assertEqual(target_pct, 62.5)
        self.assertFalse(at_limit)
        backend.set_servo_target.assert_called_once_with(7, 62.5)

    def test_step_pedestal_preset_at_bumper_stop(self):
        """Verify step_pedestal_preset at limit returns moved=False without sending write"""
        backend = RobotBackend()
        backend.servos[7]["normalized"] = 100.0
        backend.set_servo_target = MagicMock()

        ok, moved, msg, target_pct, at_limit = backend.step_pedestal_preset("right")
        self.assertTrue(ok)
        self.assertFalse(moved)
        self.assertTrue(at_limit)
        self.assertEqual(target_pct, 100.0)
        assert "limit reached" in msg
        backend.set_servo_target.assert_not_called()

class TestJoyConPedestalAUX(unittest.TestCase):
    @patch("zmq.Context")
    def setUp(self, mock_zmq):
        from pi4b.apps.joycon_app.app import TeleopApp
        self.app = TeleopApp()
        self.app._post = MagicMock()
        self.app.mode = "AUX"
        self.app.is_armed = False

    def test_aux_pedestal_single_click_right(self):
        """Single press of R button in AUX mode must trigger exactly one /pedestal_step right"""
        # 1. First report with R pressed
        report = {"buttons": {"r": True, "zr": False}, "stick": {"norm_x": 0.0, "norm_y": 0.0}}
        self.app.process_report(report)

        self.app._post.assert_called_once_with("/pedestal_step", {"app_name": "joycon_app", "direction": "right"})
        self.app._post.reset_mock()

        # 2. Hold R across 5 subsequent reports (no release)
        for _ in range(5):
            self.app.process_report(report)

        # Must NOT call _post again while held
        self.app._post.assert_not_called()

    def test_aux_pedestal_single_click_left(self):
        """Single press of ZR button in AUX mode must trigger exactly one /pedestal_step left"""
        report = {"buttons": {"r": False, "zr": True}, "stick": {"norm_x": 0.0, "norm_y": 0.0}}
        self.app.process_report(report)

        self.app._post.assert_called_once_with("/pedestal_step", {"app_name": "joycon_app", "direction": "left"})
        self.app._post.reset_mock()

        # Hold ZR across subsequent reports
        for _ in range(5):
            self.app.process_report(report)

        self.app._post.assert_not_called()

    def test_aux_pedestal_cooldown_rearm(self):
        """Releasing and re-pressing before cooldown expires must be rejected, but succeeds after cooldown"""
        # Step 1: Click R
        t0 = 1000.0
        with patch("time.time", return_value=t0):
            self.app.process_report({"buttons": {"r": True, "zr": False}, "stick": {"norm_x": 0.0, "norm_y": 0.0}})
        self.app._post.assert_called_once_with("/pedestal_step", {"app_name": "joycon_app", "direction": "right"})
        self.app._post.reset_mock()

        # Release R at t0 + 0.1s
        with patch("time.time", return_value=t0 + 0.1):
            self.app.process_report({"buttons": {"r": False, "zr": False}, "stick": {"norm_x": 0.0, "norm_y": 0.0}})

        # Press R again at t0 + 0.2s (faster than 0.4s cooldown)
        with patch("time.time", return_value=t0 + 0.2):
            self.app.process_report({"buttons": {"r": True, "zr": False}, "stick": {"norm_x": 0.0, "norm_y": 0.0}})
        # Should be rejected by cooldown
        self.app._post.assert_not_called()

        # Release at t0 + 0.3s
        with patch("time.time", return_value=t0 + 0.3):
            self.app.process_report({"buttons": {"r": False, "zr": False}, "stick": {"norm_x": 0.0, "norm_y": 0.0}})

        # Press R again at t0 + 0.45s (after cooldown)
        with patch("time.time", return_value=t0 + 0.45):
            self.app.process_report({"buttons": {"r": True, "zr": False}, "stick": {"norm_x": 0.0, "norm_y": 0.0}})
        self.app._post.assert_called_once_with("/pedestal_step", {"app_name": "joycon_app", "direction": "right"})

    def test_aux_simultaneous_r_zr_ignored(self):
        """Pressing both R and ZR simultaneously must not trigger any step"""
        report = {"buttons": {"r": True, "zr": True}, "stick": {"norm_x": 0.0, "norm_y": 0.0}}
        self.app.process_report(report)
        self.app._post.assert_not_called()

if __name__ == "__main__":
    unittest.main()
