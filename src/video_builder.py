import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Dict, List, Optional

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


def _generate_hf_flux_image(prompt: str, out_path: Path) -> bool:
    """Generate scene-exact 9:16 historical artwork via Hugging Face FLUX.1-schnell using HF_TOKEN."""
    hf_token = os.getenv("HF_TOKEN", "").strip()
    if not hf_token:
        return False
    try:
        resp = requests.post(
            "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell",
            headers={
                "Authorization": f"Bearer {hf_token}",
                "Accept": "image/png",
                "Content-Type": "application/json",
            },
            json={
                "inputs": prompt,
                "parameters": {"width": 768, "height": 1344, "num_inference_steps": 4},
            },
            timeout=60,
        )
        if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("image/"):
            out_path.write_bytes(resp.content)
            return out_path.stat().st_size > 10_000
    except Exception as exc:
        print(f"[FLUX] Image gen skipped ({exc})")
    return False


def _fetch_wikimedia_image(query: str, out_path: Path) -> bool:
    """Fetch real copyright-free historical landmark/fort/freedom-fighter photo from Wikimedia Commons."""
    headers = {"User-Agent": "AutoSocialHistoryAgent/1.0 (https://github.com)"}
    try:
        resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            headers=headers,
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": f"{query} filetype:bitmap",
                "gsrnamespace": 6,
                "gsrlimit": 6,
                "prop": "imageinfo",
                "iiprop": "url|size|mime",
                "iiurlwidth": 1280,
                "format": "json",
            },
            timeout=25,
        )
        if resp.status_code != 200:
            return False
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            info = (page.get("imageinfo") or [{}])[0]
            mime = info.get("mime", "")
            if mime not in ("image/jpeg", "image/png"):
                continue
            img_url = info.get("thumburl") or info.get("url")
            if not img_url:
                continue
            r = requests.get(img_url, headers=headers, timeout=30)
            if r.status_code == 200 and len(r.content) > 15_000:
                out_path.write_bytes(r.content)
                return True
    except Exception as exc:
        print(f"[Wikimedia] Search failed for '{query}': {exc}")
    return False


def _fetch_pixabay_photo(query: str, out_path: Path) -> bool:
    api_key = (os.getenv("PIXABAY_API_KEY") or os.getenv("PEXELS_API_KEY") or "").strip()
    if not api_key:
        return False
    try:
        resp = requests.get(
            "https://pixabay.com/api/",
            params={"key": api_key, "q": query, "image_type": "photo", "per_page": 5, "safesearch": "true"},
            timeout=25,
        )
        if resp.status_code != 200:
            return False
        hits = resp.json().get("hits", [])
        if hits:
            url = hits[0].get("largeImageURL") or hits[0].get("webformatURL")
            if url:
                r = requests.get(url, timeout=30)
                if r.status_code == 200 and len(r.content) > 15_000:
                    out_path.write_bytes(r.content)
                    return True
    except Exception:
        pass
    return False


def _create_fallback_scene_image(out_path: Path, title_hint: str, idx: int) -> Path:
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "pillow"])
        from PIL import Image, ImageDraw

    palettes = [((18, 24, 42), (66, 32, 6)), ((28, 25, 23), (120, 53, 15)), ((15, 23, 42), (30, 58, 95))]
    c1, c2 = palettes[idx % len(palettes)]
    img = Image.new("RGB", (1080, 1920), c1)
    draw = ImageDraw.Draw(img)
    for y in range(1920):
        t = y / 1920.0
        col = tuple(int(c1[i] * (1 - t) + c2[i] * t) for i in range(3))
        draw.line([(0, y), (1080, y)], fill=col)
    img.save(out_path)
    return out_path


def fetch_scene_images(sentences: List[Dict[str, str]], scenes_dir: Path) -> List[Path]:
    """Fetch 1 exact matched visual per sentence: FLUX AI artwork -> Wikimedia real history photo -> Pixabay -> fallback."""
    scenes_dir.mkdir(parents=True, exist_ok=True)
    images: List[Path] = []
    for idx, s in enumerate(sentences):
        out_img = scenes_dir / f"scene_{idx:02d}.png"
        prompt = s.get("image_prompt", "").strip()
        wiki_q = s.get("wiki_query", "").strip() or "Indian historic fort"

        if prompt and _generate_hf_flux_image(prompt, out_img):
            print(f"[Visuals] Scene {idx + 1}: Generated custom AI historical art (FLUX)")
            images.append(out_img)
        elif _fetch_wikimedia_image(wiki_q, out_img):
            print(f"[Visuals] Scene {idx + 1}: Fetched real historical photo from Wikimedia ('{wiki_q}')")
            images.append(out_img)
        elif _fetch_pixabay_photo(wiki_q, out_img):
            print(f"[Visuals] Scene {idx + 1}: Fetched stock photo from Pixabay ('{wiki_q}')")
            images.append(out_img)
        else:
            print(f"[Visuals] Scene {idx + 1}: Using cinematic gradient backdrop")
            images.append(_create_fallback_scene_image(out_img, wiki_q, idx))
    return images


def _animate_image_ken_burns(img_path: Path, out_mp4: Path, duration: float, motion_idx: int) -> None:
    """Turn a still image into a smooth 30fps cinematic Ken Burns clip with warm historical color grade."""
    frames = max(45, int(round(duration * 30)))
    # Alternate zoom-in, zoom-out, pan-right, pan-left for dynamic documentary feel
    mode = motion_idx % 4
    if mode == 0:
        zp = f"zoompan=z='min(zoom+0.0012,1.18)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps=30"
    elif mode == 1:
        zp = f"zoompan=z='if(lte(on,1),1.18,max(1.0,zoom-0.0012))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps=30"
    elif mode == 2:
        zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps=30"
    else:
        zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps=30"

    vf = (
        "scale=1280:2276:force_original_aspect_ratio=increase,"
        "crop=1280:2276,"
        f"{zp},"
        "eq=brightness=-0.04:contrast=1.10:saturation=1.15,"
        "vignette=PI/5,format=yuv420p"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-i",
            str(img_path),
            "-t",
            f"{duration:.2f}",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            str(out_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _merge_with_xfade(norm_files: List[Path], merged_video: Path, target_dur: float, fade_dur: float = 0.45) -> None:
    if len(norm_files) == 1:
        shutil.copy(norm_files[0], merged_video)
        return

    cmd = ["ffmpeg", "-y"]
    for nf in norm_files:
        cmd += ["-i", str(nf)]

    filter_parts = []
    cur_label = "[0:v]"
    cur_offset = get_media_duration(norm_files[0]) - fade_dur
    transitions = ["fadeblack", "slideleft", "smoothup", "dissolve", "wipeleft"]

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
        "21",
        "-pix_fmt",
        "yuv420p",
        str(merged_video),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _build_sfx_and_ambient_track(
    work_dir: Path,
    total_dur: float,
    transition_times: List[float],
    bgm_path: Optional[Path],
    bgm_volume: float,
) -> Path:
    """Synthesize cinematic opening Boom SFX + Whoosh SFX on every scene cut + subtle dramatic pad/BGM."""
    boom_wav = work_dir / "sfx_boom.wav"
    whoosh_wav = work_dir / "sfx_whoosh.wav"
    pad_wav = work_dir / "sfx_pad.wav"
    sfx_mix = work_dir / "sfx_mix.m4a"

    # 1. Cinematic low impact boom at 0.0s (for Hook Banner reveal)
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi",
            "-i", "sine=frequency=58:duration=0.9",
            "-af", "afade=t=in:st=0:d=0.03,afade=t=out:st=0.1:d=0.8,volume=0.45",
            str(boom_wav),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    # 2. Crisp filtered noise whoosh SFX for scene transitions
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi",
            "-i", "anoisesrc=color=pink:duration=0.45",
            "-af", "bandpass=f=900:width_type=h:w=700,afade=t=in:st=0:d=0.18,afade=t=out:st=0.22:d=0.23,volume=0.32",
            str(whoosh_wav),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    # 3. Subtle historical ambient drone (only if user didn't provide assets/bgm.mp3)
    if bgm_path and bgm_path.exists():
        pad_input = str(bgm_path.resolve())
        pad_loop = ["-stream_loop", "-1"]
        pad_vol = bgm_volume
    else:
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", f"sine=frequency=110:duration={total_dur:.2f}",
                "-f", "lavfi",
                "-i", f"sine=frequency=165:duration={total_dur:.2f}",
                "-filter_complex",
                f"[0:a][1:a]amix=inputs=2,lowpass=f=320,afade=t=in:st=0:d=1.2,afade=t=out:st={max(0.5, total_dur-1.5):.2f}:d=1.5,volume=0.05[p]",
                "-map", "[p]",
                str(pad_wav),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        pad_input = str(pad_wav)
        pad_loop = []
        pad_vol = 1.0

    # Combine pad + boom at 0ms + whoosh at each transition timestamp
    cmd = ["ffmpeg", "-y"] + pad_loop + ["-i", pad_input, "-i", str(boom_wav)]
    filter_parts = [
        f"[0:a]atrim=0:{total_dur:.2f},volume={pad_vol}[base]",
        "[1:a]adelay=0|0[b0]",
    ]
    mix_labels = ["[base]", "[b0]"]

    for idx, t_sec in enumerate(transition_times):
        if 0.5 < t_sec < total_dur - 0.5:
            cmd += ["-i", str(whoosh_wav)]
            inp_i = idx + 2
            ms = int(round((t_sec - 0.15) * 1000))
            filter_parts.append(f"[{inp_i}:a]adelay={ms}|{ms}[w{idx}]")
            mix_labels.append(f"[w{idx}]")

    filter_parts.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0[sfxout]"
    )
    cmd += [
        "-filter_complex", ";".join(filter_parts),
        "-map", "[sfxout]",
        "-c:a", "aac", "-b:a", "192k",
        str(sfx_mix),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return sfx_mix


def _find_font_path() -> Optional[str]:
    for c in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    ):
        if Path(c).exists():
            return c
    return None


def _create_overlay_pngs(work_dir: Path, hook_title: str, watermark_text: str) -> tuple[Path, Path]:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "pillow"])
        from PIL import Image, ImageDraw, ImageFont

    font_path = _find_font_path()
    title_font = ImageFont.truetype(font_path, 52) if font_path else ImageFont.load_default()
    wm_font = ImageFont.truetype(font_path, 34) if font_path else ImageFont.load_default()
    badge_font = ImageFont.truetype(font_path, 24) if font_path else ImageFont.load_default()

    # Watermark & top/bottom cinematic gradient
    wm_img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    wm_draw = ImageDraw.Draw(wm_img)
    for y in range(280):
        wm_draw.line([(0, y), (1080, y)], fill=(0, 0, 0, int(150 * (1 - y / 280))))
    for y in range(440):
        wm_draw.line([(0, 1480 + y), (1080, 1480 + y)], fill=(0, 0, 0, int(185 * (y / 440))))

    wm_label = watermark_text.strip() or "@SwapnilGoBeyond"
    bbox = wm_draw.textbbox((0, 0), wm_label, font=wm_font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    wm_draw.rounded_rectangle(
        [48, 72, 48 + tw + 52, 72 + th + 28],
        radius=28,
        fill=(15, 23, 42, 185),
        outline=(250, 204, 21, 230),
        width=2,
    )
    wm_draw.text((74, 84), wm_label, font=wm_font, fill=(255, 255, 255, 245))
    wm_path = work_dir / "watermark_overlay.png"
    wm_img.save(wm_path)

    # 3.5-second Hook Title Card
    hook_img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    hook_draw = ImageDraw.Draw(hook_img)
    clean_title = hook_title.replace("#Shorts", "").replace("#shorts", "").strip()
    lines = textwrap.wrap(clean_title, width=23)[:3] or ["REAL INDIAN HISTORY"]
    line_heights, max_w = [], 0
    for ln in lines:
        b = hook_draw.textbbox((0, 0), ln, font=title_font)
        max_w = max(max_w, b[2] - b[0])
        line_heights.append(b[3] - b[1])

    box_w = min(980, max(640, max_w + 90))
    box_h = sum(line_heights) + len(lines) * 22 + 70
    x0, y0 = (1080 - box_w) // 2, 230
    hook_draw.rounded_rectangle(
        [x0, y0, x0 + box_w, y0 + box_h],
        radius=28,
        fill=(15, 23, 42, 230),
        outline=(250, 204, 21, 255),
        width=4,
    )
    hook_draw.rounded_rectangle([x0 + 28, y0 - 15, x0 + 275, y0 + 20], radius=12, fill=(220, 38, 38, 255))
    hook_draw.text((x0 + 44, y0 - 11), "REAL HISTORY", font=badge_font, fill=(255, 255, 255, 255))

    cur_y = y0 + 42
    for ln, lh in zip(lines, line_heights):
        b = hook_draw.textbbox((0, 0), ln, font=title_font)
        hook_draw.text(((1080 - (b[2] - b[0])) // 2, cur_y), ln, font=title_font, fill=(250, 204, 21, 255))
        cur_y += lh + 22

    hook_path = work_dir / "hook_banner.png"
    hook_img.save(hook_path)
    return wm_path, hook_path


def build_cinematic_video(
    scene_images: List[Path],
    scene_durations: List[float],
    audio_path: Path,
    srt_path: Path,
    output_path: Path,
    work_dir: Path,
    bgm_path: Optional[Path] = None,
    bgm_volume: float = 0.14,
    subtitle_font: str = "DejaVu Sans",
    hook_title: str = "",
    watermark_text: str = "@SwapnilGoBeyond",
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    total_dur = get_media_duration(audio_path) + 0.4
    fade_dur = 0.45

    # Animate each scene image with Ken Burns VFX matched to THAT scene's exact spoken duration!
    animated_clips: List[Path] = []
    transition_times: List[float] = []
    running_t = 0.0
    for idx, (img_p, dur) in enumerate(zip(scene_images, scene_durations)):
        clip_dur = max(2.5, dur + (fade_dur if idx < len(scene_images) - 1 else 0.5))
        clip_out = work_dir / f"scene_anim_{idx:02d}.mp4"
        _animate_image_ken_burns(img_p, clip_out, clip_dur, idx)
        animated_clips.append(clip_out)
        running_t += dur
        if idx < len(scene_images) - 1:
            transition_times.append(running_t)

    merged_video = work_dir / "merged_vfx.mp4"
    _merge_with_xfade(animated_clips, merged_video, total_dur, fade_dur=fade_dur)

    wm_png, hook_png = _create_overlay_pngs(work_dir, hook_title or "REAL INDIAN HISTORY", watermark_text)

    # Studio-grade voice polish
    polished_voice = work_dir / "polished_voice.m4a"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(audio_path.resolve()),
            "-af", "highpass=f=80,acompressor=threshold=-18dB:ratio=3:attack=10:release=120,loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:a", "aac", "-b:a", "192k", str(polished_voice),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    # Synthesize Boom + Whoosh SFX + Ambient/BGM track
    sfx_track = _build_sfx_and_ambient_track(work_dir, total_dur, transition_times, bgm_path, bgm_volume)

    srt_name = srt_path.name
    subtitle_style = (
        f"FontName={subtitle_font},FontSize=18,PrimaryColour=&H0000EAFF,"
        "OutlineColour=&H00000000,BackColour=&H90000000,BorderStyle=1,Outline=3,"
        "Shadow=2,Alignment=2,MarginV=85,Bold=1"
    )
    has_valid_srt = srt_path.exists() and "-->" in srt_path.read_text(encoding="utf-8", errors="ignore")

    def _mux(use_subtitles: bool) -> None:
        v_chain = (
            "[0:v][3:v]overlay=0:0[v_wm];"
            "[v_wm][4:v]overlay=0:0:enable='between(t,0,3.5)'[v_hook];"
            f"color=c=#FACC15:s=1080x14:r=30:d={total_dur:.2f}[bar];"
            f"[v_hook][bar]overlay=x='-1080+(1080*t/{total_dur:.2f})':y=1906[v_prog]"
        )
        if use_subtitles:
            v_chain += f";[v_prog]subtitles=filename={srt_name}:force_style='{subtitle_style}'[vout]"
        else:
            v_chain += ";[v_prog]null[vout]"

        a_chain = ";[1:a][2:a]amix=inputs=2:duration=first:normalize=0[aout]"
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(merged_video.resolve()),
                "-i", str(polished_voice.resolve()),
                "-i", str(sfx_track.resolve()),
                "-i", str(wm_png.resolve()),
                "-i", str(hook_png.resolve()),
                "-filter_complex", v_chain + a_chain,
                "-map", "[vout]",
                "-map", "[aout]",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest",
                str(output_path.resolve()),
            ],
            check=True,
            cwd=str(srt_path.resolve().parent),
        )

    if has_valid_srt:
        try:
            _mux(True)
        except subprocess.CalledProcessError:
            _mux(False)
    else:
        _mux(False)

    return output_path
