import os
import subprocess
import logging
import json

logger = logging.getLogger("audio_player")

def get_audio_file(event_name: str) -> str:
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    config_path = os.path.join(base_dir, "config", "audio_files.json")
    if not os.path.exists(config_path):
        config_path = os.path.join(os.path.dirname(base_dir), "config", "audio_files.json")
    if not os.path.exists(config_path):
        return ""
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            file_name = cfg["events"][event_name]["file"]
            if file_name:
                search_dirs = [
                    "/home/carson/so101/assets/sounds",
                    "/home/carson/touch_ui/assets/sounds",
                    "/home/carson/mario_sounds"
                ]
                for d in search_dirs:
                    cand = os.path.join(d, file_name)
                    if os.path.exists(cand):
                        return cand
                return f"/home/carson/touch_ui/assets/sounds/{file_name}"
    except Exception as e:
        logger.error("Failed to read audio config: %s", e)
    return ""

def get_configured_volume_pct() -> int:
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    config_path = os.path.join(base_dir, "config", "audio_files.json")
    if not os.path.exists(config_path):
        config_path = os.path.join(os.path.dirname(base_dir), "config", "audio_files.json")
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    return int(cfg["volume"]["volume_pct"])

def _pulse_env():
    env = dict(os.environ)
    env["XDG_RUNTIME_DIR"] = "/run/user/1000"
    env["PULSE_SERVER"] = "unix:/run/user/1000/pulse/native"
    return env


def prepare_audio_sink():
    """Stops any stale paplay process and applies configured PulseAudio volume upfront
    so subsequent play_audio_fast() calls launch with zero blocking subprocess overhead.
    """
    try:
        subprocess.run(
            ["killall", "paplay"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        vol_pct = get_configured_volume_pct()
        subprocess.run(
            ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{vol_pct}%"],
            env=_pulse_env(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception as e:
        logger.debug("prepare_audio_sink notice: %s", e)


def play_audio_fast(target_wav: str):
    """Launches paplay immediately with no blocking killall/pactl overhead."""
    try:
        subprocess.Popen(["paplay", "--latency-msec=20", target_wav], env=_pulse_env())
    except Exception as e:
        logger.debug("paplay fast launch failed: %s", e)


def play_audio(target_wav: str):
    try:
        vol_pct = get_configured_volume_pct()
        env = _pulse_env()
        subprocess.run(
            ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{vol_pct}%"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        subprocess.Popen(["paplay", "--latency-msec=20", target_wav], env=env)
    except Exception as e:
        logger.debug("aplay/paplay failed: %s", e)

def stop_audio():
    try:
        subprocess.run(["killall", "paplay"], check=False)
    except Exception as e:
        logger.debug("Failed to killall paplay: %s", e)
