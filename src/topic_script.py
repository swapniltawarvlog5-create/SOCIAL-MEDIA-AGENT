import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests


def load_history(history_path: Path) -> List[Dict[str, Any]]:
    if not history_path.exists():
        return []
    try:
        return json.loads(history_path.read_text(encoding="utf-8"))
    except Exception:
        return []


def _discover_models(api_key: str) -> List[str]:
    fallback = ["gemini-3-flash-preview", "gemini-2.5-flash", "gemini-4-hydrogen"]
    try:
        resp = requests.get(
            f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}",
            timeout=20,
        )
        if resp.status_code == 200:
            models = resp.json().get("models", [])
            valid = []
            for m in models:
                methods = m.get("supportedGenerationMethods", [])
                name = m.get("name", "").replace("models/", "")
                low = name.lower()
                if "generateContent" in methods and "gemini" in low:
                    if any(skip in low for skip in ("embedding", "aqa", "tts", "image", "audio", "robotics", "computer-use")):
                        continue
                    valid.append(name)
            valid.sort(
                key=lambda n: (
                    0 if any(k in n.lower() for k in ("flash", "hydrogen", "lite")) else 1,
                    n,
                )
            )
            if valid:
                return valid
    except Exception as exc:
        print(f"[Gemini] Model auto-discovery warning: {exc}")
    return fallback


def generate_topic_and_script(
    config: Dict[str, Any],
    history: List[Dict[str, Any]],
    custom_topic: Optional[str] = None,
) -> Dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is missing.")

    past_topics = [item.get("topic", "") for item in history[-30:] if item.get("topic")]
    lang = config.get("language", "hi").lower()
    lang_label = (
        "Marathi (Devanagari script)"
        if lang == "mr"
        else "Hindi (Devanagari script, natural everyday conversational tone)"
    )
    niche = config.get("niche_prompt", "Educational and safety awareness facts for Indian audience")

    topic_instruction = (
        f"Use this exact topic: {custom_topic}"
        if custom_topic
        else (
            f"Pick ONE fresh, high-retention viral topic in this niche: {niche}. "
            f"Do NOT repeat any of these previously covered topics: {json.dumps(past_topics, ensure_ascii=False)}"
        )
    )

    prompt = f"""
You are a viral short-form video scriptwriter for Indian YouTube Shorts, Instagram Reels, and Facebook Reels.

{topic_instruction}

Write a 45-55 second high-retention script broken into 5 to 6 short, punchy sentences.
For EACH sentence, provide:
- "hi": Clean spoken text in {lang_label} (for accurate voiceover pronunciation, NO emojis, NO brackets).
- "hinglish": The EXACT same sentence written in clean, readable Roman Hinglish (English letters, e.g. "Kya aapko pata hai, ek galat click aapka bank account khali kar sakta hai?") for crisp on-screen captions.

Rules:
1. Sentence 1 must be a strong 3-second hook.
2. Middle sentences give 3 practical safety tips/facts.
3. Last sentence is a short call-to-action (like/share/subscribe).
4. Provide 6 short English search queries in "pexels_keywords" (2-3 words each) for stock video clips.

Return ONLY valid JSON with these exact keys:
{{
  "topic": "Short topic title in English",
  "sentences": [
    {{"hi": "Hindi Devanagari sentence 1", "hinglish": "Matching clean Hinglish sentence 1"}},
    {{"hi": "Hindi Devanagari sentence 2", "hinglish": "Matching clean Hinglish sentence 2"}}
  ],
  "pexels_keywords": ["keyword 1", "keyword 2", "keyword 3", "keyword 4", "keyword 5", "keyword 6"],
  "youtube_title": "Catchy English/Hinglish title under 70 characters with #Shorts",
  "youtube_description": "2-3 sentence description with relevant hashtags",
  "tags": ["tag1", "tag2", "tag3", "tag4", "tag5"],
  "social_caption": "Engaging Instagram/Facebook Reels caption with 6-8 hashtags"
}}
""".strip()

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.8,
            "responseMimeType": "application/json",
        },
    }

    models_to_try = _discover_models(api_key)
    last_err = None
    for model in models_to_try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        resp = requests.post(url, json=payload, timeout=60)
        if resp.status_code == 200:
            print(f"[Gemini] Using model: {model}")
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            if text.startswith("```"):
                text = text.strip("`")
                if text.startswith("json"):
                    text = text[4:].strip()
            result = json.loads(text)
            sents = result.get("sentences", [])
            if not sents:
                raise ValueError("Gemini response missing sentences list.")
            result["script"] = " ".join(s.get("hi", "").strip() for s in sents if s.get("hi"))
            return result
        last_err = f"{model}: HTTP {resp.status_code} - {resp.text[:300]}"
        print(f"[Gemini] Model {model} failed ({resp.status_code}), trying next...")

    raise RuntimeError(f"All Gemini models failed. Last error: {last_err}")
