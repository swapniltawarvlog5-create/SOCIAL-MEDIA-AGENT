import math
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import List, Optional

import requests


def get_media_duration(media_path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        text=True,
    ).strip()
    return float(out)


def fetch_pexels_clips(keywords: List[str], clips_dir: Path, max_clips: int = 8) -> List[Path]:
    """Fetch fast-paced HD stock clips from Pixabay (using PIXABAY_API_KEY or PEXELS_API_KEY)."""
    api_key = (os.getenv("PIXABAY_API_KEY") or os.getenv("PEXELS_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("PIXABAY_API_KEY / PEXELS_API_KEY environment variable is missing.")

    clips_dir.mkdir(parents=True, exist_ok=True)
    downloaded: List[Path] = []
    seen_ids = set()

    # Expand search queries if fewer than max_clips
    search_list = list(keywords)
    if len(search_list) < max_clips:
        search_list += ["technology", "smartphone", "city night", "security"]

    for idx, kw in enumerate(search_list[:max_clips]):
        params = {"key": api_key, "q": kw, "per_page": 6, "safesearch": "true"}
        try:
            resp = requests.get("https://pixabay.com/api/videos/", params=params, timeout=30)
            if resp.status_code != 200:
                continue
            hits = resp.json().get("hits", [])
            chosen_url, chosen_id = None, None
            for hit in hits:
                if hit["id"] in seen_ids:
                    continue
                vids = hit.get("videos", {})
                for quality in ("medium", "large", "small"):
                    url = vids.get(quality, {}).get("url")
                    if url:
                        chosen_url, chosen_id = url, hit["id"]
                        break
                if chosen_url:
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
            print(f"[Pixabay] Downloaded clip for '{kw}' -> {out_file.name}")
        except Exception as exc:
            print(f"[Pixabay] Failed for '{kw}': {exc}")

    return downloaded


def create_fallback_clip(output_path: Path, duration: float, color: str = "0x0f172a") -> Path:
    subprocess.run(
        [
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
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return output_path


def _find_font_path() -> Optional[str]:
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    return None


def _create_overlay_pngs(
    work_dir: Path,
    hook_title: str,
    watermark_text: str,
) -> tuple[Path, Path]:
    """Generate transparent 1080x1920 PNG overlays: (1) 3-sec Hook Banner, (2) Persistent Watermark & Gradient."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "pillow"])
        from PIL import Image, ImageDraw, ImageFont

    font_path = _find_font_path()
    title_font = ImageFont.truetype(font_path, 54) if font_path else ImageFont.load_default()
    wm_font = ImageFont.truetype(font_path, 34) if font_path else ImageFont.load_default()

    # 1. Persistent cinematic vignette + channel watermark overlay
    wm_img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    wm_draw = ImageDraw.Draw(wm_img)
    # Subtle top & bottom dark gradient bands for readability
    for y in range(280):
        alpha = int(145 * (1 - y / 280))
        wm_draw.line([(0, y), (1080, y)], fill=(0, 0, 0, alpha))
    for y in range(420):
        alpha = int(175 * (y / 420))
        wm_draw.line([(0, 1500 + y), (1080, 1500 + y)], fill=(0, 0, 0, alpha))

    # Top-left pill badge for channel watermark
    wm_label = watermark_text.strip() or "@SwapnilGoBeyond"
    bbox = wm_draw.textbbox((0, 0), wm_label, font=wm_font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 26, 14
    wm_draw.rounded_rectangle(
        [48, 72, 48 + tw + pad_x * 2, 72 + th + pad_y * 2],
        radius=28,
        fill=(15, 23, 42, 175),
        outline=(250, 204, 21, 220),
        width=2,
    )
    wm_draw.text((48 + pad_x, 72 + pad_y - 2), wm_label, font=wm_font, fill=(255, 255, 255, 240))
    wm_path = work_dir / "watermark_overlay.png"
    wm_img.save(wm_path)

    # 2. 3-second Viral Hook Title Banner (top-center card)
    hook_img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    hook_draw = ImageDraw.Draw(hook_img)
    clean_title = hook_title.replace("#Shorts", "").replace("#shorts", "").strip()
    lines = textwrap.wrap(clean_title, width=24)[:3] or ["IMPORTANT UPDATE"]
    line_heights = []
    max_w = 0
    for ln in lines:
        b = hook_draw.textbbox((0, 0), ln, font=title_font)
        max_w = max(max_w, b[2] - b[0])
        line_heights.append(b[3] - b[1])

    box_w = min(980, max(640, max_w + 90))
    box_h = sum(line_heights) + len(lines) * 22 + 70
    x0 = (1080 - box_w) // 2
    y0 = 240
    # Accent yellow bar + dark glass card
    hook_draw.rounded_rectangle(
        [x0, y0, x0 + box_w, y0 + box_h],
        radius=28,
        fill=(15, 23, 42, 225),
        outline=(250, 204, 21, 255),
        width=4,
    )
    hook_draw.rounded_rectangle(
        [x0 + 28, y0 - 14, x0 + 230, y0 + 20],
        radius=12,
        fill=(239, 68, 68, 255),
    )
    badge_font = ImageFont.truetype(font_path, 24) if font_path else ImageFont.load_default()
    hook_draw.text((x0 + 46, y0 - 11), "MUST WATCH", font=badge_font, fill=(255, 255, 255, 255))

    cur_y = y0 + 42
    for ln, lh in zip(lines, line_heights):
        b = hook_draw.textbbox((0, 0), ln, font=title_font)
        lw = b[2] - b[0]
        hook_draw.text(((1080 - lw) // 2, cur_y), ln, font=title_font, fill=(250, 204, 21, 255))
        cur_y += lh + 22

    hook_path = work_dir / "hook_banner.png"
    hook_img.save(hook_path)
    return wm_path, hook_path


def _normalize_clip(src: Path, dst: Path, segment_duration: float) -> None:
    """Scale, center-crop to 1080x1920 30fps with smooth subtle zoom & cinematic color grade."""
    vf = (
        "scale=1160:2062:force_original_aspect_ratio=increase,"
        "crop=1080:1920:(iw-1080)/2:(ih-1920)/2,"
        "fps=30,format=yuv420p,"
        "eq=brightness=-0.05:contrast=1.08:saturation=1.12"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-stream_loop",
            "-1",
            "-i",
            str(src),
            "-t",
            f"{segment_duration:.2f}",
            "-vf",
            vf,
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            str(dst),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _merge_with_xfade(norm_files: List[Path], merged_video: Path, target_dur: float, fade_dur: float = 0.4) -> None:
    """Stitch normalized clips with smooth crossfade transitions (xfade)."""
    if len(norm_files) == 1:
        shutil.copy(norm_files[0], merged_video)
        return

    cmd = ["ffmpeg", "-y"]
    for nf in norm_files:
        cmd += ["-i", str(nf)]

    filter_parts = []
    cur_label = "[0:v]"
    cur_offset = get_media_duration(norm_files[0]) - fade_dur
    transitions = ["fade", "slideleft", "smoothup", "dissolve", "wipeleft"]

    for i in range(1, len(norm_files)):
        out_label = f"[v{i}]"
        trans = transitions[(i - 1) % len(transitions)]
        filter_parts.append(
            f"{cur_label}[{i}:v]xfade=transition={trans}:duration={fade_dur:.2f}:offset={max(0.5, cur_offset):.2f}{out_label}"
        )
        cur_label = out_label
        if i < len(norm_files) - 1:
            cur_offset += get_media_duration(norm_files[i]) - fade_dur

    cmd += [
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        cur_label,
        "-t",
        f"{target_dur:.2f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "22",
        "-pix_fmt",
        "yuv420p",
        str(merged_video),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def build_final_video(
    clip_paths: List[Path],
    audio_path: Path,
    srt_path: Path,
    output_path: Path,
    work_dir: Path,
    bgm_path: Optional[Path] = None,
    bgm_volume: float = 0.12,
    subtitle_font: str = "Noto Sans Devanagari",
    hook_title: str = "",
    watermark_text: str = "@SwapnilGoBeyond",
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    audio_dur = get_media_duration(audio_path) + 0.5
    if not clip_paths:
        fb = create_fallback_clip(work_dir / "fallback.mp4", audio_dur)
        clip_paths = [fb]

    fade_dur = 0.4
    seg_dur = max(3.5, math.ceil(((audio_dur + fade_dur * len(clip_paths)) / len(clip_paths)) * 10) / 10.0)
    norm_files: List[Path] = []
    for idx, clip in enumerate(clip_paths):
        norm_out = work_dir / f"norm_{idx:02d}.mp4"
        _normalize_clip(clip, norm_out, seg_dur)
        norm_files.append(norm_out)

    merged_video = work_dir / "merged_visuals.mp4"
    try:
        _merge_with_xfade(norm_files, merged_video, audio_dur, fade_dur=fade_dur)
    except Exception as exc:
        print(f"[FFmpeg] xfade fallback to concat ({exc})")
        concat_list = work_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve().as_posix()}'" for p in norm_files) + "\n",
            encoding="utf-8",
        )
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-t", f"{audio_dur:.2f}", "-c", "copy", str(merged_video)],
            check=True,
        )

    wm_png, hook_png = _create_overlay_pngs(work_dir, hook_title or "MUST WATCH", watermark_text)

    # Studio audio polish (podcast compressor + loudness normalization)
    polished_audio = work_dir / "polished_voice.m4a"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(audio_path.resolve()),
            "-af",
            "highpass=f=80,acompressor=threshold=-18dB:ratio=3:attack=10:release=120,loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(polished_audio),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    srt_name = srt_path.name
    # Bold Reels-style yellow/white centered captions with thick outline & shadow
    subtitle_style = (
        f"FontName={subtitle_font},FontSize=18,PrimaryColour=&H0000EAFF,"
        "OutlineColour=&H00000000,BackColour=&H90000000,BorderStyle=1,Outline=3,"
        "Shadow=2,Alignment=2,MarginV=85,Bold=1"
    )
    has_valid_srt = srt_path.exists() and "-->" in srt_path.read_text(encoding="utf-8", errors="ignore")

    def _run_pro_mux(use_subtitles: bool) -> None:
        inputs = [
            "-i", str(merged_video.resolve()),
            "-i", str(polished_audio.resolve()),
            "-i", str(wm_png.resolve()),
            "-i", str(hook_png.resolve()),
        ]
        has_bgm = bool(bgm_path and bgm_path.exists())
        if has_bgm:
            inputs += ["-stream_loop", "-1", "-i", str(bgm_path.resolve())]

        # Video filtergraph: watermark + 3.5s hook banner + animated yellow progress bar + bold captions
        v_chain = (
            "[0:v][2:v]overlay=0:0[v_wm];"
            "[v_wm][3:v]overlay=0:0:enable='between(t,0,3.5)'[v_hook];"
            f"color=c=#FACC15:s=1080x14:r=30:d={audio_dur:.2f}[bar];"
            f"[v_hook][bar]overlay=x='-1080+(1080*t/{audio_dur:.2f})':y=1906[v_prog]"
        )
        if use_subtitles:
            v_chain += f";[v_prog]subtitles=filename={srt_name}:force_style='{subtitle_style}'[vout]"
        else:
            v_chain += ";[v_prog]null[vout]"

        if has_bgm:
            fade_out_start = max(0.5, audio_dur - 1.5)
            a_chain = (
                f";[4:a]volume={bgm_volume},afade=t=in:st=0:d=1,afade=t=out:st={fade_out_start:.2f}:d=1.5[bgm];"
                "[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]"
            )
            audio_map = "[aout]"
        else:
            a_chain = ""
            audio_map = "1:a:0"

        cmd = (
            ["ffmpeg", "-y"]
            + inputs
            + [
                "-filter_complex", v_chain + a_chain,
                "-map", "[vout]",
                "-map", audio_map,
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", "20",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "192k",
                "-movflags", "+faststart",
                "-shortest",
                str(output_path.resolve()),
            ]
        )
        subprocess.run(cmd, check=True, cwd=str(srt_path.resolve().parent))

    if has_valid_srt:
        try:
            _run_pro_mux(use_subtitles=True)
        except subprocess.CalledProcessError:
            print("[FFmpeg] Subtitle burn skipped, rendering Pro video cleanly...")
            _run_pro_mux(use_subtitles=False)
    else:
        _run_pro_mux(use_subtitles=False)

    return output_path
