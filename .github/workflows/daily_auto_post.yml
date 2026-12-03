name: Daily Free Social Media Auto-Agent

on:
  schedule:
    - cron: "30 3 * * *"
  workflow_dispatch:
    inputs:
      dry_run:
        description: "Dry run (sirf video banaye, upload na kare)"
        required: false
        default: "true"
        type: choice
        options:
          - "true"
          - "false"
      custom_topic:
        description: "Optional custom topic (khali chhodein toh AI khud naya topic chunega)"
        required: false
        default: ""
        type: string

permissions:
  contents: write

jobs:
  create-and-publish:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python 3.11
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Install FFmpeg and Devanagari Fonts
        run: |
          sudo apt-get update -y
          sudo apt-get install -y ffmpeg fonts-noto-core fonts-noto-extra

      - name: Install Python dependencies
        run: pip install -r requirements.txt

      - name: Generate daily video (Gemini + edge-tts + Pexels + FFmpeg)
        env:
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          PEXELS_API_KEY: ${{ secrets.PEXELS_API_KEY }}
        run: |
          python src/main.py --generate-only --topic "${{ github.event.inputs.custom_topic }}"

      - name: Upload video preview artifact (download & check anytime)
        uses: actions/upload-artifact@v4
        with:
          name: daily-reel-${{ github.run_number }}
          path: |
            output/final_reel.mp4
            output/metadata.json
          retention-days: 7

      - name: Host temporary public video URL on GitHub Releases (for Instagram API)
        id: host_video
        if: ${{ github.event.inputs.dry_run != 'true' && secrets.INSTAGRAM_USER_ID != '' && secrets.META_ACCESS_TOKEN != '' }}
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          TAG="temp-reel-host"
          gh release delete "$TAG" --yes --cleanup-tag || true
          gh release create "$TAG" output/final_reel.mp4 --title "Temp Reel Host" --notes "Temporary public URL for Instagram Graph API"
          URL="https://github.com/${{ github.repository }}/releases/download/${TAG}/final_reel.mp4"
          echo "video_url=${URL}" >> "$GITHUB_OUTPUT"

      - name: Publish to YouTube, Instagram & Facebook
        if: ${{ github.event.inputs.dry_run != 'true' }}
        env:
          YOUTUBE_CLIENT_ID: ${{ secrets.YOUTUBE_CLIENT_ID }}
          YOUTUBE_CLIENT_SECRET: ${{ secrets.YOUTUBE_CLIENT_SECRET }}
          YOUTUBE_REFRESH_TOKEN: ${{ secrets.YOUTUBE_REFRESH_TOKEN }}
          INSTAGRAM_USER_ID: ${{ secrets.INSTAGRAM_USER_ID }}
          FACEBOOK_PAGE_ID: ${{ secrets.FACEBOOK_PAGE_ID }}
          FACEBOOK_PAGE_ACCESS_TOKEN: ${{ secrets.FACEBOOK_PAGE_ACCESS_TOKEN }}
          META_ACCESS_TOKEN: ${{ secrets.META_ACCESS_TOKEN }}
        run: |
          python src/main.py --publish-only --public-video-url "${{ steps.host_video.outputs.video_url }}"

      - name: Cleanup temporary GitHub Release
        if: ${{ always() && github.event.inputs.dry_run != 'true' && secrets.INSTAGRAM_USER_ID != '' }}
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          gh release delete "temp-reel-host" --yes --cleanup-tag || true

      - name: Save updated topic history back to repo
        if: ${{ github.event.inputs.dry_run != 'true' }}
        run: |
          git config user.name "Auto Social Agent"
          git config user.email "actions@github.com"
          git add history.json
          git diff --staged --quiet || (git commit -m "chore: log daily published topic" && git push)
