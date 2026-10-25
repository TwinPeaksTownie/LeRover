#!/usr/bin/env python3
"""Standalone Lyrics Retrieval & Forced Alignment Service for Beat Bandit (Mac Mini).
Strict Single Responsibility Principle (SRP):
  1. Resolves canonical track/artist metadata from YouTube / yt-dlp.
  2. Retrieves ground-truth lyrics and [Section] headers from Genius & LRCLIB.
  3. Runs active-vocal bounded MMS_FA CTC forced alignment against isolated vocals.
  4. Coalesces short half-bar lines into 1-2 bar musical phrase blocks.
  5. Derives structural song sections (intro, verse, chorus, bridge, outro) from Genius headers.

Can be imported by mac_daemon.py or executed directly from the command line.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple

import numpy as np
import librosa
import torch
import torchaudio

logger = logging.getLogger("so101.lyrics_service")

DEFAULT_CACHE_DIR = Path("/Users/twinpeakstownie/reachy_mini/audio_cache")


def clean_title_and_artist(raw_title: str, raw_artist: str = "") -> Tuple[str, str]:
    """Cleans YouTube noise (Official Video, HD, feat., etc.) into canonical (title, artist)."""
    t = str(raw_title or "").strip()
    a = str(raw_artist or "").strip()
    t = re.sub(r"\[[^\]]*\]", "", t)
    t = re.sub(
        r"\((?:official|music|lyric|audio|video|hd|hq|4k|remaster|live|visualizer)[^)]*\)",
        "",
        t,
        flags=re.IGNORECASE,
    )
    if " - " in t and (not a or a.lower() in ["unknown", "youtube", ""]):
        parts = t.split(" - ", 1)
        a = parts[0].strip()
        t = parts[1].strip()
    a = re.sub(r"\s+(?:-\s*topic|vevo|official)$", "", a, flags=re.IGNORECASE).strip()
    return t.strip(), a.strip()


def resolve_track_metadata(
    track_id: str,
    url: str = "",
    title: str = "",
    artist: str = "",
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> Dict[str, str]:
    """Resolves and caches canonical track title and artist for a YouTube track_id."""
    meta_path = cache_dir / f"{track_id}_meta.json"
    cached: Dict[str, str] = {}
    if meta_path.exists():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
        except Exception:
            cached = {}

    cur_title = (title or cached.get("title") or "").strip()
    cur_artist = (artist or cached.get("artist") or "").strip()

    if not cur_title or cur_title == track_id:
        target_url = url if "http" in str(url) else f"https://www.youtube.com/watch?v={track_id}"
        try:
            import yt_dlp
            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "extractor_args": {"youtube": {"player_client": ["android", "ios", "web"]}},
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(target_url, download=False)
                if isinstance(info, dict):
                    yt_track = info.get("track") or info.get("title") or ""
                    yt_artist = (
                        info.get("artist")
                        or info.get("creator")
                        or info.get("uploader")
                        or info.get("channel")
                        or ""
                    )
                    cur_title, cur_artist = clean_title_and_artist(yt_track, yt_artist)
        except Exception as e:
            logger.warning(f"Metadata lookup via yt_dlp failed for {track_id}: {e}")

    cur_title, cur_artist = clean_title_and_artist(cur_title or track_id, cur_artist)
    meta = {"track_id": track_id, "title": cur_title or track_id, "artist": cur_artist}
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)
    except Exception as e:
        logger.debug("Failed writing metadata cache %s: %s", meta_path, e)
    return meta


class GeniusLyricsHTMLParser(HTMLParser):
    """Stdlib HTMLParser that extracts text and linebreaks from Genius data-lyrics-container divs
    while excluding contributor/header banners (data-exclude-from-selection="true").
    """

    def __init__(self):
        super().__init__()
        self.in_container = False
        self.depth = 0
        self.exclude_depth = 0
        self.parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: list):
        attr_dict = dict(attrs)
        if not self.in_container:
            if tag == "div" and attr_dict.get("data-lyrics-container") == "true":
                self.in_container = True
                self.depth = 1
                self.exclude_depth = 0
            return
        self.depth += 1
        if self.exclude_depth > 0 or attr_dict.get("data-exclude-from-selection") == "true":
            self.exclude_depth += 1
        elif tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag: str):
        if not self.in_container:
            return
        if self.exclude_depth > 0:
            self.exclude_depth -= 1
        self.depth -= 1
        if self.depth <= 0:
            self.in_container = False
            self.parts.append("\n")

    def handle_data(self, data: str):
        if self.in_container and self.exclude_depth == 0:
            self.parts.append(data)


def _strip_feat(text: str) -> str:
    s = re.sub(r"\s*[\(\[]?\b(?:feat\.?|ft\.?|featuring)\b.*$", "", text, flags=re.IGNORECASE)
    return s.strip()


def fetch_lrclib_lyrics(title: str, artist: str) -> Optional[Dict[str, Any]]:
    """Queries LRCLIB for time-synced LRC lines and plain lyrics."""
    clean_t = _strip_feat(title)
    clean_a = _strip_feat(artist)
    if not clean_t or clean_t == "custom_track":
        return None
    base_clean_t = re.sub(r"[\(\[].*?[\)\]]", "", clean_t).strip()
    t_norm = re.sub(r"[^a-z0-9]+", "", (base_clean_t or clean_t).lower())
    a_tokens = set(re.findall(r"[a-z0-9]+", clean_a.lower())) - {"the", "and", "feat", "ft"}
    headers = {"User-Agent": "SO101-BeatBandit/2.0 (https://github.com/carson/refactored_rover)"}
    for endpoint, params in [
        ("get", {"track_name": clean_t, "artist_name": clean_a}),
        ("search", {"q": f"{clean_a} {clean_t}".strip()}),
    ]:
        try:
            q = urllib.parse.urlencode({k: v for k, v in params.items() if v})
            url = f"https://lrclib.net/api/{endpoint}?{q}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            items = [data] if isinstance(data, dict) else (data if isinstance(data, list) else [])
            for item in items:
                if not isinstance(item, dict):
                    continue
                cand_t = str(item.get("trackName") or "")
                cand_a = str(item.get("artistName") or "")
                low_t = cand_t.lower()
                if any(bad in low_t for bad in ("parody", "translation", "romanized", "instrumental")):
                    if not any(bad in clean_t.lower() for bad in ("parody", "translation", "romanized", "instrumental")):
                        continue
                cand_base_t = re.sub(r"[\(\[].*?[\)\]]", "", cand_t).strip()
                cand_t_norm = re.sub(r"[^a-z0-9]+", "", (cand_base_t or cand_t).lower())
                if t_norm and cand_t_norm and (t_norm not in cand_t_norm and cand_t_norm not in t_norm):
                    continue
                if a_tokens:
                    cand_a_tokens = set(re.findall(r"[a-z0-9]+", cand_a.lower()))
                    if not (a_tokens & cand_a_tokens):
                        continue
                synced_raw = item.get("syncedLyrics") or ""
                plain_raw = item.get("plainLyrics") or ""
                if synced_raw or plain_raw:
                    synced_lines = []
                    for line in synced_raw.splitlines():
                        m = re.match(r"^\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)$", line.strip())
                        if m:
                            sec = int(m.group(1)) * 60.0 + float(m.group(2))
                            txt = m.group(3).strip()
                            if txt:
                                synced_lines.append({"start_sec": round(sec, 2), "text": txt})
                    return {
                        "source": "lrclib",
                        "track_name": cand_t or clean_t,
                        "artist_name": cand_a or clean_a,
                        "synced_lines": synced_lines,
                        "plain_lines": [l.strip() for l in plain_raw.splitlines() if l.strip()],
                    }
        except Exception as e:
            logger.debug(f"LRCLIB /{endpoint} lookup skipped ({e})")
    return None


_HOMOGLYPH_MAP = str.maketrans({
    "\u0435": "e", "\u0415": "E",
    "\u0430": "a", "\u0410": "A",
    "\u043e": "o", "\u041e": "O",
    "\u0440": "p", "\u0420": "P",
    "\u0441": "c", "\u0421": "C",
    "\u0445": "x", "\u0425": "X",
    "\u0456": "i", "\u0406": "I",
    "\u0443": "y", "\u0423": "Y",
    "\u2018": "'", "\u2019": "'", "\u201b": "'", "\u0060": "'", "\u00b4": "'",
    "\u201c": '"', "\u201d": '"',
})

_PAREN_SECTION_RE = re.compile(
    r"^\(\s*((?:verse|chorus|pre[-\s]?chorus|post[-\s]?chorus|bridge|intro|outro|hook|refrain|interlude|breakdown|solo|guitar\s+solo|instrumental)(?:\s*\d+)?(?:\s*[:\-].*)?)\s*\)$",
    re.IGNORECASE,
)


def _normalize_lyric_text(text: str) -> str:
    """Normalizes Genius Cyrillic anti-scrape homoglyphs and curly punctuation to standard ASCII."""
    return str(text or "").translate(_HOMOGLYPH_MAP).strip()


def _parse_section_header_line(line: str) -> Optional[Tuple[str, str, str]]:
    """Parses [Section: Artist] or standalone (Verse 1) / (Chorus) section headers into (header, section_type, vocalist)."""
    s = _normalize_lyric_text(line)
    raw_hdr = None
    if s.startswith("[") and s.endswith("]"):
        raw_hdr = s.strip("[]").strip()
    else:
        m = _PAREN_SECTION_RE.match(s)
        if m:
            raw_hdr = m.group(1).strip()

    if not raw_hdr:
        return None

    vocalist = raw_hdr.split(":", 1)[1].strip() if ":" in raw_hdr else ""
    hl = raw_hdr.lower()
    if "pre-chorus" in hl or "pre chorus" in hl or "bridge" in hl or "interlude" in hl or "breakdown" in hl:
        sec_type = "bridge"
    elif "chorus" in hl or "hook" in hl or "refrain" in hl:
        sec_type = "chorus"
    elif "verse" in hl:
        sec_type = "verse"
    elif "intro" in hl:
        sec_type = "intro"
    elif "outro" in hl:
        sec_type = "outro"
    else:
        sec_type = "verse"
    return raw_hdr, sec_type, vocalist


def fetch_genius_lyrics(title: str, artist: str) -> Optional[Dict[str, Any]]:
    """Queries Genius public search API and scrapes canonical lyrics + [Section] headers."""
    clean_t = _strip_feat(title)
    clean_a = _strip_feat(artist)
    if not clean_t:
        return None

    queries = []
    if clean_a and clean_a.lower() not in ("unknown", "unknown artist"):
        queries.append(f"{clean_a} {clean_t}")
    queries.append(clean_t)

    ua_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        )
    }

    song_url = None
    matched_title = clean_t
    matched_artist = clean_a
    base_clean_t = re.sub(r"[\(\[].*?[\)\]]", "", clean_t).strip()
    t_tokens = set(re.findall(r"[a-z0-9]+", (base_clean_t or clean_t).lower()))
    t_norm = re.sub(r"[^a-z0-9]+", "", (base_clean_t or clean_t).lower())
    a_tokens = set(re.findall(r"[a-z0-9]+", clean_a.lower())) - {"the", "and", "feat", "ft"}

    for q_str in queries:
        try:
            q = urllib.parse.urlencode({"q": q_str})
            search_url = f"https://genius.com/api/search/multi?{q}"
            req = urllib.request.Request(search_url, headers=ua_headers)
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="ignore"))

            sections = payload.get("response", {}).get("sections", [])
            fallback_candidate = None
            for sec in sections:
                if sec.get("type") not in ("top_hit", "song"):
                    continue
                for hit in sec.get("hits", []):
                    res = hit.get("result", {})
                    cand_url = str(res.get("url") or "")
                    cand_title = str(res.get("title") or "")
                    cand_artist = str(res.get("primary_artist", {}).get("name") or "")
                    if not cand_url or not cand_url.endswith("-lyrics"):
                        continue
                    low_title = cand_title.lower()
                    low_url = cand_url.lower()
                    if any(bad in low_title or bad in low_url for bad in ("parody", "translation", "traducciones", "romanized", "instrumental")):
                        if not any(bad in clean_t.lower() for bad in ("parody", "translation", "romanized", "instrumental")):
                            continue
                    cand_base_title = re.sub(r"[\(\[].*?[\)\]]", "", cand_title).strip()
                    cand_tokens = set(re.findall(r"[a-z0-9]+", (cand_base_title or cand_title).lower()))
                    cand_t_norm = re.sub(r"[^a-z0-9]+", "", (cand_base_title or cand_title).lower())
                    title_matches = bool(t_tokens & cand_tokens) or bool(t_norm and cand_t_norm and (t_norm in cand_t_norm or cand_t_norm in t_norm))
                    if t_tokens and not title_matches:
                        continue
                    cand_a_tokens = set(re.findall(r"[a-z0-9]+", cand_artist.lower()))
                    if a_tokens and (a_tokens & cand_a_tokens):
                        song_url = cand_url
                        matched_title = cand_title or clean_t
                        matched_artist = cand_artist or clean_a
                        break
                    elif fallback_candidate is None:
                        fallback_candidate = (cand_url, cand_title or clean_t, cand_artist or clean_a)
                if song_url:
                    break
            if not song_url and fallback_candidate is not None and not a_tokens:
                song_url, matched_title, matched_artist = fallback_candidate
            if song_url:
                break
        except Exception as e:
            logger.warning(f"Genius search failed for '{q_str}': {e}")

    if not song_url:
        return None

    try:
        req = urllib.request.Request(song_url, headers=ua_headers)
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            html_doc = resp.read().decode("utf-8", errors="ignore")

        parser = GeniusLyricsHTMLParser()
        parser.feed(html_doc)
        raw_lines = [_normalize_lyric_text(l) for l in "".join(parser.parts).splitlines() if _normalize_lyric_text(l)]
        if not raw_lines:
            return None

        structured_lines = []
        cur_sec = "verse"
        cur_header = "Verse"
        cur_vocalist = ""
        for line in raw_lines:
            parsed_hdr = _parse_section_header_line(line)
            if parsed_hdr is not None:
                cur_header, cur_sec, cur_vocalist = parsed_hdr
            else:
                structured_lines.append({
                    "text": line,
                    "section_type": cur_sec,
                    "header": cur_header,
                    "vocalist": cur_vocalist,
                })

        if not structured_lines:
            return None

        return {
            "source": "genius",
            "url": song_url,
            "track_name": matched_title,
            "artist_name": matched_artist,
            "structured_lines": structured_lines,
        }
    except Exception as e:
        logger.warning(f"Genius page scrape failed for {song_url}: {e}")
        return None


def fetch_hybrid_lyrics(
    track_id: str,
    title: str,
    artist: str,
    force_refresh: bool = False,
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> Optional[Dict[str, Any]]:
    """Retrieves and caches ground-truth lyrics + structural headers from LRCLIB and Genius."""
    cache_file = cache_dir / f"{track_id}_lyrics_gt.json"
    if cache_file.exists() and not force_refresh:
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if cached and cached.get("structured_lines"):
                return cached
        except Exception as e:
            logger.debug("Failed reading cached lyrics %s: %s", cache_file, e)

    lrc_data = fetch_lrclib_lyrics(title, artist)
    genius_data = fetch_genius_lyrics(title, artist)

    if not genius_data and not lrc_data:
        return None

    structured_lines = []
    if genius_data and genius_data.get("structured_lines"):
        structured_lines = genius_data["structured_lines"]
    elif lrc_data:
        src_lines = [x["text"] for x in lrc_data.get("synced_lines", [])] or lrc_data.get("plain_lines", [])
        structured_lines = [{"text": l, "section_type": "verse", "header": "Verse"} for l in src_lines if l]

    result = {
        "track_id": track_id,
        "title": (genius_data or lrc_data or {}).get("track_name") or title,
        "artist": (genius_data or lrc_data or {}).get("artist_name") or artist,
        "genius_url": (genius_data or {}).get("url", ""),
        "has_genius_sections": bool(genius_data and genius_data.get("structured_lines")),
        "has_lrc_timestamps": bool(lrc_data and lrc_data.get("synced_lines")),
        "synced_lines": (lrc_data or {}).get("synced_lines", []),
        "structured_lines": structured_lines,
    }
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
    except Exception as e:
        logger.debug("Failed writing cached lyrics %s: %s", cache_file, e)
    return result


def extract_vocal_voiceprint(y_16k: np.ndarray, start_sec: float, end_sec: float, sr: int = 16000) -> np.ndarray:
    """Extracts a 42-dimensional acoustic voiceprint vector (20 MFCC means, 20 MFCC stds,
    spectral centroid, and spectral rolloff) from an isolated vocal audio span.
    """
    mid_sec = 0.5 * (start_sec + end_sec)
    span_dur = end_sec - start_sec
    if span_dur < 0.45:
        st_s = max(0.0, mid_sec - 0.225)
        en_s = min(len(y_16k) / float(sr), mid_sec + 0.225)
    else:
        st_s = max(0.0, start_sec)
        en_s = min(len(y_16k) / float(sr), end_sec)

    st_idx = int(st_s * sr)
    en_idx = int(en_s * sr)
    seg = y_16k[st_idx:en_idx]
    if len(seg) < 512:
        return np.zeros(42, dtype=np.float32)

    mfcc = librosa.feature.mfcc(y=seg, sr=sr, n_mfcc=20, n_fft=512, hop_length=160)
    rms = librosa.feature.rms(y=seg, frame_length=512, hop_length=160)[0]
    active_mask = rms > (np.percentile(rms, 25) if len(rms) > 4 else 0.0)
    if np.any(active_mask):
        mfcc_active = mfcc[:, active_mask]
    else:
        mfcc_active = mfcc

    mfcc_mean = np.mean(mfcc_active, axis=1)
    mfcc_std = np.std(mfcc_active, axis=1)
    cent = float(np.mean(librosa.feature.spectral_centroid(y=seg, sr=sr, n_fft=512, hop_length=160)))
    rolloff = float(np.mean(librosa.feature.spectral_rolloff(y=seg, sr=sr, n_fft=512, hop_length=160)))
    vec = np.concatenate([mfcc_mean, mfcc_std, [cent / 4000.0, rolloff / 8000.0]]).astype(np.float32)
    return np.nan_to_num(vec, nan=0.0, posinf=0.0, neginf=0.0)


def diarize_aligned_blocks(aligned_lines: List[Dict[str, Any]], y_16k: np.ndarray) -> List[Dict[str, Any]]:
    """Uses acoustic voiceprint centroids (and fallback unsupervised clustering) on isolated vocals
    to assign vocalists to parenthetical ad-libs and classify 'call_response' vs 'self_echo'.
    """
    if not aligned_lines:
        return aligned_lines

    raw_vecs = np.array([
        extract_vocal_voiceprint(y_16k, float(b["start_sec"]), float(b["end_sec"]))
        for b in aligned_lines
    ], dtype=np.float32)

    mean_v = np.mean(raw_vecs, axis=0, keepdims=True)
    std_v = np.std(raw_vecs, axis=0, keepdims=True) + 1e-6
    norm_vecs = (raw_vecs - mean_v) / std_v
    norms = np.linalg.norm(norm_vecs, axis=1, keepdims=True) + 1e-6
    unit_vecs = norm_vecs / norms

    # Build anchor voiceprint centroids for each named single-artist section
    artist_vecs: Dict[str, List[np.ndarray]] = {}
    artist_sec_types: Dict[str, set] = {}
    for idx, b in enumerate(aligned_lines):
        if b.get("is_adlib"):
            continue
        voc = str(b.get("vocalist") or "").strip()
        if not voc or any(sep in voc.lower() for sep in ["&", " and ", ",", "feat"]):
            continue
        artist_vecs.setdefault(voc, []).append(unit_vecs[idx])
        artist_sec_types.setdefault(voc, set()).add(b.get("section_type", "verse"))

    artist_centroids: Dict[str, np.ndarray] = {}
    for voc, vlist in artist_vecs.items():
        c = np.mean(np.stack(vlist, axis=0), axis=0)
        artist_centroids[voc] = c / (np.linalg.norm(c) + 1e-6)

    for idx, b in enumerate(aligned_lines):
        b.setdefault("interaction", "lead")
        if not b.get("is_adlib"):
            continue

        lead_voc = str(b.get("vocalist") or "").strip()
        sec_hdr = str(b.get("section_header") or "")
        sec_type_cur = str(b.get("section_type") or "verse")
        prev_lead_idx = idx - 1 if idx > 0 else idx
        for scan_i in range(idx - 1, -1, -1):
            if not aligned_lines[scan_i].get("is_adlib"):
                prev_lead_idx = scan_i
                lead_voc = str(aligned_lines[scan_i].get("vocalist") or lead_voc).strip()
                break

        # If lead_voc is a multi-artist credit like "Macklemore & ScHoolboy Q", resolve primary lead
        header_co_artists = [a for a in artist_centroids.keys() if a.lower() in sec_hdr.lower()]
        if any(sep in lead_voc.lower() for sep in ["&", " and ", ",", "feat"]) and header_co_artists:
            lead_voc = header_co_artists[0]
            if aligned_lines[prev_lead_idx].get("vocalist") != lead_voc:
                aligned_lines[prev_lead_idx]["vocalist"] = lead_voc

        u_cur = unit_vecs[idx]
        u_prev = unit_vecs[prev_lead_idx]
        sim_to_prev = float(np.dot(u_cur, u_prev))

        other_artists = [a for a in artist_centroids.keys() if a != lead_voc]
        if len(header_co_artists) >= 2:
            co_others = [a for a in header_co_artists if a != lead_voc]
            if co_others:
                other_artists = co_others

        if other_artists:
            # Prefer verse/rap feature artists over chorus-only hooks when scoring spoken ad-libs in verses/intros
            has_verse_cand = any("verse" in artist_sec_types.get(c, set()) for c in other_artists)
            best_other = None
            best_score = -2.0
            for cand in other_artists:
                sim = float(np.dot(u_cur, artist_centroids[cand]))
                cand_secs = artist_sec_types.get(cand, set())
                if sec_type_cur in ("verse", "intro") and has_verse_cand:
                    verse_bonus = 0.45 if "verse" in cand_secs else -0.25
                else:
                    verse_bonus = 0.15 if "verse" in cand_secs else 0.0
                score = sim + verse_bonus
                if score > best_score:
                    best_score = score
                    best_other = cand

            lead_sim = float(np.dot(u_cur, artist_centroids[lead_voc])) if lead_voc in artist_centroids else sim_to_prev
            if best_other and (best_score >= lead_sim - 0.18 or sim_to_prev < 0.65):
                b["vocalist"] = best_other
                b["interaction"] = "call_response"
                aligned_lines[prev_lead_idx]["interaction"] = "call_response"
            else:
                b["vocalist"] = lead_voc
                b["interaction"] = "self_echo"
        else:
            # Single-artist or unlabeled song: check acoustic divergence from lead line
            if sim_to_prev < 0.25:
                b["vocalist"] = f"{lead_voc} (Ad-Lib)" if lead_voc else "Vocalist 2"
                b["interaction"] = "call_response"
                aligned_lines[prev_lead_idx]["interaction"] = "call_response"
            else:
                b["interaction"] = "self_echo"

    return aligned_lines


def align_ground_truth_lyrics(
    vocals_wav_path: Path,
    mouth_envelope: list,
    structured_lines: List[Dict[str, Any]],
    fps: int = 50,
) -> list:
    """Aligns canonical ground-truth lyric lines (from Genius/LRCLIB) to isolated vocals using
    active-vocal bounded MMS_FA CTC forced alignment, splits parenthetical call-and-response
    ad-libs into discrete sub-blocks, and runs acoustic voiceprint diarization.
    """
    logger.info(f"Running MMS_FA ground-truth forced alignment ({len(structured_lines)} canonical lines)...")
    y_16k, _ = librosa.load(str(vocals_wav_path), sr=16000, mono=True)
    if len(y_16k) == 0:
        return []
    y_16k = np.ascontiguousarray(y_16k, dtype=np.float32)
    y_16k = y_16k / (np.max(np.abs(y_16k)) + 1e-6)
    total_dur = len(y_16k) / 16000.0

    # Expand multi-clause spoken lines and split inline parenthetical call-and-response ad-libs
    expanded_lines: List[Dict[str, Any]] = []
    cur_sec_override: Optional[str] = None
    cur_hdr_override: Optional[str] = None
    cur_voc_override: Optional[str] = None
    for item in structured_lines:
        txt = _normalize_lyric_text(item.get("text") or "")
        if not txt:
            continue
        parsed_hdr = _parse_section_header_line(txt)
        if parsed_hdr is not None:
            cur_hdr_override, cur_sec_override, cur_voc_override = parsed_hdr
            continue

        hdr = cur_hdr_override or _normalize_lyric_text(item.get("header") or "Verse")
        sec = cur_sec_override or item.get("section_type", "verse")
        voc = cur_voc_override if cur_voc_override is not None else _normalize_lyric_text(
            item.get("vocalist") or (hdr.split(":", 1)[1].strip() if ":" in hdr else "")
        )

        parts = [p.strip() for p in re.split(r"(\([^)]+\))", txt) if p.strip()]
        if len(parts) > 1:
            for p in parts:
                is_adlib = p.startswith("(") and p.endswith(")")
                expanded_lines.append({
                    "text": p,
                    "section_type": sec,
                    "header": hdr,
                    "vocalist": voc,
                    "is_adlib": is_adlib,
                    "in_dialogue_line": True,
                })
        elif len(txt.split()) > 16 and "," in txt:
            clauses = [c.strip() for c in txt.split(",") if c.strip()]
            for c in clauses:
                expanded_lines.append({
                    "text": c,
                    "section_type": sec,
                    "header": hdr,
                    "vocalist": voc,
                    "is_adlib": False,
                    "in_dialogue_line": False,
                })
        else:
            item_copy = dict(item)
            item_copy["text"] = txt
            item_copy["section_type"] = sec
            item_copy["header"] = hdr
            item_copy["vocalist"] = voc
            item_copy["is_adlib"] = False
            item_copy["in_dialogue_line"] = False
            expanded_lines.append(item_copy)

    # Bound CTC emission window to active vocal range so trailing tokens don't drift into instrumental fadeout
    active_env_indices = [i for i, v in enumerate(mouth_envelope) if v >= 3.5]
    first_active_sec = max(0.0, (active_env_indices[0] / fps) - 0.5) if active_env_indices else 0.0
    last_active_sec = min(total_dur, (active_env_indices[-1] / fps) + 1.0) if active_env_indices else total_dur

    st_sample = int(first_active_sec * 16000)
    en_sample = int(last_active_sec * 16000)
    y_active = y_16k[st_sample:en_sample]
    if len(y_active) < 1600:
        return []
    active_dur = len(y_active) / 16000.0

    global _MMS_FA_CACHE
    if "_MMS_FA_CACHE" not in globals() or _MMS_FA_CACHE is None:
        bundle = torchaudio.pipelines.MMS_FA
        _MMS_FA_CACHE = (
            bundle.get_model().to("cpu"),
            bundle.get_tokenizer(),
            bundle.get_aligner(),
        )
    fa_model, tokenizer, aligner = _MMS_FA_CACHE

    chunk_len = 30 * 16000
    emission_chunks = []
    with torch.inference_mode():
        for st in range(0, len(y_active), chunk_len):
            chunk = y_active[st : st + chunk_len]
            if len(chunk) < 400:
                break
            wf = torch.from_numpy(chunk).unsqueeze(0).float()
            em, _ = fa_model(wf)
            em = torch.log_softmax(em, dim=-1)
            emission_chunks.append(em[0].cpu().detach())

    if not emission_chunks:
        return []

    full_emission = torch.cat(emission_chunks, dim=0)
    ratio = active_dur / full_emission.shape[0]

    num_map = {
        "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
        "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
        "10": "ten", "2:11": "two eleven", "24/7": "twenty four seven",
        "24s": "twenty fours", "30k": "thirty k", "120": "one twenty",
    }
    all_clean_words: List[str] = []
    word_meta: List[Tuple[int, str]] = []

    for l_idx, item in enumerate(expanded_lines):
        for rw in item["text"].split():
            clean_key = re.sub(r"[^a-z0-9:/]", "", rw.lower())
            w_sub = num_map.get(clean_key, rw)
            for sub_w in w_sub.split():
                cw = re.sub(r"[^a-z']", "", sub_w.lower()).strip("'")
                if cw:
                    all_clean_words.append(cw)
                    word_meta.append((l_idx, rw))

    if not all_clean_words:
        return []

    tokens = tokenizer(all_clean_words)
    aligned_spans = aligner(full_emission, tokens)

    line_words_map: Dict[int, List[Dict[str, Any]]] = {i: [] for i in range(len(expanded_lines))}
    for spans, (l_idx, rw) in zip(aligned_spans, word_meta):
        if not spans:
            continue
        w_st = round(first_active_sec + float(spans[0].start * ratio), 2)
        w_en = round(first_active_sec + float(spans[-1].end * ratio), 2)
        line_words_map[l_idx].append({
            "word": rw,
            "start": w_st,
            "end": max(round(w_st + 0.04, 2), w_en),
        })

    aligned_lines: List[Dict[str, Any]] = []
    for i, item in enumerate(expanded_lines):
        wlist = line_words_map[i]
        if not wlist:
            continue
        if len(wlist) > 2 and (wlist[1]["start"] - wlist[0]["end"]) > 1.5:
            wlist[0]["start"] = max(wlist[0]["start"], round(wlist[1]["start"] - 0.35, 2))
            wlist[0]["end"] = max(wlist[0]["start"] + 0.05, round(wlist[1]["start"] - 0.05, 2))
        if len(wlist) > 2 and (wlist[-1]["start"] - wlist[-2]["end"]) > 1.5:
            wlist[-1]["end"] = min(wlist[-1]["end"], round(wlist[-2]["end"] + 0.45, 2))
            wlist[-1]["start"] = min(wlist[-1]["start"], round(wlist[-1]["end"] - 0.05, 2))

        st = float(wlist[0]["start"])
        en = float(wlist[-1]["end"])
        aligned_lines.append({
            "text": item["text"],
            "section_type": item.get("section_type", "verse"),
            "header": item.get("header", "Verse"),
            "vocalist": item.get("vocalist", ""),
            "is_adlib": bool(item.get("is_adlib", False)),
            "in_dialogue_line": bool(item.get("in_dialogue_line", False)),
            "start_sec": round(st, 2),
            "end_sec": round(en, 2),
            "duration": round(en - st, 2),
            "words": wlist,
        })

    # Run acoustic voiceprint diarization to assign ad-lib vocalists and tag call_response exchanges
    aligned_lines = diarize_aligned_blocks(aligned_lines, y_16k)

    # Coalesce short consecutive non-dialogue half-bar lines (< 2.3s) in the same section & vocalist when gap < 0.85s and merged dur <= 5.5s
    coalesced: List[Dict[str, Any]] = []
    for line in aligned_lines:
        if not coalesced:
            coalesced.append(dict(line))
            continue
        prev = coalesced[-1]
        gap = line["start_sec"] - prev["end_sec"]
        combined_dur = line["end_sec"] - prev["start_sec"]
        if (
            not prev.get("is_adlib")
            and not line.get("is_adlib")
            and not prev.get("in_dialogue_line")
            and not line.get("in_dialogue_line")
            and prev.get("interaction") == "lead"
            and line.get("interaction") == "lead"
            and prev["section_type"] == line["section_type"]
            and prev.get("header") == line.get("header")
            and prev.get("vocalist") == line.get("vocalist")
            and gap < 0.85
            and (prev["duration"] < 2.3 or line["duration"] < 1.8)
            and combined_dur <= 5.5
        ):
            prev["text"] = f"{prev['text']} / {line['text']}"
            prev["end_sec"] = line["end_sec"]
            prev["duration"] = round(prev["end_sec"] - prev["start_sec"], 2)
            prev["words"] = prev["words"] + line["words"]
        else:
            coalesced.append(dict(line))

    blocks = []
    for idx, b in enumerate(coalesced, start=1):
        blocks.append({
            "id": f"ly_{idx:03d}",
            "name": f"Line {idx}",
            "text": b["text"],
            "original_asr_text": b["text"],
            "type": "lyric",
            "section_type": b["section_type"],
            "section_header": b["header"],
            "vocalist": b.get("vocalist", ""),
            "is_adlib": bool(b.get("is_adlib", False)),
            "interaction": str(b.get("interaction", "lead")),
            "is_user_edited": False,
            "start_sec": b["start_sec"],
            "end_sec": b["end_sec"],
            "duration": b["duration"],
            "words": b["words"],
        })
    return blocks


def build_sections_from_genius_lyrics(
    lyrics_blocks: List[Dict[str, Any]],
    audio_mono: np.ndarray,
    sr: int,
    beat_times: List[float],
    duration: float,
) -> Optional[List[Dict[str, Any]]]:
    """Derives structural sections (intro, verse, chorus, bridge, outro) directly from
    aligned Genius section headers when available, computing real acoustic RMS energy for each.
    """
    typed_blocks = [b for b in lyrics_blocks if b.get("section_type")]
    if not typed_blocks:
        return None

    spans: List[Dict[str, Any]] = []
    first_st = float(typed_blocks[0]["start_sec"])
    if first_st >= 3.0:
        spans.append({"type": "intro", "start_sec": 0.0, "end_sec": round(first_st, 2)})

    for blk in typed_blocks:
        sec_t = str(blk["section_type"])
        st = float(blk["start_sec"])
        en = float(blk["end_sec"])
        if not spans:
            spans.append({"type": sec_t, "start_sec": 0.0, "end_sec": round(en, 2)})
        elif spans[-1]["type"] == sec_t:
            spans[-1]["end_sec"] = round(max(float(spans[-1]["end_sec"]), en), 2)
        else:
            spans[-1]["end_sec"] = round(st, 2)
            spans.append({"type": sec_t, "start_sec": round(st, 2), "end_sec": round(en, 2)})

    if spans:
        if (duration - float(spans[-1]["end_sec"])) >= 4.0 and spans[-1]["type"] != "outro":
            last_end = float(spans[-1]["end_sec"])
            spans.append({"type": "outro", "start_sec": round(last_end, 2), "end_sec": round(duration, 2)})
        else:
            spans[-1]["end_sec"] = round(duration, 2)

    sections: List[Dict[str, Any]] = []
    for sp in spans:
        st_sec = float(sp["start_sec"])
        en_sec = float(sp["end_sec"])
        if en_sec <= st_sec:
            continue
        st_sample = int(st_sec * sr)
        en_sample = int(en_sec * sr)
        seg_audio = audio_mono[st_sample:en_sample]
        seg_rms = float(np.sqrt(np.mean(seg_audio**2))) if len(seg_audio) > 0 else 0.0
        seg_beats = sum(1 for b in beat_times if st_sec <= b < en_sec)
        sections.append({
            "type": sp["type"],
            "start_sec": round(st_sec, 2),
            "end_sec": round(en_sec, 2),
            "duration": round(en_sec - st_sec, 2),
            "energy": round(seg_rms, 4),
            "beat_count": seg_beats,
        })

    if not sections:
        return None

    energies = np.array([float(s["energy"]) for s in sections])
    mean_e = float(np.mean(energies))
    std_e = float(np.std(energies))
    if std_e < 1e-6:
        std_e = 1.0
    for s in sections:
        s["energy_score"] = round(float((float(s["energy"]) - mean_e) / std_e), 3)
    return sections


def main():
    parser = argparse.ArgumentParser(description="Standalone Beat Bandit Lyrics & Alignment Service")
    parser.add_argument("--track-id", required=True, help="YouTube track ID (e.g. jvoQkZOq0qU)")
    parser.add_argument("--title", default="", help="Track title")
    parser.add_argument("--artist", default="", help="Artist name")
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR), help="Audio & manifest cache directory")
    parser.add_argument("--align", action="store_true", help="Run MMS_FA forced alignment against cached vocals")
    args = parser.parse_args()

    cache_dir = Path(args.cache_dir)
    meta = resolve_track_metadata(args.track_id, title=args.title, artist=args.artist, cache_dir=cache_dir)
    gt = fetch_hybrid_lyrics(args.track_id, meta["title"], meta["artist"], force_refresh=True, cache_dir=cache_dir)
    if not gt:
        print(json.dumps({"error": "No lyrics found", "meta": meta}, indent=2))
        return

    if args.align:
        vocals_path = cache_dir / f"{args.track_id}_vocals.wav"
        manifest_path = cache_dir / f"{args.track_id}_manifest.json"
        mouth_env = []
        if manifest_path.exists():
            with open(manifest_path, "r", encoding="utf-8") as f:
                mouth_env = json.load(f).get("mouth_envelope_50hz", [])
        blocks = align_ground_truth_lyrics(vocals_path, mouth_env, gt["structured_lines"])
        print(json.dumps({"meta": meta, "blocks_count": len(blocks), "blocks": blocks}, indent=2))
    else:
        print(json.dumps(gt, indent=2))


if __name__ == "__main__":
    main()
