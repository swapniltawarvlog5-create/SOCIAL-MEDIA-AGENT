import asyncio
import os
import shutil
import subprocess
import sys
import time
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
    words_per_cue: int = 3,
) -> int:
    """Sync 3-word Hinglish captions to the exact audio duration of this sentence."""
    words = caption_text.split()
    groups = [" ".join(words[i : i + words_per_cue]) for i in range(0, len(words), words_per_cue)]
    if not groups:
        return start_idx
    weights = [max(3, len(g.replace(" ", ""))) for g in groups]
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


def _call_chatterbox_space(client, space_id: str, text: str, ref_voice_path: Path, lang_code: str = "hi") -> Path:
    from gradio_client import handle_file

    # Verified primary call for ResembleAI/Chatterbox-Multilingual-TTS
    if space_id == "ResembleAI/Chatterbox-Multilingual-TTS":
        res = client.predict(
            text_input=text,
            language_id=lang_code,
            audio_prompt_path_input=handle_file(str(ref_voice_path)),
            api_name="/generate_tts_audio",
        )
        return Path(res[0] if isinstance(res, (list, tuple)) else res)

    # Dynamic endpoint discovery for single-language Hindi Space
    api_info = client.view_api(return_format="dict")
    named = api_info.get("named_endpoints", {})
    for ep_name, ep_spec in named.items():
        params = ep_spec.get("parameters", [])
        kwargs = {}
        has_text = False
        has_audio = False
        for p in params:
            pname = p.get("parameter_name") or ""
            comp = (p.get("component") or "").lower()
            if "text" in pname.lower() or comp == "textbox":
                if not has_text:
                    kwargs[pname] = text
                    has_text = True
            elif "audio" in pname.lower() or comp == "audio":
                if not has_audio:
                    kwargs[pname] = handle_file(str(ref_voice_path))
                    has_audio = True
            elif "lang" in pname.lower():
                kwargs[pname] = lang_code
            elif p.get("parameter_has_default"):
                kwargs[pname] = p.get("parameter_default")
        if has_text and has_audio:
            res = client.predict(**kwargs, api_name=ep_name)
            return Path(res[0] if isinstance(res, (list, tuple)) else res)

    raise RuntimeError(f"No matching TTS endpoint found in {space_id}. Endpoints: {list(named.keys())}")


def _clone_voice_chatterbox(
    sentences: List[Dict[str, str]],
    ref_voice_path: Path,
    audio_path: Path,
    srt_path: Path,
) -> bool:
    try:
        from gradio_client import Client
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "gradio_client"])
        from gradio_client import Client

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    # Put ResembleAI/Chatterbox-Multilingual-TTS first (verified /generate_tts_audio signature)
    spaces_to_try = [
        "ResembleAI/Chatterbox-Multilingual-TTS",
        "ResembleAI/Chatterbox-Multilingual-TTS-hi",
    ]

    work_dir = audio_path.parent / "voice_chunks"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    print(f"[VoiceClone] Cloning your voice from {ref_voice_path.name} ({len(sentences)} sentences)...")

    for space_id in spaces_to_try:
        try:
            client = Client(space_id, token=hf_token) if hf_token else Client(space_id)
            seg_files: List[Path] = []
            cues: List[str] = []
            cue_idx = 1
            timeline = 0.0

            for idx, item in enumerate(sentences):
                hi_text = item.get("hi", "").strip()
                cap_text = item.get("hinglish", hi_text).strip()
                if not hi_text:
                    continue
                out_file = _call_chatterbox_space(client, space_id, hi_text, ref_voice_path, lang_code="hi")
                if not out_file.exists():
                    raise RuntimeError(f"Missing output audio from {space_id}")
                seg_wav = work_dir / f"seg_{idx:02d}.wav"
                shutil.copy(out_file, seg_wav)
                seg_dur = _get_audio_duration(seg_wav)
                cue_idx = _append_weighted_cues(cues, cue_idx, cap_text, timeline, seg_dur)
                timeline += seg_dur
                seg_files.append(seg_wav)
                print(f"[VoiceClone] Sentence {idx + 1}/{len(sentences)} cloned ({seg_dur:.1f}s)")

            _concat_audio_segments(seg_files, audio_path)
            srt_path.write_text("\n".join(cues), encoding="utf-8")
            print(f"[VoiceClone] SUCCESS using {space_id}! Total duration: {timeline:.1f}s")
            return True
        except Exception as exc:
            print(f"[VoiceClone] Space {space_id} failed ({exc}), trying next...")

    return False


async def _edge_sentence_async(text: str, voice: str, rate: str, out_mp3: Path) -> None:
    communicate = edge_tts.Communicate(text, voice=voice, rate=rate)
    await communicate.save(str(out_mp3))


def _generate_edge_or_gtts_synced(
    sentences: List[Dict[str, str]],
    voice: str,
    rate: str,
    audio_path: Path,
    srt_path: Path,
) -> None:
    work_dir = audio_path.parent / "tts_chunks"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    # Try sentence-by-sentence edge-tts first
    try:
        seg_files: List[Path] = []
        cues: List[str] = []
        cue_idx = 1
        timeline = 0.0
        for idx, item in enumerate(sentences):
            hi_text = item.get("hi", "").strip()
            cap_text = item.get("hinglish", hi_text).strip()
            if not hi_text:
                continue
            seg_mp3 = work_dir / f"edge_{idx:02d}.mp3"
            asyncio.run(_edge_sentence_async(hi_text, voice, rate, seg_mp3))
            seg_dur = _get_audio_duration(seg_mp3)
            cue_idx = _append_weighted_cues(cues, cue_idx, cap_text, timeline, seg_dur)
            timeline += seg_dur
            seg_files.append(seg_mp3)
        _concat_audio_segments(seg_files, audio_path)
        srt_path.write_text("\n".join(cues), encoding="utf-8")
        print("[TTS] Generated sentence-synced voiceover with edge-tts.")
        return
    except Exception as exc:
        print(f"[TTS] edge-tts unavailable ({exc}), switching to sentence-synced gTTS...")

    try:
        from gtts import gTTS
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "gTTS"])
        from gtts import gTTS

    lang = "mr" if voice.lower().startswith("mr") else "hi"
    seg_files = []
    cues = []
    cue_idx = 1
    timeline = 0.0
    for idx, item in enumerate(sentences):
        hi_text = item.get("hi", "").strip()
        cap_text = item.get("hinglish", hi_text).strip()
        if not hi_text:
            continue
        seg_mp3 = work_dir / f"gtts_{idx:02d}.mp3"
        gTTS(text=hi_text, lang=lang, slow=False).save(str(seg_mp3))
        seg_dur = _get_audio_duration(seg_mp3)
        cue_idx = _append_weighted_cues(cues, cue_idx, cap_text, timeline, seg_dur)
        timeline += seg_dur
        seg_files.append(seg_mp3)

    _concat_audio_segments(seg_files, audio_path)
    srt_path.write_text("\n".join(cues), encoding="utf-8")
    print("[TTS] Generated sentence-synced voiceover with gTTS.")


def generate_voice_and_captions(
    sentences: List[Dict[str, str]],
    voice: str,
    rate: str,
    audio_path: Path,
    srt_path: Path,
    ref_voice_path: Optional[Path] = None,
) -> None:
    audio_path.parent.mkdir(parents=True, exist_ok=True)

    if ref_voice_path and ref_voice_path.exists():
        if _clone_voice_chatterbox(sentences, ref_voice_path, audio_path, srt_path):
            return
        print("[VoiceClone] Falling back to synced edge-tts/gTTS so daily run never fails.")

    _generate_edge_or_gtts_synced(sentences, voice, rate, audio_path, srt_path)
