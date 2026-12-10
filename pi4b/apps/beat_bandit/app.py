#!/usr/bin/env python3
"""Beat Bandit Application Coordinator for SO-101.
Strict Single Responsibility:
Coordinates application lifecycle, REST API commands, the audio transport client,
the studio manager, and the 50 Hz choreography player.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple

from pi4b.daemon.app_manager import BaseApp, AppMetadata
from pi4b.apps.beat_bandit.api_client import DaemonApiClient as RobotBackend, dispatch_audio_event
from pi4b.apps.beat_bandit.beat_bandit_audio import BeatBanditAudioClient, sanitize_title_and_artist
from pi4b.apps.beat_bandit.beat_studio import BeatStudioManager
try:
    from .motion.player import ChoreographyPlayer
    from .motion.compiler import load_dance_presets, load_choreography_probabilities, load_choreo_settings
except ImportError:
    from pi4b.apps.beat_bandit.motion.player import ChoreographyPlayer
    from pi4b.apps.beat_bandit.motion.compiler import load_dance_presets, load_choreography_probabilities, load_choreo_settings

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"

def load_beat_bandit_config() -> dict:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"Missing required BeatBandit config: {CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

_CONFIG = load_beat_bandit_config()

LIBRARY_SUBDIR = _CONFIG["library_subdir"]
LOCAL_LIBRARY_DIR = APP_DIR / LIBRARY_SUBDIR


def get_library_path() -> Path:
    if LOCAL_LIBRARY_DIR.exists():
        return LOCAL_LIBRARY_DIR
    legacy_dir = APP_DIR.parent.parent / "library" / "beat_bandit"
    if legacy_dir.exists():
        return legacy_dir
    LOCAL_LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    return LOCAL_LIBRARY_DIR


class BeatBanditApp(BaseApp):
    _config = load_beat_bandit_config()
    metadata = AppMetadata(
        name=_config["name"],
        title=_config["title"],
        description=_config["description"],
        version=_config["version"],
        icon=_config["icon"],
        tags=_config["tags"],
    )

    def __init__(self, running_on_pi: bool = True) -> None:
        super().__init__(running_on_pi=running_on_pi)
        self.logger = logging.getLogger("so101.app.beat_bandit")
        self.config = _CONFIG
        self.library_dir = get_library_path()
        self.manifest_file = self.library_dir / "manifest.json"
        self.audio_client = BeatBanditAudioClient(self.library_dir)
        self.studio_manager = BeatStudioManager(self.library_dir, self.manifest_file)
        self.manifest = self._load_manifest()

        self.player: Optional[ChoreographyPlayer] = None
        self.active_track: Optional[Dict[str, Any]] = None
        self.active_analysis: Optional[Dict[str, Any]] = None
        self.current_state: str = "IDLE"
        self.current_worker: Optional[threading.Thread] = None
        self.error: Optional[str] = None
        self.duet_active: bool = False
        self._reachy_host_override: Optional[str] = None
        self._reachy_port_override: Optional[int] = None
        self._resolved_reachy_base_url: Optional[str] = None
        self._rover_public_host: Optional[str] = None

    def _load_manifest(self) -> Dict[str, Any]:
        if self.manifest_file.exists():
            try:
                with open(self.manifest_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                self.logger.warning(f"Failed to load manifest: {e}")
        return {}

    def _save_manifest(self) -> None:
        try:
            with open(self.manifest_file, "w", encoding="utf-8") as f:
                json.dump(self.manifest, f, indent=2)
        except Exception as e:
            self.logger.error(f"Failed to save manifest: {e}")

    def list_tracks(self) -> List[Dict[str, Any]]:
        self.manifest = self._load_manifest()
        tracks = []
        for tid, meta in self.manifest.items():
            if "wav_path" not in meta:
                raise KeyError(f"Track '{tid}' missing required 'wav_path' in manifest.")
            wav_path = meta["wav_path"]
            if not os.path.exists(wav_path):
                local_wav = str(self.library_dir / f"{tid}.wav")
                if os.path.exists(local_wav):
                    wav_path = local_wav
                    meta["wav_path"] = local_wav
            if os.path.exists(wav_path):
                if "bpm" in meta and meta["bpm"] is not None:
                    bpm_val = float(meta["bpm"])
                elif "tempo" in meta and meta["tempo"] is not None:
                    bpm_val = float(meta["tempo"])
                else:
                    raise KeyError(f"Track '{tid}' missing required 'bpm' or 'tempo' in manifest.")

                if "title" not in meta:
                    raise KeyError(f"Track '{tid}' missing required 'title' in manifest.")
                if "artist" not in meta:
                    raise KeyError(f"Track '{tid}' missing required 'artist' in manifest.")
                if "duration" not in meta:
                    raise KeyError(f"Track '{tid}' missing required 'duration' in manifest.")

                tracks.append({
                    "track_id": tid,
                    "title": str(meta["title"]),
                    "artist": str(meta["artist"]),
                    "duration": float(meta["duration"]),
                    "bpm": bpm_val,
                    "is_ready": True
                })
        return tracks

    def setup(self, backend: RobotBackend) -> None:
        self.logger.info("Setting up Beat Bandit Character Kinematics Coordinator...")
        self.manifest = self._load_manifest()

    def run(self, backend: RobotBackend, stop_event: threading.Event) -> None:
        self.stop_event = stop_event

        if self.app_manager is None:
            raise AttributeError("BeatBanditApp requires authoritative app_manager injected by daemon host")
        if not hasattr(self.app_manager, "joycon_service") or self.app_manager.joycon_service is None:
            raise AttributeError("BeatBanditApp requires authoritative app_manager.joycon_service from daemon host")
        service = self.app_manager.joycon_service

        if not hasattr(service, "button_b_click_event") or service.button_b_click_event is None:
            raise AttributeError("JoyConService is missing required 'button_b_click_event' attribute")
        service.button_b_click_event.clear()

        if "double_click_window_sec" not in self.config:
            raise KeyError("Fail-Fast Error: Missing required 'double_click_window_sec' in config.json")
        double_click_window = float(self.config["double_click_window_sec"])

        self.logger.info("BeatBanditApp run loop active. Monitoring Joy-Con Button B double-clicks (window=%.2fs)...", double_click_window)

        last_b_click_time = 0.0

        while not stop_event.is_set():
            if service.button_b_click_event.is_set():
                service.button_b_click_event.clear()
                now = time.time()
                if (now - last_b_click_time) <= double_click_window:
                    self.logger.info("🛑 Double Button B click detected (interval=%.3fs). Triggering stop_and_center...", now - last_b_click_time)
                    last_b_click_time = 0.0
                    self.stop_and_center(backend)
                else:
                    self.logger.info("🔘 First Button B click detected. Waiting for second click within %.2fs...", double_click_window)
                    last_b_click_time = now

            time.sleep(0.03)

        self.stop_dance()


    def teardown(self, backend: RobotBackend) -> None:
        self.stop_dance(release_control=True)

    def get_status(self) -> Dict[str, Any]:
        if self.player and self.player.is_playing:
            p_stat = self.player.get_status()
            tempo_val = 0.0
            if self.active_track:
                if "bpm" in self.active_track and self.active_track["bpm"] is not None:
                    tempo_val = float(self.active_track["bpm"])
                elif "tempo" in self.active_track and self.active_track["tempo"] is not None:
                    tempo_val = float(self.active_track["tempo"])

            track_obj = None
            active_title = None
            active_artist = None
            if self.active_track:
                active_title = str(self.active_track["title"])
                active_artist = str(self.active_track["artist"])
                track_obj = {
                    "title": active_title,
                    "artist": active_artist
                }

            return {
                "app_name": "beat_bandit_app",
                "state": p_stat["state"],
                "is_dancing": True,
                "is_playing": True,
                "active_track": active_title,
                "artist": active_artist,
                "track": track_obj,
                "tempo": tempo_val,
                "progress": p_stat["progress_pct"],
                "progress_pct": p_stat["progress_pct"],
                "time_sec": p_stat["time_sec"],
                "current_beat": p_stat["current_beat"],
                "current_move": p_stat["current_move"],
                "energy_level": p_stat["energy_level"],
                "vocal_power": p_stat["vocal_power"],
                "pedestal_rom_pct": p_stat["pedestal_rom_pct"],
                "pedestal_angle_deg": p_stat["pedestal_angle_deg"],
                "s7_angle_deg": p_stat["pedestal_angle_deg"],
                "tracks_count": len(self.manifest),
                "error": p_stat["error"] or self.error,
            }

        tempo_val = 0.0
        if self.active_track:
            if "bpm" in self.active_track and self.active_track["bpm"] is not None:
                tempo_val = float(self.active_track["bpm"])
            elif "tempo" in self.active_track and self.active_track["tempo"] is not None:
                tempo_val = float(self.active_track["tempo"])

        track_obj = None
        active_title = None
        active_artist = None
        if self.active_track:
            active_title = str(self.active_track["title"])
            active_artist = str(self.active_track["artist"])
            track_obj = {
                "title": active_title,
                "artist": active_artist
            }

        return {
            "app_name": "beat_bandit_app",
            "state": self.current_state,
            "is_dancing": (self.current_state == "DANCING"),
            "is_playing": False,
            "active_track": active_title,
            "artist": active_artist,
            "track": track_obj,
            "tempo": tempo_val,
            "progress": 0.0,
            "progress_pct": 0.0,
            "time_sec": 0.0,
            "current_beat": 0,
            "current_move": "Rest Stance",
            "energy_level": "IDLE",
            "vocal_power": 0.0,
            "pedestal_rom_pct": 50.0,
            "pedestal_angle_deg": 0.0,
            "s7_angle_deg": 0.0,
            "tracks_count": len(self.manifest),
            "error": self.error,
        }

    def start_track_by_url_or_id(
        self,
        backend: RobotBackend,
        url_or_id: str,
        start_sec: float = 0.0,
        end_sec: Optional[float] = None,
        loop: bool = False,
        reachy_host: Optional[str] = None,
        reachy_port: Optional[int] = None,
        rover_host: Optional[str] = None,
        force_duet: bool = False,
    ) -> Dict[str, Any]:
        self.stop_dance()
        self._reachy_host_override = (reachy_host or "").strip() or None
        self._reachy_port_override = int(reachy_port) if reachy_port else None
        self._resolved_reachy_base_url = None
        self._rover_public_host = (rover_host or "").strip() or None
        clean_id = url_or_id.strip()
        if "youtu" in clean_id:
            m = re.search(r"(?:v=|\/|embed\/|shorts\/)([0-9A-Za-z_-]{11})", clean_id)
            track_id = m.group(1) if m else clean_id
        else:
            track_id = clean_id

        # 1. Reload manifest dynamically from disk to detect newly analyzed tracks
        self.manifest = self._load_manifest()

        # 2. Check local cache
        if track_id in self.manifest:
            track_meta = self.manifest[track_id]
            if "wav_path" not in track_meta:
                cand_path = str(self.library_dir / f"{track_id}.wav")
                if os.path.exists(cand_path):
                    track_meta["wav_path"] = cand_path
                else:
                    raise KeyError(f"Track '{track_id}' missing mandatory 'wav_path' in manifest")
            wav_path = track_meta["wav_path"]
            if not os.path.exists(wav_path):
                local_wav = str(self.library_dir / f"{track_id}.wav")
                if os.path.exists(local_wav):
                    wav_path = local_wav
                    track_meta["wav_path"] = local_wav
                else:
                    raise FileNotFoundError(f"WAV audio file for track '{track_id}' not found at: {wav_path}")

            if "title" not in track_meta:
                raise KeyError(f"Track '{track_id}' missing mandatory 'title' in manifest")
            if "analysis" not in track_meta:
                raise KeyError(f"Track '{track_id}' missing mandatory 'analysis' in manifest")

            self.logger.info(f"Loading cached track '{track_meta['title']}' ({track_id})...")
            self.active_track = track_meta
            self.active_analysis = track_meta["analysis"]
            self._start_player_session(
                backend,
                start_sec=start_sec,
                end_sec=end_sec,
                loop=loop,
                force_duet=force_duet,
            )
            return {
                "status": "ok",
                "mode": "cached_instant",
                "track": self.active_track,
                "start_sec": start_sec,
                "end_sec": end_sec,
                "loop": loop,
                "duet_active": self.duet_active,
            }

        # 2. Download and Analyze asynchronously
        self.current_state = "DOWNLOADING"
        self.current_worker = threading.Thread(
            target=self._download_and_dance_worker,
            args=(backend, clean_id, track_id, start_sec, end_sec, loop, force_duet),
            daemon=True
        )
        self.current_worker.start()
        return {
            "status": "ok",
            "mode": "downloading_and_analyzing",
            "target": clean_id,
            "start_sec": start_sec,
            "end_sec": end_sec,
            "loop": loop
        }

    def _download_and_dance_worker(
        self,
        backend: RobotBackend,
        url: str,
        track_id: str,
        start_sec: float = 0.0,
        end_sec: Optional[float] = None,
        loop: bool = False,
        force_duet: bool = False,
    ) -> None:
        try:
            self.logger.info(f"Initiating neural audio analysis pipeline for {url} ({track_id})...")
            self.current_state = "DOWNLOADING"

            # 1. Fetch analysis from Mac Mini
            analysis = self.audio_client.fetch_analysis(url, track_id)

            # 2. Download WAV and Duet Pi Mix stem from Mac Mini
            wav_path = self.audio_client.download_wav(track_id)
            for duet_stem in ("pi_mix", "reachy_stream", "reachy_vocals"):
                try:
                    self.audio_client.download_wav(track_id, stem=duet_stem)
                except Exception as stem_err:
                    self.logger.debug(f"Optional duet {duet_stem} download skipped: {stem_err}")

            if "title" not in analysis or not analysis["title"]:
                raise KeyError(f"Audio analysis for '{track_id}' missing required 'title' field.")
            raw_title = str(analysis["title"])
            song_title, artist = sanitize_title_and_artist(raw_title)

            if "duration" not in analysis or float(analysis["duration"]) <= 0.0:
                raise ValueError("Audio analysis is missing valid 'duration'.")
            if "bpm" not in analysis or float(analysis["bpm"]) <= 0.0:
                raise ValueError("Audio analysis is missing valid 'bpm'.")

            track_meta = {
                "track_id": track_id,
                "title": song_title,
                "artist": artist,
                "duration": float(analysis["duration"]),
                "bpm": float(analysis["bpm"]),
                "wav_path": wav_path,
                "analysis": analysis,
                "created_at": time.time(),
            }
            self.manifest[track_id] = track_meta
            self._save_manifest()

            self.active_track = track_meta
            self.active_analysis = analysis

            self.logger.info(f"Ready to perform '{song_title}'. Starting dance session...")
            self._start_player_session(
                backend,
                start_sec=start_sec,
                end_sec=end_sec,
                loop=loop,
                force_duet=force_duet,
            )

        except Exception as e:
            self.logger.error(f"Download/Analysis worker error: {e}", exc_info=True)
            self.current_state = "ERROR"
            self.error = str(e)
            dispatch_audio_event(kind="incorrect")

    def _get_local_wlan_ip(self) -> Optional[str]:
        try:
            from pi4b.daemon import network_resolver
            ip = network_resolver.get_interface_ip("wlan0")
            return str(ip).strip() if ip else None
        except Exception:
            return None

    @staticmethod
    def _same_slash24(ip_a: Optional[str], ip_b: Optional[str]) -> bool:
        if not ip_a or not ip_b:
            return False
        try:
            a = str(ipaddress.IPv4Address(ip_a))
            b = str(ipaddress.IPv4Address(ip_b))
            return a.rsplit(".", 1)[0] == b.rsplit(".", 1)[0]
        except ValueError:
            return False

    def _get_reachy_duet_port(self) -> int:
        if self._reachy_port_override:
            return int(self._reachy_port_override)
        return int(self.config["duet"]["reachy_port"])

    def _get_reachy_duet_base_url(self) -> str:
        if self._resolved_reachy_base_url:
            return self._resolved_reachy_base_url
        duet_cfg = self.config["duet"]
        host = self._reachy_host_override or str(duet_cfg["reachy_host"])
        port = self._get_reachy_duet_port()
        return f"http://{host}:{port}"

    def _probe_reachy_duet_armed(self, host: str, port: int, timeout_sec: float) -> Tuple[bool, str]:
        base_url = f"http://{host}:{port}"
        url = f"{base_url}/api/duet/status"
        try:
            with urllib.request.urlopen(url, timeout=timeout_sec) as resp:
                if resp.status != 200:
                    return False, base_url
                data = json.loads(resp.read().decode("utf-8"))
                return bool(data["duet"]["armed"]), base_url
        except Exception as e:
            self.logger.debug(f"Reachy Mini duet status check unreachable ({url}): {e}")
            return False, base_url

    def _check_reachy_duet_armed(self) -> bool:
        duet_cfg = self.config["duet"]
        port = self._get_reachy_duet_port()
        timeout_sec = min(float(duet_cfg["request_timeout_sec"]), 1.5)
        local_ip = self._get_local_wlan_ip()

        candidates: List[str] = []
        if self._reachy_host_override:
            candidates.append(self._reachy_host_override)
        if "reachy-mini.local" not in candidates:
            candidates.append("reachy-mini.local")
        cfg_host = str(duet_cfg["reachy_host"]).strip()
        if cfg_host and cfg_host not in candidates:
            try:
                ipaddress.IPv4Address(cfg_host)
                is_ip = True
            except ValueError:
                is_ip = False
            if not is_ip or not local_ip or self._same_slash24(cfg_host, local_ip):
                candidates.append(cfg_host)

        for host in candidates:
            armed, base_url = self._probe_reachy_duet_armed(host, port, timeout_sec)
            if armed:
                self._resolved_reachy_base_url = base_url
                return True

        # iPhone Personal Hotspot fallback scan (172.20.10.2 - 172.20.10.14)
        if local_ip and local_ip.startswith("172.20.10."):
            scan_hosts = [
                f"172.20.10.{octet}"
                for octet in range(2, 15)
                if f"172.20.10.{octet}" != local_ip and f"172.20.10.{octet}" not in candidates
            ]
            if scan_hosts:
                with ThreadPoolExecutor(max_workers=len(scan_hosts)) as pool:
                    futs = [
                        pool.submit(self._probe_reachy_duet_armed, h, port, 0.7)
                        for h in scan_hosts
                    ]
                    for fut in as_completed(futs):
                        armed, base_url = fut.result()
                        if armed:
                            self._resolved_reachy_base_url = base_url
                            return True

        return False

    def _get_duet_stem_url(self, track_id: str, stem: str) -> str:
        """Serves Reachy duet stems directly from Rover when cached locally (works offline on iPhone hotspot)."""
        local_stem = self.library_dir / f"{track_id}_{stem}.wav"
        if local_stem.exists() and local_stem.stat().st_size > 1000:
            rover_host = self._rover_public_host or self._get_local_wlan_ip() or "lastpi.local"
            return f"http://{rover_host}:8085/api/apps/beat_bandit/audio/{track_id}_{stem}"
        return self.audio_client.get_mac_audio_url(track_id, stem=stem)

    def _stage_reachy_duet_track(
        self,
        track_id: str,
        title: str,
        bpm: float,
        dance_only: bool = False,
    ) -> bool:
        """Sends Reachy Mini everything it needs to pre-plan its whole duet performance at load time:
        the speaker stream (or empty for dance-only solo tracks), the isolated vocal stem,
        the Essentia beat/downbeat grid, the full-mix 50Hz amplitude envelope, and its singing spans.
        """
        duet_cfg = self.config["duet"]
        timeout_sec = float(duet_cfg["request_timeout_sec"])
        analysis = self.active_analysis
        url = f"{self._get_reachy_duet_base_url()}/api/duet/load"
        if dance_only:
            audio_url = ""
            vocals_url = None
            vocal_spans: List[Any] = []
        else:
            audio_url = self._get_duet_stem_url(track_id, "reachy_stream")
            vocals_url = self._get_duet_stem_url(track_id, "reachy_vocals")
            vocal_spans = (analysis.get("duet_stems") or {}).get("reachy_spans_sec") or []
        payload = json.dumps({
            "track_id": track_id,
            "title": title,
            "audio_url": audio_url,
            "vocals_url": vocals_url,
            "bpm": float(bpm),
            "duration": float(analysis["duration"]),
            "beat_times": [float(t) for t in analysis["beat_times"]],
            "downbeats": [float(t) for t in analysis["downbeats"]],
            "sections": [
                {
                    "type": str(s["type"]),
                    "start_sec": float(s["start_sec"]),
                    "end_sec": float(s["end_sec"]),
                    "energy": float(s["energy"]),
                }
                for s in analysis["sections"]
            ],
            "amplitude_envelope_50hz": [float(v) for v in analysis["amplitude_envelope_50hz"]],
            "vocal_spans": vocal_spans,
        }).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=max(timeout_sec, 25.0)) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return bool(data["ok"]) and bool(data["armed"])
        except Exception as e:
            self.logger.warning(f"Reachy Mini duet load failed ({url}): {e}")
            return False

    def _trigger_reachy_duet_start(
        self,
        start_sec: float = 0.0,
        end_sec: Optional[float] = None,
        delay_sec: float = 0.0,
    ) -> Tuple[bool, float]:
        if not self.duet_active:
            return False, 0.0
        duet_cfg = self.config["duet"]
        timeout_sec = float(duet_cfg["request_timeout_sec"])
        url = f"{self._get_reachy_duet_base_url()}/api/duet/start"
        payload = json.dumps({
            "start_sec": float(start_sec),
            "end_sec": end_sec,
            "delay_sec": float(delay_sec),
        }).encode("utf-8")
        t0 = time.monotonic()
        try:
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                pass
            return True, time.monotonic() - t0
        except Exception as e:
            self.logger.warning(f"Reachy Mini duet start call failed ({url}): {e}")
            return False, 0.0

    def _trigger_reachy_duet_stop(self) -> None:
        if not self.duet_active:
            return
        self.duet_active = False
        duet_cfg = self.config["duet"]
        timeout_sec = float(duet_cfg["request_timeout_sec"])
        url = f"{self._get_reachy_duet_base_url()}/api/duet/stop"
        try:
            req = urllib.request.Request(url, data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                pass
        except Exception as e:
            self.logger.debug(f"Reachy Mini duet stop notice: {e}")

    def _start_synchronized_audio(self, start_sec: float, end_sec: Optional[float]) -> bool:
        if not self.duet_active:
            return self.audio_client.start_playback()
        # Both robots share a 0.30s countdown from the moment Reachy receives /api/duet/start.
        # Reachy pre-opens GStreamer during the countdown while Rover already ran pactl during prepare_track.
        sync_countdown_sec = 0.30
        latency_sec = float(self.config["duet"]["reachy_audio_latency_sec"])
        t_send = time.monotonic()
        ok, rtt = self._trigger_reachy_duet_start(
            start_sec=start_sec,
            end_sec=end_sec,
            delay_sec=sync_countdown_sec,
        )
        if ok:
            target_rover_mono = t_send + (0.5 * rtt) + sync_countdown_sec + latency_sec
            rem = target_rover_mono - time.monotonic()
            if rem > 0.002:
                time.sleep(rem)
            self.logger.info(
                "Duet sync launch: rtt=%.1fms countdown=%.0fms latency_adj=%.0fms",
                rtt * 1000.0,
                sync_countdown_sec * 1000.0,
                latency_sec * 1000.0,
            )
        return self.audio_client.start_playback()

    def _handle_player_loop(self, wav_path: str, st: float, et: Optional[float]) -> None:
        self.audio_client.prepare_track(wav_path, start_sec=st, end_sec=et)
        self._start_synchronized_audio(start_sec=st, end_sec=et)

    def _handle_player_finish(self) -> None:
        self._trigger_reachy_duet_stop()
        self.player = None
        self.current_state = "IDLE"
        self.audio_client.stop_playback()
        if hasattr(self, "app_manager") and self.app_manager:
            if self.app_manager.active_app == "scene_client_app":
                return
            if self.app_manager.active_app in ("beat_bandit", "beat_bandit_app"):
                self.app_manager.stop_active_app(send_sigint=True, move_to_transition=True)
                self.app_manager._play_chime("app_exit_idle")
            else:
                self.app_manager.release_control("beat_bandit_app")

    def _start_player_session(
        self,
        backend: RobotBackend,
        start_sec: float = 0.0,
        end_sec: Optional[float] = None,
        loop: bool = False,
        force_duet: bool = False,
    ) -> None:
        if not self.active_track or not self.active_analysis:
            return

        track_id = self.active_track["track_id"]
        choreo = self.studio_manager.get_track_choreography(track_id)
        self.active_track["choreography"] = choreo

        canonical_settings = load_choreo_settings()
        if "settings" not in choreo or not isinstance(choreo["settings"], dict):
            choreo["settings"] = dict(canonical_settings)
        else:
            for k, v in canonical_settings.items():
                if k not in choreo["settings"]:
                    choreo["settings"][k] = v

        if "probabilities" not in choreo or not isinstance(choreo["probabilities"], dict):
            choreo["probabilities"] = load_choreography_probabilities()

        wav_path = self.active_track["wav_path"]
        self.duet_active = False

        # If Reachy Mini is online and ARMED in WAITING FOR DUET state, stage Reachy vocal stem (or dance-only on force_duet)
        has_duet_singer = any(
            (b.get("singer") == 2 or b.get("target_robot") == "reachy_mini")
            for b in (self.active_analysis.get("lyrics") or [])
            if isinstance(b, dict)
        )
        if (has_duet_singer or force_duet) and self._check_reachy_duet_armed():
            try:
                bpm_val = float(self.active_track["bpm"]) if "bpm" in self.active_track else float(choreo["tempo"])
                if has_duet_singer:
                    pi_mix_path = self.audio_client.download_wav(track_id, stem="pi_mix")
                    staged = self._stage_reachy_duet_track(
                        track_id=track_id,
                        title=str(self.active_track["title"]),
                        bpm=bpm_val,
                        dance_only=False,
                    )
                    if staged and os.path.exists(pi_mix_path):
                        wav_path = pi_mix_path
                        self.duet_active = True
                        self.logger.info(
                            "🎤 Duet Mode ACTIVE with Reachy Mini for '%s' (%s): playing %s on Rover, female vocals on Reachy Mini.",
                            self.active_track["title"],
                            track_id,
                            wav_path,
                        )
                else:
                    staged = self._stage_reachy_duet_track(
                        track_id=track_id,
                        title=str(self.active_track["title"]),
                        bpm=bpm_val,
                        dance_only=True,
                    )
                    if staged:
                        self.duet_active = True
                        self.logger.info(
                            "🕺 Dance-Only Duet Mode ACTIVE with Reachy Mini for '%s' (%s): Rover plays full mix, Reachy dances on beat grid.",
                            self.active_track["title"],
                            track_id,
                        )
            except Exception as duet_err:
                self.logger.warning(f"Duet staging fallback to solo Rover playback: {duet_err}")
                self.duet_active = False

        # Validate canonical audio configuration keys per fail-fast schema rules
        audio_engine = self.config["audio_engine"]
        audio_driver = self.config["audio_driver"]
        sync_mode = self.config["sync_mode"]

        # Pre-load audio in memory before starting choreography loop (<1ms startup)
        self.audio_client.prepare_track(wav_path, start_sec=start_sec, end_sec=end_sec)

        # 1. Instantiate ChoreographyPlayer with master audio clock callback
        self.player = ChoreographyPlayer(
            backend=backend,
            choreography=choreo,
            analysis=self.active_analysis,
            start_sec=start_sec,
            end_sec=end_sec,
            loop=loop,
            on_start_audio_callback=lambda: self._start_synchronized_audio(start_sec=start_sec, end_sec=end_sec),
            on_loop_callback=lambda st, et: self._handle_player_loop(wav_path, st, et),
            on_finish_callback=self._handle_player_finish,
            get_audio_time_fn=self.audio_client.get_audio_playback_time,
        )

        self.current_state = "DANCING"
        self.player.start()

    def stop_dance(self, release_control: bool = False) -> None:
        self._trigger_reachy_duet_stop()
        if self.player:
            self.player.stop()
            self.player = None
        self.audio_client.stop_playback()
        self.current_state = "IDLE"
        if release_control and hasattr(self, "app_manager") and self.app_manager:
            self.app_manager.release_control("beat_bandit_app")

    def stop_and_center(self, backend: RobotBackend) -> None:
        """Stops active choreography, halts audio on Pi 4B, and returns Servos 1-8 to Beat Bandit startup pose."""
        pose_key = str(self.config["startup_pose"])
        self.logger.info("🛑 stop_and_center requested! Halting choreography and moving to '%s'...", pose_key)
        self.stop_dance(release_control=True)

        if hasattr(self, "app_manager") and self.app_manager is not None:
            self.app_manager.move_to_transition_pose(pose_key)
        elif hasattr(backend, "poses") and hasattr(backend, "set_multi_servo_targets"):
            target_pose = backend.poses[pose_key]
            backend.set_multi_servo_targets(target_pose, duration=float(backend.transition_duration_sec))
        elif hasattr(backend, "dispatch_dance_frame"):
            follower_file = Path(__file__).resolve().parent.parent.parent.parent / "config" / "follower.json"
            if not follower_file.exists():
                follower_file = Path(__file__).resolve().parent.parent.parent / "config" / "follower.json"
            if not follower_file.exists():
                raise FileNotFoundError(f"Fail-Fast Error: 'follower.json' not found at {follower_file}")
            with open(follower_file, "r", encoding="utf-8") as f:
                follower_cfg = json.load(f)
            target_pose = follower_cfg["poses"][pose_key]
            home_rom = {
                "1": float(target_pose["1"]),
                "2": float(target_pose["2"]),
                "3": float(target_pose["3"]),
                "4": float(target_pose["4"]),
                "5": float(target_pose["5"]),
                "6": float(target_pose["6"]),
            }
            s7_neutral_rom = float(target_pose["7"])
            s8_neutral_rom = float(target_pose["8"])
            homing_speed = int(self.config["homing_speed"])
            backend.dispatch_dance_frame(
                home_rom,
                s7_rom=s7_neutral_rom,
                s8_goal=s8_neutral_rom,
                s8_is_rom=True,
                s8_speed=homing_speed,
            )

        dispatch_audio_event(kind="app_exit_idle")
        self.current_state = "IDLE"


    def preview_isolated_block(
        self,
        backend: RobotBackend,
        track_id: str,
        channel: str,
        block: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Runs a 50 Hz dynamic preview session for a single block while isolating all other channels at neutral defaults."""
        self.stop_dance()
        if track_id not in self.manifest:
            raise KeyError(f"Fail-Fast Error: Track '{track_id}' not found in manifest")

        track_meta = self.manifest[track_id]
        if "analysis" not in track_meta:
            raise KeyError(f"Fail-Fast Error: 'analysis' missing for track '{track_id}'")
        analysis = track_meta["analysis"]
        if "wav_path" not in track_meta:
            raise KeyError(f"Fail-Fast Error: 'wav_path' missing in manifest for track '{track_id}'")
        wav_path = track_meta["wav_path"]
        if not os.path.exists(wav_path):
            local_wav = str(self.library_dir / f"{track_id}.wav")
            if os.path.exists(local_wav):
                wav_path = local_wav
                track_meta["wav_path"] = local_wav
            else:
                raise FileNotFoundError(f"Fail-Fast Error: WAV audio file not found at '{wav_path}' for track '{track_id}'")

        if "start_sec" not in block or "end_sec" not in block or "name" not in block:
            raise KeyError("Fail-Fast Error: 'name', 'start_sec', and 'end_sec' required in preview block payload")

        st = max(0.0, float(block["start_sec"]))
        et = float(block["end_sec"])
        if et <= st:
            et = st + 1.0

        poses = load_dance_presets()
        probs = load_choreography_probabilities()

        if "neck_pitch_s4" not in probs or "pitch_level_rom" not in probs["neck_pitch_s4"]:
            raise KeyError("Fail-Fast Error: 'neck_pitch_s4.pitch_level_rom' missing in choreography probabilities")
        neutral_neck_pitch = float(probs["neck_pitch_s4"]["pitch_level_rom"])

        if "pedestal_s7" not in probs or "target_rom" not in probs["pedestal_s7"] or "center" not in probs["pedestal_s7"]["target_rom"]:
            raise KeyError("Fail-Fast Error: 'pedestal_s7.target_rom.center' missing in choreography probabilities")
        neutral_s7_center = float(probs["pedestal_s7"]["target_rom"]["center"])

        if "head_tilt_s5" not in probs or "center_rom" not in probs["head_tilt_s5"]:
            raise KeyError("Fail-Fast Error: 'head_tilt_s5.center_rom' missing in choreography probabilities")
        neutral_s5_center = float(probs["head_tilt_s5"]["center_rom"])

        # Dynamically load Auxiliary Servo 8 Calibration from canonical follower.json
        follower_file = Path(__file__).resolve().parent.parent.parent.parent / "config" / "follower.json"
        if not follower_file.exists():
            follower_file = Path(__file__).resolve().parent.parent.parent / "config" / "follower.json"
        if not follower_file.exists():
            raise FileNotFoundError("Fail-Fast Error: 'follower.json' not found on system")
        with open(follower_file, "r", encoding="utf-8") as f:
            follower_cfg = json.load(f)
        if "gantry_8" not in follower_cfg or "range_min" not in follower_cfg["gantry_8"] or "range_max" not in follower_cfg["gantry_8"]:
            raise KeyError("Fail-Fast Error: Servo 8 calibration parameters missing in follower.json")
        min_8 = float(follower_cfg["gantry_8"]["range_min"])
        max_8 = float(follower_cfg["gantry_8"]["range_max"])
        center_8 = (min_8 + max_8) / 2.0
        neutral_s8_center = round(((center_8 - min_8) / (max_8 - min_8)) * 100.0, 2)

        isolated_tracks: Dict[str, List[Dict[str, Any]]] = {
            "lyrics": [],
            "spine_gaze": [],
            "s8_gantry": [],
            "s7_pedestal": [],
            "s1_torso": [],
            "s5_head_tilt": [],
            "s6_jaw": [],
        }

        # Normalize channel name aliases
        target_channel = channel
        if channel == "body_pose":
            target_channel = "spine_gaze"
        elif channel == "head_jaw":
            target_channel = "s6_jaw"

        if target_channel not in isolated_tracks:
            raise KeyError(f"Fail-Fast Error: Unsupported preview channel '{channel}'")

        # Copy block to target channel
        isolated_tracks[target_channel] = [dict(block)]

        # Fill default neutral blocks for other channels across [st, et]
        if target_channel != "spine_gaze":
            isolated_tracks["spine_gaze"] = [{
                "id": "neutral_spine",
                "name": "Neutral Hold",
                "start_sec": st,
                "end_sec": et,
                "pose_name": "stand",
                "pattern": "hold_stand",
                "transition_sec": 0.3,
                "neck_pitch_rom": neutral_neck_pitch,
                "bounce_modifier": {"enabled": False, "intensity": 0.0, "target": "body_bounce"}
            }]

        if target_channel != "s7_pedestal":
            isolated_tracks["s7_pedestal"] = [{
                "id": "neutral_s7",
                "name": "Center Hold",
                "start_sec": st,
                "end_sec": et,
                "mode": "center_hold",
                "target_pos_rom": neutral_s7_center,
                "transition_sec": 0.3
            }]

        if target_channel != "s8_gantry":
            isolated_tracks["s8_gantry"] = [{
                "id": "neutral_s8",
                "name": "Center Hold",
                "start_sec": st,
                "end_sec": et,
                "mode": "hold",
                "target_pos_rom": neutral_s8_center,
                "speed": 500
            }]

        if target_channel != "s1_torso":
            isolated_tracks["s1_torso"] = [{
                "id": "neutral_s1",
                "name": "Base Aligned",
                "start_sec": st,
                "end_sec": et,
                "facing_mode": "base_aligned"
            }]

        if target_channel != "s5_head_tilt":
            isolated_tracks["s5_head_tilt"] = [{
                "id": "neutral_s5",
                "name": "Level Center",
                "start_sec": st,
                "end_sec": et,
                "tilt_mode": "center",
                "tilt_rom": neutral_s5_center
            }]

        if target_channel != "s6_jaw":
            isolated_tracks["s6_jaw"] = [{
                "id": "neutral_s6",
                "name": "Closed",
                "start_sec": st,
                "end_sec": et,
                "jaw_mode": "closed"
            }]

        isolated_choreo = {
            "version": "3.3.0",
            "title": f"Preview: {block['name']}",
            "duration": et,
            "poses": poses,
            "probabilities": probs,
            "blocks": [dict(block)],
            "tracks": isolated_tracks,
        }

        self.active_track = track_meta
        self.active_analysis = analysis

        # 1. Instantiate and strictly validate 50 Hz Player for exact block duration [st, et]
        self.player = ChoreographyPlayer(
            backend=backend,
            choreography=isolated_choreo,
            analysis=analysis,
            start_sec=st,
            end_sec=et,
            loop=False,
            on_finish_callback=self._handle_player_finish,
        )

        # 2. Dispatch Audio Slice to Pi 4B only after player initialization succeeds
        if wav_path and os.path.exists(wav_path):
            self.audio_client.dispatch_playback(wav_path, start_sec=st, end_sec=et)

        self.current_state = "PREVIEWING"
        self.player.start()

        return {
            "status": "ok",
            "mode": "block_preview",
            "channel": target_channel,
            "start_sec": st,
            "end_sec": et,
            "duration": et - st,
        }


if __name__ == "__main__":
    import signal
    import urllib.request
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s [%(name)s]: %(message)s")

    autoplay_track = os.environ["AUTOPLAY_TRACK_ID"] if "AUTOPLAY_TRACK_ID" in os.environ else None
    if autoplay_track:
        logging.info(f"Triggering auto-play for track '{autoplay_track}' via daemon API...")
        try:
            req = urllib.request.Request(
                "http://127.0.0.1:8085/api/apps/beat_bandit/start",
                data=json.dumps({"track_id": autoplay_track}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                logging.info(f"Auto-play started successfully: {resp.status}")
        except Exception as e:
            logging.error(f"Failed to trigger auto-play via daemon API: {e}")

    stop_evt = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop_evt.set())
    signal.signal(signal.SIGTERM, lambda *_: stop_evt.set())
    while not stop_evt.is_set():
        time.sleep(0.5)

    logging.info("Beat Bandit subprocess exiting cleanly on signal.")


