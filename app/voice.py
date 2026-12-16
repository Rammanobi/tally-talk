"""Speech to text for Telegram voice notes (OGG/Opus)."""
import httpx

from app.config import env

PROMPT = "Transcribe this audio exactly. The speaker asks about restaurant accounts: Zomato, Swiggy, Koramangala, " \
         "Indiranagar, HSR Layout, Whitefield, Jayanagar, JP Nagar, Malleshwaram, Electronic City. Reply with the words only."
OPENAI_STYLE = (("GROQ_API_KEY", "https://api.groq.com/openai/v1/audio/transcriptions", "whisper-large-v3-turbo"),
                ("OPENAI_API_KEY", "https://api.openai.com/v1/audio/transcriptions", "whisper-1"))


def transcribe(audio):
    if env("GEMINI_API_KEY"):
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=env("GEMINI_API_KEY"))
        out = client.models.generate_content(
            model=env("STT_MODEL") or env("LLM_MODEL") or "gemini-3.5-flash-lite",
            contents=[PROMPT, types.Part.from_bytes(data=audio, mime_type="audio/ogg")])
        return (out.text or "").strip()
    for key, url, model in OPENAI_STYLE:
        if env(key):
            r = httpx.post(url, headers={"Authorization": f"Bearer {env(key)}"},
                           data={"model": env("STT_MODEL") or model}, files={"file": ("note.ogg", audio, "audio/ogg")},
                           timeout=60)
            r.raise_for_status()
            return r.json()["text"].strip()
    raise RuntimeError("no speech-to-text key")
