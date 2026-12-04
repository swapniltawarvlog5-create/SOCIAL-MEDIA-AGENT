import asyncio
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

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


def _get_audio_duration(audio_path: Path) -> float:
    out = subprocess.check_output(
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
    return float(out)


def _write_estimated_srt(script_text: str, total_dur: float, srt_path: Path, words_per_cue: int = 3) -> None:
    """Create punchy 3-word Reels-style SRT captions synced across the audio duration."""
    words = script_text.split()
    chunks = [" ".join(words[i : i + words_per_cue]) for i in range(0, len(words), words_per_cue)]
    if not chunks:
        return
    step = total_dur / len(chunks)
    cues = []
    for idx, chunk in enumerate(chunks, 1):
        start = (idx - 1) * step
        end = idx * step
        cues.append(f"{idx}\n{_format_srt_time(start)} --> {_format_srt_time(end)}\n{chunk}\n")
    srt_path.write_text("\n".join(cues), encoding="utf-8")


def _split_sentences(text: str, max_chars: int = 220) -> List[str]:
    parts = [p.strip() for p in re.split(r"(?<=[।.!?])\s+", text.strip()) if p.strip()]
    chunks: List[str] = []
    buf = ""
    for part in parts:
        if len(buf) + len(part) + 1 <= max_chars:
            buf = f"{buf} {part}".strip()
        else:
            if buf:
                chunks.append(buf)
            buf = part
    if buf:
        chunks.append(buf)
    return chunks or [text.strip()]


def _clone_voice_chatterbox(
    script_text: str,
    ref_voice_path: Path,
    audio_path: Path,
    srt_path: Path,
) -> bool:
    """Clone user's Hindi voice via free ResembleAI Chatterbox Multilingual Hindi Space."""
    try:
        from gradio_client import Client, handle_file
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "gradio_client"])
        from gradio_client import Client, handle_file

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    spaces_to_try = [
        ("ResembleAI/Chatterbox-Multilingual-TTS-hi", "hi"),
        ("ResembleAI/Chatterbox-Multilingual-TTS", "hi"),
    ]

    work_dir = audio_path.parent / "voice_chunks"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    sentences = _split_sentences(script_text, max_chars=210)
    print(f"[VoiceClone] Cloning your voice from {ref_voice_path.name} ({len(sentences)} segments)...")

    for space_id, lang_code in spaces_to_try:
        try:
            client = Client(space_id, token=hf_token) if hf_token else Client(space_id)
            seg_files: List[Path] = []
            for idx, seg_text in enumerate(sentences):
                try:
                    # Try standard Chatterbox Multilingual Space signature
                    res = client.predict(
                        text_input=seg_text,
                        language_id=lang_code,
                        audio_prompt_path_input=handle_file(str(ref_voice_path)),
                        exaggeration_input=0.5,
                        temperature_input=0.75,
                        seed_num_input=0,
                        cfgw_input=0.5,
                        api_name="/generate_tts_audio",
                    )
                except Exception:
                    # Fallback positional call for single-language Hindi Space
                    res = client.predict(
                        seg_text,
                        handle_file(str(ref_voice_path)),
                        0.5,
                        0.5,
                        api_name="/generate",
                    )

                out_file = Path(res[0] if isinstance(res, (list, tuple)) else res)
                if not out_file.exists():
                    raise RuntimeError(f"Chatterbox returned missing audio file: {out_file}")
                seg_wav = work_dir / f"seg_{idx:02d}.wav"
                shutil.copy(out_file, seg_wav)
                seg_files.append(seg_wav)

            # Concatenate cloned segments cleanly into MP3
            concat_txt = work_dir / "concat_audio.txt"
            concat_txt.write_text(
                "\n".join(f"file '{p.resolve().as_posix()}'" for p in seg_files) + "\n",
                encoding="utf-8",
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_txt),
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "192k",
                    str(audio_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            total_dur = _get_audio_duration(audio_path)
            _write_estimated_srt(script_text, total_dur, srt_path, words_per_cue=3)
            print(f"[VoiceClone] Success using {space_id}! Duration: {total_dur:.1f}s")
            return True
        except Exception as exc:
            print(f"[VoiceClone] Space {space_id} unavailable ({exc}), trying next...")

    return False


async def _generate_edge_async(
    script_text: str,
    voice: str,
    rate: str,
    audio_path: Path,
    srt_path: Path,
) -> None:
    communicate = edge_tts.Communicate(script_text, voice=voice, rate=rate)
    word_timings: List[Tuple[float, float, str]] = []
    with open(audio_path, "wb") as audio_file:
        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                audio_file.write(chunk["data"])
            elif ctype == "WordBoundary":
                start_s = chunk["offset"] / 10_000_000.0
                dur_s = chunk["duration"] / 10_000_000.0
                word_timings.append((start_s, start_s + dur_s, chunk["text"]))

    if word_timings:
        cues = []
        idx = 1
        for i in range(0, len(word_timings), 3):
            grp = word_timings[i : i + 3]
            start = grp[0][0]
            end = max(start + 0.3, grp[-1][1])
            text = " ".join(w[2] for w in grp).strip()
            if text:
                cues.append(f"{idx}\n{_format_srt_time(start)} --> {_format_srt_time(end)}\n{text}\n")
                idx += 1
        srt_path.write_text("\n".join(cues), encoding="utf-8")
    else:
        _write_estimated_srt(script_text, _get_audio_duration(audio_path), srt_path, words_per_cue=3)


def _fallback_gtts(script_text: str, voice: str, audio_path: Path, srt_path: Path) -> None:
    print("[TTS] Using free gTTS fallback...")
    try:
        from gtts import gTTS
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "gTTS"])
        from gtts import gTTS

    lang = "mr" if voice.lower().startswith("mr") else "hi"
    tts = gTTS(text=script_text, lang=lang, slow=False)
    tts.save(str(audio_path))
    _write_estimated_srt(script_text, _get_audio_duration(audio_path), srt_path, words_per_cue=3)


def generate_voice_and_captions(
    script_text: str,
    voice: str,
    rate: str,
    audio_path: Path,
    srt_path: Path,
    ref_voice_path: Optional[Path] = None,
) -> None:
    audio_path.parent.mkdir(parents=True, exist_ok=True)

    # Priority 1: User's own cloned voice if assets/my_voice.wav (or .mp3) exists
    if ref_voice_path and ref_voice_path.exists():
        if _clone_voice_chatterbox(script_text, ref_voice_path, audio_path, srt_path):
            return
        print("[VoiceClone] Falling back to edge-tts/gTTS so daily run never fails.")

    # Priority 2: edge-tts
    for attempt in range(2):
        try:
            asyncio.run(_generate_edge_async(script_text, voice, rate, audio_path, srt_path))
            if audio_path.exists() and audio_path.stat().st_size > 1000:
                print("[TTS] Generated voiceover with edge-tts.")
                return
        except Exception as exc:
            print(f"[TTS] edge-tts attempt {attempt + 1} failed: {exc}")
            time.sleep(2)

    # Priority 3: gTTS fallback
    _fallback_gtts(script_text, voice, audio_path, srt_path)
    if not audio_path.exists() or audio_path.stat().st_size == 0:
        raise RuntimeError("All TTS engines failed to generate audio.")
