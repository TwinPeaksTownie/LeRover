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
                        "track_name": item.get("trackName") or clean_t,
                        "artist_name": item.get("artistName") or clean_a,
                        "synced_lines": synced_lines,
                        "plain_lines": [l.strip() for l in plain_raw.splitlines() if l.strip()],
                    }
        except Exception as e:
            logger.debug(f"LRCLIB /{endpoint} lookup skipped ({e})")
    return None


def fetch_genius_lyrics(title: str, artist: str) -> Optional[Dict[str, Any]]:
    """Queries Genius public search API and scrapes canonical lyrics + [Section] headers."""
    clean_t = _strip_feat(title)
    clean_a = _strip_feat(artist)
    if not clean_t:
        return None

    queries = []
    if clean_a:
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
    t_tokens = set(re.findall(r"[a-z0-9]+", clean_t.lower()))

    for q_str in queries:
        try:
            q = urllib.parse.urlencode({"q": q_str})
            search_url = f"https://genius.com/api/search/multi?{q}"
            req = urllib.request.Request(search_url, headers=ua_headers)
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="ignore"))

            sections = payload.get("response", {}).get("sections", [])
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
                    cand_tokens = set(re.findall(r"[a-z0-9]+", cand_title.lower()))
                    if t_tokens and not (t_tokens & cand_tokens):
                        continue
                    song_url = cand_url
                    matched_title = cand_title or clean_t
                    matched_artist = cand_artist or clean_a
                    break
                if song_url:
                    break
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
        raw_lines = [l.strip() for l in "".join(parser.parts).splitlines() if l.strip()]
        if not raw_lines:
            return None

        structured_lines = []
        cur_sec = "verse"
        cur_header = "Verse"
        for line in raw_lines:
            if line.startswith("[") and line.endswith("]"):
                cur_header = line.strip("[]").strip()
                hl = cur_header.lower()
                if "chorus" in hl or "hook" in hl or "refrain" in hl:
                    cur_sec = "chorus"
                elif "verse" in hl:
                    cur_sec = "verse"
                elif "bridge" in hl or "pre-chorus" in hl or "interlude" in hl or "breakdown" in hl:
                    cur_sec = "bridge"
                elif "intro" in hl:
                    cur_sec = "intro"
                elif "outro" in hl:
                    cur_sec = "outro"
                else:
                    cur_sec = "verse"
            else:
                structured_lines.append({
                    "text": line,
                    "section_type": cur_sec,
                    "header": cur_header,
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


def align_ground_truth_lyrics(
    vocals_wav_path: Path,
    mouth_envelope: list,
    structured_lines: List[Dict[str, Any]],
    fps: int = 50,
) -> list:
    """Aligns canonical ground-truth lyric lines (from Genius/LRCLIB) to isolated vocals using
    active-vocal bounded MMS_FA CTC forced alignment and coalesces short half-bar lines into
    coherent 1-2 bar musical phrase blocks.
    """
    logger.info(f"Running MMS_FA ground-truth forced alignment ({len(structured_lines)} canonical lines)...")
    y_16k, _ = librosa.load(str(vocals_wav_path), sr=16000, mono=True)
    if len(y_16k) == 0:
        return []
    y_16k = np.ascontiguousarray(y_16k, dtype=np.float32)
    y_16k = y_16k / (np.max(np.abs(y_16k)) + 1e-6)
    total_dur = len(y_16k) / 16000.0

    # Expand very long multi-clause spoken lines (> 16 words with commas, e.g., spoken prayers/outros)
    expanded_lines: List[Dict[str, Any]] = []
    for item in structured_lines:
        txt = str(item.get("text") or "").strip()
        if len(txt.split()) > 16 and "," in txt:
            clauses = [c.strip() for c in txt.split(",") if c.strip()]
            for c in clauses:
                expanded_lines.append({
                    "text": c,
                    "section_type": item.get("section_type", "verse"),
                    "header": item.get("header", "Verse"),
                })
        else:
            expanded_lines.append(dict(item))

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

    bundle = torchaudio.pipelines.MMS_FA
    fa_model = bundle.get_model().to("cpu")
    tokenizer = bundle.get_tokenizer()
    aligner = bundle.get_aligner()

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
    }
    all_clean_words: List[str] = []
    word_meta: List[Tuple[int, str]] = []

    for l_idx, item in enumerate(expanded_lines):
        main_text = re.sub(r"\([^)]*\)", "", item["text"]).strip()
        if not main_text:
            main_text = item["text"]
        for rw in main_text.split():
            w_sub = num_map.get(rw.strip(".,!?;:\"'"), rw)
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
            "start_sec": round(st, 2),
            "end_sec": round(en, 2),
            "duration": round(en - st, 2),
            "words": wlist,
        })

    # Coalesce short consecutive half-bar lines (< 2.3s) in the same section when gap < 0.85s and merged dur <= 5.5s
    coalesced: List[Dict[str, Any]] = []
    for line in aligned_lines:
        if not coalesced:
            coalesced.append(dict(line))
            continue
        prev = coalesced[-1]
        gap = line["start_sec"] - prev["end_sec"]
        combined_dur = line["end_sec"] - prev["start_sec"]
        if (
            prev["section_type"] == line["section_type"]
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
