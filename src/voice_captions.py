import asyncio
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
    """Group word timestamps into punchy 3-4 word Reels-style subtitle cues."""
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


async def _generate_async(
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
        srt_text = _build_chunked_srt(word_timings, max_words=4)
        srt_path.write_text(srt_text, encoding="utf-8")
    else:
        # Fallback if WordBoundary events are not returned for a voice
        try:
            srt_path.write_text(submaker.get_srt(), encoding="utf-8")
        except Exception:
            srt_path.write_text("1\n00:00:00,000 --> 00:00:05,000\n" + script_text[:80] + "\n", encoding="utf-8")


def generate_voice_and_captions(
    script_text: str,
    voice: str,
    rate: str,
    audio_path: Path,
    srt_path: Path,
) -> None:
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    asyncio.run(_generate_async(script_text, voice, rate, audio_path, srt_path))
    if not audio_path.exists() or audio_path.stat().st_size == 0:
        raise RuntimeError("edge-tts failed to generate audio file.")
