import math
import os
import subprocess
from pathlib import Path
from typing import List, Optional

import requests


def get_media_duration(media_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    return float(out)


def fetch_pexels_clips(keywords: List[str], clips_dir: Path, max_clips: int = 5) -> List[Path]:
    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("PEXELS_API_KEY environment variable is missing.")

    clips_dir.mkdir(parents=True, exist_ok=True)
    headers = {"Authorization": api_key}
    downloaded: List[Path] = []
    seen_ids = set()

    for idx, kw in enumerate(keywords[:max_clips]):
        params = {
            "query": kw,
            "orientation": "portrait",
            "per_page": 5,
            "size": "medium",
        }
        try:
            resp = requests.get(
                "https://api.pexels.com/videos/search",
                headers=headers,
                params=params,
                timeout=30,
            )
            if resp.status_code != 200:
                print(f"[Pexels] Warning for '{kw}': HTTP {resp.status_code}")
                continue

            videos = resp.json().get("videos", [])
            chosen_url = None
            chosen_id = None
            for vid in videos:
                if vid["id"] in seen_ids:
                    continue
                files = vid.get("video_files", [])
                # Prefer HD mp4 around 720p-1080p
                mp4s = [f for f in files if f.get("file_type") == "video/mp4" and f.get("link")]
                mp4s.sort(key=lambda f: abs((f.get("height") or 0) - 1280))
                if mp4s:
                    chosen_url = mp4s[0]["link"]
                    chosen_id = vid["id"]
                    break

            if not chosen_url:
                continue

            out_file = clips_dir / f"clip_{idx:02d}.mp4"
            with requests.get(chosen_url, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(out_file, "wb") as f:
                    for chunk in r.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)
            seen_ids.add(chosen_id)
            downloaded.append(out_file)
            print(f"[Pexels] Downloaded clip for '{kw}' -> {out_file.name}")
        except Exception as exc:
            print(f"[Pexels] Failed for '{kw}': {exc}")

    return downloaded


def create_fallback_clip(output_path: Path, duration: float, color: str = "0x111827") -> Path:
    """Create a clean dark vertical fallback clip if stock download fails."""
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s=1080x1920:r=30:d={duration:.2f}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(output_path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return output_path


def _normalize_clip(src: Path, dst: Path, segment_duration: float) -> None:
    """Scale & center-crop any clip to 1080x1920 30fps, looping if shorter than needed."""
    cmd = [
        "ffmpeg",
        "-y",
        "-stream_loop",
        "-1",
        "-i",
        str(src),
        "-t",
        f"{segment_duration:.2f}",
        "-vf",
        (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,fps=30,format=yuv420p,"
            "eq=brightness=-0.06:contrast=1.05"
        ),
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        str(dst),
    ]
    subprocess.run(cmd, check=True)


def build_final_video(
    clip_paths: List[Path],
    audio_path: Path,
    srt_path: Path,
    output_path: Path,
    work_dir: Path,
    bgm_path: Optional[Path] = None,
    bgm_volume: float = 0.12,
    subtitle_font: str = "Noto Sans Devanagari",
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    audio_dur = get_media_duration(audio_path) + 0.5
    if not clip_paths:
        fb = create_fallback_clip(work_dir / "fallback.mp4", audio_dur)
        clip_paths = [fb]

    seg_dur = max(3.0, math.ceil((audio_dur / len(clip_paths)) * 10) / 10.0)
    norm_files: List[Path] = []
    for idx, clip in enumerate(clip_paths):
        norm_out = work_dir / f"norm_{idx:02d}.mp4"
        _normalize_clip(clip, norm_out, seg_dur)
        norm_files.append(norm_out)

    concat_list = work_dir / "concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in norm_files) + "\n",
        encoding="utf-8",
    )

    merged_video = work_dir / "merged_visuals.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-t",
            f"{audio_dur:.2f}",
            "-c",
            "copy",
            str(merged_video),
        ],
        check=True,
    )

    # Run FFmpeg with cwd=srt_path.parent and basename only so special chars (:, =, spaces) never break subtitles filter
    srt_name = srt_path.name
    subtitle_style = (
        f"FontName={subtitle_font},FontSize=15,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,BackColour=&H80000000,BorderStyle=1,Outline=2,"
        "Shadow=1,Alignment=2,MarginV=55,Bold=1"
    )
    vf_filter = f"subtitles=filename={srt_name}:force_style='{subtitle_style}'"

    if bgm_path and bgm_path.exists():
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(merged_video.resolve()),
            "-i",
            str(audio_path.resolve()),
            "-stream_loop",
            "-1",
            "-i",
            str(bgm_path.resolve()),
            "-vf",
            vf_filter,
            "-filter_complex",
            f"[2:a]volume={bgm_volume}[bgm];[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]",
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "21",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_path.resolve()),
        ]
    else:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(merged_video.resolve()),
            "-i",
            str(audio_path.resolve()),
            "-vf",
            vf_filter,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "21",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_path.resolve()),
        ]

    subprocess.run(cmd, check=True, cwd=str(srt_path.resolve().parent))
    return output_path
