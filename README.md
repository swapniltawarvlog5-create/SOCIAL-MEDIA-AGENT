# Free Daily Social Media AI Agent (YouTube + Instagram + Facebook)

Yeh 100% free (₹0) automation project hai jo **[GitHub Actions](https://docs.github.com/billing/managing-billing-for-github-actions/about-billing-for-github-actions)** par roz subah automatically chalta hai, **[Google Gemini API](https://aistudio.google.com/docs)** se naya Hindi/Marathi topic aur script likhta hai, **[edge-tts](https://pypi.org/project/edge-tts/)** se AI voiceover aur subtitles banata hai, **[Pexels API](https://www.pexels.com/api/documentation/)** + **FFmpeg** se 1080×1920 vertical video render karta hai, aur **[YouTube Data API v3](https://developers.google.com/youtube/data/guides/uploading_a_video)**, **[Instagram Content Publishing API](https://developers.facebook.com/documentation/instagram-platform/content-publishing)**, aur **[Facebook Reels Publishing API](https://developers.facebook.com/documentation/video-api/guides/reels-publishing)** par auto-upload karta hai.

## Step 1: GitHub Repository Banayein
1. Apne GitHub account par ek **naya repository** banayein (e.g. `auto-social-agent`).
   - *Note:* Agar aap Instagram auto-upload ke liye built-in free GitHub Releases hosting use kar rahe hain, toh repo **Public** rakhein (API keys **Secrets** mein safe rehti hain, koi nahi dekh sakta). Agar sirf YouTube + Facebook chahiye, toh repo **Private** bhi rakh sakte hain.
2. Is ZIP ke saare files aur folders (`.github/` samet) us repository mein upload/push kar dein.

## Step 2: Free API Keys & Tokens Nikalein

| GitHub Secret Name | Kahan se milega (100% Free) | Zaroori? |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | [Google AI Studio](https://aistudio.google.com/docs) → **Get API Key** | Haan (Required) |
| `PEXELS_API_KEY` | [Pexels API](https://www.pexels.com/api/documentation/) → Free account banakar key lein | Haan (Required) |
| `YOUTUBE_CLIENT_ID` | Google Cloud Console → YouTube Data API v3 enable karein → OAuth Desktop Client JSON download karke `python scripts/get_youtube_token.py` chalayein | YouTube ke liye |
| `YOUTUBE_CLIENT_SECRET` | Upar wale script se milega | YouTube ke liye |
| `YOUTUBE_REFRESH_TOKEN` | Upar wale script se milega | YouTube ke liye |
| `META_ACCESS_TOKEN` | [Meta for Developers](https://developers.facebook.com/documentation/instagram-platform/content-publishing) → Business App banakar Long-Lived Token generate karein (`instagram_content_publish`, `pages_manage_posts`, `pages_show_list`) | Instagram/FB ke liye |
| `INSTAGRAM_USER_ID` | Aapke Instagram Creator/Business account ka Graph API ID | Instagram ke liye |
| `FACEBOOK_PAGE_ID` | Aapke Facebook Page ka ID | Facebook ke liye |
| `FACEBOOK_PAGE_ACCESS_TOKEN` | Aapke Facebook Page ka Long-Lived Page Access Token | Facebook ke liye |

Saari keys ko GitHub Repo mein **Settings → Secrets and variables → Actions → New repository secret** mein add karein.

## Step 3: Pehle Dry-Run Test Karein (Safe Testing)
1. GitHub Repo ke **Actions** tab mein jaayein → **Daily Free Social Media Auto-Agent** select karein.
2. **Run workflow** dabayein aur `dry_run = true` rakhein.
3. 2–3 minute mein workflow complete ho jayega aur **Artifacts** section mein `final_reel.mp4` download karne ke liye mil jayega!
4. Video check karne ke baad:
   - `config.json` mein `youtube_privacy_status` ko `"unlisted"` se `"public"` kar dein (jab live karne ke liye ready hon).
   - Agli baar `dry_run = false` karke run karein, aur roz subah 9:00 AM IST par cron khud chalega!

## Customization (`config.json`)
- **Marathi mein video banane ke liye:** `"language": "mr"` aur `"voice": "mr-IN-ManoharNeural"` (ya `"mr-IN-AarohiNeural"`) set karein.
- **Hindi female voice ke liye:** `"voice": "hi-IN-SwaraNeural"` set karein.
- **Background Music:** Koi bhi copyright-free `.mp3` file `assets/bgm.mp3` naam se upload kar dein.
- **Daily Time badalne ke liye:** `.github/workflows/daily_auto_post.yml` mein `cron: "30 3 * * *"` (9:00 AM IST) ko apni pasand ke UTC time par set karein.
