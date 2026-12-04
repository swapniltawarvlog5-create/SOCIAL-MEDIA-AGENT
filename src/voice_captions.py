import asyncio
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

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


def _append_weighted_cues(
    cues: List[str],
    start_idx: int,
    caption_text: str,
    seg_start: float,
    seg_dur: float,
    words_per_cue: int = 6,
) -> int:
    """For 16:9 widescreen, 6-word subtitle lines read cleanly like a documentary."""
    words = caption_text.split()
    groups = [" ".join(words[i : i + words_per_cue]) for i in range(0, len(words), words_per_cue)]
    if not groups:
        return start_idx
    weights = [max(4, len(g.replace(" ", ""))) for g in groups]
    total_w = sum(weights)
    cursor = seg_start
    idx = start_idx
    for grp, w in zip(groups, weights):
        dur = seg_dur * (w / total_w)
        end = cursor + dur
        cues.append(f"{idx}\n{_format_srt_time(cursor)} --> {_format_srt_time(end)}\n{grp}\n")
        cursor = end
        idx += 1
    return idx


def _concat_audio_segments(seg_files: List[Path], audio_path: Path) -> None:
    concat_txt = seg_files[0].parent / "concat_audio.txt"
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


def _group_into_char_batches(sentences: List[Dict[str, str]], max_chars: int = 270) -> List[List[Dict[str, str]]]:
    batches: List[List[Dict[str, str]]] = []
    cur: List[Dict[str, str]] = []
    cur_len = 0
    for s in sentences:
        t = s.get("hi", "").strip()
        if cur and cur_len + len(t) + 1 > max_chars:
            batches.append(cur)
            cur = [s]
            cur_len = len(t)
        else:
            cur.append(s)
            cur_len += len(t) + 1
    if cur:
        batches.append(cur)
    return batches


def _call_chatterbox(client, space_id: str, text: str, ref_voice_path: Path, lang_code: str = "hi") -> Path:
    from gradio_client import handle_file

    if space_id == "ResembleAI/Chatterbox-Multilingual-TTS":
        res = client.predict(
            text_input=text,
            language_id=lang_code,
            audio_prompt_path_input=handle_file(str(ref_voice_path)),
            api_name="/generate_tts_audio",
        )
        return Path(res[0] if isinstance(res, (list, tuple)) else res)

    res = client.predict(
        text_input=text,
        audio_prompt_path_input=handle_file(str(ref_voice_path)),
        api_name="/generate_tts_audio",
    )
    return Path(res[0] if isinstance(res, (list, tuple)) else res)


def _clone_voice_batched(
    sentences: List[Dict[str, str]],
    ref_voice_path: Path,
    audio_path: Path,
    srt_path: Path,
    words_per_cue: int,
) -> Optional[List[float]]:
    try:
        from gradio_client import Client
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "gradio_client"])
        from gradio_client import Client

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    spaces = [
        "ResembleAI/Chatterbox-Multilingual-TTS",
        "ResembleAI/Chatterbox-Multilingual-TTS-hi",
    ]
    work_dir = audio_path.parent / "voice_chunks"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    batches = _group_into_char_batches(sentences, max_chars=270)
    print(f"[VoiceClone] Cloning long documentary in {len(batches)} optimized batches...")

    for space_id in spaces:
        try:
            client = Client(space_id, token=hf_token) if hf_token else Client(space_id)
            batch_wavs: List[Path] = []
            scene_durations: List[float] = []
            cues: List[str] = []
            cue_idx = 1
            timeline = 0.0

            for b_idx, batch in enumerate(batches):
                hi_joined = " ".join(s.get("hi", "").strip() for s in batch)
                out_file = _call_chatterbox(client, space_id, hi_joined, ref_voice_path, lang_code="hi")
                if not out_file.exists():
                    raise RuntimeError(f"Missing audio from {space_id}")
                wav_path = work_dir / f"batch_{b_idx:02d}.wav"
                shutil.copy(out_file, wav_path)
                batch_dur = _get_audio_duration(wav_path)
                batch_wavs.append(wav_path)
                print(f"[VoiceClone] Batch {b_idx + 1}/{len(batches)} cloned ({batch_dur:.1f}s)")

                char_weights = [max(5, len(s.get("hi", ""))) for s in batch]
                total_chars = sum(char_weights)
                for s, cw in zip(batch, char_weights):
                    s_dur = batch_dur * (cw / total_chars)
                    scene_durations.append(s_dur)
                    cap_text = s.get("hinglish", s.get("hi", "")).strip()
                    cue_idx = _append_weighted_cues(cues, cue_idx, cap_text, timeline, s_dur, words_per_cue=words_per_cue)
                    timeline += s_dur

            _concat_audio_segments(batch_wavs, audio_path)
            srt_path.write_text("\n".join(cues), encoding="utf-8")
            print(f"[VoiceClone] SUCCESS using {space_id}! Total duration: {timeline:.1f}s")
            return scene_durations
        except Exception as exc:
            print(f"[VoiceClone] Space {space_id} failed ({exc}), trying next...")

    return None


async def _edge_sentence_async(text: str, voice: str, rate: str, out_mp3: Path) -> None:
    await edge_tts.Communicate(text, voice=voice, rate=rate).save(str(out_mp3))


def _fallback_tts_per_scene(
    sentences: List[Dict[str, str]],
    voice: str,
    rate: str,
    audio_path: Path,
    srt_path: Path,
    words_per_cue: int,
) -> List[float]:
    work_dir = audio_path.parent / "tts_chunks"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        seg_files: List[Path] = []
        scene_durations: List[float] = []
        cues: List[str] = []
        cue_idx = 1
        timeline = 0.0
        for idx, item in enumerate(sentences):
            hi_text = item.get("hi", "").strip()
            cap_text = item.get("hinglish", hi_text).strip()
            seg_mp3 = work_dir / f"edge_{idx:02d}.mp3"
            asyncio.run(_edge_sentence_async(hi_text, voice, rate, seg_mp3))
            dur = _get_audio_duration(seg_mp3)
            scene_durations.append(dur)
            cue_idx = _append_weighted_cues(cues, cue_idx, cap_text, timeline, dur, words_per_cue=words_per_cue)
            timeline += dur
            seg_files.append(seg_mp3)
        _concat_audio_segments(seg_files, audio_path)
        srt_path.write_text("\n".join(cues), encoding="utf-8")
        print(f"[TTS] Generated scene-synced voiceover with edge-tts ({timeline:.1f}s).")
        return scene_durations
    except Exception as exc:
        print(f"[TTS] edge-tts unavailable ({exc}), using scene-synced gTTS...")

    try:
        from gtts import gTTS
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "gTTS"])
        from gtts import gTTS

    lang = "mr" if voice.lower().startswith("mr") else "hi"
    seg_files = []
    scene_durations = []
    cues = []
    cue_idx = 1
    timeline = 0.0
    for idx, item in enumerate(sentences):
        hi_text = item.get("hi", "").strip()
        cap_text = item.get("hinglish", hi_text).strip()
        seg_mp3 = work_dir / f"gtts_{idx:02d}.mp3"
        gTTS(text=hi_text, lang=lang, slow=False).save(str(seg_mp3))
        dur = _get_audio_duration(seg_mp3)
        scene_durations.append(dur)
        cue_idx = _append_weighted_cues(cues, cue_idx, cap_text, timeline, dur, words_per_cue=words_per_cue)
        timeline += dur
        seg_files.append(seg_mp3)

    _concat_audio_segments(seg_files, audio_path)
    srt_path.write_text("\n".join(cues), encoding="utf-8")
    print(f"[TTS] Generated scene-synced voiceover with gTTS ({timeline:.1f}s).")
    return scene_durations


def generate_voice_and_captions(
    sentences: List[Dict[str, str]],
    voice: str,
    rate: str,
    audio_path: Path,
    srt_path: Path,
    ref_voice_path: Optional[Path] = None,
    is_long: bool = True,
) -> List[float]:
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    wpc = 6 if is_long else 3
    if ref_voice_path and ref_voice_path.exists():
        durs = _clone_voice_batched(sentences, ref_voice_path, audio_path, srt_path, words_per_cue=wpc)
        if durs:
            return durs
        print("[VoiceClone] Falling back to synced edge-tts/gTTS.")
    return _fallback_tts_per_scene(sentences, voice, rate, audio_path, srt_path, words_per_cue=wpc)
