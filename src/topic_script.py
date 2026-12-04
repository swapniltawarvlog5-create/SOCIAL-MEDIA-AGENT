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
        else "Hindi (Devanagari script, dramatic documentary storytelling tone)"
    )
    niche = config.get(
        "niche_prompt",
        "True, verified Indian history facts, historic Indian forts, and freedom struggle stories.",
    )

    topic_instruction = (
        f"Use this exact topic: {custom_topic}"
        if custom_topic
        else (
            f"Pick ONE fresh, fascinating, historically accurate topic in this niche: {niche}. "
            f"Do NOT repeat any of these previously covered topics: {json.dumps(past_topics, ensure_ascii=False)}"
        )
    )

    prompt = f"""
You are an elite Indian historical documentary Shorts scriptwriter and visual director.

{topic_instruction}

Write a 45-55 second high-retention script broken into 5 dramatic scenes (sentences).
For EACH scene, provide:
- "hi": Spoken narration in {lang_label} (clean spoken words ONLY, no brackets, no emojis).
- "hinglish": Exact same sentence in crisp, readable Roman Hinglish (English letters) for on-screen bold captions.
- "image_prompt": A vivid, specific cinematic AI artwork prompt in English matching EXACTLY what this sentence describes (mention Indian architecture, dramatic golden-hour or torchlight lighting, ultra-detailed historical cinema still, vertical 9:16, no text, no watermarks).
- "wiki_query": A 2-4 word exact historical search term for Wikimedia Commons real photos (e.g. "Raigad Fort Maharashtra", "Chittorgarh Fort", "Red Fort Delhi", "Rani Lakshmibai").

Rules:
1. Scene 1 must be a gripping 3-second hook.
2. Scenes 2-4 reveal 3 true, verified historical facts.
3. Scene 5 ends with a short call-to-action (like/share/subscribe for real Indian history).

Return ONLY valid JSON with these exact keys:
{{
  "topic": "Short topic title in English",
  "sentences": [
    {{
      "hi": "Hindi narration sentence 1",
      "hinglish": "Matching Hinglish caption 1",
      "image_prompt": "Cinematic vertical historical illustration prompt for scene 1, no text",
      "wiki_query": "Exact fort or historical landmark name"
    }}
  ],
  "youtube_title": "Catchy English/Hinglish title under 70 characters with #Shorts",
  "youtube_description": "2-3 sentence historical description with hashtags",
  "tags": ["IndianHistory", "HistoricForts", "Shorts", "HistoryFacts", "India"],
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
