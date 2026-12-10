#!/usr/bin/env python3
"""Choreography Playback Engine for Beat Bandit SO-101.
Strict Single Responsibility:
Encapsulates real-time 50 Hz timeline evaluation, alpha smoothing,
sway/bounce modulation, and unified frame dispatch to the hardware backend.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Dict, Any, Optional, List, Callable

import numpy as np

try:
    from .compiler import ROM_POSES, load_dance_presets, load_choreography_probabilities
except ImportError:
    try:
        from pi4b.apps.beat_bandit.motion.compiler import ROM_POSES, load_dance_presets, load_choreography_probabilities
    except ImportError:
        import os
        import sys
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from compiler import ROM_POSES, load_dance_presets, load_choreography_probabilities

logger = logging.getLogger("so101.choreography_player")


class ChoreographyPlayer:
    """Real-time 50 Hz playback engine for 6-track 0-100% ROM choreography."""

    def __init__(
        self,
        backend: Any,
        choreography: Dict[str, Any],
        analysis: Dict[str, Any],
        start_sec: float = 0.0,
        end_sec: Optional[float] = None,
        loop: bool = False,
        on_start_audio_callback: Optional[Callable[[], None]] = None,
        on_loop_callback: Optional[Callable[[float, Optional[float]], None]] = None,
        on_finish_callback: Optional[Callable[[], None]] = None,
        get_audio_time_fn: Optional[Callable[[], float]] = None,
    ) -> None:
        self.backend = backend
        if not isinstance(choreography, dict):
            raise KeyError("Fail-Fast Error: choreography payload must be a dict")
        if not isinstance(analysis, dict):
            raise KeyError("Fail-Fast Error: audio analysis payload must be a dict")
        if "duration" not in choreography:
            raise KeyError("Fail-Fast Error: 'duration' missing in choreography payload")
        if "poses" not in choreography or not isinstance(choreography["poses"], dict):
            raise KeyError("Fail-Fast Error: 'poses' dictionary missing in choreography payload")
        if "probabilities" not in choreography or not isinstance(choreography["probabilities"], dict):
            raise KeyError("Fail-Fast Error: 'probabilities' dictionary missing in choreography payload")
        if "tracks" not in choreography or not isinstance(choreography["tracks"], dict):
            raise KeyError("Fail-Fast Error: 'tracks' dictionary missing in choreography payload")
        if "blocks" not in choreography or not isinstance(choreography["blocks"], list):
            raise KeyError("Fail-Fast Error: 'blocks' list missing in choreography payload")
        if "settings" not in choreography or not isinstance(choreography["settings"], dict):
            raise KeyError("Fail-Fast Error: 'settings' dictionary missing in choreography payload")

        required_settings = ["smoothing_alpha_pan", "smoothing_alpha_roll", "neutral_pose"]
        for s in required_settings:
            if s not in choreography["settings"]:
                raise KeyError(f"Fail-Fast Error: Mandatory setting '{s}' missing in choreography['settings']")

        required_tracks = ["spine_gaze", "s7_pedestal", "s8_gantry", "s1_torso", "s5_head_tilt", "s6_jaw"]
        for tr in required_tracks:
            if tr not in choreography["tracks"] or not isinstance(choreography["tracks"][tr], list):
                raise KeyError(f"Fail-Fast Error: Mandatory track '{tr}' missing or not a list in choreography['tracks']")

        if "beat_times" not in analysis:
            raise KeyError("Fail-Fast Error: 'beat_times' missing in audio analysis")
        if "mouth_envelope_50hz" not in analysis:
            raise KeyError("Fail-Fast Error: 'mouth_envelope_50hz' missing in audio analysis")

        self.choreo = choreography
        self.analysis = analysis
        self.start_sec = max(0.0, float(start_sec))
        self.duration = float(choreography["duration"])
        self.end_sec = min(self.duration, float(end_sec)) if (end_sec is not None and float(end_sec) > 0.0) else self.duration
        if self.end_sec <= self.start_sec:
            self.end_sec = self.duration

        self.loop = loop
        self.on_start_audio_callback = on_start_audio_callback
        self.on_loop_callback = on_loop_callback
        self.on_finish_callback = on_finish_callback
        self.get_audio_time_fn = get_audio_time_fn

        # State Telemetry
        self.is_playing = False
        self.current_state = "IDLE"
        self.current_time_sec = self.start_sec
        self.progress_pct = 0.0
        self.current_beat_idx = 0
        self.current_move_name = "Rest Stance"
        self.current_energy_level = "IDLE"
        self.current_vocal_power = 0.0
        self.current_s7_target_rom = 50.0
        self.current_s7_target_deg = 0.0
        self.error: Optional[str] = None

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Starts background 50 Hz playback thread."""
        self.stop()
        self._stop_event.clear()
        self.is_playing = True
        self.current_state = "PLAYING"
        self._thread = threading.Thread(target=self._playback_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Signals stop and waits for playback thread to return to neutral."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=3.5)
            if self._thread.is_alive():
                logger.warning("Choreography player thread still alive after 3.5s join timeout!")
        self._thread = None
        self.is_playing = False
        self.current_state = "IDLE"

    def get_status(self) -> Dict[str, Any]:
        return {
            "state": self.current_state,
            "is_playing": self.is_playing,
            "time_sec": round(self.current_time_sec, 2),
            "progress_pct": round(self.progress_pct, 1),
            "current_beat": self.current_beat_idx,
            "current_move": self.current_move_name,
            "energy_level": self.current_energy_level,
            "vocal_power": round(self.current_vocal_power, 1),
            "pedestal_rom_pct": round(self.current_s7_target_rom, 1),
            "pedestal_angle_deg": round(self.current_s7_target_deg, 1),
            "error": self.error,
        }

    def _playback_loop(self) -> None:
        """Core 50 Hz playback execution."""
        try:
            beat_times = np.array(self.analysis["beat_times"])
            if len(beat_times) == 0:
                raise ValueError("Missing 'beat_times' in audio analysis.")

            choreo_tracks = self.choreo["tracks"]
            spine_track = choreo_tracks["spine_gaze"]
            s7_track = choreo_tracks["s7_pedestal"]
            s8_track = choreo_tracks["s8_gantry"]
            s1_track = choreo_tracks["s1_torso"]
            s5_track = choreo_tracks["s5_head_tilt"]
            jaw_track = choreo_tracks["s6_jaw"]
            mouth_env_50hz = self.analysis["mouth_envelope_50hz"]

            live_dance_poses = load_dance_presets()
            choreo_poses = {**self.choreo["poses"], **live_dance_poses}
            choreo_probs = self.choreo["probabilities"]
            if "bounce_modifier" not in choreo_probs:
                raise KeyError("Fail-Fast Error: 'bounce_modifier' section missing in choreography probabilities")
            bounce_cfg = choreo_probs["bounce_modifier"]
            if "max_rom" not in bounce_cfg:
                raise KeyError("Fail-Fast Error: 'max_rom' dict missing in bounce_modifier section")
            max_rom = bounce_cfg["max_rom"]
            if "hip_sway" not in max_rom:
                raise KeyError("Fail-Fast Error: 'hip_sway' missing in bounce_modifier.max_rom")
            if "body_bounce_lift" not in max_rom:
                raise KeyError("Fail-Fast Error: 'body_bounce_lift' missing in bounce_modifier.max_rom")
            if "body_bounce_elbow_ratio" not in max_rom:
                raise KeyError("Fail-Fast Error: 'body_bounce_elbow_ratio' missing in bounce_modifier.max_rom")
            if "head_bob_pitch" not in max_rom:
                raise KeyError("Fail-Fast Error: 'head_bob_pitch' missing in bounce_modifier.max_rom")
            if "head_tilt_roll" not in max_rom:
                raise KeyError("Fail-Fast Error: 'head_tilt_roll' missing in bounce_modifier.max_rom")

            max_hip_sway = float(max_rom["hip_sway"])
            max_body_lift = float(max_rom["body_bounce_lift"])
            elbow_ratio = float(max_rom["body_bounce_elbow_ratio"])
            max_pitch = float(max_rom["head_bob_pitch"])
            max_tilt = float(max_rom["head_tilt_roll"])

            base_home_rom = {
                "shoulder_pan": float(choreo_poses["stand"]["shoulder_pan"]),
                "shoulder_lift": float(choreo_poses["stand"]["shoulder_lift"]),
                "elbow_flex": float(choreo_poses["stand"]["elbow_flex"]),
                "wrist_flex": float(choreo_poses["stand"]["wrist_flex"]),
                "wrist_roll": float(choreo_poses["stand"]["wrist_roll"]),
                "gripper": 1.0,
            }

            smooth_posture_rom = dict(base_home_rom)
            current_s7_rom = 50.0
            last_s8_block_id: Optional[str] = None

            # Mark choreography active on backend so telemetry poller and any stale relax timers yield the bus
            if hasattr(self.backend, "_choreo_active"):
                self.backend._choreo_active = True

            # Pre-roll: Enable torque on arm and pedestal, and smoothly transition to canonical stand pose
            if hasattr(self.backend, "set_arm_torque"):
                try:
                    self.backend.set_arm_torque(True)
                except Exception as ex:
                    logger.debug(f"Arm torque enable warning: {ex}")

            if hasattr(self.backend, "set_aux_torque"):
                try:
                    self.backend.set_aux_torque(7, True)
                    self.backend.set_aux_torque(8, True)
                except Exception as ex:
                    logger.debug(f"Aux 7/8 torque enable warning: {ex}")
            elif hasattr(self.backend, "ctrl") and self.backend.ctrl:
                try:
                    self.backend.ctrl.set_torque(7, True)
                    self.backend.ctrl.set_torque(8, True)
                except Exception as ex:
                    logger.debug(f"Ctrl 7/8 torque enable warning: {ex}")

            # Gantry (S8) & Pedestal (S7) center alignment check
            # The robot must start and end at center (50% ROM). If already moving (e.g. from a prior stop), wait for it first.
            if hasattr(self.backend, "is_gantry_moving"):
                t_wait_end = time.time() + 4.5
                while self.backend.is_gantry_moving() and time.time() < t_wait_end and not self._stop_event.is_set():
                    time.sleep(0.05)

            lead_in_sec = 0.75
            if "lead_in_interpolation_sec" in self.choreo["settings"]:
                lead_in_sec = float(self.choreo["settings"]["lead_in_interpolation_sec"])

            gantry_speed = 500
            wait_for_gantry_sec = 0.0
            s8_preroll_goal = 50.0

            if hasattr(self.backend, "follower_config") and "gantry_8" in self.backend.follower_config:
                rmin = float(self.backend.follower_config["gantry_8"]["range_min"])
                rmax = float(self.backend.follower_config["gantry_8"]["range_max"])
                center_ticks = (rmin + rmax) / 2.0
                if hasattr(self.backend, "get_current_gantry_pos"):
                    cur_ticks = float(self.backend.get_current_gantry_pos())
                elif hasattr(self.backend, "_gantry_pos"):
                    cur_ticks = float(self.backend._gantry_pos)
                else:
                    cur_ticks = center_ticks

                tick_delta = abs(cur_ticks - center_ticks)
                if tick_delta <= 15.0:
                    s8_preroll_goal = None
                else:
                    wait_for_gantry_sec = (tick_delta / float(gantry_speed)) + 0.15

            # Smooth lead-in ramp: interpolate arm (1..6) + pedestal (7) to canonical stand pose
            preroll_rom = dict(base_home_rom)
            preroll_rom[7] = 50.0
            if hasattr(self.backend, "interpolate_arm_norm"):
                try:
                    self.backend.interpolate_arm_norm(preroll_rom, duration=lead_in_sec, steps=25)
                except Exception as interp_ex:
                    logger.debug(f"Lead-in interpolation warning: {interp_ex}")

            if s8_preroll_goal is not None and hasattr(self.backend, "dispatch_dance_frame"):
                time.sleep(0.005)
                try:
                    self.backend.dispatch_dance_frame(
                        {},
                        s7_rom=None,
                        s8_goal=s8_preroll_goal,
                        s8_is_rom=True,
                        s8_speed=gantry_speed
                    )
                except Exception as ex:
                    logger.debug(f"Center frame dispatch warning: {ex}")

            # Wait for pre-roll arm interpolation and/or gantry centering before starting audio & 50Hz loop
            preroll_wait = max(wait_for_gantry_sec, lead_in_sec if lead_in_sec > 0.0 else 0.0)
            if preroll_wait > 0.0:
                logger.info(f"Pre-roll settling before playback ({preroll_wait:.2f}s)...")
                t_end = time.time() + min(preroll_wait, 6.0)
                while time.time() < t_end and not self._stop_event.is_set():
                    time.sleep(0.05)

            if self.on_start_audio_callback:
                self.on_start_audio_callback()
            start_clock = time.time()
            logger.info(f"Choreography player loop active ({self.start_sec:.1f}s -> {self.end_sec:.1f}s, loop={self.loop})...")

            while not self._stop_event.is_set():
                loop_start = time.time()
                if self.get_audio_time_fn is not None:
                    audio_t = self.get_audio_time_fn()
                    if audio_t >= 0.0:
                        elapsed = audio_t
                    else:
                        elapsed = (loop_start - start_clock) + self.start_sec
                else:
                    elapsed = (loop_start - start_clock) + self.start_sec
                self.current_time_sec = elapsed

                if elapsed >= self.end_sec:
                    if self.loop and not self._stop_event.is_set():
                        logger.info("Looping choreography playback...")
                        start_clock = time.time()
                        if self.on_loop_callback:
                            self.on_loop_callback(self.start_sec, self.end_sec)
                        continue
                    else:
                        break

                self.progress_pct = min(100.0, (elapsed / max(0.1, self.duration)) * 100.0)

                # Active Master Block & Beat Lookup
                current_block = next((b for b in self.choreo["blocks"] if b["start_sec"] <= elapsed < b["end_sec"]), None)
                beat_idx = int(np.searchsorted(beat_times, elapsed)) - 1
                beat_idx = max(0, min(beat_idx, len(beat_times) - 1))
                self.current_beat_idx = beat_idx

                # Continuous rhythmic sway & single-beat vertical harmonic bounce
                if beat_idx < len(beat_times) - 1:
                    b_cur = beat_times[beat_idx]
                    b_nxt = beat_times[beat_idx + 1]
                    b_frac = (elapsed - b_cur) / max(0.05, b_nxt - b_cur)
                    # 2-beat sinusoidal cycle: sway_offset in [-1.0, 1.0]
                    sway_offset = math.sin((beat_idx % 2 + b_frac) * math.pi)
                    # 1-beat symmetric vertical harmonic cycle: in [-1.0, 1.0]
                    beat_bounce_cycle = math.sin(b_frac * 2.0 * math.pi)
                else:
                    sway_offset = 0.0
                    beat_bounce_cycle = 0.0

                # 1. Tracks 2-4: Spine & Pitch (Servos 2, 3, 4)
                spine_block = next((b for b in spine_track if b["start_sec"] <= elapsed < b["end_sec"]), None)

                # Bounce Modifier: prioritize user-edited spine block, fallback to master block
                bmod = None
                if spine_block is not None and "bounce_modifier" in spine_block:
                    bmod = spine_block["bounce_modifier"]
                elif current_block is not None and "bounce_modifier" in current_block:
                    bmod = current_block["bounce_modifier"]

                hip_sway_rom = 0.0
                body_bounce_rom = 0.0
                head_bob_rom = 0.0
                head_tilt_bounce_rom = 0.0
                if bmod is not None:
                    if "enabled" not in bmod or "intensity" not in bmod or "target" not in bmod:
                        raise KeyError(f"Fail-Fast Error: Bounce modifier payload missing required keys ('enabled', 'intensity', 'target'): {bmod}")
                    is_enabled = bool(bmod["enabled"])
                    if is_enabled:
                        b_int = float(bmod["intensity"])
                        btarget = str(bmod["target"])
                        if btarget == "hip_sway":
                            hip_sway_rom = b_int * max_hip_sway * sway_offset
                        elif btarget == "body_bounce":
                            body_bounce_rom = b_int * max_body_lift * beat_bounce_cycle
                            head_bob_rom = b_int * max_pitch * beat_bounce_cycle
                            head_tilt_bounce_rom = b_int * max_tilt * sway_offset
                        elif btarget == "head_bob":
                            head_bob_rom = b_int * max_pitch * beat_bounce_cycle
                            head_tilt_bounce_rom = b_int * max_tilt * sway_offset
                        else:
                            raise ValueError(f"Unsupported bounce target: {btarget}")

                if spine_block:
                    pat = spine_block["pattern"]
                    b_st = float(spine_block["start_sec"])
                    b_et = float(spine_block["end_sec"])
                    b_dur = max(0.1, b_et - b_st)

                    neutral_pose = str(self.choreo["settings"]["neutral_pose"])
                    is_arch_block = (
                        ("pose_name" in spine_block and spine_block["pose_name"] == "arch")
                        or ("mid_pose" in spine_block and spine_block["mid_pose"] == "arch")
                    )
                    next_spine_block = next(
                        (b for b in spine_track if float(b["start_sec"]) >= b_et - 0.05 and b is not spine_block),
                        None,
                    )
                    next_is_arch = bool(
                        next_spine_block
                        and (
                            ("pose_name" in next_spine_block and next_spine_block["pose_name"] == "arch")
                            or ("mid_pose" in next_spine_block and next_spine_block["mid_pose"] == "arch")
                        )
                    )
                    lead_in_window = min(0.45, b_dur * 0.45)
                    in_pre_arch_snap = (
                        not is_arch_block
                        and (pat == "lead_in_to_arch" or next_is_arch)
                        and elapsed >= (b_et - lead_in_window)
                    )

                    target_pitch = float(spine_block["neck_pitch_rom"])
                    trans_sec = float(spine_block["transition_sec"])

                    if in_pre_arch_snap:
                        # Abruptly move to arch at the end of the previous block so it arrives in arch at the start of the arch block
                        p_arch = choreo_poses["arch"]
                        target_lift = float(p_arch["shoulder_lift"])
                        target_elbow = float(p_arch["elbow_flex"])
                        target_pitch = 50.0
                        trans_sec = 0.12
                        active_pose_name = "arch"
                    elif is_arch_block:
                        # Start at 100% arch at the beginning of the block and slowly return to stand across the entire block
                        progress = max(0.0, min(1.0, (elapsed - b_st) / b_dur))
                        arch_weight = 1.0 - progress
                        p_stand = choreo_poses[neutral_pose]
                        p_arch = choreo_poses["arch"]
                        target_lift = float(p_stand["shoulder_lift"]) + (float(p_arch["shoulder_lift"]) - float(p_stand["shoulder_lift"])) * arch_weight
                        target_elbow = float(p_stand["elbow_flex"]) + (float(p_arch["elbow_flex"]) - float(p_stand["elbow_flex"])) * arch_weight
                        peak_pitch = float(spine_block["neck_pitch_rom"]) if float(spine_block["neck_pitch_rom"]) != 70.0 else 50.0
                        target_pitch = 70.0 + (peak_pitch - 70.0) * arch_weight
                        trans_sec = min(trans_sec, 0.18)
                        active_pose_name = "arch" if arch_weight >= 0.3 else neutral_pose
                    elif pat == "stand_dip_stand":
                        progress = max(0.0, min(1.0, (elapsed - b_st) / b_dur))
                        dip_weight = math.sin(progress * math.pi)
                        p_stand = choreo_poses[neutral_pose]
                        mid_pose_name = spine_block["mid_pose"]
                        p_mid = choreo_poses[mid_pose_name]
                        target_lift = p_stand["shoulder_lift"] + (p_mid["shoulder_lift"] - p_stand["shoulder_lift"]) * dip_weight
                        target_elbow = p_stand["elbow_flex"] + (p_mid["elbow_flex"] - p_stand["elbow_flex"]) * dip_weight
                        if dip_weight < 0.3:
                            active_pose_name = neutral_pose
                        else:
                            active_pose_name = mid_pose_name
                    else:
                        if pat == "lead_in_to_arch":
                            active_pose_name = neutral_pose
                        elif pat == "return_stand_mid":
                            if elapsed < (b_st + b_dur * 0.5):
                                active_pose_name = spine_block["start_pose"]
                            else:
                                active_pose_name = neutral_pose
                        elif pat == "return_stand_late":
                            if elapsed < (b_et - 0.4):
                                active_pose_name = spine_block["start_pose"]
                            else:
                                active_pose_name = neutral_pose
                        elif pat == "return_stand_early":
                            active_pose_name = neutral_pose
                        else:
                            active_pose_name = spine_block["pose_name"]

                        pose_dict = choreo_poses[active_pose_name]
                        target_lift = float(pose_dict["shoulder_lift"])
                        target_elbow = float(pose_dict["elbow_flex"])

                    alpha = min(1.0, max(0.04, 0.020 / max(0.1, trans_sec)))

                    target_lift_final = max(0.0, min(100.0, target_lift + body_bounce_rom))
                    target_elbow_final = max(0.0, min(100.0, target_elbow - (body_bounce_rom * elbow_ratio)))
                    target_pitch_final = max(0.0, min(100.0, target_pitch + head_bob_rom))

                    smooth_posture_rom["shoulder_lift"] += alpha * (target_lift_final - smooth_posture_rom["shoulder_lift"])
                    smooth_posture_rom["elbow_flex"] += alpha * (target_elbow_final - smooth_posture_rom["elbow_flex"])
                    smooth_posture_rom["wrist_flex"] += alpha * (target_pitch_final - smooth_posture_rom["wrist_flex"])
                    smooth_posture_rom["shoulder_lift"] = max(0.0, min(100.0, smooth_posture_rom["shoulder_lift"]))
                    smooth_posture_rom["elbow_flex"] = max(0.0, min(100.0, smooth_posture_rom["elbow_flex"]))
                    smooth_posture_rom["wrist_flex"] = max(0.0, min(100.0, smooth_posture_rom["wrist_flex"]))

                    self.current_move_name = str(spine_block["name"])
                    self.current_energy_level = "HIGH ENERGY" if active_pose_name in ["tiptoe", "arch"] else "GROOVE"

                # 2. Track 7: Pedestal (Servo 7)
                s7_block = next((b for b in s7_track if b["start_sec"] <= elapsed < b["end_sec"]), None)
                if s7_block:
                    if "target_pct" in s7_block and s7_block["target_pct"] is not None:
                        target_s7_rom = float(s7_block["target_pct"])
                    else:
                        target_s7_rom = float(s7_block["target_pos_rom"])
                    trans_s7 = float(s7_block["transition_sec"])
                    alpha_s7 = min(1.0, max(0.04, 0.020 / max(0.1, trans_s7)))
                    current_s7_rom += alpha_s7 * (target_s7_rom - current_s7_rom)
                    current_s7_rom = max(0.0, min(100.0, current_s7_rom))
                    self.current_s7_target_rom = current_s7_rom
                    self.current_s7_target_deg = (current_s7_rom - 50.0) * 2.7

                # 3. Track 1: Torso / Hips & Groove (Servo 1)
                s1_block = next((b for b in s1_track if b["start_sec"] <= elapsed < b["end_sec"]), None)
                if s1_block:
                    facing_mode = s1_block["facing_mode"]
                    groove_int = float(s1_block["groove_intensity"]) if "groove_intensity" in s1_block else (0.50 if facing_mode == "audience_counter" else 0.35)
                    groove_int = min(0.50, max(0.0, groove_int))
                    sway_scaled = groove_int * max_hip_sway * sway_offset
                    if facing_mode == "audience_counter":
                        counter_pan_rom = 50.0 - current_s7_rom
                        target_pan = 50.0 + counter_pan_rom + sway_scaled
                    elif facing_mode == "base_aligned":
                        target_pan = 50.0 + sway_scaled
                    else:
                        raise ValueError(f"Fail-Fast Error: Unknown facing_mode '{facing_mode}' in s1_torso block")
                    alpha_pan = float(self.choreo["settings"]["smoothing_alpha_pan"])
                    smooth_posture_rom["shoulder_pan"] += alpha_pan * (target_pan - smooth_posture_rom["shoulder_pan"])
                    smooth_posture_rom["shoulder_pan"] = max(0.0, min(100.0, smooth_posture_rom["shoulder_pan"]))

                # 4. Track 5: Head Tilt (Servo 5) - 3-Phase Motion Lifecycle (Attack -> Settle -> Return to Center)
                s5_block = next((b for b in s5_track if b["start_sec"] <= elapsed < b["end_sec"]), None)
                if s5_block:
                    mode = s5_block["tilt_mode"]
                    b_st = float(s5_block["start_sec"])
                    b_dur = max(0.001, float(s5_block["end_sec"]) - b_st)
                    t_in_block = elapsed - b_st

                    if mode == "center":
                        target_roll = 50.0
                    elif mode == "continuous_roll":
                        amp = float(s5_block["roll_amplitude"])
                        freq = float(s5_block["roll_freq_hz"])
                        env = 1.0
                        fade_time = min(0.4, b_dur * 0.2)
                        if t_in_block < fade_time:
                            env = t_in_block / max(0.001, fade_time)
                        elif (b_dur - t_in_block) < fade_time:
                            env = max(0.0, (b_dur - t_in_block) / max(0.001, fade_time))
                        target_roll = 50.0 + env * amp * math.sin(2.0 * math.pi * freq * t_in_block)
                    elif mode in ["snap_pulse", "snap_pulse_left", "snap_pulse_right", "vocal_accent"] or mode.startswith("snap_pulse"):
                        u = max(0.0, min(1.0, t_in_block / b_dur))
                        peak_rom = float(s5_block["tilt_rom"])
                        if u < 0.20:
                            # Attack Phase (0% - 20%): Level Center (50.0) -> Peak ROM
                            attack_p = u / 0.20
                            target_roll = 50.0 + attack_p * (peak_rom - 50.0)
                        elif u < 0.45:
                            # Hold / Vocal Accent Phase (20% - 45%): Peak ROM
                            target_roll = peak_rom
                        else:
                            # Return to Center Phase (45% - 100%): Peak ROM -> Level Center (50.0)
                            return_p = (u - 0.45) / 0.55
                            target_roll = peak_rom + return_p * (50.0 - peak_rom)
                    else:
                        raise ValueError(f"Fail-Fast Error: Unknown tilt_mode '{mode}' in s5_head_tilt block")
                else:
                    target_roll = 50.0

                # Combine macro tilt with sinusoidal bounce micro-offset across full calibrated range [0.0, 100.0]
                target_roll_final = max(0.0, min(100.0, target_roll + head_tilt_bounce_rom))
                alpha_roll = float(self.choreo["settings"]["smoothing_alpha_roll"])
                smooth_posture_rom["wrist_roll"] += alpha_roll * (target_roll_final - smooth_posture_rom["wrist_roll"])
                smooth_posture_rom["wrist_roll"] = max(0.0, min(100.0, smooth_posture_rom["wrist_roll"]))

                # 5. Track 8: Gantry (Servo 8)
                s8_block = next((b for b in s8_track if b["start_sec"] <= elapsed < b["end_sec"]), None)
                s8_goal_rom = None
                s8_speed = 500
                if s8_block and s8_block["id"] != last_s8_block_id:
                    s8_mode = s8_block["mode"]
                    s8_speed = int(s8_block["speed"])
                    if s8_mode == "hold":
                        last_s8_block_id = s8_block["id"]
                    else:
                        should_move = True
                        if s8_mode == "hold_to_drop_glide" and s8_block["drop_sec"] is not None:
                            s8_drop_sec = float(s8_block["drop_sec"])
                            if elapsed < s8_drop_sec:
                                should_move = False
                        elif s8_mode in ("late_step", "late_move"):
                            b_st_s8 = float(s8_block["start_sec"])
                            b_et_s8 = float(s8_block["end_sec"])
                            if elapsed < b_st_s8 + 0.35 * (b_et_s8 - b_st_s8):
                                should_move = False

                        # Never stomp an in-flight Mode 3 relative step move; wait for it to complete
                        if should_move and hasattr(self.backend, "is_gantry_moving") and self.backend.is_gantry_moving():
                            should_move = False

                        if should_move:
                            if "target_pos_rom" in s8_block:
                                s8_goal_rom = float(s8_block["target_pos_rom"])
                            elif "target_pos" in s8_block and hasattr(self.backend, "follower_config") and "gantry_8" in self.backend.follower_config:
                                rmin = float(self.backend.follower_config["gantry_8"]["range_min"])
                                rmax = float(self.backend.follower_config["gantry_8"]["range_max"])
                                span = max(1.0, rmax - rmin)
                                s8_goal_rom = max(0.0, min(100.0, ((float(s8_block["target_pos"]) - rmin) / span) * 100.0))
                            last_s8_block_id = s8_block["id"]

                # 6. Track 6: Singing Jaw (Servo 6) Capped strictly at 45% (or configured jaw_max_open_rom)
                jaw_block = next((b for b in jaw_track if b["start_sec"] <= elapsed < b["end_sec"]), None)
                if jaw_block:
                    jaw_mode = jaw_block["jaw_mode"]
                    jaw_open_pct = 0.0
                    choreo_settings = self.choreo["settings"]
                    max_jaw_rom = float(choreo_settings["jaw_max_open_rom"])

                    if jaw_mode == "singing":
                        env_idx = int(elapsed * 50.0)
                        if 0 <= env_idx < len(mouth_env_50hz):
                            raw_env = float(mouth_env_50hz[env_idx])
                            # Retrieve noise gate threshold via strict fail-fast direct bracket indexing
                            jaw_gate = float(choreo_settings["jaw_gate_threshold"])
                            gate_cutoff = jaw_gate * max_jaw_rom
                            if raw_env < gate_cutoff:
                                jaw_open_pct = 0.0
                            else:
                                jaw_open_pct = raw_env
                    elif jaw_mode == "nod":
                        jaw_open_pct = 12.0 if sway_offset > 0.4 else 0.0
                    elif jaw_mode == "closed":
                        jaw_open_pct = 0.0
                    else:
                        raise ValueError(f"Fail-Fast Error: Unknown jaw_mode '{jaw_mode}' in s6_jaw block")

                    jaw_open_pct = max(1.0, min(max_jaw_rom, jaw_open_pct))
                    smooth_posture_rom["gripper"] = jaw_open_pct
                    self.current_vocal_power = 0.0 if jaw_open_pct <= 1.0 else jaw_open_pct

                # Dispatch atomic frame to backend
                if hasattr(self.backend, "dispatch_dance_frame"):
                    self.backend.dispatch_dance_frame(
                        smooth_posture_rom,
                        s7_rom=current_s7_rom,
                        s8_goal=s8_goal_rom,
                        s8_is_rom=True,
                        s8_speed=s8_speed,
                    )

                loop_time = time.time() - loop_start
                sleep_time = max(0.002, 0.020 - loop_time)
                time.sleep(sleep_time)

                # Periodic mid-choreography torque assertion (every 2.0s / 100 frames)
                # Recovers servos immediately if bus noise or transient voltage sag causes torque release
                if int(elapsed * 50.0) % 100 == 0:
                    if hasattr(self.backend, "set_arm_torque"):
                        try:
                            self.backend.set_arm_torque(True)
                        except Exception as e:
                            logger.debug("Periodic arm torque assertion failed: %s", e)
                    if hasattr(self.backend, "set_aux_torque"):
                        try:
                            self.backend.set_aux_torque(7, True)
                            self.backend.set_aux_torque(8, True)
                        except Exception as e:
                            logger.debug("Periodic aux torque assertion failed: %s", e)

        except Exception as ex:
            logger.error(f"Error in choreography player: {ex}", exc_info=True)
            self.error = str(ex)
        finally:
            self.is_playing = False
            self.current_state = "IDLE"
            # Return home neutral before yielding bus guard
            if hasattr(self.backend, "dispatch_dance_frame"):
                try:
                    live_dance_poses = load_dance_presets()
                    choreo_poses = {**self.choreo["poses"], **live_dance_poses}
                    home_rom = {
                        "shoulder_pan": float(choreo_poses["stand"]["shoulder_pan"]),
                        "shoulder_lift": float(choreo_poses["stand"]["shoulder_lift"]),
                        "elbow_flex": float(choreo_poses["stand"]["elbow_flex"]),
                        "wrist_flex": float(choreo_poses["stand"]["wrist_flex"]),
                        "wrist_roll": float(choreo_poses["stand"]["wrist_roll"]),
                        "gripper": 1.0,
                    }
                    if hasattr(self.backend, "is_gantry_moving") and self.backend.is_gantry_moving():
                        self.backend.dispatch_dance_frame(home_rom, s7_rom=50.0, s8_goal=None)
                        t_wait = time.time() + (1.5 if self._stop_event.is_set() else 4.5)
                        while self.backend.is_gantry_moving() and time.time() < t_wait:
                            time.sleep(0.05)
                        time.sleep(0.05)
                    self.backend.dispatch_dance_frame(home_rom, s7_rom=50.0, s8_goal=50.0, s8_is_rom=True, s8_speed=500)
                except Exception as ex:
                    logger.warning(f"Home neutral frame dispatch failed: {ex}")

            if hasattr(self.backend, "_choreo_active"):
                self.backend._choreo_active = False

            # Only notify finish on natural track completion, NOT on explicit stop/teardown
            if self.on_finish_callback and not self._stop_event.is_set():
                self.on_finish_callback()
