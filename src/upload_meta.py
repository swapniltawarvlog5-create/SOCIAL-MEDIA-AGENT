import os
import time
from pathlib import Path
from typing import Optional

import requests

GRAPH_API_VERSION = "v21.0"
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_API_VERSION}"


def upload_to_instagram(public_video_url: str, caption: str) -> Optional[str]:
    ig_user_id = os.getenv("INSTAGRAM_USER_ID", "").strip()
    access_token = os.getenv("META_ACCESS_TOKEN", "").strip()

    if not (ig_user_id and access_token):
        print("[Instagram] Skipped: INSTAGRAM_USER_ID or META_ACCESS_TOKEN not configured.")
        return None
    if not public_video_url:
        print("[Instagram] Skipped: Public HTTPS video URL is required by Instagram Graph API.")
        return None

    # Step 1: Create Reels media container
    create_resp = requests.post(
        f"{GRAPH_BASE}/{ig_user_id}/media",
        data={
            "media_type": "REELS",
            "video_url": public_video_url,
            "caption": caption[:2200],
            "share_to_feed": "true",
            "access_token": access_token,
        },
        timeout=60,
    )
    create_resp.raise_for_status()
    creation_id = create_resp.json()["id"]
    print(f"[Instagram] Container created: {creation_id}. Waiting for Meta processing...")

    # Step 2: Poll container status until FINISHED
    for _ in range(30):
        status_resp = requests.get(
            f"{GRAPH_BASE}/{creation_id}",
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=30,
        )
        status_resp.raise_for_status()
        status_data = status_resp.json()
        code = status_data.get("status_code")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"Instagram processing failed: {status_data}")
        time.sleep(5)
    else:
        raise TimeoutError("Instagram media processing timed out.")

    # Step 3: Publish the container
    pub_resp = requests.post(
        f"{GRAPH_BASE}/{ig_user_id}/media_publish",
        data={"creation_id": creation_id, "access_token": access_token},
        timeout=60,
    )
    pub_resp.raise_for_status()
    media_id = pub_resp.json()["id"]
    print(f"[Instagram] Reel published! Media ID: {media_id}")
    return media_id


def upload_to_facebook_reel(video_path: Path, description: str) -> Optional[str]:
    page_id = os.getenv("FACEBOOK_PAGE_ID", "").strip()
    page_token = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "").strip() or os.getenv("META_ACCESS_TOKEN", "").strip()

    if not (page_id and page_token):
        print("[Facebook] Skipped: FACEBOOK_PAGE_ID or FACEBOOK_PAGE_ACCESS_TOKEN not configured.")
        return None

    file_size = video_path.stat().st_size

    # Step 1: Initialize Reels upload session
    start_resp = requests.post(
        f"{GRAPH_BASE}/{page_id}/video_reels",
        data={"upload_phase": "start", "access_token": page_token},
        timeout=30,
    )
    start_resp.raise_for_status()
    start_data = start_resp.json()
    video_id = start_data["video_id"]
    upload_url = start_data.get("upload_url", f"https://rupload.facebook.com/video-upload/{GRAPH_API_VERSION}/{video_id}")
    print(f"[Facebook] Upload session started. Video ID: {video_id}")

    # Step 2: Upload binary mp4 to Meta rupload endpoint
    with open(video_path, "rb") as f:
        up_resp = requests.post(
            upload_url,
            headers={
                "Authorization": f"OAuth {page_token}",
                "offset": "0",
                "file_size": str(file_size),
            },
            data=f,
            timeout=180,
        )
    up_resp.raise_for_status()

    # Step 3: Publish Reel to Facebook Page
    finish_resp = requests.post(
        f"{GRAPH_BASE}/{page_id}/video_reels",
        data={
            "upload_phase": "finish",
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "description": description[:2200],
            "access_token": page_token,
        },
        timeout=60,
    )
    finish_resp.raise_for_status()
    print(f"[Facebook] Reel published to Page! Video ID: {video_id}")
    return video_id
