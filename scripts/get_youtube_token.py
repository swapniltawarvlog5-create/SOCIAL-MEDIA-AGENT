"""
One-time helper script to generate YOUTUBE_REFRESH_TOKEN on your laptop.

Usage:
1. Download OAuth 2.0 Desktop Client JSON from Google Cloud Console and save it as 'client_secret.json' in the project root.
2. Run: pip install google-auth-oauthlib
3. Run: python scripts/get_youtube_token.py
4. Sign in with your YouTube channel Google account and copy the printed secrets into GitHub Secrets.
"""
import json
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def main() -> None:
    secret_file = Path("client_secret.json")
    if not secret_file.exists():
        print("ERROR: 'client_secret.json' not found in current folder.")
        print("Download it from Google Cloud Console -> APIs & Services -> Credentials -> OAuth 2.0 Client IDs (Desktop App).")
        return

    flow = InstalledAppFlow.from_client_secrets_file(str(secret_file), SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")

    raw = json.loads(secret_file.read_text(encoding="utf-8"))
    info = raw.get("installed") or raw.get("web") or {}

    print("\n=== Copy these 3 values into GitHub Repository Secrets ===")
    print(f"YOUTUBE_CLIENT_ID     = {info.get('client_id', '')}")
    print(f"YOUTUBE_CLIENT_SECRET = {info.get('client_secret', '')}")
    print(f"YOUTUBE_REFRESH_TOKEN = {creds.refresh_token}")
    print("==========================================================\n")


if __name__ == "__main__":
    main()
