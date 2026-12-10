#!/usr/bin/env python3
"""Choreography Compiler Module for Beat Bandit SO-101.
Strict Single Responsibility Principle (SRP):
Encapsulates pure decision-tree compilation, musical partitioning,
and 0-100% Range of Motion (ROM) kinematics synthesis from audio analysis.
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import re
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple

logger = logging.getLogger("so101.choreography_compiler")

_SCAT_RE = re.compile(
    r"\b(?:pa[\s\-]*pa[\s\-]*ra|pa[\s\-]*ra[\s\-]*ra|parara)\b",
    re.IGNORECASE,
)


def _is_scat_text(text: str) -> bool:
    """Returns True if lyric text is a repetitive scat/horn vocalization (e.g. 'Pa-pa-ra-pa-ra')."""
    s = str(text or "").strip()
    return bool(s and _SCAT_RE.search(s))

# -----------------------------------------------------------------------------
# 0-100% ROM Standard Pose Definitions (Spine & Pitch)
# -----------------------------------------------------------------------------
# All joints normalized strictly to 0.0 - 100.0% ROM:
# Motor 1: 50% = Center Pan
# Motor 2: 4% = Squat, 26% = Stand, 43% = Tiptoe, 10% = Arch
# Motor 3: 69% = Squat, 46% = Stand, 19% = Tiptoe, 20% = Arch
# Motor 4: 50% = Lifted Up, 70% = Audience Gaze (Level), 85% = Pointed Down
# Motor 5: 35% = Left, 50% = Center, 65% = Right
# Motor 6: 0% = Closed, 45% = Max Singing Aperture
# Motor 7: 25% = Left, 50% = Center, 75% = Right
# Motor 8: 0% = Left rail hardstop, 50% = Center, 100% = Right rail hardstop
# -----------------------------------------------------------------------------

def _get_pi4b_dir() -> Path:
    cur = Path(__file__).resolve().parent
    for p in [cur, cur.parent, cur.parent.parent, cur.parent.parent.parent]:
        if p.name == "pi4b":
            return p
        if (p / "pi4b").exists():
            return p / "pi4b"
    return cur.parent.parent.parent


def get_dance_presets_path() -> Path:
    """Resolves the empirical presets_dance.json file path."""
    base_dir = _get_pi4b_dir()
    p1 = base_dir / "apps" / "preset_app" / "presets" / "presets_dance.json"
    if p1.exists():
        return p1
    p2 = Path.home() / "so101" / "apps" / "preset_app" / "presets" / "presets_dance.json"
    if p2.exists():
        return p2
    raise FileNotFoundError(f"presets_dance.json not found at {p1} or {p2}")


def load_dance_presets() -> Dict[str, Dict[str, float]]:
    """Loads empirical 0-100% ROM joint postures strictly from presets_dance.json."""
    fpath = get_dance_presets_path()
    with open(fpath, "r", encoding="utf-8-sig") as f:
        data = json.load(f)

    clean_poses = {}
    for name, pdata in data.items():
        if not isinstance(pdata, dict):
            continue
        if "rom_pct" in pdata:
            clean_poses[name] = {
                k: float(v)
                for k, v in pdata["rom_pct"].items()
                if k in ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]
            }
        elif "normalized" in pdata:
            clean_poses[name] = {
                k: float(v)
                for k, v in pdata["normalized"].items()
                if k in ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]
            }

    for mandatory_pose in ["stand", "squat", "tiptoe", "arch"]:
        if mandatory_pose not in clean_poses:
            raise KeyError(f"Mandatory posture '{mandatory_pose}' missing in {fpath}")
    return clean_poses


ROM_POSES = load_dance_presets()


def get_choreography_probabilities_path() -> Path:
    """Resolves the empirical choreography_probabilities.json file path."""
    app_dir = Path(__file__).resolve().parent.parent
    p0 = app_dir / "library" / "choreography_probabilities.json"
    if p0.exists():
        return p0
    base_dir = _get_pi4b_dir()
    p1 = base_dir / "apps" / "beat_bandit" / "library" / "choreography_probabilities.json"
    if p1.exists():
        return p1
    p2 = base_dir / "library" / "beat_bandit" / "choreography_probabilities.json"
    if p2.exists():
        return p2
    p3 = Path.home() / "so101" / "library" / "beat_bandit" / "choreography_probabilities.json"
    if p3.exists():
        return p3
    raise FileNotFoundError(f"choreography_probabilities.json not found at {p0}")


def load_choreography_probabilities(filepath: Optional[str] = None) -> Dict[str, Any]:
    """Loads master choreography decision probabilities and ROM thresholds strictly from JSON with fail-fast KeyError enforcement."""
    if filepath is None:
        fpath = str(get_choreography_probabilities_path())
    else:
        fpath = filepath
    if not os.path.exists(fpath):
        raise FileNotFoundError(f"Choreography probabilities configuration file not found at: {fpath}")
    with open(fpath, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    return validate_probabilities_schema(data, source_desc=fpath)

def validate_probabilities_schema(data: Dict[str, Any], source_desc: str = "probabilities") -> Dict[str, Any]:
    """Strict fail-fast contract validator for choreography probabilities schema."""
    if not isinstance(data, dict):
        raise KeyError(f"Fail-Fast Schema Error: {source_desc} must be a dictionary")

    required_sections = ["pedestal_s7", "gantry_s8", "torso_s1", "head_tilt_s5", "neck_pitch_s4", "spine_gaze", "bounce_modifier"]
    for sec in required_sections:
        if sec not in data or not isinstance(data[sec], dict):
            raise KeyError(f"Fail-Fast Schema Error: Mandatory section '{sec}' missing in {source_desc}")

    # Validate Pedestal keys
    ped = data["pedestal_s7"]
    _ = float(ped["vocal_start_shift_probability"])
    _ = float(ped["target_rom"]["shift_left"])
    _ = float(ped["target_rom"]["shift_right"])
    _ = float(ped["target_rom"]["center"])
    _ = float(ped["transition_beats"]["vocal_shift"])
    _ = float(ped["transition_beats"]["return_center"])
    _ = float(ped["transition_beats"]["hold"])

    # Validate Gantry keys
    gan = data["gantry_s8"]
    _ = float(gan["non_drop_move_probability"])
    _ = float(gan["move_type_probabilities"]["full_glide"])
    _ = float(gan["move_type_probabilities"]["early_step"])
    _ = float(gan["move_type_probabilities"]["late_step"])
    _ = [float(x) for x in gan["drop_targets_rom"]]
    _ = [float(x) for x in gan["normal_targets_rom_left"]]
    _ = [float(x) for x in gan["normal_targets_rom_right"]]
    _ = int(gan["speeds"]["drop_glide"])
    _ = int(gan["speeds"]["drop_hold"])
    _ = int(gan["speeds"]["hold"])
    _ = int(gan["speeds"]["min_glide"])
    _ = int(gan["speeds"]["max_glide"])

    # Validate Torso keys
    _ = float(data["torso_s1"]["audience_counter_probability"])

    # Validate Head Tilt keys
    tilt = data["head_tilt_s5"]
    _ = float(tilt["center_probability"])
    _ = float(tilt["snap_pulse_probability"])
    _ = float(tilt["continuous_roll_probability"])
    _ = float(tilt["snap_pulse_left_rom"])
    _ = float(tilt["snap_pulse_right_rom"])
    _ = float(tilt["snap_pulse_duration_sec"])
    _ = float(tilt["continuous_roll_amplitude_rom"])
    _ = float(tilt["continuous_roll_freq_hz"])
    _ = float(tilt["center_rom"])

    # Validate Neck Pitch keys
    pitch = data["neck_pitch_s4"]
    _ = float(pitch["up_probability"])
    _ = float(pitch["down_probability"])
    _ = float(pitch["level_probability"])
    _ = float(pitch["pitch_up_rom"])
    _ = float(pitch["pitch_down_rom"])
    _ = float(pitch["pitch_level_rom"])

    # Validate Spine Gaze keys
    spine = data["spine_gaze"]
    _ = int(spine["max_climax_arches"])
    _ = int(spine["min_separation_bars"])

    # Validate Bounce Modifier keys
    bounce = data["bounce_modifier"]
    _ = float(bounce["default_intensity"])
    if "targets" not in bounce or not isinstance(bounce["targets"], list):
        raise KeyError(f"Fail-Fast Schema Error: Mandatory 'targets' list missing in bounce_modifier section of {source_desc}")
    if "max_rom" not in bounce or not isinstance(bounce["max_rom"], dict):
        raise KeyError(f"Fail-Fast Schema Error: Mandatory 'max_rom' dict missing in bounce_modifier section of {source_desc}")
    max_rom = bounce["max_rom"]
    _ = float(max_rom["hip_sway"])
    _ = float(max_rom["body_bounce_lift"])
    _ = float(max_rom["body_bounce_elbow_ratio"])
    _ = float(max_rom["head_bob_pitch"])
    _ = float(max_rom["head_tilt_roll"])

    return data





def get_choreo_settings_path() -> Path:
    """Resolves canonical choreo_settings.json file path."""
    app_dir = Path(__file__).resolve().parent.parent
    p0 = app_dir / "library" / "choreo_settings.json"
    if p0.exists():
        return p0
    base_dir = _get_pi4b_dir()
    p1 = base_dir / "apps" / "beat_bandit" / "library" / "choreo_settings.json"
    if p1.exists():
        return p1
    p2 = base_dir / "library" / "beat_bandit" / "choreo_settings.json"
    if p2.exists():
        return p2
    p3 = Path.home() / "so101" / "library" / "beat_bandit" / "choreo_settings.json"
    if p3.exists():
        return p3
    raise FileNotFoundError(f"choreo_settings.json not found at {p0}")


def load_choreo_settings(filepath: Optional[str] = None) -> Dict[str, Any]:
    """Loads master choreography default settings strictly from JSON."""
    if filepath is None:
        fpath = str(get_choreo_settings_path())
    else:
        fpath = filepath
    if not os.path.exists(fpath):
        raise FileNotFoundError(f"Choreography settings configuration file not found at: {fpath}")
    with open(fpath, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    required_keys = [
        "smoothing_alpha_pan",
        "smoothing_alpha_roll",
        "neutral_pose",
        "jaw_gate_threshold",
        "jaw_max_open_rom",
        "head_nod_depth_rom",
        "vibrato_amplitude",
        "groove_max_sway_rom",
        "head_tilt_max_rom",
        "gantry_default_speed"
    ]
    for k in required_keys:
        if k not in data:
            raise KeyError(f"choreo_settings.json missing mandatory key '{k}'")
    return data


DEFAULT_CHOREO_PROBABILITIES: Dict[str, Any] = load_choreography_probabilities()
DEFAULT_CHOREO_SETTINGS: Dict[str, Any] = load_choreo_settings()


def sec_to_beat_index(sec: float, beat_times: List[float]) -> int:
    """Resolves a continuous second timestamp to the closest discrete musical beat index."""
    if not beat_times:
        return 0
    import bisect
    pos = bisect.bisect_left(beat_times, sec)
    if pos == 0:
        return 0
    if pos >= len(beat_times):
        return len(beat_times) - 1
    before = beat_times[pos - 1]
    after = beat_times[pos]
    if (after - sec) < (sec - before):
        return pos
    return pos - 1


def validate_audio_analysis(analysis: Dict[str, Any]) -> None:
    """Strict fail-fast validator for audio analysis schema."""
    if not isinstance(analysis, dict):
        raise KeyError("Audio analysis payload must be a dictionary")
    required = ["beat_times", "drops", "held_notes", "sections"]
    for k in required:
        if k not in analysis:
            raise KeyError(f"Audio analysis missing mandatory key '{k}'")


def partition_timeline_into_blocks(analysis: Dict[str, Any], duration: float) -> List[Dict[str, Any]]:
    """Partitions the song into continuous discrete blocks spanning vocal segments
    and instrumental gaps (subdividing long instrumental gaps into musical chunks of 4-8 beats).
    All blocks track both physical timestamps and discrete musical beats/measures.
    """
    validate_audio_analysis(analysis)
    beat_times = [float(b) for b in analysis["beat_times"]]
    if len(beat_times) >= 2 and beat_times[0] > 1.5:
        diffs = [beat_times[i + 1] - beat_times[i] for i in range(min(16, len(beat_times) - 1))]
        diffs.sort()
        beat_step = diffs[len(diffs) // 2] if diffs else (60.0 / float(analysis["bpm"]) if "bpm" in analysis else 0.55)
        beat_step = max(0.25, min(1.2, beat_step))
        pre_beats: List[float] = []
        cur_b = beat_times[0] - beat_step
        while cur_b >= 0.35:
            pre_beats.append(round(cur_b, 3))
            cur_b -= beat_step
        pre_beats.reverse()
        beat_times = pre_beats + beat_times
        analysis["beat_times"] = beat_times
        analysis["downbeats"] = beat_times[::4]

    raw_lyrics = []
    if "lyrics" in analysis and isinstance(analysis["lyrics"], list):
        raw_lyrics = analysis["lyrics"]

    sorted_lyrics = []
    for l_idx, seg in enumerate(raw_lyrics):
        if not isinstance(seg, dict) or "start_sec" not in seg or "end_sec" not in seg:
            continue
        st = max(0.0, float(seg["start_sec"]))
        et = min(duration, float(seg["end_sec"]))
        if et > st:
            s_beat = sec_to_beat_index(st, beat_times)
            e_beat = max(s_beat + 1, sec_to_beat_index(et, beat_times))

            seg_id = f"ly_{l_idx + 1:03d}"
            if "id" in seg:
                seg_id = str(seg["id"])

            seg_text = ""
            if "text" in seg:
                seg_text = str(seg["text"])

            seg_name = f"Line {l_idx + 1}"
            if "name" in seg:
                seg_name = str(seg["name"])
            elif seg_text:
                seg_name = seg_text

            orig_asr = seg_text
            if "original_asr_text" in seg:
                orig_asr = str(seg["original_asr_text"])

            seg_type = "lyric"
            if "type" in seg:
                seg_type = str(seg["type"])

            is_scat_seg = (
                seg_type == "scat"
                or ("is_scat" in seg and bool(seg["is_scat"]))
                or _is_scat_text(seg_text)
            )
            if is_scat_seg and seg_type == "lyric":
                seg_type = "scat"

            is_vocal_seg = (seg_type == "lyric") and not is_scat_seg

            is_edited = False
            if "is_user_edited" in seg:
                is_edited = bool(seg["is_user_edited"])

            sec_header = str(seg["section_header"]) if "section_header" in seg and seg["section_header"] else ""
            sec_type_val = str(seg["section_type"]) if "section_type" in seg and seg["section_type"] else ""
            vocalist_val = str(seg["vocalist"]).strip() if "vocalist" in seg and seg["vocalist"] else ""
            if not vocalist_val and ":" in sec_header:
                vocalist_val = sec_header.split(":", 1)[1].strip()
            is_adlib_val = bool(seg["is_adlib"]) if "is_adlib" in seg else False
            interaction_val = str(seg["interaction"]) if "interaction" in seg and seg["interaction"] else "lead"
            singer_val = seg["singer"] if "singer" in seg else 1
            vocal_gender_val = str(seg["vocal_gender"]) if "vocal_gender" in seg else "male"
            target_robot_val = str(seg["target_robot"]) if "target_robot" in seg else "rover"
            pitch_f0_val = float(seg["pitch_f0_hz"]) if "pitch_f0_hz" in seg else 0.0

            sorted_lyrics.append({
                "id": seg_id,
                "name": seg_name,
                "text": seg_text,
                "original_asr_text": orig_asr,
                "type": seg_type,
                "is_scat": is_scat_seg,
                "section_type": sec_type_val,
                "section_header": sec_header,
                "vocalist": vocalist_val,
                "is_adlib": is_adlib_val,
                "interaction": interaction_val,
                "singer": singer_val,
                "vocal_gender": vocal_gender_val,
                "target_robot": target_robot_val,
                "pitch_f0_hz": pitch_f0_val,
                "is_user_edited": is_edited,
                "start_sec": round(st, 2),
                "end_sec": round(et, 2),
                "duration": round(et - st, 2),
                "start_beat": s_beat,
                "end_beat": e_beat,
                "duration_beats": e_beat - s_beat,
                "measure": s_beat // 4,
                "is_vocal": is_vocal_seg,
            })
    sorted_lyrics.sort(key=lambda x: (float(x["start_sec"]), float(x["end_sec"])))

    # Resolve any overlapping lyric timestamps so consecutive blocks never collide in the 50 Hz player
    for idx in range(len(sorted_lyrics) - 1):
        cur_b = sorted_lyrics[idx]
        nxt_b = sorted_lyrics[idx + 1]
        if float(cur_b["end_sec"]) > float(nxt_b["start_sec"]):
            if float(nxt_b["start_sec"]) <= float(cur_b["start_sec"]) + 0.35:
                mid_t = round(0.5 * (float(cur_b["start_sec"]) + max(float(cur_b["end_sec"]), float(nxt_b["end_sec"]))), 2)
                cur_b["end_sec"] = max(round(float(cur_b["start_sec"]) + 0.5, 2), mid_t)
                nxt_b["start_sec"] = cur_b["end_sec"]
                if float(nxt_b["end_sec"]) <= float(nxt_b["start_sec"]) + 0.3:
                    nxt_b["end_sec"] = round(min(duration, float(nxt_b["start_sec"]) + 1.2), 2)
            else:
                cur_b["end_sec"] = round(float(nxt_b["start_sec"]), 2)
            for b_upd in (cur_b, nxt_b):
                b_upd["duration"] = round(float(b_upd["end_sec"]) - float(b_upd["start_sec"]), 2)
                b_upd["start_beat"] = sec_to_beat_index(float(b_upd["start_sec"]), beat_times)
                b_upd["end_beat"] = max(int(b_upd["start_beat"]) + 1, sec_to_beat_index(float(b_upd["end_sec"]), beat_times))
                b_upd["duration_beats"] = int(b_upd["end_beat"]) - int(b_upd["start_beat"])
                b_upd["measure"] = int(b_upd["start_beat"]) // 4

    # Subdivide any non-user-edited scat or lyric block > 3.6s (> 6 beats) on 4-beat boundaries so the robot hits fresh dance moves every bar
    paced_lyrics: List[Dict[str, Any]] = []
    for seg in sorted_lyrics:
        s_dur = float(seg["end_sec"]) - float(seg["start_sec"])
        s_beats_in = [b for b in beat_times if float(seg["start_sec"]) + 0.3 <= b <= float(seg["end_sec"]) - 0.3]
        if not seg.get("is_user_edited") and (s_dur > 3.6 or len(s_beats_in) >= 7):
            step_b = 4
            cuts = [float(seg["start_sec"])]
            if len(s_beats_in) >= step_b:
                for bi in range(step_b - 1, len(s_beats_in), step_b):
                    cand = round(float(s_beats_in[bi]), 2)
                    if (cand - cuts[-1]) >= 1.6 and (float(seg["end_sec"]) - cand) >= 1.4:
                        cuts.append(cand)
            else:
                cur_c = float(seg["start_sec"]) + 2.25
                while cur_c <= float(seg["end_sec"]) - 1.4:
                    cuts.append(round(cur_c, 2))
                    cur_c += 2.25
            cuts.append(float(seg["end_sec"]))
            if len(cuts) > 2:
                for p_i in range(len(cuts) - 1):
                    p_st = round(cuts[p_i], 2)
                    p_et = round(cuts[p_i + 1], 2)
                    p_sb = sec_to_beat_index(p_st, beat_times)
                    p_eb = max(p_sb + 1, sec_to_beat_index(p_et, beat_times))
                    sub_seg = dict(seg)
                    sub_seg["id"] = seg["id"] if p_i == 0 else f"{seg['id']}_p{p_i + 1}"
                    sub_seg["name"] = f"{seg['name']} ({p_i + 1}/{len(cuts) - 1})"
                    sub_seg["start_sec"] = p_st
                    sub_seg["end_sec"] = p_et
                    sub_seg["duration"] = round(p_et - p_st, 2)
                    sub_seg["start_beat"] = p_sb
                    sub_seg["end_beat"] = p_eb
                    sub_seg["duration_beats"] = p_eb - p_sb
                    sub_seg["measure"] = p_sb // 4
                    paced_lyrics.append(sub_seg)
                continue
        paced_lyrics.append(seg)
    sorted_lyrics = paced_lyrics

    mouth_env = analysis["mouth_envelope_50hz"] if ("mouth_envelope_50hz" in analysis and isinstance(analysis["mouth_envelope_50hz"], list)) else []
    amp_env = analysis["amplitude_envelope_50hz"] if ("amplitude_envelope_50hz" in analysis and isinstance(analysis["amplitude_envelope_50hz"], list)) else []
    raw_drops = analysis["drops"] if ("drops" in analysis and isinstance(analysis["drops"], list)) else []
    drop_secs = [float(d["drop_sec"]) for d in raw_drops if isinstance(d, dict) and "drop_sec" in d]
    has_ground_truth_lyrics = bool(
        sorted_lyrics and "lyrics_source" in analysis and analysis["lyrics_source"] == "genius_lrclib"
    )

    def _make_gap_chunk(c_st: float, c_et: float, label: str) -> Dict[str, Any]:
        s_beat = sec_to_beat_index(c_st, beat_times)
        e_beat = max(s_beat + 1, sec_to_beat_index(c_et, beat_times))
        has_vocal_energy = False
        if mouth_env and not has_ground_truth_lyrics:
            s_idx = max(0, int(c_st * 50))
            e_idx = min(len(mouth_env), int(c_et * 50))
            sub_env = [float(v) for v in mouth_env[s_idx:e_idx]]
            if sub_env:
                avg_m = sum(sub_env) / len(sub_env)
                max_m = max(sub_env)
                active_15 = sum(1 for v in sub_env if v >= 15.0) / len(sub_env)
                active_5 = sum(1 for v in sub_env if v >= 5.0) / len(sub_env)
                if avg_m >= 8.0 or active_15 >= 0.20 or (max_m >= 10.0 and active_5 >= 0.12):
                    has_vocal_energy = True

        if has_vocal_energy:
            return {
                "id": f"voc_{abs(hash((round(c_st, 2), round(c_et, 2)))) % 1000000:06x}",
                "name": f"{label} (Vocal)",
                "text": "[Vocal]",
                "type": "lyric",
                "is_user_edited": False,
                "start_sec": round(c_st, 2),
                "end_sec": round(c_et, 2),
                "duration": round(c_et - c_st, 2),
                "start_beat": s_beat,
                "end_beat": e_beat,
                "duration_beats": e_beat - s_beat,
                "measure": s_beat // 4,
                "is_vocal": True,
            }
        return {
            "id": f"inst_{abs(hash((round(c_st, 2), round(c_et, 2)))) % 1000000:06x}",
            "name": label,
            "text": "",
            "type": "instrumental",
            "is_user_edited": False,
            "start_sec": round(c_st, 2),
            "end_sec": round(c_et, 2),
            "duration": round(c_et - c_st, 2),
            "start_beat": s_beat,
            "end_beat": e_beat,
            "duration_beats": e_beat - s_beat,
            "measure": s_beat // 4,
            "is_vocal": False,
        }

    def _find_acoustic_breakpoints(gap_start: float, gap_end: float, beats_in_gap: List[float]) -> List[float]:
        """Detects musical transition timestamps (drops, sharp amplitude entrances, and vocal bursts)
        within an instrumental/intro span so block boundaries align with audible changes.
        """
        if len(beats_in_gap) < 4 or (gap_end - gap_start) < 4.5:
            return []

        anchors: List[float] = []

        def _add_anchor(t_val: float, min_dist: float = 1.8) -> None:
            t_r = round(float(t_val), 2)
            if t_r <= gap_start + 1.5 or t_r >= gap_end - 1.5:
                return
            if all(abs(t_r - a) >= min_dist for a in anchors):
                anchors.append(t_r)

        # 1. Beat Drops: snap each drop inside the gap to the exact beat where amplitude steps up sharpest
        for d_sec in drop_secs:
            if gap_start + 1.5 < d_sec < gap_end - 1.5:
                nearby_beats = [b for b in beats_in_gap if abs(b - d_sec) <= 0.65]
                best_b = d_sec
                if nearby_beats and amp_env:
                    def _drop_step_score(b_t: float) -> float:
                        pre_sl = amp_env[max(0, int((b_t - 0.55) * 50)):max(1, int(b_t * 50))]
                        post_sl = amp_env[max(0, int(b_t * 50)):min(len(amp_env), int((b_t + 0.55) * 50))]
                        pre_m = (sum(pre_sl) / len(pre_sl)) if pre_sl else 0.0
                        post_m = (sum(post_sl) / len(post_sl)) if post_sl else 0.0
                        return (post_m - pre_m) + 0.3 * post_m
                    best_b = max(nearby_beats, key=_drop_step_score)
                elif nearby_beats:
                    best_b = min(nearby_beats, key=lambda b: abs(b - d_sec))
                _add_anchor(best_b, min_dist=2.0)

        # 2. Sharp Amplitude Step-Changes (e.g. horn/piano/drum entrance in an intro)
        if amp_env and len(beats_in_gap) >= 6:
            for bi in range(4, len(beats_in_gap) - 2):
                b_prev = beats_in_gap[bi - 4]
                b_cur = beats_in_gap[bi]
                b_one = beats_in_gap[bi + 1]
                b_next = beats_in_gap[min(len(beats_in_gap) - 1, bi + 2)]
                pre_slice = amp_env[max(0, int(b_prev * 50)):min(len(amp_env), int(b_cur * 50))]
                cur_slice = amp_env[max(0, int(b_cur * 50)):min(len(amp_env), int(b_one * 50))]
                post_slice = amp_env[max(0, int(b_cur * 50)):min(len(amp_env), int(b_next * 50))]
                if not pre_slice or not cur_slice or not post_slice:
                    continue
                pre_avg = sum(pre_slice) / len(pre_slice)
                cur_avg = sum(cur_slice) / len(cur_slice)
                post_avg = sum(post_slice) / len(post_slice)
                post_max = max(post_slice)
                if (
                    post_max >= 0.55
                    and cur_avg >= max(0.32, pre_avg * 1.65)
                    and post_avg >= max(0.32, pre_avg * 1.85)
                    and (post_avg - pre_avg) >= 0.14
                ):
                    _add_anchor(b_cur, min_dist=2.5)

        # 3. Vocal-Energy Bursts (e.g. pre-drop vocal sample / chant in an intro)
        if mouth_env and len(beats_in_gap) >= 6:
            for bi in range(1, len(beats_in_gap) - 2):
                b_prev = beats_in_gap[bi - 1]
                b_cur = beats_in_gap[bi]
                b_one = beats_in_gap[bi + 1]
                b_win = beats_in_gap[min(len(beats_in_gap) - 1, bi + 3)]
                pre_m = mouth_env[max(0, int(b_prev * 50)):min(len(mouth_env), int(b_cur * 50))]
                cur_m = mouth_env[max(0, int(b_cur * 50)):min(len(mouth_env), int(b_one * 50))]
                win_m = mouth_env[max(0, int(b_cur * 50)):min(len(mouth_env), int(b_win * 50))]
                if not pre_m or not cur_m or not win_m:
                    continue
                pre_max = max(pre_m)
                cur_max = max(cur_m)
                win_max = max(win_m)
                win_active = sum(1 for v in win_m if float(v) >= 5.0) / len(win_m)
                if pre_max < 3.0 and cur_max >= 8.0 and win_max >= 10.0 and win_active >= 0.12:
                    _add_anchor(b_cur, min_dist=1.8)

        anchors.sort()
        return anchors

    def sub_chunk_instrumental(gap_start: float, gap_end: float, base_name: str) -> List[Dict[str, Any]]:
        gap_dur = gap_end - gap_start
        if gap_dur <= 0.2:
            return []

        beats_in_gap = [b for b in beat_times if gap_start <= b <= gap_end]
        if len(beats_in_gap) <= 4 and gap_dur < 2.8:
            return [_make_gap_chunk(gap_start, gap_end, base_name)]

        anchors = _find_acoustic_breakpoints(gap_start, gap_end, beats_in_gap)
        waypoints = [gap_start] + anchors + [gap_end]

        cut_points: List[float] = [gap_start]
        step = 4  # 4-beat (1-bar, ~2.2s) musical phrase subdivision between acoustic anchors
        for w_idx in range(len(waypoints) - 1):
            seg_st = waypoints[w_idx]
            seg_et = waypoints[w_idx + 1]
            seg_dur = seg_et - seg_st
            seg_beats = [b for b in beats_in_gap if seg_st + 0.25 <= b <= seg_et - 0.25]

            if len(seg_beats) >= 6:
                # Anchor 4-beat subdivisions backward from seg_et so bars lock onto the upcoming transition/verse downbeat
                sub_cuts: List[float] = []
                idx_cursor = len(seg_beats) - step
                while idx_cursor >= 0:
                    cand_b = seg_beats[idx_cursor]
                    if (cand_b - seg_st) >= 1.6 and (seg_et - cand_b) >= 1.6:
                        sub_cuts.append(cand_b)
                    idx_cursor -= step
                sub_cuts.reverse()
                cut_points.extend(sub_cuts)
            elif seg_dur >= 3.6:
                n_sub = max(2, int(round(seg_dur / 2.25)))
                for si in range(1, n_sub):
                    cand_b = round(seg_st + (seg_dur * si) / n_sub, 2)
                    if (cand_b - seg_st) >= 1.6 and (seg_et - cand_b) >= 1.6:
                        cut_points.append(cand_b)

            if seg_et > cut_points[-1] + 0.2:
                cut_points.append(seg_et)

        chunks = []
        for ci in range(len(cut_points) - 1):
            c_st = cut_points[ci]
            c_et = cut_points[ci + 1]
            if c_et <= c_st + 0.2:
                continue
            lbl = f"{base_name} Pt {len(chunks) + 1}" if len(cut_points) > 2 else base_name
            chunks.append(_make_gap_chunk(c_st, c_et, lbl))
        return chunks

    master_blocks: List[Dict[str, Any]] = []
    curr_time = 0.0

    if not sorted_lyrics:
        master_blocks = sub_chunk_instrumental(0.0, duration, "Instrumental")
    else:
        for seg in sorted_lyrics:
            seg_st = float(seg["start_sec"])
            seg_et = float(seg["end_sec"])
            gap_dur = seg_st - curr_time
            gap_beats = sum(1 for b in beat_times if curr_time <= b <= seg_st)

            if curr_time == 0.0:
                if gap_dur >= 1.5 or gap_beats >= 4:
                    master_blocks.extend(sub_chunk_instrumental(curr_time, seg_st, "Intro"))
                elif gap_dur > 0.0:
                    seg["start_sec"] = 0.0
                    seg["duration"] = round(seg_et, 2)
                    seg["start_beat"] = 0
                    seg["duration_beats"] = max(1, seg["end_beat"])
                    seg["measure"] = 0
            else:
                if gap_dur >= 2.0 or gap_beats >= 4:
                    master_blocks.extend(sub_chunk_instrumental(curr_time, seg_st, "Instrumental Break"))
                elif gap_dur > 0.0 and master_blocks and master_blocks[-1].get("is_vocal"):
                    prev_blk = master_blocks[-1]
                    prev_blk["end_sec"] = round(seg_st, 2)
                    prev_blk["duration"] = round(seg_st - float(prev_blk["start_sec"]), 2)
                    prev_blk["end_beat"] = max(int(prev_blk["start_beat"]) + 1, int(seg["start_beat"]))
                    prev_blk["duration_beats"] = int(prev_blk["end_beat"]) - int(prev_blk["start_beat"])

            master_blocks.append(seg)
            curr_time = max(curr_time, seg_et)

        if (duration - curr_time) >= 1.5:
            outro_chunks = sub_chunk_instrumental(curr_time, duration, "Outro")
            master_blocks.extend(outro_chunks)

    cleaned_blocks = []
    for idx, b in enumerate(master_blocks):
        b["block_index"] = idx
        cleaned_blocks.append(b)
    return cleaned_blocks


def identify_climax_blocks(
    timeline_blocks: List[Dict[str, Any]],
    analysis: Dict[str, Any],
    first_vocal_beat: int,
    max_arches: int = 2,
    min_separation_bars: int = 4,
) -> set[str]:
    """Identifies up to max_arches peak climax blocks across the song (e.g. audio drops,
    highest section energy, held vocal notes) to reserve the dramatic 'arch' posture for.
    Calculates candidate alignment strictly in musical beats, measures, and 4-bar / 8-bar phrases.
    """
    if max_arches <= 0 or not timeline_blocks:
        return set()

    beat_times = [float(b) for b in analysis["beat_times"]]
    min_separation_beats = min_separation_bars * 4  # Standard 4/4 musical measure phrasing

    drops = analysis["drops"]
    drop_beats = [
        sec_to_beat_index(float(d["drop_sec"]), beat_times)
        for d in drops
        if "drop_sec" in d
    ]
    held_notes = analysis["held_notes"]
    held_spans = [
        (
            sec_to_beat_index(float(h["start_sec"]), beat_times),
            sec_to_beat_index(float(h["end_sec"]), beat_times)
        )
        for h in held_notes
        if "start_sec" in h and "end_sec" in h
    ]
    raw_sections = analysis["sections"]
    section_spans = []
    for s in raw_sections:
        if "start_sec" in s and "end_sec" in s:
            e_sc = 0.5
            if "energy_score" in s:
                raw_z = float(s["energy_score"])
                # Map z-score [-1.5, +1.5] smoothly into [0.1, 1.0]
                e_sc = max(0.1, min(1.0, round(0.5 + 0.3 * raw_z, 3)))
            s_tp = ""
            if "type" in s:
                s_tp = str(s["type"])
            section_spans.append((
                sec_to_beat_index(float(s["start_sec"]), beat_times),
                sec_to_beat_index(float(s["end_sec"]), beat_times),
                e_sc,
                s_tp.lower()
            ))

    candidates: List[Tuple[float, int, str]] = []  # (score, start_beat, block_id)

    for blk in timeline_blocks:
        if "start_beat" not in blk or "end_beat" not in blk:
            err_id = "unknown"
            if "id" in blk:
                err_id = str(blk["id"])
            raise KeyError(f"Block '{err_id}' missing mandatory 'start_beat' / 'end_beat' fields")
        b_sbeat = int(blk["start_beat"])
        b_ebeat = int(blk["end_beat"])
        blk_id = str(blk["id"])

        # Exclude intro blocks prior to first vocal beat
        if b_ebeat <= first_vocal_beat and first_vocal_beat > 0:
            continue

        score = 0.0

        # 1. Drop Match (Highest Priority)
        is_drop_hit = any(b_sbeat <= db <= b_ebeat for db in drop_beats)
        if is_drop_hit:
            score += 100.0

        # 2. Section Energy Score
        sec_match = next((s for s in section_spans if s[0] <= b_sbeat < s[1]), None)
        if sec_match:
            sec_energy, stype = sec_match[2], sec_match[3]
            score += sec_energy * 20.0
            if stype in ["chorus", "drop", "climax", "solo"]:
                score += 10.0

        # 3. Held Notes (Vocal Sustain)
        has_held = any(h_st <= b_sbeat < h_et for h_st, h_et in held_spans)
        if has_held:
            score += 15.0

        if score > 0.0:
            candidates.append((score, b_sbeat, blk_id))

    # Sort candidates by score descending, then start_beat ascending
    candidates.sort(key=lambda x: (-x[0], x[1]))

    # If no candidates met positive criteria, fallback to post-intro long phrases
    if not candidates:
        for blk in timeline_blocks:
            b_sbeat = int(blk["start_beat"])
            b_ebeat = int(blk["end_beat"])
            if b_ebeat <= first_vocal_beat and first_vocal_beat > 0:
                continue
            candidates.append((float(b_ebeat - b_sbeat), b_sbeat, str(blk["id"])))
        candidates.sort(key=lambda x: (-x[0], x[1]))

    selected_ids: set[str] = set()
    selected_beats: List[int] = []

    for score, b_sbeat, blk_id in candidates:
        if len(selected_ids) >= max_arches:
            break
        # Ensure 4-bar (16-beat) musical phrasing separation between climax arches
        if any(abs(b_sbeat - s_beat) < min_separation_beats for s_beat in selected_beats):
            continue
        selected_ids.add(blk_id)
        selected_beats.append(b_sbeat)

    return selected_ids


CHOREO_SCHEMA_VERSION = "3.4.0"


def get_gantry_calibration() -> Tuple[int, int]:
    """Resolves canonical Servo 8 (gantry_8) range_min and range_max from follower.json."""
    base_dir = _get_pi4b_dir()
    candidates = [
        base_dir.parent / "config" / "follower.json",
        base_dir / "config" / "follower.json",
        Path.home() / "refactored_rover" / "config" / "follower.json",
        Path.home() / "so101" / "config" / "follower.json",
    ]
    for fpath in candidates:
        if fpath.exists():
            with open(fpath, "r", encoding="utf-8-sig") as f:
                cfg = json.load(f)
            if "gantry_8" not in cfg or "range_min" not in cfg["gantry_8"] or "range_max" not in cfg["gantry_8"]:
                raise KeyError(f"Fail-Fast Error: 'gantry_8' range_min/range_max missing in {fpath}")
            return int(cfg["gantry_8"]["range_min"]), int(cfg["gantry_8"]["range_max"])
    raise FileNotFoundError(f"Fail-Fast Error: follower.json not found in {candidates}")


def compile_choreography_tracks(
    analysis: Dict[str, Any],
    duration: float,
    seed: int = 42,
    existing_choreography: Optional[Dict[str, Any]] = None,
    probabilities: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compiles audio analysis into discrete 0-100% ROM movement tracks using
    exact decision trees and probability distributions, while preserving any
    blocks marked with is_user_edited: true.
    """
    if not analysis:
        raise ValueError("Cannot compile choreography: audio 'analysis' payload is empty.")

    if duration <= 0.0:
        if "duration" in analysis:
            duration = float(analysis["duration"])
        else:
            raise KeyError("Duration missing from call and audio analysis")
    if duration <= 0.0:
        raise ValueError(f"Invalid duration '{duration}' for choreography compilation.")

    if "beat_times" not in analysis:
        raise KeyError("Audio analysis missing 'beat_times'")
    beat_times = analysis["beat_times"]

    if "bpm" in analysis:
        tempo = float(analysis["bpm"])
    elif "tempo" in analysis:
        tempo = float(analysis["tempo"])
    else:
        raise KeyError("Audio analysis payload missing mandatory 'bpm' or 'tempo' field")
    if tempo <= 0.0:
        raise ValueError(f"Invalid non-positive tempo '{tempo}' in audio analysis.")
    bpm = tempo

    probs = validate_probabilities_schema(probabilities, source_desc="custom_probabilities") if probabilities is not None else load_choreography_probabilities()

    raw_sections = analysis["sections"]
    drops = analysis["drops"]
    held_notes = analysis["held_notes"]
    drop_times = [float(d["drop_sec"]) for d in drops if "drop_sec" in d]

    # Build lookup of existing user-edited moves across all channels
    existing_tracks = {}
    existing_master_blocks = []
    if existing_choreography:
        if "tracks" in existing_choreography:
            existing_tracks = existing_choreography["tracks"]
        if "blocks" in existing_choreography:
            existing_master_blocks = existing_choreography["blocks"]
    edited_master_by_id = {
        b["id"]: b
        for b in existing_master_blocks
        if ("is_user_edited" in b and b["is_user_edited"]) or ("user_override" in b and b["user_override"])
    }

    has_user_edits = bool(edited_master_by_id)
    for ch_moves in existing_tracks.values():
        if any(
            ("is_user_edited" in m and m["is_user_edited"]) or ("user_override" in m and m["user_override"])
            for m in ch_moves
        ):
            has_user_edits = True
            break
            
    if has_user_edits and existing_master_blocks:
        timeline_blocks = existing_master_blocks
        for b in timeline_blocks:
            if "start_beat" not in b or "end_beat" not in b:
                s_beat = sec_to_beat_index(float(b["start_sec"]), beat_times)
                e_beat = max(s_beat + 1, sec_to_beat_index(float(b["end_sec"]), beat_times))
                b["start_beat"] = s_beat
                b["end_beat"] = e_beat
                b["duration_beats"] = e_beat - s_beat
                b["measure"] = s_beat // 4
    else:
        timeline_blocks = partition_timeline_into_blocks(analysis, duration)

    edited_moves_by_channel: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for ch in ["spine_gaze", "s8_gantry", "s7_pedestal", "s1_torso", "s5_head_tilt", "s6_jaw"]:
        edited_moves_by_channel[ch] = {}
        ch_list = []
        if ch in existing_tracks:
            ch_list = existing_tracks[ch]
        for m in ch_list:
            is_m_edited = False
            if ("is_user_edited" in m and m["is_user_edited"]) or ("user_override" in m and m["user_override"]):
                is_m_edited = True
            elif "block_id" in m and m["block_id"] in edited_master_by_id:
                is_m_edited = True
            if is_m_edited:
                blk_key = ""
                if "block_id" in m:
                    blk_key = m["block_id"]
                elif "id" in m:
                    blk_key = m["id"]
                if blk_key:
                    edited_moves_by_channel[ch][blk_key] = m

    first_vocal_beat = len(beat_times)
    first_vocal_sec = duration
    for b in timeline_blocks:
        if "is_vocal" in b and b["is_vocal"]:
            if "start_beat" not in b:
                raise KeyError(f"Vocal block missing mandatory 'start_beat' field: {b}")
            first_vocal_beat = int(b["start_beat"])
            first_vocal_sec = float(b["start_sec"])
            break

    # Tag peak climax blocks to receive the dramatic 'arch' posture (configured via spine_gaze)
    climax_arch_block_ids = identify_climax_blocks(
        timeline_blocks,
        analysis,
        first_vocal_beat,
        max_arches=int(probs["spine_gaze"]["max_climax_arches"]),
        min_separation_bars=int(probs["spine_gaze"]["min_separation_bars"]),
    )

    sec_blocks = []
    for idx, s in enumerate(raw_sections):
        st = float(s["start_sec"])
        et = min(duration, float(s["end_sec"]))
        stype = "section"
        if "type" in s:
            stype = str(s["type"]).lower()
        e_score = 0.5
        if "energy_score" in s:
            raw_z = float(s["energy_score"])
            e_score = max(0.1, min(1.0, round(0.5 + 0.3 * raw_z, 3)))
        sec_blocks.append({
            "id": f"sec_{idx + 1}",
            "name": stype.title(),
            "type": stype,
            "start_sec": round(st, 2),
            "end_sec": round(et, 2),
            "energy_score": e_score,
        })

    prev_state = {
        "gantry_moving": False,
        "gantry_pos_rom": 50.0,
        "spine_pose": "stand",
        "pedestal_rom": 50.0,
        "sec_id": None,
    }

    s8_rmin, s8_rmax = get_gantry_calibration()
    s8_span = float(max(1, s8_rmax - s8_rmin))

    spine_moves = []
    s8_moves = []
    s7_moves = []
    s1_moves = []
    s5_moves = []
    jaw_moves = []
    compiled_master_blocks = []

    rng = random.Random(seed)

    for blk_idx, blk in enumerate(timeline_blocks):
        b_st = float(blk["start_sec"])
        b_et = float(blk["end_sec"])
        b_dur = b_et - b_st
        is_vocal = False
        if "is_vocal" in blk:
            is_vocal = bool(blk["is_vocal"])
        is_adlib = False
        if "is_adlib" in blk:
            is_adlib = bool(blk["is_adlib"])
        interaction = "lead"
        if "interaction" in blk and blk["interaction"]:
            interaction = str(blk["interaction"])
        blk_type = str(blk["type"]).lower() if "type" in blk and blk["type"] else "lyric"
        is_scat_blk = (blk_type == "scat") or bool(blk.get("is_scat", False))
        blk_id = blk["id"]
        blk_name = blk["name"]
        # Only hold still on the very first opening bar (< 3.2s) if it precedes vocals;
        # multi-bar instrumental intros should dance actively rather than standing frozen.
        is_opening_bar = (blk_idx == 0 and b_st == 0.0 and b_et <= min(3.2, first_vocal_sec))
        next_is_climax = (
            blk_idx + 1 < len(timeline_blocks)
            and timeline_blocks[blk_idx + 1]["id"] in climax_arch_block_ids
        )

        sec = next((s for s in sec_blocks if s["start_sec"] <= b_st < s["end_sec"]), None)
        sec_energy = 0.5
        sec_type = "verse"
        sec_id = None
        if sec is not None:
            sec_energy = max(0.0, min(1.0, float(sec["energy_score"])))
            sec_type = str(sec["type"]).lower() if "type" in sec else "verse"
            sec_id = sec["id"] if "id" in sec else None

        sec_changed = (sec_id is not None and sec_id != prev_state["sec_id"])
        prev_state["sec_id"] = sec_id

        is_drop_hit = any(b_st <= d_t <= b_et for d_t in drop_times)
        drop_t_hit = next((d_t for d_t in drop_times if b_st <= d_t <= b_et), b_st)
        is_high_energy = (
            is_scat_blk
            or is_drop_hit
            or sec_type in ("chorus", "drop", "climax", "solo", "outro")
            or (not is_vocal and not is_opening_bar)
        )

        # 1. Track 8: Gantry Slider (S8)
        if blk_id in edited_moves_by_channel["s8_gantry"]:
            s8_entry = dict(edited_moves_by_channel["s8_gantry"][blk_id])
            if "target_pos" in s8_entry and int(s8_entry["target_pos"]) >= s8_rmin:
                rom_from_ticks = ((float(s8_entry["target_pos"]) - s8_rmin) / s8_span) * 100.0
                s8_entry["target_pos_rom"] = round(max(0.0, min(100.0, rom_from_ticks)), 1)
            elif "target_pos_rom" in s8_entry:
                s8_entry["target_pos"] = int(round(s8_rmin + (float(s8_entry["target_pos_rom"]) / 100.0) * s8_span))
            s8_moves.append(s8_entry)
            if "target_pos_rom" in s8_entry:
                prev_state["gantry_pos_rom"] = float(s8_entry["target_pos_rom"])
        else:
            gan_cfg = probs["gantry_s8"]
            cur_rom = float(prev_state["gantry_pos_rom"])
            if is_drop_hit:
                if prev_state["gantry_moving"]:
                    g_mode = "glide_to_drop_hold"
                    if cur_rom < 50.0:
                        target_rom = float(gan_cfg["drop_targets_rom"][0])
                    else:
                        target_rom = float(gan_cfg["drop_targets_rom"][1])
                    g_spd = int(gan_cfg["speeds"]["drop_hold"])
                else:
                    g_mode = "hold_to_drop_glide"
                    if cur_rom < 50.0:
                        target_rom = float(gan_cfg["drop_targets_rom"][0])
                    else:
                        target_rom = float(gan_cfg["drop_targets_rom"][1])
                    g_spd = int(gan_cfg["speeds"]["drop_glide"])
            elif interaction == "call_response" and not is_scat_blk:
                # Keep gantry stationary during call-and-response vocal exchanges so 90-degree pedestal turns take center stage
                g_mode = "hold"
                target_rom = cur_rom
                g_spd = int(gan_cfg["speeds"]["hold"])
            else:
                move_prob = float(gan_cfg["non_drop_move_probability"])
                if is_high_energy:
                    move_prob = min(0.92, max(0.84, move_prob * 1.35))
                full_glide_p = float(gan_cfg["move_type_probabilities"]["full_glide"])
                early_step_p = float(gan_cfg["move_type_probabilities"]["early_step"])
                if rng.random() < move_prob:
                    sub_r = rng.random()
                    if sub_r < full_glide_p:
                        g_mode = "full_glide"
                    elif sub_r < (full_glide_p + early_step_p):
                        g_mode = "early_step"
                    else:
                        g_mode = "late_step"

                    if cur_rom <= 50.0:
                        target_rom = round(rng.uniform(float(gan_cfg["normal_targets_rom_right"][0]), float(gan_cfg["normal_targets_rom_right"][1])), 1)
                    else:
                        target_rom = round(rng.uniform(float(gan_cfg["normal_targets_rom_left"][0]), float(gan_cfg["normal_targets_rom_left"][1])), 1)
                    min_spd = int(gan_cfg["speeds"]["min_glide"])
                    max_spd = int(gan_cfg["speeds"]["max_glide"])
                    eff_energy = max(0.75, sec_energy) if is_high_energy else sec_energy
                    g_spd = int(min_spd + (max_spd - min_spd) * eff_energy)
                else:
                    g_mode = "hold"
                    target_rom = cur_rom
                    g_spd = int(gan_cfg["speeds"]["hold"])

            # Enforce physical duration constraints so Mode 3 relative step moves never overrun
            # the block window and stomp subsequent blocks.
            if g_mode != "hold":
                if g_mode == "hold_to_drop_glide":
                    avail_sec = (b_et - drop_t_hit) - 0.35
                elif g_mode == "late_step":
                    avail_sec = (0.65 * b_dur) - 0.35
                else:
                    avail_sec = b_dur - 0.35

                if avail_sec < 0.5:
                    g_mode = "hold"
                    target_rom = cur_rom
                    g_spd = int(gan_cfg["speeds"]["hold"])
                else:
                    req_ticks = abs(target_rom - cur_rom) / 100.0 * s8_span
                    if req_ticks / max(1.0, float(g_spd)) > avail_sec:
                        needed_spd = int(math.ceil(req_ticks / avail_sec))
                        g_spd = min(800, max(g_spd, needed_spd))
                    max_ticks = float(g_spd) * avail_sec
                    max_rom_delta = (max_ticks / s8_span) * 100.0
                    if abs(target_rom - cur_rom) > max_rom_delta:
                        direction = 1.0 if target_rom >= cur_rom else -1.0
                        target_rom = round(cur_rom + direction * max_rom_delta, 1)
                        target_rom = max(10.0, min(90.0, target_rom))
                    if abs(target_rom - cur_rom) < 5.0:
                        g_mode = "hold"
                        target_rom = cur_rom
                        g_spd = int(gan_cfg["speeds"]["hold"])

            prev_state["gantry_moving"] = g_mode in ("hold_to_drop_glide", "full_glide", "late_step")
            prev_state["gantry_pos_rom"] = float(target_rom)

            if is_drop_hit:
                drop_sec_val = drop_t_hit
            else:
                drop_sec_val = None

            target_ticks = int(round(s8_rmin + (float(target_rom) / 100.0) * s8_span))
            s8_moves.append({
                "id": f"s8_{blk_id}",
                "block_id": blk_id,
                "name": f"{blk_name} Rail {g_mode.replace('_', ' ').title()} ({target_rom:.0f}%)",
                "mode": g_mode,
                "start_sec": b_st,
                "end_sec": b_et,
                "target_pos_rom": float(target_rom),
                "target_pos": target_ticks,
                "speed": int(max(200, min(800, g_spd))),
                "drop_sec": drop_sec_val,
            })

        # 2. Track 6: Singing Jaw (S6)
        if blk_id in edited_moves_by_channel["s6_jaw"]:
            jaw_moves.append(dict(edited_moves_by_channel["s6_jaw"][blk_id]))
        else:
            blk_singer = blk["singer"] if "singer" in blk else 1
            blk_target_robot = str(blk["target_robot"]) if "target_robot" in blk else "rover"
            is_reachy_only_turn = (blk_target_robot == "reachy_mini") or (blk_singer == 2)
            jaw_mode = "singing" if (is_vocal and not is_reachy_only_turn) else "closed"
            jaw_moves.append({
                "id": f"jw_{blk_id}",
                "block_id": blk_id,
                "name": f"{blk_name} Jaw ({jaw_mode.title()})",
                "start_sec": b_st,
                "end_sec": b_et,
                "jaw_mode": jaw_mode,
                "singer": blk_singer,
                "target_robot": blk_target_robot,
                "max_open_rom": 45.0,
            })

        # 3. Track 4: Neck Pitch (S4)
        pitch_cfg = probs["neck_pitch_s4"]
        pitch_r = rng.random()
        has_held_note = any(
            float(h["start_sec"]) <= b_st < float(h["end_sec"])
            for h in held_notes
            if "start_sec" in h and "end_sec" in h
        )

        up_prob = float(pitch_cfg["up_probability"])
        down_prob = float(pitch_cfg["down_probability"])

        if has_held_note or pitch_r < up_prob:
            head_pitch_mode = "up"
            neck_pitch_rom = float(pitch_cfg["pitch_up_rom"])
        elif pitch_r < (up_prob + down_prob):
            head_pitch_mode = "down"
            neck_pitch_rom = float(pitch_cfg["pitch_down_rom"])
        else:
            head_pitch_mode = "level"
            neck_pitch_rom = float(pitch_cfg["pitch_level_rom"])

        # 4. Tracks 2-3: Spine Elevation Group (S2 Lift & S3 Elbow)
        bounce_cfg = probs["bounce_modifier"]
        base_bounce_int = float(bounce_cfg["default_intensity"])
        block_bounce_int = round(min(0.30, base_bounce_int * (2.0 if is_high_energy else 1.5)), 2)
        block_bounce_target = "body_bounce" if (is_high_energy and rng.random() < 0.70) else rng.choice(bounce_cfg["targets"])

        if blk_id in edited_moves_by_channel["spine_gaze"]:
            custom_spine = dict(edited_moves_by_channel["spine_gaze"][blk_id])
            spine_moves.append(custom_spine)
            if "end_pose" in custom_spine:
                prev_state["spine_pose"] = custom_spine["end_pose"]
            elif "pose_name" in custom_spine:
                prev_state["spine_pose"] = custom_spine["pose_name"]
        else:
            start_pose = prev_state["spine_pose"]
            is_climax_arch = (blk_id in climax_arch_block_ids)

            if is_opening_bar:
                spine_pattern = "hold_stand"
                mid_pose = "stand"
                end_pose = "stand"
                trans_sec = 0.5
            elif is_climax_arch:
                # Reserved peak climax moment: starts already in arch (from previous block's abrupt lead-in)
                # and uses the entire block duration to slowly return to stand.
                spine_pattern = "arch_return_stand"
                start_pose = "arch"
                mid_pose = "arch"
                end_pose = "stand"
                trans_sec = 0.2
            elif next_is_climax:
                # Lead-in block immediately preceding a climax arch: hold/return to stand, then
                # abruptly travel to arch at the very end of this block so the robot hits arch at the start of the climax block.
                spine_pattern = "lead_in_to_arch"
                mid_pose = "stand"
                end_pose = "arch"
                trans_sec = 0.35
            elif start_pose == "stand":
                available_poses = ["squat", "tiptoe"]  # arch is reserved exclusively for climax blocks
                spine_r = rng.random()
                hold_thresh = 0.0 if is_high_energy else 0.15
                dip_thresh = 0.55 if is_high_energy else 0.65
                if spine_r < hold_thresh:
                    spine_pattern = "hold_stand"
                    mid_pose = "stand"
                    end_pose = "stand"
                    trans_sec = 0.45
                elif spine_r < dip_thresh:
                    spine_pattern = "stand_dip_stand"
                    mid_pose = rng.choice(available_poses)
                    end_pose = "stand"
                    trans_sec = 0.35
                else:
                    spine_pattern = "stand_to_pose"
                    mid_pose = rng.choice(available_poses)
                    end_pose = mid_pose
                    trans_sec = 0.45
            else:
                spine_r = rng.random()
                if spine_r < 0.40:
                    spine_pattern = "return_stand_early"
                    mid_pose = "stand"
                    end_pose = "stand"
                    trans_sec = 0.35
                elif spine_r < 0.75:
                    spine_pattern = "return_stand_mid"
                    mid_pose = start_pose
                    end_pose = "stand"
                    trans_sec = 0.45
                else:
                    spine_pattern = "return_stand_late"
                    mid_pose = start_pose
                    end_pose = "stand"
                    trans_sec = 0.55

            if mid_pose == "arch":
                head_pitch_mode = "up"
                neck_pitch_rom = 50.0

            prev_state["spine_pose"] = end_pose
            if mid_pose == "arch":
                display_pose = "arch"
            elif spine_pattern == "lead_in_to_arch":
                display_pose = "stand"
            else:
                display_pose = end_pose

            spine_moves.append({
                "id": f"sp_{blk_id}",
                "block_id": blk_id,
                "name": f"{blk_name} Spine {spine_pattern.replace('_', ' ').title()}",
                "start_pose": start_pose,
                "mid_pose": mid_pose,
                "end_pose": end_pose,
                "pose_name": display_pose,
                "pattern": spine_pattern,
                "head_pitch": head_pitch_mode,
                "neck_pitch_rom": neck_pitch_rom,
                "start_beat": blk["start_beat"],
                "end_beat": blk["end_beat"],
                "duration_beats": blk["duration_beats"],
                "measure": blk["measure"],
                "start_sec": b_st,
                "end_sec": b_et,
                "transition_sec": trans_sec,
                "bounce_modifier": {
                    "enabled": True,
                    "intensity": block_bounce_int,
                    "target": block_bounce_target,
                },
            })

        # 5. Track 7: Pedestal Spinner (S7)
        if blk_id in edited_moves_by_channel["s7_pedestal"]:
            custom_s7 = dict(edited_moves_by_channel["s7_pedestal"][blk_id])
            s7_moves.append(custom_s7)
            prev_state["pedestal_rom"] = float(custom_s7["target_pos_rom"])
        else:
            ped_cfg = probs["pedestal_s7"]
            cur_p = prev_state["pedestal_rom"]
            vocal_shift_p = float(ped_cfg["vocal_start_shift_probability"])
            left_rom = 35.0 if is_scat_blk else float(ped_cfg["target_rom"]["shift_left"])
            right_rom = 65.0 if is_scat_blk else float(ped_cfg["target_rom"]["shift_right"])
            center_rom = float(ped_cfg["target_rom"]["center"])
            is_final_block = (blk_idx == len(timeline_blocks) - 1)

            sec_per_beat = (60.0 / bpm)
            p_trans_override = None

            if is_final_block and sec_type == "outro":
                # Smoothly return home on the final outro block
                p_mode = "return_center" if cur_p != center_rom else "center_hold"
                target_p_rom = center_rom
                trans_beats = float(ped_cfg["transition_beats"]["return_center"])
            elif interaction == "call_response" and not is_scat_blk:
                # 90-degree pedestal turn back and forth across center (+45.1° at 66.7% ROM <-> -45.1° at 33.3% ROM)
                if is_adlib:
                    target_p_rom = 33.3
                    p_mode = "shift_right"
                else:
                    target_p_rom = 66.7
                    p_mode = "shift_left"
                p_trans_override = min(0.35, max(0.18, b_dur * 0.45))
                trans_beats = round(p_trans_override / sec_per_beat, 2)
            elif interaction == "self_echo" and not is_scat_blk:
                p_mode = "hold"
                target_p_rom = cur_p
                trans_beats = float(ped_cfg["transition_beats"]["hold"])
            else:
                # Evaluate stage shifts across every phrase block, boosting on scat hooks, section changes, choruses, drops, and instrumental breaks
                shift_prob = vocal_shift_p
                if is_scat_blk or is_drop_hit or sec_changed:
                    shift_prob = min(0.92, max(0.85, vocal_shift_p * 1.5))
                elif not is_vocal:
                    # Instrumental break: work the stage actively instead of freezing at center
                    shift_prob = min(0.88, max(0.75, vocal_shift_p * 1.4))
                elif sec_type in ("chorus", "drop", "climax", "solo", "outro"):
                    shift_prob = min(0.85, max(0.75, vocal_shift_p * 1.3))

                if rng.random() < shift_prob:
                    if cur_p == center_rom:
                        target_p_rom = left_rom if rng.random() < 0.5 else right_rom
                        p_mode = "shift_left" if target_p_rom == left_rom else "shift_right"
                    elif cur_p < center_rom:
                        target_p_rom = right_rom if rng.random() < 0.78 else center_rom
                        p_mode = "shift_right" if target_p_rom == right_rom else "center"
                    else:
                        target_p_rom = left_rom if rng.random() < 0.78 else center_rom
                        p_mode = "shift_left" if target_p_rom == left_rom else "center"
                    trans_beats = float(ped_cfg["transition_beats"]["vocal_shift"])
                else:
                    p_mode = "hold"
                    target_p_rom = cur_p
                    trans_beats = float(ped_cfg["transition_beats"]["hold"])

            prev_state["pedestal_rom"] = target_p_rom
            p_trans = float(p_trans_override) if p_trans_override is not None else float(trans_beats * sec_per_beat)
            target_deg = round((float(target_p_rom) - 50.0) * 2.7, 1)

            s7_moves.append({
                "id": f"s7_{blk_id}",
                "block_id": blk_id,
                "name": f"{blk_name} Pedestal ({p_mode.replace('_', ' ').title()})",
                "mode": p_mode,
                "start_beat": blk["start_beat"],
                "end_beat": blk["end_beat"],
                "duration_beats": blk["duration_beats"],
                "measure": blk["measure"],
                "start_sec": b_st,
                "end_sec": b_et,
                "target_pos_rom": float(target_p_rom),
                "target_pct": float(target_p_rom),
                "target_deg": target_deg,
                "transition_sec": p_trans,
                "transition_beats": trans_beats,
            })

        # 6. Track 1: Hips / Torso Pan & Groove (S1)
        if blk_id in edited_moves_by_channel["s1_torso"]:
            s1_moves.append(dict(edited_moves_by_channel["s1_torso"][blk_id]))
        else:
            torso_cfg = probs["torso_s1"]
            counter_p = float(torso_cfg["audience_counter_probability"])
            if interaction == "call_response" and not is_scat_blk:
                facing_mode = "base_aligned"
            elif is_high_energy:
                facing_mode = "audience_counter"
            else:
                facing_mode = "audience_counter" if rng.random() < counter_p else "base_aligned"

            groove_prob = float(torso_cfg["groove_probability"]) if "groove_probability" in torso_cfg else 0.40
            hold_g = float(torso_cfg["hold_groove_intensity"]) if "hold_groove_intensity" in torso_cfg else 0.50
            glide_g = float(torso_cfg["glide_groove_intensity"]) if "glide_groove_intensity" in torso_cfg else 0.35
            s8_cur_mode = str(s8_moves[-1]["mode"]) if (s8_moves and "mode" in s8_moves[-1]) else "hold"
            if is_high_energy:
                groove_intensity = hold_g if s8_cur_mode == "hold" else glide_g
            elif rng.random() < max(0.75, groove_prob):
                groove_intensity = hold_g if s8_cur_mode == "hold" else glide_g
            else:
                groove_intensity = round(glide_g * 0.6, 2)

            s1_moves.append({
                "id": f"s1_{blk_id}",
                "block_id": blk_id,
                "name": f"{blk_name} Hips ({facing_mode.replace('_', ' ').title()})",
                "facing_mode": facing_mode,
                "groove_intensity": float(groove_intensity),
                "start_beat": blk["start_beat"],
                "end_beat": blk["end_beat"],
                "duration_beats": blk["duration_beats"],
                "measure": blk["measure"],
                "start_sec": b_st,
                "end_sec": b_et,
            })

        # 7. Track 5: Head Tilt & Wrist Roll (S5)
        if blk_id in edited_moves_by_channel["s5_head_tilt"]:
            s5_moves.append(dict(edited_moves_by_channel["s5_head_tilt"][blk_id]))
        else:
            tilt_cfg = probs["head_tilt_s5"]
            tilt_r = rng.random()
            c_prob = 0.18 if is_high_energy else min(0.35, float(tilt_cfg["center_probability"]))
            p_prob = 0.47 if is_high_energy else max(0.38, float(tilt_cfg["snap_pulse_probability"]))
            
            if tilt_r < c_prob:
                tilt_mode = "center"
                tilt_rom = float(tilt_cfg["center_rom"])
                pulse_dur = 0.0
                roll_amp = 0.0
                roll_freq = 0.0
            elif tilt_r < (c_prob + p_prob):
                tilt_dir = "left" if rng.random() < 0.5 else "right"
                tilt_mode = f"snap_pulse_{tilt_dir}"
                tilt_rom = float(tilt_cfg["snap_pulse_left_rom"] if tilt_dir == "left" else tilt_cfg["snap_pulse_right_rom"])
                pulse_dur = min(b_et - b_st, float(tilt_cfg["snap_pulse_duration_sec"]))
                roll_amp = 0.0
                roll_freq = 0.0
            else:
                tilt_mode = "continuous_roll"
                tilt_rom = float(tilt_cfg["center_rom"])
                pulse_dur = 0.0
                roll_amp = float(tilt_cfg["continuous_roll_amplitude_rom"])
                roll_freq = float(tilt_cfg["continuous_roll_freq_hz"])

            s5_moves.append({
                "id": f"s5_{blk_id}",
                "block_id": blk_id,
                "name": f"{blk_name} Tilt ({tilt_mode.replace('_', ' ').title()})",
                "tilt_mode": tilt_mode,
                "tilt_rom": float(tilt_rom),
                "tilt_deg": round((float(tilt_rom) - 50.0) * 0.5, 1),
                "pulse_duration_sec": float(pulse_dur),
                "roll_amplitude": float(roll_amp),
                "roll_freq_hz": float(roll_freq),
                "start_beat": blk["start_beat"],
                "end_beat": blk["end_beat"],
                "duration_beats": blk["duration_beats"],
                "measure": blk["measure"],
                "start_sec": b_st,
                "end_sec": b_et,
            })

        # 8. Master Block Bounce Modifier
        if blk_id in edited_master_by_id and "bounce_modifier" in edited_master_by_id[blk_id]:
            blk_with_accent = dict(edited_master_by_id[blk_id])
        else:
            blk_with_accent = dict(blk)
            blk_with_accent["bounce_modifier"] = {
                "enabled": True,
                "intensity": block_bounce_int,
                "target": block_bounce_target,
            }
        compiled_master_blocks.append(blk_with_accent)

    # STRICT FAIL-FAST: Single canonical key per parameter
    if "amplitude_envelope_50hz" not in analysis:
        raise KeyError("Fail-Fast Error: 'amplitude_envelope_50hz' missing in audio analysis")
    amp_env = analysis["amplitude_envelope_50hz"]

    if "mouth_envelope_50hz" not in analysis:
        raise KeyError("Fail-Fast Error: 'mouth_envelope_50hz' missing in audio analysis")
    mouth_env = analysis["mouth_envelope_50hz"]

    if "drops" not in analysis:
        raise KeyError("Fail-Fast Error: 'drops' missing in audio analysis")
    drops_list = analysis["drops"]

    if "downbeats" not in analysis:
        raise KeyError("Fail-Fast Error: 'downbeats' missing in audio analysis")
    downbeats_list = analysis["downbeats"]

    choreo_title = "Compiled Choreography"
    if "title" in analysis:
        choreo_title = str(analysis["title"])

    return {
        "version": CHOREO_SCHEMA_VERSION,
        "title": choreo_title,
        "duration": duration,
        "bpm": tempo,
        "settings": DEFAULT_CHOREO_SETTINGS,
        "poses": load_dance_presets(),
        "probabilities": probs,
        "sections": sec_blocks,
        "blocks": compiled_master_blocks,
        "beat_times": beat_times,
        "downbeats": downbeats_list,
        "drops": drops_list,
        "amplitude_envelope_50hz": amp_env,
        "mouth_envelope_50hz": mouth_env,
        "tracks": {
            "lyrics": [
                b for b in timeline_blocks
                if ("is_vocal" in b and b["is_vocal"]) or ("type" in b and b["type"] in ("scat", "breath"))
            ],
            "spine_gaze": spine_moves,
            "s8_gantry": s8_moves,
            "s7_pedestal": s7_moves,
            "s1_torso": s1_moves,
            "s5_head_tilt": s5_moves,
            "s6_jaw": jaw_moves,
        },
    }
