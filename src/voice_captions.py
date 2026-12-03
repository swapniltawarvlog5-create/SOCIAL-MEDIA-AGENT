import asyncio
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Tuple

import edge_tts


def _format_srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    hours = ms // 3_600_000
    ms %= 3_600_000
    minutes = ms // 60_000
    ms %= 60_000
    secs = ms // 1000
    ms %= 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _build_chunked_srt(words: List[Tuple[float, float, str]], max_words: int = 4) -> str:
    if not words:
        return ""
    cues = []
    idx = 1
    i = 0
    while i < len(words):
        chunk = words[i : i + max_words]
        start = chunk[0][0]
        end = chunk[-1][1]
        if end <= start:
            end = start + 0.35
        text = " ".join(w[2] for w in chunk).strip()
        if text:
            cues.append(f"{idx}\n{_format_srt_time(start)} --> {_format_srt_time(end)}\n{text}\n")
            idx += 1
        i += max_words
    return "\n".join(cues)


async def _generate_edge_async(
    script_text: str,
    voice: str,
    rate: str,
    audio_path: Path,
    srt_path: Path,
) -> None:
    communicate = edge_tts.Communicate(script_text, voice=voice, rate=rate)
    word_timings: List[Tuple[float, float, str]] = []
    submaker = edge_tts.SubMaker()

    with open(audio_path, "wb") as audio_file:
        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                audio_file.write(chunk["data"])
            elif ctype == "WordBoundary":
                start_s = chunk["offset"] / 10_000_000.0
                dur_s = chunk["duration"] / 10_000_000.0
                word_timings.append((start_s, start_s + dur_s, chunk["text"]))
                try:
                    submaker.feed(chunk)
                except Exception:
                    pass

    if word_timings:
        srt_path.write_text(_build_chunked_srt(word_timings, max_words=4), encoding="utf-8")
    else:
        try:
            srt_path.write_text(submaker.get_srt(), encoding="utf-8")
        except Exception:
            pass


def _fallback_gtts(script_text: str, voice: str, audio_path: Path, srt_path: Path) -> None:
    print("[TTS] edge-tts rate-limited on runner IP. Using free gTTS fallback...")
    try:
        from gtts import gTTS
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "gTTS"])
        from gtts import gTTS

    lang = "mr" if voice.lower().startswith("mr") else "hi"
    tts = gTTS(text=script_text, lang=lang, slow=False)
    tts.save(str(audio_path))

    dur_out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        text=True,
    ).strip()
    total_dur = float(dur_out)
    words = script_text.split()
    chunks = [" ".join(words[i : i + 4]) for i in range(0, len(words), 4)]
    if chunks:
        step = total_dur / len(chunks)
        cues = []
        for idx, chunk in enumerate(chunks, 1):
            cues.append(f"{idx}\n{_format_srt_time((idx - 1) * step)} --> {_format_srt_time(idx * step)}\n{chunk}\n")
        srt_path.write_text("\n".join(cues), encoding="utf-8")


def generate_voice_and_captions(
    script_text: str,
    voice: str,
    rate: str,
    audio_path: Path,
    srt_path: Path,
) -> None:
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(2):
        try:
            asyncio.run(_generate_edge_async(script_text, voice, rate, audio_path, srt_path))
            if audio_path.exists() and audio_path.stat().st_size > 1000:
                print("[TTS] Generated voiceover with edge-tts.")
                return
        except Exception as exc:
            print(f"[TTS] edge-tts attempt {attempt + 1} failed: {exc}")
            time.sleep(2)

    _fallback_gtts(script_text, voice, audio_path, srt_path)
    if not audio_path.exists() or audio_path.stat().st_size == 0:
        raise RuntimeError("Both edge-tts and gTTS fallback failed to generate audio.")
