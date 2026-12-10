import json
import logging
import os
import random
import threading
import time
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger("daemon.scene_motion")


_JOINT_NAME_TO_ID = {
    "shoulder_pan": 1,
    "shoulder_lift": 2,
    "elbow_flex": 3,
    "wrist_flex": 4,
    "wrist_roll": 5,
    "gripper": 6,
}


def _clamp_pct(val: float) -> float:
    return max(0.0, min(100.0, round(float(val), 2)))


class SceneMotionController:
    """
    Unified stateful motion arbiter for Rover inside the Pi hardware daemon.
    Owns persistent stances, relative gestures, aux pedestal/gantry moves,
    bounded wheel nudges, discrete turn-taking breathing, and camera tracking hooks.
    """

    def __init__(
        self,
        backend: Any,
        app_manager: Any,
        config_dir: str = "config",
        rng: Optional[random.Random] = None,
    ) -> None:
        self.backend = backend
        self.app_manager = app_manager
        self.config_dir = config_dir
        self.config_path = os.path.join(self.config_dir, "scene_motion_config.json")
        self.config = self._load_config()
        self._rng = rng if rng is not None else random.Random()

        self._lock = threading.RLock()
        self._shutdown_event = threading.Event()
        self._gesture_stop_event = threading.Event()
        self._gesture_thread: Optional[threading.Thread] = None
        self._drive_stop_event = threading.Event()
        self._drive_thread: Optional[threading.Thread] = None
        self._breathing_thread: Optional[threading.Thread] = None

        self.elbow_ratio = float(self.config["spine_coupling"]["elbow_ratio"])
        self.neck_pitch_comp_ratio = float(
            self.config["spine_coupling"]["neck_pitch_compensation_ratio"]
        )

        default_stance = str(self.config["default_stance"])
        if default_stance not in self.config["stances"]:
            raise KeyError(f"default_stance '{default_stance}' missing from stances config")

        self.current_stance: str = default_stance
        self.stance_targets: Dict[int, float] = self._build_stance_targets(default_stance)
        self.stance_targets[7] = float(self.config["aux_limits"]["pedestal_7"]["default_pct"])
        self.stance_targets[8] = float(self.config["aux_limits"]["gantry_8"]["default_pct"])

        self.breathing_enabled: bool = bool(self.config["breathing"]["enabled_by_default"])
        self.breathing_offsets: Dict[int, float] = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0, 7: 0.0}
        self.jaw_held_open: bool = False
        self._last_breathing_group: Optional[str] = None
        self._last_breathing_action: str = "idle"
        self._breathing_group_cursor: int = 0

        self.tracking_mode: str = str(self.config["tracking"]["default_mode"])
        self._last_tracking_target_ts: float = 0.0
        self._last_tracking_cmd_ts: float = 0.0

        self._active_gesture: Optional[str] = None
        self._wheel_nudge_active: bool = False
        self._busy_until: float = 0.0

    def _load_config(self) -> Dict[str, Any]:
        if not os.path.exists(self.config_path):
            raise FileNotFoundError(f"Missing required scene motion config: {self.config_path}")
        with open(self.config_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _resolve_presets_path(self) -> str:
        rel_path = str(self.config["presets_file"])
        if os.path.isabs(rel_path):
            return rel_path
        return os.path.normpath(os.path.join(self.config_dir, rel_path))

    def _load_live_scene_presets(self) -> Dict[str, Dict[int, float]]:
        presets_path = self._resolve_presets_path()
        if not os.path.exists(presets_path):
            raise FileNotFoundError(f"Missing required Piranha Pose scene presets file: {presets_path}")
        with open(presets_path, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
        out: Dict[str, Dict[int, float]] = {}
        for pose_name, entry in raw.items():
            if not isinstance(entry, dict):
                continue
            joint_map = entry["normalized"] if "normalized" in entry else (entry["rom_pct"] if "rom_pct" in entry else None)
            if not isinstance(joint_map, dict):
                continue
            mapped: Dict[int, float] = {}
            for jname, jid in _JOINT_NAME_TO_ID.items():
                if jname in joint_map:
                    mapped[jid] = _clamp_pct(float(joint_map[jname]))
            if len(mapped) == 6:
                out[str(pose_name).strip().lower()] = mapped
        return out

    def _build_stance_targets(self, stance_name: str) -> Dict[int, float]:
        live_presets = self._load_live_scene_presets()
        if stance_name in live_presets:
            return dict(live_presets[stance_name])
        stance_cfg = self.config["stances"][stance_name]
        arm_cfg = stance_cfg["arm"]
        return {int(sid): _clamp_pct(val) for sid, val in arm_cfg.items()}

    def start(self) -> None:
        self._shutdown_event.clear()
        if not (self._breathing_thread and self._breathing_thread.is_alive()):
            self._breathing_thread = threading.Thread(
                target=self._breathing_loop,
                daemon=True,
                name="SceneMotionBreathingLoop",
            )
            self._breathing_thread.start()
            logger.info("Started SceneMotionController breathing worker (stance=%s)", self.current_stance)

    def stop_all(self) -> None:
        with self._lock:
            self.breathing_enabled = False
            self.tracking_mode = "off"
            self._active_gesture = None
            self._wheel_nudge_active = False
        self._gesture_stop_event.set()
        self._drive_stop_event.set()
        if self._gesture_thread and self._gesture_thread.is_alive():
            self._gesture_thread.join(timeout=0.5)
        if self._drive_thread and self._drive_thread.is_alive():
            self._drive_thread.join(timeout=0.5)
        try:
            self.backend.set_drive(0.0, 0.0, brake=True, armed=True)
        except Exception as exc:
            logger.warning("Failed to brake drivetrain during SceneMotionController.stop_all: %s", exc)

    def shutdown(self) -> None:
        self._shutdown_event.set()
        self.stop_all()
        if self._breathing_thread and self._breathing_thread.is_alive():
            self._breathing_thread.join(timeout=1.0)

    def _cancel_gesture(self) -> None:
        self._gesture_stop_event.set()
        t = self._gesture_thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=0.5)
        self._gesture_stop_event.clear()
        with self._lock:
            self._active_gesture = None

    def _cancel_drive_nudge(self) -> None:
        self._drive_stop_event.set()
        t = self._drive_thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=0.5)
        self._drive_stop_event.clear()
        with self._lock:
            self._wheel_nudge_active = False

    def _mark_busy(self, duration_sec: float) -> None:
        settle = float(self.config["breathing"]["post_action_settle_sec"])
        deadline = time.monotonic() + max(0.0, float(duration_sec)) + settle
        with self._lock:
            self._busy_until = max(self._busy_until, deadline)

    def notify_external_motion(self, targets: Optional[Dict[Any, Any]] = None, duration: Optional[float] = None) -> None:
        """Called when another daemon endpoint moves motors directly so breathing yields cleanly."""
        dur = float(duration) if duration is not None and duration > 0.0 else 0.5
        self._mark_busy(dur)
        if isinstance(targets, dict):
            with self._lock:
                for sid_raw, val in targets.items():
                    sid = int(sid_raw)
                    if sid in (7, 8):
                        self.stance_targets[sid] = _clamp_pct(float(val))

    # =========================================================================
    # COUPLED SPINE MATH
    # =========================================================================

    def compute_coupled_spine_targets(
        self,
        base_targets: Dict[int, float],
        spine_delta: float,
        extra_pitch_delta: float = 0.0,
    ) -> Dict[int, float]:
        """Moves servos 2 and 3 in tandem with subtle servo 4 pitch trim."""
        s2 = _clamp_pct(base_targets[2] + float(spine_delta))
        s3 = _clamp_pct(base_targets[3] - (float(spine_delta) * self.elbow_ratio))
        s4 = _clamp_pct(
            base_targets[4]
            + (float(spine_delta) * self.neck_pitch_comp_ratio)
            + float(extra_pitch_delta)
        )
        return {2: s2, 3: s3, 4: s4}

    # =========================================================================
    # PHASE 1: PERSISTENT STANCES, RELATIVE GESTURES, AUX, AND WHEEL NUDGES
    # =========================================================================

    def set_stance(
        self,
        stance_name: str,
        duration: Optional[float] = None,
        include_aux: bool = False,
    ) -> Dict[str, Any]:
        key = str(stance_name).strip().lower()
        stances = self.config["stances"]
        if key not in stances:
            raise ValueError(f"Unknown Rover stance '{stance_name}'. Valid stances: {sorted(stances.keys())}")

        self._cancel_gesture()
        stance_cfg = stances[key]
        move_dur = float(duration) if duration is not None and duration > 0.0 else float(stance_cfg["default_duration_sec"])
        arm_targets = self._build_stance_targets(key)

        with self._lock:
            self.current_stance = key
            for sid, val in arm_targets.items():
                self.stance_targets[sid] = val
            self.breathing_offsets = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0, 7: 0.0}
            self.jaw_held_open = False
            dispatch_targets = dict(arm_targets)
            if include_aux:
                dispatch_targets[7] = self.stance_targets[7]
                dispatch_targets[8] = self.stance_targets[8]

        self._mark_busy(move_dur)
        ok = self.backend.set_multi_servo_targets(dispatch_targets, duration=move_dur)
        return {
            "status": "ok" if ok else "error",
            "stance": key,
            "label": str(stance_cfg["label"]),
            "duration": move_dur,
            "targets": dispatch_targets,
        }

    def _compute_gesture_step_targets(
        self,
        base_targets: Dict[int, float],
        step_spec: Dict[str, Any],
    ) -> Dict[int, float]:
        out: Dict[int, float] = {}
        if "preset" in step_spec:
            preset_key = str(step_spec["preset"]).strip().lower()
            out.update(self._build_stance_targets(preset_key))

        deltas = step_spec["deltas"] if "deltas" in step_spec else {}
        pitch_extra = float(deltas["4"]) if "4" in deltas else (float(deltas[4]) if 4 in deltas else 0.0)

        if "spine_delta" in step_spec:
            spine_targets = self.compute_coupled_spine_targets(
                base_targets,
                float(step_spec["spine_delta"]),
                extra_pitch_delta=pitch_extra,
            )
            out.update(spine_targets)

        for sid_k, delta_val in deltas.items():
            sid = int(sid_k)
            if sid == 4 and "spine_delta" in step_spec:
                continue
            if sid == 6:
                out[6] = _clamp_pct(float(delta_val))
            else:
                anchor = out[sid] if sid in out else base_targets[sid]
                out[sid] = _clamp_pct(anchor + float(delta_val))

        if "servos" in step_spec and isinstance(step_spec["servos"], list):
            allowed = {int(s) for s in step_spec["servos"]}
            out = {sid: val for sid, val in out.items() if sid in allowed}
        return out

    def _dispatch_gesture_step(
        self,
        step_targets: Dict[int, float],
        step_spec: Dict[str, Any],
    ) -> None:
        spd = int(step_spec["speed"]) if "speed" in step_spec else None
        acc = int(step_spec["acc"]) if "acc" in step_spec else None
        dur = None if spd is not None else float(step_spec["duration"])
        self.backend.set_multi_servo_targets(step_targets, duration=dur, acc=acc, speed=spd)

    def play_gesture(
        self,
        gesture_name: str,
        duration_sec: Optional[float] = None,
        repeat_to_fill: bool = True,
        return_to_stance: bool = True,
    ) -> Dict[str, Any]:
        key = str(gesture_name).strip().lower()
        gestures = self.config["gestures"]
        if key not in gestures:
            raise ValueError(f"Unknown Rover gesture '{gesture_name}'. Valid gestures: {sorted(gestures.keys())}")

        self._cancel_gesture()
        gesture_cfg = gestures[key]
        steps: List[Dict[str, Any]] = list(gesture_cfg["steps"])
        return_dur = float(gesture_cfg["return_duration_sec"])
        immediate = bool(gesture_cfg["immediate"]) if "immediate" in gesture_cfg else False
        effective_repeat = bool(gesture_cfg["repeat_to_fill"]) if "repeat_to_fill" in gesture_cfg else bool(repeat_to_fill)
        total_step_dur = sum(float(s["duration"]) for s in steps)
        min_full_dur = total_step_dur + (return_dur if return_to_stance else 0.0)
        target_dur = (
            float(duration_sec)
            if duration_sec is not None and duration_sec > 0.0
            else min_full_dur
        )
        if not effective_repeat:
            target_dur = max(target_dur, min_full_dur)

        with self._lock:
            base_snapshot = dict(self.stance_targets)
            stance_name = self.current_stance
            self._active_gesture = key
            self.breathing_offsets = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0, 7: 0.0}
            self.jaw_held_open = False

        self._mark_busy(target_dur)
        stop_ev = self._gesture_stop_event

        initial_touched: Set[int] = set()
        if immediate and steps:
            first_spec = steps[0]
            first_targets = self._compute_gesture_step_targets(base_snapshot, first_spec)
            initial_touched.update(first_targets.keys())
            self._dispatch_gesture_step(first_targets, first_spec)

        def _worker() -> None:
            touched_sids: Set[int] = set(initial_touched)
            elapsed = 0.0
            step_idx = 0
            try:
                if immediate and steps:
                    first_dur = float(steps[0]["duration"])
                    if stop_ev.wait(first_dur):
                        return
                    elapsed += first_dur
                    step_idx = 1

                while not stop_ev.is_set() and not self._shutdown_event.is_set():
                    if not effective_repeat and step_idx >= len(steps):
                        break
                    step_spec = steps[step_idx % len(steps)]
                    step_dur = float(step_spec["duration"])
                    reserve = return_dur if return_to_stance else 0.0
                    if effective_repeat and elapsed > 0.0 and (elapsed + step_dur + reserve) > target_dur:
                        break
                    step_targets = self._compute_gesture_step_targets(base_snapshot, step_spec)
                    touched_sids.update(step_targets.keys())
                    self._dispatch_gesture_step(step_targets, step_spec)
                    if stop_ev.wait(step_dur):
                        return
                    elapsed += step_dur
                    step_idx += 1
                    if not effective_repeat and step_idx >= len(steps):
                        break
                    if not effective_repeat and len(steps) == 1:
                        break

                if return_to_stance and touched_sids and not stop_ev.is_set() and not self._shutdown_event.is_set():
                    return_targets = {sid: base_snapshot[sid] for sid in sorted(touched_sids)}
                    self.backend.set_multi_servo_targets(return_targets, duration=return_dur)
                    stop_ev.wait(return_dur)
            finally:
                with self._lock:
                    if self._active_gesture == key:
                        self._active_gesture = None
                self._mark_busy(0.0)

        self._gesture_thread = threading.Thread(target=_worker, daemon=True, name=f"RoverGesture-{key}")
        self._gesture_thread.start()
        return {
            "status": "started",
            "gesture": key,
            "label": str(gesture_cfg["label"]),
            "anchor_stance": stance_name,
            "duration_sec": target_dur,
            "return_to_stance": return_to_stance,
        }

    def set_aux(
        self,
        pedestal_pct: Optional[float] = None,
        gantry_pct: Optional[float] = None,
        duration: Optional[float] = None,
        gantry_speed: Optional[int] = None,
    ) -> Dict[str, Any]:
        if pedestal_pct is None and gantry_pct is None:
            raise ValueError("Provide pedestal_pct, gantry_pct, or both")

        aux_cfg = self.config["aux_limits"]
        p_cfg = aux_cfg["pedestal_7"]
        g_cfg = aux_cfg["gantry_8"]

        targets: Dict[int, float] = {}
        move_dur = (
            float(duration)
            if duration is not None and duration > 0.0
            else float(p_cfg["default_duration_sec"])
        )

        with self._lock:
            if pedestal_pct is not None:
                p_clamped = max(float(p_cfg["min_pct"]), min(float(p_cfg["max_pct"]), float(pedestal_pct)))
                self.stance_targets[7] = round(p_clamped, 2)
                self.breathing_offsets[7] = 0.0
                targets[7] = self.stance_targets[7]
            if gantry_pct is not None:
                g_clamped = max(float(g_cfg["min_pct"]), min(float(g_cfg["max_pct"]), float(gantry_pct)))
                self.stance_targets[8] = round(g_clamped, 2)
                targets[8] = self.stance_targets[8]

        self._mark_busy(move_dur)
        ok = True
        if 7 in targets:
            ok = bool(self.backend.set_multi_servo_targets({7: targets[7]}, duration=move_dur)) and ok
        if 8 in targets:
            g_spd = int(gantry_speed) if gantry_speed is not None else int(g_cfg["default_speed"])
            ok = bool(self.backend.set_servo_target(8, targets[8], speed=g_spd)) and ok

        return {
            "status": "ok" if ok else "error",
            "targets": targets,
            "duration": move_dur,
        }

    def drive_nudge(
        self,
        x: float,
        y: float,
        duration_sec: float,
        speed_pct: Optional[int] = None,
        allow_long_duration: bool = False,
    ) -> Dict[str, Any]:
        wn_cfg = self.config["wheel_nudge"]
        default_spd = int(wn_cfg["default_speed_pct"])
        max_spd = int(wn_cfg["max_speed_pct"])
        nudge_accel = float(wn_cfg["accel_rate_us_per_sec"])
        min_dur = float(wn_cfg["min_duration_sec"])
        max_dur = (
            float(wn_cfg["extended_max_duration_sec"])
            if allow_long_duration
            else float(wn_cfg["max_duration_sec"])
        )
        interval = float(wn_cfg["command_interval_sec"])
        brake_hold = float(wn_cfg["brake_hold_sec"])

        clamped_x = max(-1.0, min(1.0, float(x)))
        clamped_y = max(-1.0, min(1.0, float(y)))
        clamped_dur = max(min_dur, min(max_dur, float(duration_sec)))
        req_spd = default_spd if speed_pct is None else max(1, min(max_spd, int(speed_pct)))

        self._cancel_drive_nudge()
        with self._lock:
            self._wheel_nudge_active = True
        self._mark_busy(clamped_dur + brake_hold)

        stop_ev = self._drive_stop_event

        def _drive_worker() -> None:
            dt = self.backend.drivetrain
            orig_max_speed = None
            orig_accel_rate = None
            try:
                if dt is not None:
                    with dt._lock:
                        orig_max_speed = dt.max_speed_pct
                        orig_accel_rate = dt.accel_rate_us_per_sec
                        dt.max_speed_pct = req_spd
                        dt.accel_rate_us_per_sec = nudge_accel
                end_t = time.monotonic() + clamped_dur
                while time.monotonic() < end_t and not stop_ev.is_set() and not self._shutdown_event.is_set():
                    self.backend.set_drive(clamped_x, clamped_y, brake=False, armed=True)
                    stop_ev.wait(interval)
                # Coast smoothly to zero instead of slamming hard brake
                self.backend.set_drive(0.0, 0.0, brake=False, armed=True)
                if brake_hold > 0.0:
                    stop_ev.wait(brake_hold)
            finally:
                if dt is not None and orig_max_speed is not None and orig_accel_rate is not None:
                    with dt._lock:
                        dt.max_speed_pct = orig_max_speed
                        dt.accel_rate_us_per_sec = orig_accel_rate
                with self._lock:
                    self._wheel_nudge_active = False
                self._mark_busy(0.0)

        self._drive_thread = threading.Thread(target=_drive_worker, daemon=True, name="RoverWheelNudge")
        self._drive_thread.start()
        return {
            "status": "started",
            "x": clamped_x,
            "y": clamped_y,
            "duration_sec": clamped_dur,
            "speed_pct": req_spd,
        }

    # =========================================================================
    # PHASE 2: DISCRETE TURN-TAKING BREATHING ENGINE
    # =========================================================================

    def set_breathing(self, enabled: bool, return_to_stance: bool = False) -> Dict[str, Any]:
        with self._lock:
            self.breathing_enabled = bool(enabled)
            stance = self.current_stance
            base_arm = {sid: self.stance_targets[sid] for sid in range(1, 7)}
            if not self.breathing_enabled:
                self._last_breathing_action = "paused"
                if return_to_stance:
                    self.breathing_offsets = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0, 7: 0.0}
                    self.jaw_held_open = False
        if not enabled and return_to_stance:
            dur = float(self.config["stances"][stance]["default_duration_sec"])
            self.backend.set_multi_servo_targets(base_arm, duration=dur)
        return {
            "status": "ok",
            "breathing_enabled": self.breathing_enabled,
            "current_stance": stance,
        }

    def _tracking_owned_groups(self, now: float) -> Set[str]:
        stale = float(self.config["tracking"]["stale_timeout_sec"])
        if self.tracking_mode == "off" or (now - self._last_tracking_target_ts) > stale:
            return set()
        if self.tracking_mode in ("arm_aim", "pedestal_aim", "wheel_follow"):
            return {"base_yaw"}
        return set()

    def _can_breathe_now(self) -> bool:
        now = time.monotonic()
        with self._lock:
            if not self.breathing_enabled:
                return False
            if self._active_gesture is not None or self._wheel_nudge_active:
                return False
            if now < self._busy_until:
                return False
        if self.app_manager is not None and not self.app_manager.has_control("scene_client_app"):
            return False
        return True

    def _pick_next_breathing_group(self) -> Optional[str]:
        b_cfg = self.config["breathing"]
        groups: List[str] = list(b_cfg["groups"])
        now = time.monotonic()

        with self._lock:
            stance_scale = self.config["stances"][self.current_stance]["breathing_scale"]
            owned = self._tracking_owned_groups(now)
            eligible: List[str] = []
            for grp in groups:
                if grp in owned:
                    continue
                if grp == "base_yaw" and float(stance_scale["base_yaw"]) <= 0.0:
                    continue
                if grp == "coupled_spine" and float(stance_scale["spine"]) <= 0.0:
                    continue
                if grp == "wrist_roll_jaw" and (
                    float(stance_scale["wrist_roll"]) <= 0.0 and float(stance_scale["jaw"]) <= 0.0
                ):
                    continue
                eligible.append(grp)

            if not eligible:
                return None

            for _ in range(len(groups)):
                cand = groups[self._breathing_group_cursor % len(groups)]
                self._breathing_group_cursor = (self._breathing_group_cursor + 1) % len(groups)
                if cand in eligible and (len(eligible) == 1 or cand != self._last_breathing_group):
                    self._last_breathing_group = cand
                    return cand

            chosen = eligible[0]
            self._last_breathing_group = chosen
            return chosen

    def execute_breathing_beat(self, forced_group: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Executes exactly one discrete breathing micro-move on one servo group."""
        if not self._can_breathe_now():
            return None

        group = forced_group if forced_group is not None else self._pick_next_breathing_group()
        if group is None:
            return None

        b_cfg = self.config["breathing"]
        with self._lock:
            stance_scale = self.config["stances"][self.current_stance]["breathing_scale"]
            base_targets = dict(self.stance_targets)
            cur_offsets = dict(self.breathing_offsets)
            jaw_open = self.jaw_held_open

        if group == "base_yaw":
            g_cfg = b_cfg["base_yaw"]
            scale = float(stance_scale["base_yaw"])
            arm_sid = int(g_cfg["servo_id"])
            ped_sid = int(g_cfg["pedestal_servo_id"])
            smooth_acc = int(g_cfg["acc"])
            use_pedestal = self._rng.random() < float(g_cfg["pedestal_probability"])

            if use_pedestal:
                sid = ped_sid
                dur = float(g_cfg["pedestal_move_duration_sec"])
                min_off = float(g_cfg["pedestal_min_offset_pct"])
                max_off = float(g_cfg["pedestal_max_offset_pct"])
                center_action = "pedestal_yaw_center"
                pan_action = "pedestal_yaw_pan"
            else:
                sid = arm_sid
                dur = float(g_cfg["move_duration_sec"])
                min_off = float(g_cfg["min_offset_pct"])
                max_off = float(g_cfg["max_offset_pct"])
                center_action = "base_yaw_center"
                pan_action = "base_yaw_pan"

            if abs(cur_offsets[sid]) > 0.1 and self._rng.random() < float(g_cfg["return_to_center_prob"]):
                new_off = 0.0
                action = center_action
            else:
                mag = self._rng.uniform(min_off, max_off) * scale
                sign = -1.0 if cur_offsets[sid] > 0.1 else (1.0 if cur_offsets[sid] < -0.1 else self._rng.choice([-1.0, 1.0]))
                new_off = round(sign * mag, 2)
                action = pan_action
            target = _clamp_pct(base_targets[sid] + new_off)
            self.backend.set_multi_servo_targets({sid: target}, duration=dur, acc=smooth_acc)
            with self._lock:
                self.breathing_offsets[sid] = new_off
                self._last_breathing_action = action
            return {"group": group, "action": action, "targets": {sid: target}, "duration": dur}

        if group == "wrist_roll_jaw":
            g_cfg = b_cfg["wrist_roll_jaw"]
            roll_sid = int(g_cfg["roll_servo_id"])
            jaw_sid = int(g_cfg["jaw_servo_id"])
            roll_scale = float(stance_scale["wrist_roll"])
            jaw_scale = float(stance_scale["jaw"])
            roll_dur = float(g_cfg["roll_duration_sec"])
            weights_map = g_cfg["action_weights"]

            choices: List[str] = []
            weights: List[float] = []
            if roll_scale > 0.0:
                for act in ("roll_new", "roll_opposite", "roll_center"):
                    choices.append(act)
                    weights.append(float(weights_map[act]))
            if jaw_scale > 0.0:
                for act in ("jaw_open_hold", "jaw_open_close"):
                    choices.append(act)
                    weights.append(float(weights_map[act]))

            chosen = self._rng.choices(choices, weights=weights, k=1)[0]

            if chosen == "roll_center":
                new_off = 0.0
                target = _clamp_pct(base_targets[roll_sid])
                self.backend.set_multi_servo_targets({roll_sid: target}, duration=roll_dur)
                with self._lock:
                    self.breathing_offsets[roll_sid] = new_off
                    self._last_breathing_action = "roll_center"
                return {"group": group, "action": "roll_center", "targets": {roll_sid: target}, "duration": roll_dur}

            if chosen in ("roll_new", "roll_opposite"):
                mag = self._rng.uniform(float(g_cfg["min_roll_offset_pct"]), float(g_cfg["max_roll_offset_pct"])) * roll_scale
                if chosen == "roll_opposite" and abs(cur_offsets[roll_sid]) > 0.1:
                    sign = -1.0 if cur_offsets[roll_sid] > 0.0 else 1.0
                else:
                    sign = self._rng.choice([-1.0, 1.0])
                new_off = round(sign * mag, 2)
                target = _clamp_pct(base_targets[roll_sid] + new_off)
                self.backend.set_multi_servo_targets({roll_sid: target}, duration=roll_dur)
                with self._lock:
                    self.breathing_offsets[roll_sid] = new_off
                    self._last_breathing_action = chosen
                return {"group": group, "action": chosen, "targets": {roll_sid: target}, "duration": roll_dur}

            if chosen == "jaw_open_hold":
                if jaw_open:
                    target = _clamp_pct(float(g_cfg["jaw_closed_pct"]))
                    self.backend.set_multi_servo_targets({jaw_sid: target}, duration=0.25)
                    with self._lock:
                        self.jaw_held_open = False
                        self.breathing_offsets[jaw_sid] = 0.0
                        self._last_breathing_action = "jaw_close_from_hold"
                    return {"group": group, "action": "jaw_close_from_hold", "targets": {jaw_sid: target}, "duration": 0.25}
                open_pct = _clamp_pct(
                    self._rng.uniform(float(g_cfg["jaw_open_min_pct"]), float(g_cfg["jaw_open_max_pct"])) * jaw_scale
                )
                self.backend.set_multi_servo_targets({jaw_sid: open_pct}, duration=0.25)
                with self._lock:
                    self.jaw_held_open = True
                    self.breathing_offsets[jaw_sid] = open_pct
                    self._last_breathing_action = "jaw_open_hold"
                return {"group": group, "action": "jaw_open_hold", "targets": {jaw_sid: open_pct}, "duration": 0.25}

            # jaw_open_close
            open_pct = _clamp_pct(
                self._rng.uniform(float(g_cfg["jaw_open_min_pct"]), float(g_cfg["jaw_open_max_pct"])) * jaw_scale
            )
            closed_pct = _clamp_pct(float(g_cfg["jaw_closed_pct"]))
            hold_sec = float(g_cfg["jaw_chomp_hold_sec"])
            self.backend.set_multi_servo_targets({jaw_sid: open_pct}, duration=0.25)
            self._sleep_breathing_slice(hold_sec)
            if self._can_breathe_now():
                self.backend.set_multi_servo_targets({jaw_sid: closed_pct}, duration=0.25)
            with self._lock:
                self.jaw_held_open = False
                self.breathing_offsets[jaw_sid] = 0.0
                self._last_breathing_action = "jaw_open_close"
            return {"group": group, "action": "jaw_open_close", "targets": {jaw_sid: closed_pct}, "duration": 0.25 + hold_sec}

        if group == "coupled_spine":
            g_cfg = b_cfg["coupled_spine"]
            scale = float(stance_scale["spine"])
            dur = float(g_cfg["move_duration_sec"])
            cur_lift_off = cur_offsets[2]
            if abs(cur_lift_off) > 0.1 and self._rng.random() < float(g_cfg["return_to_center_prob"]):
                new_lift = 0.0
                action = "spine_center"
            else:
                mag = self._rng.uniform(float(g_cfg["min_lift_delta_pct"]), float(g_cfg["max_lift_delta_pct"])) * scale
                sign = -1.0 if cur_lift_off > 0.1 else (1.0 if cur_lift_off < -0.1 else self._rng.choice([-1.0, 1.0]))
                new_lift = round(sign * mag, 2)
                action = "spine_inhale" if new_lift > 0.0 else "spine_exhale"
            targets = self.compute_coupled_spine_targets(base_targets, new_lift)
            self.backend.set_multi_servo_targets(targets, duration=dur)
            with self._lock:
                self.breathing_offsets[2] = new_lift
                self.breathing_offsets[3] = round(-new_lift * self.elbow_ratio, 2)
                self.breathing_offsets[4] = round(new_lift * self.neck_pitch_comp_ratio, 2)
                self._last_breathing_action = action
            return {"group": group, "action": action, "targets": targets, "duration": dur}

        raise ValueError(f"Unsupported breathing group '{group}'")

    def _sleep_breathing_slice(self, total_sec: float) -> bool:
        tick = float(self.config["breathing"]["tick_interval_sec"])
        end_t = time.monotonic() + max(0.0, float(total_sec))
        while time.monotonic() < end_t:
            if self._shutdown_event.is_set() or not self._can_breathe_now():
                return False
            step = min(tick, end_t - time.monotonic())
            if step > 0.0:
                time.sleep(step)
        return True

    def _breathing_loop(self) -> None:
        b_cfg = self.config["breathing"]
        tick = float(b_cfg["tick_interval_sec"])
        pause_min = float(b_cfg["pause_min_sec"])
        pause_max = float(b_cfg["pause_max_sec"])

        while not self._shutdown_event.is_set():
            if not self._can_breathe_now():
                time.sleep(tick)
                continue

            beat = self.execute_breathing_beat()
            if beat is None:
                time.sleep(tick)
                continue

            # Wait for the servo move to complete, then hold completely still for the pause break
            if not self._sleep_breathing_slice(float(beat["duration"])):
                continue
            pause_sec = self._rng.uniform(pause_min, pause_max)
            self._sleep_breathing_slice(pause_sec)

    # =========================================================================
    # CAMERA BODY TRACKING HOOKS (READY FOR PHASE 4 CAMERA WORKER)
    # =========================================================================

    def set_tracking(self, mode: str) -> Dict[str, Any]:
        cleaned = str(mode).strip().lower()
        valid = list(self.config["tracking"]["valid_modes"])
        if cleaned not in valid:
            raise ValueError(f"Unknown tracking mode '{mode}'. Valid modes: {valid}")
        with self._lock:
            self.tracking_mode = cleaned
        return {"status": "ok", "tracking_mode": cleaned}

    def update_tracking_target(self, x_norm: float, y_norm: float, confidence: float = 1.0) -> Dict[str, Any]:
        """Accepts normalized camera target offsets in [-1.0, +1.0] and steers active aim joints."""
        t_cfg = self.config["tracking"]
        now = time.monotonic()
        with self._lock:
            mode = self.tracking_mode
            if mode == "off" or float(confidence) <= 0.0:
                return {"status": "ignored", "tracking_mode": mode}
            if self._active_gesture is not None or self._wheel_nudge_active or now < self._busy_until:
                return {"status": "yielded", "tracking_mode": mode}
            self._last_tracking_target_ts = now
            if (now - self._last_tracking_cmd_ts) < float(t_cfg["min_update_interval_sec"]):
                return {"status": "throttled", "tracking_mode": mode}

            deadband = float(t_cfg["deadband_norm"])
            dx = float(x_norm) if abs(float(x_norm)) >= deadband else 0.0
            dy = float(y_norm) if abs(float(y_norm)) >= deadband else 0.0
            if dx == 0.0 and dy == 0.0:
                return {"status": "deadband", "tracking_mode": mode}

            max_step = float(t_cfg["max_step_pct"])
            targets: Dict[int, float] = {}
            if mode == "arm_aim":
                step_yaw = max(-max_step, min(max_step, dx * float(t_cfg["yaw_gain_pct"])))
                step_pitch = max(-max_step, min(max_step, dy * float(t_cfg["pitch_gain_pct"])))
                self.stance_targets[1] = _clamp_pct(self.stance_targets[1] + step_yaw)
                self.stance_targets[4] = _clamp_pct(self.stance_targets[4] + step_pitch)
                targets[1] = self.stance_targets[1]
                targets[4] = self.stance_targets[4]
            elif mode == "pedestal_aim":
                step_ped = max(-max_step, min(max_step, dx * float(t_cfg["pedestal_gain_pct"])))
                step_pitch = max(-max_step, min(max_step, dy * float(t_cfg["pitch_gain_pct"])))
                self.stance_targets[7] = _clamp_pct(self.stance_targets[7] + step_ped)
                self.stance_targets[4] = _clamp_pct(self.stance_targets[4] + step_pitch)
                targets[7] = self.stance_targets[7]
                targets[4] = self.stance_targets[4]
            elif mode == "wheel_follow":
                step_pitch = max(-max_step, min(max_step, dy * float(t_cfg["pitch_gain_pct"])))
                self.stance_targets[4] = _clamp_pct(self.stance_targets[4] + step_pitch)
                targets[4] = self.stance_targets[4]

            self._last_tracking_cmd_ts = now

        if targets:
            self.backend.set_multi_servo_targets(targets, duration=float(t_cfg["move_duration_sec"]))
        if mode == "wheel_follow" and dx != 0.0:
            self.drive_nudge(x=max(-0.5, min(0.5, dx)), y=0.0, duration_sec=0.25)

        return {"status": "ok", "tracking_mode": mode, "targets": targets}

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "current_stance": self.current_stance,
                "stance_targets": dict(self.stance_targets),
                "breathing_enabled": self.breathing_enabled,
                "last_breathing_group": self._last_breathing_group,
                "last_breathing_action": self._last_breathing_action,
                "jaw_held_open": self.jaw_held_open,
                "tracking_mode": self.tracking_mode,
                "active_gesture": self._active_gesture,
                "wheel_nudge_active": self._wheel_nudge_active,
                "available_stances": sorted(self.config["stances"].keys()),
                "available_gestures": sorted(self.config["gestures"].keys()),
            }
