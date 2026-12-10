#!/usr/bin/env python3
"""Deep Audio Analysis Engine for Beat Bandit (Mac Mini).
Strict Single Responsibility Principle (SRP):
  1. YouTube audio download (yt-dlp) & candidate search.
  2. MMDenseLSTM Apple Silicon vocal isolation & 50Hz mouth/amplitude envelopes.
  3. Librosa beat tracking, MFCC/Chroma structural clustering, and sub-bass drop detection.
  4. Lyrics extraction (delegating ground-truth Genius/LRCLIB alignment to lyrics_service.py,
     with Whisper + MMS_FA fallback).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

import numpy as np
import soundfile as sf
import librosa
import torch
import torchaudio

try:
    import essentia.standard as es
except ImportError:
    es = None

try:
    from sklearn.cluster import AgglomerativeClustering
    from sklearn.neighbors import kneighbors_graph
    from sklearn.preprocessing import StandardScaler
    from scipy.ndimage import uniform_filter1d
except ImportError:
    AgglomerativeClustering = None
    kneighbors_graph = None
    StandardScaler = None
    uniform_filter1d = None

BASE_DIR = Path("/Users/twinpeakstownie/reachy_mini")
REACHY_MIX_DIR = BASE_DIR / "reachy_ultradancemix_9000"
if REACHY_MIX_DIR.exists():
    sys.path.insert(0, str(REACHY_MIX_DIR))

from reachy_ultradancemix_9000.vendor.audyn.models.mm_dense_lstm import MMDenseLSTM

try:
    from mac_mini.lyrics_service import (
        resolve_track_metadata,
        fetch_hybrid_lyrics,
        align_ground_truth_lyrics,
        build_sections_from_genius_lyrics,
    )
except ImportError:
    from lyrics_service import (
        resolve_track_metadata,
        fetch_hybrid_lyrics,
        align_ground_truth_lyrics,
        build_sections_from_genius_lyrics,
    )

CACHE_DIR = BASE_DIR / "audio_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
_MAC_DUET_CONFIG_PATH = BASE_DIR / "config" / "duet_config.json"
_REPO_DUET_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "duet_config.json"


def load_duet_config() -> Dict[str, Any]:
    """Loads duet span-refinement and Reachy stream mix settings (config/duet_config.json)."""
    cfg_path = _MAC_DUET_CONFIG_PATH if _MAC_DUET_CONFIG_PATH.exists() else _REPO_DUET_CONFIG_PATH
    with open(cfg_path, "r", encoding="utf-8") as f:
        return json.load(f)
_CACHED_WHISPER_MODEL = None

logger = logging.getLogger("so101.audio_analyzer")

MODEL_CACHE: Dict[str, Any] = {
    "mmdense": None,
    "device": "cpu",
}


def get_mmdense_model():
    if MODEL_CACHE["mmdense"] is not None:
        return MODEL_CACHE["mmdense"], MODEL_CACHE["device"]

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    logger.info(f"Loading MMDenseLSTM model on device: {device}...")

    pretrained_root = REACHY_MIX_DIR / "pretrained"
    base_model = MMDenseLSTM.build_from_pretrained(
        root=str(pretrained_root),
        task="musdb18",
        sample_rate=44100,
        target="vocals",
        quiet=True,
    )
    base_model.eval()

    wrapper = MMDenseLSTM.TimeDomainWrapper(
        base_model,
        n_fft=base_model.n_fft,
        hop_length=base_model.hop_length,
        window_fn=base_model.window_fn,
    )
    wrapper.eval()
    if device == "mps":
        wrapper = wrapper.to("mps")

    MODEL_CACHE["mmdense"] = wrapper
    MODEL_CACHE["device"] = device
    logger.info("MMDenseLSTM model initialized and cached.")
    return wrapper, device


def download_audio_from_youtube(url: str, track_id: str) -> Path:
    target_wav = CACHE_DIR / f"{track_id}.wav"
    if target_wav.exists() and target_wav.stat().st_size > 10000:
        logger.info(f"Using existing cached audio: {target_wav}")
        return target_wav

    logger.info(f"Downloading audio from {url} via yt_dlp Python module...")
    import yt_dlp

    temp_prefix = str(CACHE_DIR / f"temp_{track_id}")
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": f"{temp_prefix}.%(ext)s",
        "extractor_args": {"youtube": {"player_client": ["android", "ios", "web"]}},
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if isinstance(info, dict):
            yt_track = info.get("track") or info.get("title") or ""
            yt_artist = (
                info.get("artist")
                or info.get("creator")
                or info.get("uploader")
                or info.get("channel")
                or ""
            )
            if yt_track:
                resolve_track_metadata(
                    track_id,
                    url=url,
                    title=str(yt_track),
                    artist=str(yt_artist),
                    cache_dir=CACHE_DIR,
                )

    downloaded = list(CACHE_DIR.glob(f"temp_{track_id}.*"))
    if not downloaded:
        raise RuntimeError("yt-dlp failed to download audio file")

    raw_path = downloaded[0]
    y, sr = librosa.load(str(raw_path), sr=44100, mono=False)
    if y.ndim == 1:
        y = np.stack([y, y], axis=0)
    elif y.shape[0] > 2:
        y = y[:2, :]

    sf.write(str(target_wav), y.T, 44100, subtype="PCM_16")
    try:
        raw_path.unlink()
    except Exception as e:
        logger.debug("Failed unlinking raw audio file %s: %s", raw_path, e)

    logger.info(f"Standardized audio to 44.1kHz stereo: {target_wav}")
    return target_wav


def search_youtube_candidates(query: str, limit: int = 4) -> list:
    """Queries YouTube search results via yt-dlp without downloading audio."""
    import yt_dlp

    logger.info(f"Searching YouTube candidates for '{query}' (limit={limit})...")
    ydl_opts = {
        "extract_flat": True,
        "quiet": True,
        "no_warnings": True,
        "extractor_args": {"youtube": {"player_client": ["android", "ios", "web"]}},
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        res = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)

    if "entries" not in res or not isinstance(res["entries"], list):
        raise KeyError("Missing or invalid required key 'entries' in yt-dlp search payload")

    entries = res["entries"]
    candidates = []
    for item in entries:
        if not item:
            continue
        if "id" not in item:
            raise KeyError("Missing required key 'id' in yt-dlp search entry")
        if "title" not in item:
            raise KeyError("Missing required key 'title' in yt-dlp search entry")
        if "channel" in item and item["channel"]:
            channel = str(item["channel"])
        elif "uploader" in item and item["uploader"]:
            channel = str(item["uploader"])
        else:
            raise KeyError("Missing required key 'channel' or 'uploader' in yt-dlp search entry")
        if "duration" not in item or item["duration"] is None:
            raise KeyError("Missing required key 'duration' in yt-dlp search entry")

        video_id = str(item["id"])
        title = str(item["title"])
        duration = float(item["duration"])
        candidates.append({
            "video_id": video_id,
            "title": title,
            "channel": channel,
            "duration": duration,
        })
        if len(candidates) >= limit:
            break
    logger.info(f"Found {len(candidates)} candidates for query '{query}'")
    return candidates


def infer_section_labels(
    segments: list[dict],
    total_duration: float,
    first_vocal_sec: Optional[float] = None,
) -> list[dict]:
    """Infers structural labels (intro, verse, chorus, bridge, outro) from segment energy z-scores,
    timeline position, and empirical vocal onset timestamp.
    """
    if not segments:
        raise ValueError("Cannot infer section labels on empty segment list.")

    energies = np.array([float(s["energy"]) for s in segments])
    mean_e = float(np.mean(energies))
    std_e = float(np.std(energies))
    if std_e < 1e-6:
        std_e = 1.0

    for i, seg in enumerate(segments):
        pos = float(seg["start_sec"]) / max(1.0, total_duration)
        dur = float(seg["duration"])
        e = float(seg["energy"])
        z = (e - mean_e) / std_e

        if i == 0:
            if first_vocal_sec is not None and first_vocal_sec < min(3.5, float(seg["end_sec"])):
                label = "verse"
            elif dur < 6.0 and (
                z < -0.2 or (first_vocal_sec is not None and first_vocal_sec >= float(seg["end_sec"]))
            ):
                label = "intro"
            else:
                label = "verse"
        elif i == len(segments) - 1:
            label = "outro" if (dur < 20.0 and z < 0.1) else "chorus"
        else:
            if z > 0.4:
                label = "chorus"
            elif dur < 8.0:
                label = "bridge"
            elif pos < 0.65:
                label = "verse"
            else:
                label = "chorus" if z > 0.0 else "bridge"

        seg["type"] = label
        seg["energy_score"] = round(float(z), 3)

    return segments


def extract_lyrics_and_breath(
    vocals_wav_path: Path,
    mouth_envelope: list,
    fps: int = 50,
    chapter_boundaries: Optional[list] = None,
    ground_truth_lyrics: Optional[Dict[str, Any]] = None,
) -> list:
    """Extracts spoken lyrics using Hybrid LRCLIB/Genius ground-truth forced alignment when available,
    falling back to Whisper + MMS_FA with phrase-level coalescing when ground-truth lyrics are unavailable.
    """
    if ground_truth_lyrics and ground_truth_lyrics.get("structured_lines"):
        try:
            gt_blocks = align_ground_truth_lyrics(
                vocals_wav_path=vocals_wav_path,
                mouth_envelope=mouth_envelope,
                structured_lines=ground_truth_lyrics["structured_lines"],
                fps=fps,
            )
            if gt_blocks:
                logger.info(f"Ground-truth alignment succeeded with {len(gt_blocks)} musical lyric blocks.")
                return gt_blocks
        except Exception as e:
            logger.warning(f"Ground-truth MMS_FA alignment failed, falling back to Whisper: {e}")

    logger.info(f"Extracting lyrics from {vocals_wav_path} via fallback Whisper + MMS_FA...")

    y_16k, sr_16k = librosa.load(str(vocals_wav_path), sr=16000, mono=True)
    if len(y_16k) == 0:
        logger.warning(f"Vocals file {vocals_wav_path} is empty.")
        return []
    y_16k = np.ascontiguousarray(y_16k, dtype=np.float32)
    max_abs = np.max(np.abs(y_16k))
    if max_abs > 1e-4:
        y_16k = y_16k / max_abs

    raw_text = ""
    segments = []
    try:
        try:
            from faster_whisper import WhisperModel

            whisper_model = WhisperModel("base.en", device="cpu", compute_type="int8")
            segments_gen, _ = whisper_model.transcribe(y_16k, beam_size=1, condition_on_previous_text=False)
            for s in segments_gen:
                t = s.text.strip()
                if t:
                    segments.append({"start": float(s.start), "end": float(s.end), "text": t})
            raw_text = " ".join(s["text"] for s in segments).strip()
        except ImportError:
            import whisper

            global _CACHED_WHISPER_MODEL
            if _CACHED_WHISPER_MODEL is None:
                _CACHED_WHISPER_MODEL = whisper.load_model("base.en")
            result = _CACHED_WHISPER_MODEL.transcribe(y_16k, fp16=False)
            if "segments" not in result:
                raise KeyError("Missing required key 'segments' in whisper transcription result")
            for s in result["segments"]:
                if "text" not in s:
                    raise KeyError("Missing required key 'text' in whisper segment")
                t = s["text"].strip()
                if t:
                    segments.append({"start": float(s["start"]), "end": float(s["end"]), "text": t})
            if "text" not in result:
                raise KeyError("Missing required key 'text' in whisper transcription result")
            raw_text = result["text"].strip()
    except Exception as e:
        logger.error(f"Whisper transcription failed on {vocals_wav_path}: {e}")
        return []

    if not raw_text or not segments:
        logger.warning(f"No spoken words transcribed in {vocals_wav_path}")
        return []

    all_words = []
    try:
        bundle = torchaudio.pipelines.MMS_FA
        fa_model = bundle.get_model().to("cpu")
        tokenizer = bundle.get_tokenizer()
        aligner = bundle.get_aligner()

        total_duration = len(y_16k) / 16000.0

        batches = []
        current_batch = []
        for s in segments:
            current_batch.append(s)
            batch_span = current_batch[-1]["end"] - current_batch[0]["start"]
            if batch_span >= 25.0:
                batches.append(current_batch)
                current_batch = []
        if current_batch:
            batches.append(current_batch)

        for b_idx, batch_segs in enumerate(batches):
            batch_text = " ".join(s["text"] for s in batch_segs).strip()
            raw_words = [w.strip() for w in batch_text.split() if w.strip()]
            cleaned_words = []
            valid_indices = []
            for idx, w in enumerate(raw_words):
                cw = re.sub(r"[^a-zA-Z']", "", w).lower()
                if cw:
                    cleaned_words.append(cw)
                    valid_indices.append(idx)

            if not cleaned_words:
                continue

            pad_st = max(0.0, batch_segs[0]["start"] - 3.0) if b_idx == 0 else batch_segs[0]["start"]
            pad_en = (
                min(total_duration, batch_segs[-1]["end"] + 3.0)
                if b_idx == len(batches) - 1
                else batch_segs[-1]["end"]
            )

            chunk_st_sample = int(pad_st * 16000)
            chunk_en_sample = int(pad_en * 16000)
            chunk_y = y_16k[chunk_st_sample:chunk_en_sample]

            if len(chunk_y) < 1600:
                continue

            chunk_waveform = torch.from_numpy(chunk_y).unsqueeze(0).float()
            with torch.inference_mode():
                emissions, _ = fa_model(chunk_waveform)
                emissions = torch.log_softmax(emissions, dim=-1)

            emission = emissions[0].cpu().detach()
            tokens = tokenizer(cleaned_words)
            aligned_tokens_list = aligner(emission, tokens)
            ratio = len(chunk_y) / emission.shape[0] / 16000.0

            for word_spans, orig_idx in zip(aligned_tokens_list, valid_indices):
                if not word_spans:
                    continue
                w_start = round(pad_st + float(word_spans[0].start * ratio), 2)
                w_end = round(pad_st + float(word_spans[-1].end * ratio), 2)
                all_words.append({
                    "word": raw_words[orig_idx],
                    "start": w_start,
                    "end": max(round(w_start + 0.04, 2), w_end),
                })
    except Exception as e:
        logger.error(f"MMS_FA forced alignment failed on {vocals_wav_path}: {e}")
        return []

    if not all_words:
        logger.warning(f"No words aligned in {vocals_wav_path}")
        return []

    chapter_bounds = sorted(chapter_boundaries or [])
    lines = []
    current_words = []

    for w in all_words:
        if not current_words:
            current_words.append(w)
            continue

        prev_w = current_words[-1]
        gap = w["start"] - prev_w["end"]
        cur_span = w["end"] - current_words[0]["start"]

        crossed_chapter = any(
            prev_w["end"] <= cb <= w["start"] or (prev_w["start"] < cb <= w["start"])
            for cb in chapter_bounds
        )
        is_acoustic_pause = (gap >= 0.85) or (cur_span >= 4.5 and gap >= 0.35)

        if crossed_chapter or is_acoustic_pause:
            lines.append(current_words)
            current_words = [w]
        else:
            current_words.append(w)

    if current_words:
        lines.append(current_words)

    blocks = []
    lyric_idx = 1
    n_lines = len(lines)

    for line_idx, line_words in enumerate(lines):
        line_text = " ".join(w["word"] for w in line_words)
        raw_st = float(line_words[0]["start"])
        raw_en = float(line_words[-1]["end"])
        prev_block_end = blocks[-1]["end_sec"] if blocks else 0.0

        if line_idx + 1 < n_lines:
            next_line_st = float(lines[line_idx + 1][0]["start"])
        else:
            next_line_st = len(mouth_envelope) / fps

        st_sec = raw_st
        search_start = max(int(prev_block_end * fps), int((raw_st - 0.3) * fps))
        search_end = min(len(mouth_envelope), int((raw_st + 0.3) * fps))
        if search_end > search_start:
            for f_idx in range(search_start, search_end):
                if mouth_envelope[f_idx] >= 5.0:
                    st_sec = round(f_idx / fps, 2)
                    break
        st_sec = max(prev_block_end, st_sec)
        line_words[0]["start"] = st_sec

        en_frame = int(raw_en * fps)
        max_frame = int(next_line_st * fps)
        last_active = max(int(st_sec * fps), en_frame)

        if en_frame < len(mouth_envelope):
            for f_idx in range(en_frame, min(len(mouth_envelope), max_frame)):
                if mouth_envelope[f_idx] >= 5.0:
                    last_active = f_idx
                elif f_idx - last_active > int(0.20 * fps):
                    break

        snapped_en = round((last_active + 1) / fps, 2)
        en_sec = max(round(st_sec + 0.1, 2), min(snapped_en, next_line_st))
        line_words[-1]["end"] = en_sec
        dur = round(en_sec - st_sec, 2)

        blocks.append({
            "id": f"ly_{lyric_idx:03d}",
            "name": f"Line {lyric_idx}",
            "text": line_text,
            "original_asr_text": line_text,
            "type": "lyric",
            "is_user_edited": False,
            "start_sec": st_sec,
            "end_sec": en_sec,
            "duration": dur,
            "words": line_words,
        })
        lyric_idx += 1

    return blocks


def estimate_block_pitch_f0(
    y_16k: np.ndarray,
    start_sec: float,
    end_sec: float,
    sr: int = 16000,
) -> float:
    """Computes the median fundamental frequency (F0 in Hz) of voiced frames in a vocal block
    using YIN pitch estimation (75 Hz - 500 Hz).
    """
    st_idx = max(0, int(start_sec * sr))
    en_idx = min(len(y_16k), int(end_sec * sr))
    seg = y_16k[st_idx:en_idx]
    if len(seg) < 1024:
        return 0.0
    f0 = librosa.yin(seg, fmin=75, fmax=500, sr=sr, frame_length=1024, hop_length=256)
    rms = librosa.feature.rms(y=seg, frame_length=1024, hop_length=256)[0]
    rms_thresh = float(np.percentile(rms, 35)) if len(rms) > 2 else 0.0
    valid = (rms >= rms_thresh) & (f0 > 80.0) & (f0 < 480.0)
    if not np.any(valid):
        return 0.0
    return round(float(np.median(f0[valid])), 1)


def diarize_male_female_singers(
    blocks: List[Dict[str, Any]],
    vocals_wav_path: Path,
    female_f0_threshold_hz: float = 245.0,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Diarizes vocal blocks into Male (Singer 1 -> Rover) and Female (Singer 2 -> Reachy Mini)
    using YIN F0 pitch estimation aggregated per named Genius vocalist (with per-block F0 fallback).
    """
    if not blocks or not vocals_wav_path.exists():
        return blocks, {
            "mode": "male_female_f0",
            "female_f0_threshold_hz": female_f0_threshold_hz,
            "vocalist_median_f0_hz": {},
            "singer_1": {"role": "male", "target": "rover", "vocalists": [], "block_count": 0},
            "singer_2": {"role": "female", "target": "reachy_mini", "vocalists": [], "block_count": 0},
            "reachy_singer": 2,
        }

    def _is_multi_vocalist(name: str) -> bool:
        low = name.strip().lower()
        if not low:
            return False
        if "&" in low or "," in low:
            return True
        return bool(re.search(r"\b(?:and|all|both)\b", low))

    y_16k, sr_16k = librosa.load(str(vocals_wav_path), sr=16000, mono=True)
    vocalist_f0_samples: Dict[str, List[float]] = {}
    for b in blocks:
        f0_hz = estimate_block_pitch_f0(y_16k, float(b["start_sec"]), float(b["end_sec"]), sr=sr_16k)
        b["pitch_f0_hz"] = f0_hz
        voc = str(b.get("vocalist") or "").strip()
        is_multi = _is_multi_vocalist(voc)
        if voc and not is_multi and f0_hz > 0.0 and not b.get("is_adlib", False):
            vocalist_f0_samples.setdefault(voc, []).append(f0_hz)

    for b in blocks:
        voc = str(b.get("vocalist") or "").strip()
        is_multi = _is_multi_vocalist(voc)
        f0_hz = float(b.get("pitch_f0_hz", 0.0))
        if voc and not is_multi and voc not in vocalist_f0_samples and f0_hz > 0.0:
            vocalist_f0_samples.setdefault(voc, []).append(f0_hz)

    vocalist_median_f0: Dict[str, float] = {
        voc: round(float(np.median(vals)), 1)
        for voc, vals in vocalist_f0_samples.items()
        if vals
    }

    male_vocalists: List[str] = []
    female_vocalists: List[str] = []
    s1_count = 0
    s2_count = 0

    for b in blocks:
        voc = str(b.get("vocalist") or "").strip()
        f0_hz = float(b.get("pitch_f0_hz", 0.0))
        is_multi = _is_multi_vocalist(voc)

        if is_multi:
            b["vocal_gender"] = "both"
            b["singer"] = "both"
            b["target_robot"] = "both"
            continue

        ref_f0 = vocalist_median_f0.get(voc, f0_hz)
        block_dur = max(0.0, float(b["end_sec"]) - float(b["start_sec"]))
        is_adlib = bool(b.get("is_adlib", False))
        override_margin = float(load_duet_config()["uncredited_female_override_margin_hz"])
        is_female = ref_f0 >= female_f0_threshold_hz or (
            not is_adlib
            and block_dur >= 2.0
            and f0_hz >= (female_f0_threshold_hz + override_margin)
        )

        if is_female:
            b["vocal_gender"] = "female"
            b["singer"] = 2
            b["target_robot"] = "reachy_mini"
            s2_count += 1
            if voc and voc not in female_vocalists:
                female_vocalists.append(voc)
        else:
            b["vocal_gender"] = "male"
            b["singer"] = 1
            b["target_robot"] = "rover"
            s1_count += 1
            if voc and voc not in male_vocalists:
                male_vocalists.append(voc)

    singers_meta = {
        "mode": "male_female_f0",
        "female_f0_threshold_hz": female_f0_threshold_hz,
        "vocalist_median_f0_hz": vocalist_median_f0,
        "singer_1": {
            "role": "male",
            "target": "rover",
            "vocalists": male_vocalists,
            "block_count": s1_count,
        },
        "singer_2": {
            "role": "female",
            "target": "reachy_mini",
            "vocalists": female_vocalists,
            "block_count": s2_count,
        },
        "reachy_singer": 2,
    }
    return blocks, singers_meta


def refine_reachy_spans_with_frame_f0(
    raw_spans: List[List[float]],
    lyrics_blocks: List[Dict[str, Any]],
    reachy_singer: int,
    vocals_mono_16k: np.ndarray,
    female_f0_threshold_hz: float,
    frame_cfg: Dict[str, Any],
) -> Tuple[List[List[float]], Dict[str, Any]]:
    """Extends Reachy singer spans through contiguous female-pitched frames (held notes and
    phrase tails that the word aligner leaves outside lyric blocks) and adds standalone
    female phrases that fall outside every lyric block.

    Never extends into a lyric block assigned to another singer.
    """
    sr = 16000
    hop_sec = float(frame_cfg["hop_sec"])
    hop = int(round(hop_sec * sr))
    f0, voiced, _ = librosa.pyin(
        vocals_mono_16k,
        fmin=float(frame_cfg["fmin_hz"]),
        fmax=float(frame_cfg["fmax_hz"]),
        sr=sr,
        frame_length=hop * 4,
        hop_length=hop,
    )
    rms = librosa.feature.rms(y=vocals_mono_16k, frame_length=hop * 4, hop_length=hop)[0]
    n = min(len(f0), len(rms))
    f0 = np.nan_to_num(f0[:n])
    voiced = voiced[:n]
    gate = rms[:n] > np.percentile(rms[:n], float(frame_cfg["rms_gate_percentile"]))
    female = voiced & gate & (f0 >= female_f0_threshold_hz)
    male = voiced & gate & (f0 > 0.0) & (f0 < female_f0_threshold_hz)

    barrier = np.zeros(n, dtype=bool)
    covered = np.zeros(n, dtype=bool)
    reachy_f0s: List[float] = []
    other_f0s: List[float] = []
    for b in lyrics_blocks:
        st_f = max(0, int(float(b["start_sec"]) / hop_sec))
        en_f = min(n, int(float(b["end_sec"]) / hop_sec) + 1)
        covered[st_f:en_f] = True
        bf0 = float(b.get("pitch_f0_hz", 0.0))
        if b.get("singer") == reachy_singer:
            if bf0 > 0.0:
                reachy_f0s.append(bf0)
        else:
            barrier[st_f:en_f] = True
            if bf0 > 0.0:
                other_f0s.append(bf0)

    reachy_is_high = (not reachy_f0s) or (float(np.median(reachy_f0s)) >= female_f0_threshold_hz)
    target_frames = female if reachy_is_high else male
    opp_frames = male if reachy_is_high else female
    other_shares_band = any(
        (v >= female_f0_threshold_hz) if reachy_is_high else (v < female_f0_threshold_hz)
        for v in other_f0s
    )

    win = max(1, int(round(float(frame_cfg["window_sec"]) / hop_sec)))
    min_target = float(frame_cfg["min_female_ratio"]) * win
    max_opp = float(frame_cfg["max_male_ratio"]) * win
    max_gap_windows = int(round(float(frame_cfg["max_silent_gap_sec"]) / float(frame_cfg["window_sec"])))
    max_ext_frames = int(round(float(frame_cfg["max_extend_sec"]) / hop_sec))

    def _window_kind(a: int, b: int) -> str:
        if a < 0 or b > n or a >= b or np.any(barrier[a:b]):
            return "stop"
        if opp_frames[a:b].sum() > max_opp:
            return "stop"
        if target_frames[a:b].sum() >= min_target:
            return "target"
        return "silent"

    def _extend(edge_f: int, direction: int) -> int:
        best = edge_f
        cur = edge_f
        gaps = 0
        while abs(cur - edge_f) < max_ext_frames:
            a, b = (cur, cur + win) if direction > 0 else (cur - win, cur)
            kind = _window_kind(a, b)
            if kind == "stop":
                break
            cur = b if direction > 0 else a
            if kind == "target":
                best = cur
                gaps = 0
            else:
                gaps += 1
                if gaps > max_gap_windows:
                    break
        # Fine 20ms frame-by-frame trim right up to a barrier so pickup words
        # (like "I got that..." right after a male verse ends) are never clipped
        # by coarse 0.5s window overshoot.
        fine_cur = best
        fine_gaps = 0
        while abs(fine_cur - edge_f) < max_ext_frames:
            nxt = fine_cur + direction
            if nxt < 0 or nxt >= n or barrier[nxt] or opp_frames[nxt]:
                break
            fine_cur = nxt
            if target_frames[nxt]:
                best = fine_cur
                fine_gaps = 0
            else:
                fine_gaps += 1
                if fine_gaps > 4:  # allow up to 80ms micro-unvoiced consonant
                    break
        return best

    refined: List[List[float]] = []
    extended_sec = 0.0
    for st_sec, en_sec in raw_spans:
        st_f = int(st_sec / hop_sec)
        en_f = int(en_sec / hop_sec)
        new_st = _extend(st_f, -1)
        new_en = _extend(en_f, +1)
        extended_sec += (st_f - new_st + new_en - en_f) * hop_sec
        refined.append([min(st_sec, new_st * hop_sec), max(en_sec, new_en * hop_sec)])

    # Standalone target phrases outside every lyric block (only when the other robot
    # does not also have singers in the same pitch band).
    min_standalone_windows = int(round(float(frame_cfg["min_standalone_sec"]) / float(frame_cfg["window_sec"])))
    standalone: List[List[float]] = []
    if not other_shares_band:
        f = 0
        while f + win <= n:
            if covered[f:f + win].any() or _window_kind(f, f + win) != "target":
                f += win
                continue
            run_st = f
            while f + win <= n and not covered[f:f + win].any() and _window_kind(f, f + win) == "target":
                f += win
            if (f - run_st) // win >= min_standalone_windows:
                standalone.append([run_st * hop_sec, f * hop_sec])

    merged: List[List[float]] = []
    for s in sorted(refined + standalone, key=lambda x: x[0]):
        if merged and s[0] <= merged[-1][1] + hop_sec:
            merged[-1][1] = max(merged[-1][1], s[1])
        else:
            merged.append([s[0], s[1]])

    report = {
        "extended_sec": round(extended_sec, 2),
        "standalone_spans_sec": [[round(a, 2), round(b, 2)] for a, b in standalone],
        "female_frames_total": int(female.sum()),
        "reachy_pitch_band": "high" if reachy_is_high else "low",
    }
    return merged, report


def render_duet_stems(
    track_id: str,
    lyrics_blocks: List[Dict[str, Any]],
    reachy_singer: int = 2,
    cache_dir: Path = CACHE_DIR,
) -> Dict[str, Any]:
    """Pre-renders synchronized duet stems:
      - {track_id}_reachy_vocals.wav (16kHz stereo PCM_16, Reachy's singer spans only, silence elsewhere;
        drives Reachy's vocal motion)
      - {track_id}_reachy_stream.wav (16kHz stereo PCM_16, Reachy's speaker feed: the Rover mix as a quiet
        bed at reachy_stream.bed_gain_db plus Reachy's singer vocals at reachy_stream.vocal_gain_db)
      - {track_id}_pi_mix.wav (44.1kHz stereo PCM_16, original mix minus Reachy's vocal spans)
    Reachy spans come from lyric blocks and are then extended through contiguous female-pitched frames.
    Applies raised-cosine fades (span_fade_sec) at span boundaries to eliminate clicks.
    """
    duet_cfg = load_duet_config()
    fade_sec = float(duet_cfg["span_fade_sec"])
    merge_gap_sec = float(duet_cfg["span_merge_gap_sec"])
    orig_wav = cache_dir / f"{track_id}.wav"
    vocals_wav = cache_dir / f"{track_id}_vocals.wav"
    if not orig_wav.exists():
        raise FileNotFoundError(f"Original WAV not found: {orig_wav}")
    if not vocals_wav.exists():
        raise FileNotFoundError(f"Isolated vocals WAV not found: {vocals_wav}")

    audio_stereo, sr = librosa.load(str(orig_wav), sr=44100, mono=False)
    if audio_stereo.ndim == 1:
        audio_stereo = np.stack([audio_stereo, audio_stereo], axis=0)

    vocals_stereo, _ = librosa.load(str(vocals_wav), sr=44100, mono=False)
    if vocals_stereo.ndim == 1:
        vocals_stereo = np.stack([vocals_stereo, vocals_stereo], axis=0)

    total_samples = min(audio_stereo.shape[1], vocals_stereo.shape[1])
    audio_stereo = audio_stereo[:, :total_samples]
    vocals_stereo = vocals_stereo[:, :total_samples]

    mask = np.zeros(total_samples, dtype=np.float32)
    fade_samples = max(1, int(fade_sec * sr))
    fade_in_curve = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, fade_samples, dtype=np.float32)))
    fade_out_curve = 1.0 - fade_in_curve

    # Merge contiguous or near-contiguous consecutive spans belonging to reachy_singer
    # (never merging across a lyric block assigned to another singer).
    raw_spans: List[List[float]] = []
    last_was_reachy = False
    for b in lyrics_blocks:
        if b.get("singer") == reachy_singer:
            st = max(0.0, float(b["start_sec"]))
            en = max(st, float(b["end_sec"]))
            if raw_spans and last_was_reachy and (st - raw_spans[-1][1]) <= merge_gap_sec:
                raw_spans[-1][1] = max(raw_spans[-1][1], en)
            else:
                raw_spans.append([st, en])
            last_was_reachy = True
        else:
            last_was_reachy = False

    lyric_spans = [[s[0], s[1]] for s in raw_spans]
    vocals_mono_16k = librosa.resample(np.mean(vocals_stereo, axis=0), orig_sr=44100, target_sr=16000)
    raw_spans, refine_report = refine_reachy_spans_with_frame_f0(
        raw_spans,
        lyrics_blocks,
        reachy_singer,
        vocals_mono_16k,
        float(duet_cfg["female_f0_threshold_hz"]),
        duet_cfg["frame_f0"],
    )
    logger.info(
        "Reachy spans for %s: %d lyric spans -> %d refined spans (+%.2fs extended, standalone=%s)",
        track_id, len(lyric_spans), len(raw_spans), refine_report["extended_sec"], refine_report["standalone_spans_sec"],
    )

    def _build_mask(r_in_sec: float, r_out_sec: float) -> np.ndarray:
        m = np.zeros(total_samples, dtype=np.float32)
        fi_n = max(1, int(r_in_sec * sr))
        fo_n = max(1, int(r_out_sec * sr))
        fi_curve = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, fi_n, dtype=np.float32)))
        fo_curve = 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, fo_n, dtype=np.float32)))
        for st_sec, en_sec in raw_spans:
            st_idx = max(0, min(total_samples, int(st_sec * sr)))
            en_idx = max(st_idx, min(total_samples, int(en_sec * sr)))
            if en_idx <= st_idx:
                continue
            m[st_idx:en_idx] = 1.0
            fi_start = max(0, st_idx - fi_n)
            fi_len = st_idx - fi_start
            if fi_len > 0:
                m[fi_start:st_idx] = np.maximum(m[fi_start:st_idx], fi_curve[-fi_len:])
            fo_end = min(total_samples, en_idx + fo_n)
            fo_len = fo_end - en_idx
            if fo_len > 0:
                m[en_idx:fo_end] = np.maximum(m[en_idx:fo_end], fo_curve[:fo_len])
        return m

    # Tight vocal isolation mask (30ms edges) for Reachy's VocalReactorRT stem
    vocal_mask = _build_mask(fade_sec, fade_sec)
    # Smooth spotlight ramp mask (e.g. 0.45s in / 0.55s out) for natural speaker volume swells
    ramp_in_sec = float(duet_cfg["span_ramp_in_sec"])
    ramp_out_sec = float(duet_cfg["span_ramp_out_sec"])
    spotlight_mask = _build_mask(ramp_in_sec, ramp_out_sec)

    inst_44k = audio_stereo - vocals_stereo

    # 1. Isolated Reachy vocals stem (16kHz stereo) strictly drives VocalReactorRT
    reachy_vocals_44k = vocals_stereo * vocal_mask[np.newaxis, :]
    reachy_16k = librosa.resample(reachy_vocals_44k, orig_sr=44100, target_sr=16000)
    reachy_vocals_path = cache_dir / f"{track_id}_reachy_vocals.wav"
    sf.write(str(reachy_vocals_path), reachy_16k.T, 16000, subtype="PCM_16")

    # 2. Rover mix (44.1kHz stereo): gently ducks Reachy's vocal while preserving/lifting
    # instrumental body so the Rover never sounds like its overall volume dropped at the chorus.
    pi_cfg = duet_cfg["pi_mix"]
    duck_gain = float(pi_cfg["female_vocal_duck_gain"])
    inst_boost = float(10.0 ** (float(pi_cfg["chorus_inst_boost_db"]) / 20.0))
    pi_inst_gain = 1.0 + (inst_boost - 1.0) * spotlight_mask
    pi_voc_gain = 1.0 - (1.0 - duck_gain) * spotlight_mask
    pi_mix_44k = np.tanh(
        (inst_44k * pi_inst_gain[np.newaxis, :] + vocals_stereo * pi_voc_gain[np.newaxis, :]) * 0.95
    ) / np.tanh(0.95)
    pi_mix_44k = np.clip(pi_mix_44k, -1.0, 1.0)
    pi_mix_path = cache_dir / f"{track_id}_pi_mix.wav"
    sf.write(str(pi_mix_path), pi_mix_44k.T, 44100, subtype="PCM_16")

    # 3. Reachy speaker feed (16kHz stereo): plays the ENTIRE song quietly at bed_gain_db,
    # then smoothly ramps UP as Reachy's female vocals enter (chorus_bed_gain_db + vocal_gain_db).
    stream_cfg = duet_cfg["reachy_stream"]
    bed_gain = float(10.0 ** (float(stream_cfg["bed_gain_db"]) / 20.0))
    chorus_bed_gain = float(10.0 ** (float(stream_cfg["chorus_bed_gain_db"]) / 20.0))
    vocal_gain = float(10.0 ** (float(stream_cfg["vocal_gain_db"]) / 20.0))

    reachy_inst_gain = bed_gain + (chorus_bed_gain - bed_gain) * spotlight_mask
    reachy_voc_gain = bed_gain + (vocal_gain - bed_gain) * spotlight_mask
    reachy_stream_44k = np.clip(
        inst_44k * reachy_inst_gain[np.newaxis, :] + vocals_stereo * reachy_voc_gain[np.newaxis, :],
        -1.0,
        1.0,
    )
    reachy_stream_16k = librosa.resample(reachy_stream_44k, orig_sr=44100, target_sr=16000)
    reachy_stream_path = cache_dir / f"{track_id}_reachy_stream.wav"
    sf.write(str(reachy_stream_path), reachy_stream_16k.T, 16000, subtype="PCM_16")

    return {
        "track_id": track_id,
        "reachy_singer": reachy_singer,
        "reachy_spans_count": len(raw_spans),
        "reachy_spans_sec": [[round(s[0], 2), round(s[1], 2)] for s in raw_spans],
        "lyric_spans_sec": [[round(s[0], 2), round(s[1], 2)] for s in lyric_spans],
        "span_refinement": refine_report,
        "pi_mix_gains": {
            "female_vocal_duck_gain": duck_gain,
            "chorus_inst_boost_db": float(pi_cfg["chorus_inst_boost_db"]),
        },
        "reachy_stream_gains_db": {
            "bed": float(stream_cfg["bed_gain_db"]),
            "chorus_bed": float(stream_cfg["chorus_bed_gain_db"]),
            "vocal": float(stream_cfg["vocal_gain_db"]),
        },
        "ramp_sec": {"in": ramp_in_sec, "out": ramp_out_sec},
        "pi_mix_wav": str(pi_mix_path),
        "reachy_vocals_wav": str(reachy_vocals_path),
        "reachy_stream_wav": str(reachy_stream_path),
    }


def analyze_track_dual_engine(
    wav_path: Path,
    track_id: str,
    title: str = "",
    artist: str = "",
    url: str = "",
) -> dict:
    logger.info(f"Starting Essentia dual-engine analysis for {track_id}...")
    meta = resolve_track_metadata(track_id, url=url, title=title, artist=artist, cache_dir=CACHE_DIR)
    resolved_title = meta.get("title") or title or track_id
    resolved_artist = meta.get("artist") or artist or ""

    gt_lyrics = fetch_hybrid_lyrics(track_id, resolved_title, resolved_artist, cache_dir=CACHE_DIR)
    if gt_lyrics:
        resolved_title = gt_lyrics.get("title") or resolved_title
        resolved_artist = gt_lyrics.get("artist") or resolved_artist

    audio_stereo, sr = librosa.load(str(wav_path), sr=44100, mono=False)
    if audio_stereo.ndim == 1:
        audio_stereo = np.stack([audio_stereo, audio_stereo], axis=0)

    duration = audio_stereo.shape[1] / sr
    total_samples = audio_stereo.shape[1]
    logger.info(f"Audio duration: {duration:.2f}s, samples: {total_samples}")

    # 1. MMDenseLSTM Vocal Isolation
    model, device = get_mmdense_model()
    chunk_samples = 44100 * 10
    vocals_stereo = np.zeros_like(audio_stereo)

    for start in range(0, total_samples, chunk_samples):
        end = min(start + chunk_samples, total_samples)
        chunk = audio_stereo[:, start:end]
        tensor_chunk = torch.from_numpy(chunk).unsqueeze(0).float()
        if device == "mps":
            tensor_chunk = tensor_chunk.to("mps")

        with torch.no_grad():
            v_out = model(tensor_chunk)

        vocals_chunk = v_out.squeeze(0).cpu().numpy()
        vocals_stereo[:, start:end] = vocals_chunk

    vocals_wav_path = CACHE_DIR / f"{track_id}_vocals.wav"
    sf.write(str(vocals_wav_path), vocals_stereo.T, 44100, subtype="PCM_16")

    # 2. Extract 50Hz Mouth Envelope (Capped at 45%)
    vocals_mono = np.mean(vocals_stereo, axis=0)
    fps = 50
    hop_length_50hz = int(sr / fps)
    frame_len = hop_length_50hz * 2
    pad_amt = frame_len // 2
    padded_vocals = np.pad(vocals_mono, pad_amt, mode="reflect")

    num_frames = int(np.ceil(len(vocals_mono) / hop_length_50hz))
    vocal_rms = np.zeros(num_frames, dtype=np.float32)

    for i in range(num_frames):
        st = i * hop_length_50hz
        en = st + frame_len
        chunk = padded_vocals[st:en]
        vocal_rms[i] = np.sqrt(np.mean(chunk**2))

    noise_floor = np.percentile(vocal_rms, 15)
    peak_val = np.percentile(vocal_rms, 98)
    if peak_val > noise_floor + 1e-4:
        norm_env = np.clip((vocal_rms - noise_floor) / (peak_val - noise_floor), 0.0, 1.0)
    else:
        norm_env = np.zeros_like(vocal_rms)

    mouth_envelope = (norm_env * 45.0).round(2).tolist()

    # Held note detection (>= 1.2s of sustained vocal energy > 18%)
    held_notes = []
    min_held_frames = int(1.2 * fps)
    cur_start = None

    for i, val in enumerate(norm_env):
        if val > 0.18:
            if cur_start is None:
                cur_start = i
        else:
            if cur_start is not None:
                if (i - cur_start) >= min_held_frames:
                    held_notes.append({
                        "start_sec": round(cur_start / fps, 2),
                        "end_sec": round(i / fps, 2),
                        "duration": round((i - cur_start) / fps, 2),
                    })
                cur_start = None
    if cur_start is not None and (len(norm_env) - cur_start) >= min_held_frames:
        held_notes.append({
            "start_sec": round(cur_start / fps, 2),
            "end_sec": round(len(norm_env) / fps, 2),
            "duration": round((len(norm_env) - cur_start) / fps, 2),
        })

    # Extract 50Hz Full Audio Amplitude Envelope (Normalized 0.0 - 1.0)
    audio_mono = np.mean(audio_stereo, axis=0)
    audio_rms = np.zeros(num_frames, dtype=np.float32)
    for i in range(num_frames):
        st = i * hop_length_50hz
        en = min(len(audio_mono), st + frame_len)
        if st < len(audio_mono):
            chunk = audio_mono[st:en]
            audio_rms[i] = np.sqrt(np.mean(chunk**2)) if len(chunk) > 0 else 0.0
    a_peak = np.percentile(audio_rms, 99) if len(audio_rms) > 0 else 1.0
    if a_peak > 1e-4:
        norm_audio_env = np.clip(audio_rms / a_peak, 0.0, 1.0)
    else:
        norm_audio_env = np.zeros_like(audio_rms)
    amplitude_envelope = [round(float(v), 3) for v in norm_audio_env]

    # 3. Librosa Empirical Beat & Rhythm Tracking
    if AgglomerativeClustering is None or StandardScaler is None:
        raise RuntimeError("scikit-learn is missing on Mac Mini for structural segmentation.")

    tempo_val, beat_frames = librosa.beat.beat_track(y=audio_mono, sr=sr)
    tempo = float(tempo_val[0]) if isinstance(tempo_val, np.ndarray) else float(tempo_val)
    beat_times = [round(float(b), 3) for b in librosa.frames_to_time(beat_frames, sr=sr)]
    if not beat_times:
        raise RuntimeError(f"Failed to detect musical beats in {wav_path}")
    downbeats = beat_times[::4]

    onset_env = librosa.onset.onset_strength(y=audio_mono, sr=sr)
    pulse = librosa.beat.plp(onset_envelope=onset_env, sr=sr)
    p_max = float(np.max(pulse)) if len(pulse) > 0 else 0.0
    danceability = round(float(np.mean(pulse) / (p_max + 1e-6)), 3)

    rms_mean = float(np.mean(audio_rms))
    if rms_mean <= 1e-6:
        raise RuntimeError(f"Audio RMS energy is zero for {wav_path}")
    dynamic_complexity = round(float(np.std(audio_rms) / rms_mean), 3)

    # 4. Beat-Synchronous Harmonic (Chroma) & Timbral (MFCC) Feature Extraction
    hop_length = 512
    mfcc_feat = librosa.feature.mfcc(y=audio_mono, sr=sr, n_mfcc=13, hop_length=hop_length)
    chroma_feat = librosa.feature.chroma_stft(y=audio_mono, sr=sr, hop_length=hop_length)
    spectral_features = np.vstack([mfcc_feat, chroma_feat])

    beat_features = librosa.util.sync(spectral_features, beat_frames, aggregate=np.median).T
    beat_features_norm = StandardScaler().fit_transform(beat_features)

    # 5. Sequential 1D Temporal Connectivity Graph (Contiguous Macro Sections)
    n_beats = len(beat_features_norm)
    n_macro = max(2, min(12, int(round(duration / 30.0))))
    time_grid = np.arange(n_beats).reshape(-1, 1)
    connectivity = kneighbors_graph(time_grid, n_neighbors=2, mode="connectivity", include_self=False)
    clust = AgglomerativeClustering(n_clusters=n_macro, connectivity=connectivity, linkage="ward")
    c_labels = clust.fit_predict(beat_features_norm)

    change_indices = [0]
    for li in range(1, len(c_labels)):
        if c_labels[li] != c_labels[li - 1]:
            change_indices.append(li)

    raw_b_times = [float(beat_times[min(idx, len(beat_times) - 1)]) for idx in change_indices]

    # Extract Hybrid LRCLIB/Genius ground-truth aligned lyrics (or Whisper fallback)
    lyrics_blocks = extract_lyrics_and_breath(
        vocals_wav_path,
        mouth_envelope,
        fps=fps,
        chapter_boundaries=raw_b_times,
        ground_truth_lyrics=gt_lyrics,
    )
    lyrics_blocks, singers_meta = diarize_male_female_singers(
        lyrics_blocks,
        vocals_wav_path,
        female_f0_threshold_hz=float(load_duet_config()["female_f0_threshold_hz"]),
    )
    duet_stems = render_duet_stems(track_id, lyrics_blocks, reachy_singer=int(singers_meta["reachy_singer"]))
    first_vocal_sec = lyrics_blocks[0]["start_sec"] if lyrics_blocks else None

    b_times = [0.0]
    if first_vocal_sec is not None and first_vocal_sec > 0.5:
        b_times.append(round(first_vocal_sec, 2))

    for bt in raw_b_times[1:]:
        if bt > b_times[-1] + 1.0 and bt < duration - 1.0:
            b_times.append(round(bt, 2))
    b_times.append(round(duration, 2))

    raw_sections = []
    for s_i in range(len(b_times) - 1):
        st_sec = b_times[s_i]
        en_sec = b_times[s_i + 1]
        st_sample = int(st_sec * sr)
        en_sample = int(en_sec * sr)
        seg_audio = audio_mono[st_sample:en_sample]
        seg_rms = float(np.sqrt(np.mean(seg_audio**2))) if len(seg_audio) > 0 else 0.0
        seg_beats = sum(1 for b in beat_times if st_sec <= b < en_sec)
        raw_sections.append({
            "start_sec": st_sec,
            "end_sec": en_sec,
            "duration": round(en_sec - st_sec, 2),
            "energy": round(seg_rms, 4),
            "beat_count": seg_beats,
        })

    if not raw_sections:
        raise RuntimeError(f"Structural segmentation failed to identify valid acoustic sections in {wav_path}")

    # Sub-bass drop detection (30 - 120 Hz)
    stft_spec = np.abs(librosa.stft(audio_mono, n_fft=2048, hop_length=hop_length_50hz))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    idx_sub = np.where((freqs >= 30) & (freqs <= 120))[0]
    sub_energy = np.mean(stft_spec[idx_sub, :], axis=0) if len(idx_sub) else np.zeros(num_frames)
    norm_sub = sub_energy / (np.max(sub_energy) + 1e-6)

    drops = []
    window_pts = int(fps * 2.0)
    for i in range(window_pts, len(norm_sub) - window_pts, int(fps * 0.5)):
        prev_min = np.min(norm_sub[i - window_pts : i])
        cur_max = np.max(norm_sub[i : i + int(fps * 0.5)])
        if prev_min < 0.15 and cur_max > 0.65:
            drop_sec = round(i / fps, 2)
            if not any(abs(d["drop_sec"] - drop_sec) < 15.0 for d in drops):
                drops.append({
                    "drop_sec": drop_sec,
                    "anticipation_start_sec": max(0.0, round(drop_sec - 4.0, 2)),
                    "vacuum_start_sec": max(0.0, round(drop_sec - 1.0, 2)),
                })

    # Prefer true Genius structural sections when available; fallback to acoustic energy z-scores
    genius_sections = build_sections_from_genius_lyrics(lyrics_blocks, audio_mono, sr, beat_times, duration)
    if genius_sections:
        sections = genius_sections
    else:
        sections = infer_section_labels(raw_sections, duration, first_vocal_sec=first_vocal_sec)

    manifest = {
        "track_id": track_id,
        "title": resolved_title,
        "artist": resolved_artist,
        "lyrics_source": "genius_lrclib" if gt_lyrics else "whisper_fallback",
        "duration": round(duration, 2),
        "bpm": round(tempo, 1),
        "danceability": danceability,
        "dynamic_complexity": dynamic_complexity,
        "fps": fps,
        "beat_times": beat_times,
        "downbeats": downbeats,
        "drops": drops,
        "sections": sections,
        "held_notes": held_notes,
        "mouth_envelope_50hz": mouth_envelope,
        "amplitude_envelope_50hz": amplitude_envelope,
        "singers_meta": singers_meta,
        "duet_stems": duet_stems,
        "lyrics": lyrics_blocks,
    }

    manifest_path = CACHE_DIR / f"{track_id}_manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    logger.info(f"Analysis complete for {track_id}. Written to: {manifest_path}")
    return manifest


def main():
    parser = argparse.ArgumentParser(description="Standalone Beat Bandit Deep Audio Analyzer")
    parser.add_argument("--track-id", required=True, help="YouTube track ID")
    parser.add_argument("--url", default="", help="YouTube URL")
    parser.add_argument("--title", default="", help="Track title")
    parser.add_argument("--artist", default="", help="Artist name")
    args = parser.parse_args()

    url = args.url or f"https://www.youtube.com/watch?v={args.track_id}"
    wav_path = download_audio_from_youtube(url, args.track_id)
    manifest = analyze_track_dual_engine(
        wav_path=wav_path,
        track_id=args.track_id,
        title=args.title,
        artist=args.artist,
        url=url,
    )
    print(
        json.dumps(
            {
                "track_id": manifest["track_id"],
                "title": manifest["title"],
                "artist": manifest["artist"],
                "lyrics_count": len(manifest["lyrics"]),
                "sections_count": len(manifest["sections"]),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
