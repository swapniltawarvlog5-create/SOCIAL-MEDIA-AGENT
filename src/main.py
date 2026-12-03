import argparse
import datetime
import json
import subprocess
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from video_builder import build_final_video, create_fallback_clip, fetch_pexels_clips


def load_config() -> dict:
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def find_reference_voice() -> Optional[Path]:
    for name in ("my_voice.wav", "my_voice.mp3", "my_voice.m4a"):
        candidate = ROOT / "assets" / name
        if candidate.exists():
            return candidate
    return None


def save_history(entry: dict) -> None:
    from topic_script import load_history
    history_path = ROOT / "history.json"
    history = load_history(history_path)
    history.append(entry)
    history_path.write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run_demo_mode(config: dict) -> None:
    out_dir = ROOT / "output"
    work_dir = out_dir / "work_demo"
    work_dir.mkdir(parents=True, exist_ok=True)

    clip1 = create_fallback_clip(work_dir / "demo_clip_1.mp4", 4.0, color="0x0f172a")
    clip2 = create_fallback_clip(work_dir / "demo_clip_2.mp4", 4.0, color="0x1e3a5f")

    audio_path = work_dir / "demo_voice.mp3"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "6.0", "-q:a", "9", str(audio_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    srt_path = work_dir / "demo_captions.srt"
    srt_path.write_text(
        "1\n00:00:00,200 --> 00:00:02,800\nUPI Scam Se Kaise Bachein\n\n"
        "2\n00:00:03,000 --> 00:00:05,800\n3 Golden Safety Rules\n",
        encoding="utf-8",
    )

    final_video = out_dir / "demo_pro_reel.mp4"
    build_final_video(
        clip_paths=[clip1, clip2],
        audio_path=audio_path,
        srt_path=srt_path,
        output_path=final_video,
        work_dir=work_dir,
        subtitle_font="DejaVu Sans",
        hook_title="WhatsApp Screen Sharing Scam Alert!",
        watermark_text=f"@{config.get('channel_name', 'SwapnilGoBeyond')}",
    )
    print(f"[Demo] Pro video rendered: {final_video} ({final_video.stat().st_size} bytes)")


def run_generate(config: dict, custom_topic: str = "") -> Path:
    from topic_script import generate_topic_and_script, load_history
    from voice_captions import generate_voice_and_captions

    out_dir = ROOT / "output"
    work_dir = out_dir / "work"
    out_dir.mkdir(parents=True, exist_ok=True)

    history = load_history(ROOT / "history.json")
    print("[1/4] Generating fresh topic & script via Gemini API...")
    meta = generate_topic_and_script(config, history, custom_topic=custom_topic or None)
    print(f"      Topic: {meta['topic']}")

    audio_path = out_dir / "voiceover.mp3"
    srt_path = out_dir / "captions.srt"
    ref_voice = find_reference_voice()
    print(f"[2/4] Generating voiceover & captions (Voice Clone: {ref_voice.name if ref_voice else 'Off - upload assets/my_voice.wav'})...")
    generate_voice_and_captions(
        script_text=meta["script"],
        voice=config.get("voice", "hi-IN-MadhurNeural"),
        rate=config.get("voice_rate", "+5%"),
        audio_path=audio_path,
        srt_path=srt_path,
        ref_voice_path=ref_voice,
    )

    print("[3/4] Fetching fast-paced HD stock clips from Pixabay...")
    clips = fetch_pexels_clips(meta.get("pexels_keywords", ["technology"]), work_dir / "stock", max_clips=8)

    final_video = out_dir / "final_reel.mp4"
    bgm_path = ROOT / "assets" / "bgm.mp3"
    channel_tag = f"@{config.get('channel_name', 'SwapnilGoBeyond')}"
    print("[4/4] Rendering Pro 1080x1920 Reel (hook banner, watermark, transitions, progress bar, studio audio)...")
    build_final_video(
        clip_paths=clips,
        audio_path=audio_path,
        srt_path=srt_path,
        output_path=final_video,
        work_dir=work_dir,
        bgm_path=bgm_path if bgm_path.exists() else None,
        bgm_volume=float(config.get("bgm_volume", 0.12)),
        subtitle_font=config.get("subtitle_font", "Noto Sans Devanagari"),
        hook_title=meta.get("youtube_title", meta["topic"]),
        watermark_text=channel_tag,
    )

    meta_path = out_dir / "metadata.json"
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[Done] Pro Video ready: {final_video}")
    return final_video


def run_publish(config: dict, public_video_url: str = "") -> None:
    out_dir = ROOT / "output"
    video_path = out_dir / "final_reel.mp4"
    meta = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))

    results = {
        "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
        "topic": meta["topic"],
        "youtube": None,
        "instagram": None,
        "facebook": None,
    }

    if config.get("enable_youtube", True):
        try:
            from upload_youtube import upload_to_youtube
            results["youtube"] = upload_to_youtube(
                video_path=video_path,
                title=meta["youtube_title"],
                description=meta.get("youtube_description", meta["social_caption"]),
                tags=meta.get("tags", []),
                category_id=config.get("youtube_category_id", "27"),
                privacy_status=config.get("youtube_privacy_status", "unlisted"),
            )
        except Exception as exc:
            print(f"[YouTube] Upload error: {exc}")

    if config.get("enable_instagram", True):
        try:
            from upload_meta import upload_to_instagram
            results["instagram"] = upload_to_instagram(
                public_video_url=public_video_url,
                caption=meta["social_caption"],
            )
        except Exception as exc:
            print(f"[Instagram] Upload error: {exc}")

    if config.get("enable_facebook", True):
        try:
            from upload_meta import upload_to_facebook_reel
            results["facebook"] = upload_to_facebook_reel(
                video_path=video_path,
                description=meta["social_caption"],
            )
        except Exception as exc:
            print(f"[Facebook] Upload error: {exc}")

    save_history(results)
    print("[Summary]", json.dumps(results, indent=2, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description="100% Free Pro Social Media AI Agent")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--publish-only", action="store_true")
    parser.add_argument("--topic", default="")
    parser.add_argument("--public-video-url", default="")
    args = parser.parse_args()

    config = load_config()
    if args.demo:
        run_demo_mode(config)
        return
    if args.publish_only:
        run_publish(config, public_video_url=args.public_video_url)
        return
    run_generate(config, custom_topic=args.topic)
    if not args.dry_run and not args.generate_only:
        run_publish(config, public_video_url=args.public_video_url)


if __name__ == "__main__":
    main()
