"""Gemini: voice/text ordering, menu photo reading, and spoken alerts (TTS)."""
import base64
import io
import json
import re
import struct

from . import config
from .net import NetError, request

API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiError(Exception):
    pass


FALLBACK_MODELS = ("gemini-3.5-flash", "gemini-3.5-flash-lite")


def _generate_once(model: str, body: dict, headers: dict, timeout: float) -> tuple[int, dict | str]:
    url = f"{API_ROOT}/{model}:generateContent"
    status, data = request("POST", url, body, headers, timeout)
    if status == 400:
        # Some models reject optional settings (thinking budget, schema). Retry plainly.
        gen = dict(body.get("generationConfig") or {})
        changed = False
        for key in ("thinkingConfig", "responseSchema"):
            if key in gen:
                gen.pop(key)
                changed = True
        if changed:
            status, data = request("POST", url, {**body, "generationConfig": gen}, headers, timeout)
    return status, data


def _generate(model: str, body: dict, timeout: float = 45) -> dict:
    if not config.gemini_ready():
        raise GeminiError("Gemini is not set up. Add GEMINI_API_KEY to .env.")
    headers = {"x-goog-api-key": config.GEMINI_API_KEY}
    candidates = [model] + [m for m in FALLBACK_MODELS if m != model and "tts" not in model]
    status, data = 500, {}
    for idx, m in enumerate(candidates):
        try:
            status, data = _generate_once(m, body, headers, timeout)
        except NetError:
            raise GeminiError("Could not reach Gemini. Check the internet and try again.")
        if status < 300 and isinstance(data, dict):
            return data
        # Retry with next fallback only on deprecated/unavailable model (404) or transient overload (429/503)
        if status not in (404, 429, 503) or idx == len(candidates) - 1:
            break
    msg = data.get("error", {}).get("message", "") if isinstance(data, dict) else str(data)[:300]
    if status in (401, 403):
        msg = "the API key was refused. Check GEMINI_API_KEY in .env. " + msg
    raise GeminiError(f"Gemini error ({status}): {msg}")


def _text_of(response: dict) -> str:
    try:
        parts = response["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        raise GeminiError("Gemini returned no answer. Try again.")
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def _parse_json(text: str):
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
        if start >= 0:
            end = max(text.rfind("}"), text.rfind("]"))
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass
    raise GeminiError("Gemini's answer could not be read. Try again.")


def _json_call(parts: list, schema: dict, temperature: float = 0.2):
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
            "responseSchema": schema,
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }
    return _parse_json(_text_of(_generate(config.GEMINI_MODEL, body)))


# ---------------------------------------------------------------- generic helpers (backup for Sarvam)

def transcribe(audio: bytes, mime: str = "audio/wav") -> str:
    parts = [{"text": "Transcribe this restaurant guest's speech exactly, in the script they spoke "
                      "(Kannada, Hindi, Tamil, Telugu, English or mixed). Reply with the transcript only."},
             {"inline_data": {"mime_type": mime, "data": base64.b64encode(audio).decode()}}]
    body = {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0, "thinkingConfig": {"thinkingBudget": 0}}}
    return _text_of(_generate(config.GEMINI_MODEL, body)).strip()


def chat_text(messages: list[dict], json_mode: bool = False) -> str:
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    user = "\n".join(m["content"] for m in messages if m["role"] != "system")
    gen = {"temperature": 0, "thinkingConfig": {"thinkingBudget": 0}}
    if json_mode:
        gen["responseMimeType"] = "application/json"
    body = {"contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": gen}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    return _text_of(_generate(config.GEMINI_MODEL, body))


def read_document_text(data: bytes, mime: str) -> str:
    """Photo or PDF of a menu -> plain text (Gemini reads images and PDFs inline)."""
    parts = [{"text": "Write out all the text on this restaurant menu as markdown, keeping each dish on its own line "
                      "with its price. Keep local-script names as they appear."},
             {"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}}]
    body = {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0, "thinkingConfig": {"thinkingBudget": 0}}}
    return _text_of(_generate(config.GEMINI_MODEL, body, timeout=60)).strip()


# ---------------------------------------------------------------- ordering

ORDER_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "transcript": {"type": "STRING"},
        "intent": {"type": "STRING", "enum": ["order", "budget", "bill", "waiter", "unknown"]},
        "items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"id": {"type": "INTEGER"}, "qty": {"type": "INTEGER"}},
                "required": ["id", "qty"],
            },
        },
        "budget_rupees": {"type": "NUMBER", "nullable": True},
        "people": {"type": "INTEGER", "nullable": True},
        "reply": {"type": "STRING"},
    },
    "required": ["transcript", "intent", "items", "reply"],
}


def understand_order(
    menu: list[dict],
    *,
    audio_wav: bytes | None = None,
    text: str | None = None,
    allow_budget: bool = True,
    allow_actions: bool = True,
) -> dict:
    menu_lines = "\n".join(
        f'{m["id"]} | {m["name"]}' + (f' / {m["name_local"]}' if m.get("name_local") else "")
        + f' | {m["category"]} | Rs {m["price_paise"] / 100:g}'
        for m in menu
    )
    intents = ["order"]
    if allow_budget:
        intents.append("budget")
    if allow_actions:
        intents += ["bill", "waiter"]
    prompt = f"""You are the friendly ordering assistant at an Indian restaurant table.
The guest may speak or type in Kannada, Hindi, English, or a mix (e.g. "2 masala dosa, 1 filter coffee",
"ಎರಡು ಮಸಾಲೆ ದೋಸೆ", "do chai aur ek samosa").

MENU (id | name / local name | category | price):
{menu_lines}

Decide the intent. Allowed intents: {", ".join(intents)}, unknown.
- order: the guest names dishes. Map each to the closest menu id (handle spelling, accents, local names,
  plurals). Default qty is 1. Only use ids from the menu. Skip dishes that are not on the menu and mention
  that in the reply.
- budget: the guest gives a money amount and/or number of people ("Rs 800, dinner for 4"). Build a sensible,
  balanced meal whose total is AT MOST budget_rupees (mains, a side or bread, drinks). Set budget_rupees
  and people.
- bill: the guest wants the bill / to pay.
- waiter: the guest wants a waiter / help / water / cutlery.
- unknown: anything else.
Write "transcript" as exactly what the guest said (in their script). Write "reply" as ONE short, warm sentence
in the same language the guest used, confirming what you understood. Return JSON only."""
    parts: list = [{"text": prompt}]
    if audio_wav:
        parts.append({"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(audio_wav).decode()}})
        parts.append({"text": "The guest's voice message is attached above."})
    if text:
        parts.append({"text": f'The guest typed: "{text}"'})
    result = _json_call(parts, ORDER_SCHEMA)
    if not isinstance(result, dict):
        raise GeminiError("Gemini's answer could not be read. Try again.")
    return result


# ---------------------------------------------------------------- menu photo

MENU_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "name": {"type": "STRING"},
            "name_local": {"type": "STRING"},
            "category": {"type": "STRING"},
            "price_rupees": {"type": "NUMBER"},
        },
        "required": ["name", "category", "price_rupees"],
    },
}


def read_menu_photo(image: bytes, mime_type: str) -> list[dict]:
    prompt = """This is a photo of a restaurant's paper menu (it may be in English, Kannada, Hindi or mixed).
Extract every dish with its price.
- name: the dish name in English (transliterate if it is written in another script).
- name_local: the name in the local script if the menu shows one, else "".
- category: the menu section (e.g. "Breakfast", "Dosa", "Beverages", "Meals"); invent a sensible one if none.
- price_rupees: the price as a number. If a dish has several sizes, make one entry per size, e.g. "Lassi (Large)".
Skip anything without a price. Return JSON only."""
    parts = [
        {"text": prompt},
        {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(image).decode()}},
    ]
    result = _json_call(parts, MENU_SCHEMA, temperature=0.1)
    if isinstance(result, dict):
        result = result.get("items") or result.get("menu") or []
    items = []
    for it in result if isinstance(result, list) else []:
        try:
            price = float(it.get("price_rupees") or 0)
        except (TypeError, ValueError):
            continue
        name = str(it.get("name") or "").strip()
        if not name or price <= 0:
            continue
        items.append(
            {
                "name": name[:80],
                "name_local": str(it.get("name_local") or "").strip()[:80],
                "category": (str(it.get("category") or "Menu").strip() or "Menu")[:40],
                "price_paise": int(round(price * 100)),
            }
        )
    return items


# ---------------------------------------------------------------- text to speech

def _pcm_to_wav(pcm: bytes, rate: int = 24000, channels: int = 1, width: int = 2) -> bytes:
    buf = io.BytesIO()
    buf.write(b"RIFF")
    buf.write(struct.pack("<I", 36 + len(pcm)))
    buf.write(b"WAVEfmt ")
    buf.write(struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * channels * width, channels * width, width * 8))
    buf.write(b"data")
    buf.write(struct.pack("<I", len(pcm)))
    buf.write(pcm)
    return buf.getvalue()


_tts_cache: dict[str, bytes] = {}


def speak(text: str) -> bytes:
    if text in _tts_cache:
        return _tts_cache[text]
    body = {
        # Send only the words to speak: the TTS model returns no audio (finishReason OTHER)
        # when an instruction is wrapped around non-English text.
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": config.GEMINI_TTS_VOICE}}},
        },
    }
    pcm = mime = None
    for _attempt in range(3):  # the preview TTS model often returns an empty answer at random; retry
        response = _generate(config.GEMINI_TTS_MODEL, body, timeout=30)
        try:
            part = response["candidates"][0]["content"]["parts"][0]
            inline = part.get("inlineData") or part.get("inline_data")
            pcm = base64.b64decode(inline["data"])
            mime = inline.get("mimeType") or inline.get("mime_type") or ""
            break
        except (KeyError, IndexError, TypeError):
            continue
    if not pcm:
        raise GeminiError("Gemini returned no audio.")
    rate_match = re.search(r"rate=(\d+)", mime)
    wav = pcm if pcm[:4] == b"RIFF" else _pcm_to_wav(pcm, int(rate_match.group(1)) if rate_match else 24000)
    if len(_tts_cache) > 200:
        _tts_cache.clear()
    _tts_cache[text] = wav
    return wav


# ---------------------------------------------------------------- floor plan (blueprint) reading

def _salvage_boxes(text: str) -> list[dict]:
    """Detection answers are a JSON list of {"box_2d": [...], "label": ...}. If the model runs on or gets cut off,
    keep every complete item, and drop exact duplicates."""
    out, seen = [], set()
    for mo in re.finditer(r"\{[^{}]*\}", text or ""):
        try:
            o = json.loads(mo.group())
        except json.JSONDecodeError:
            continue
        b = o.get("box_2d") if isinstance(o, dict) else None
        key = json.dumps(b)
        if isinstance(b, list) and len(b) == 4 and key not in seen:
            seen.add(key)
            out.append(o)
    return out


VISION_FALLBACKS = ("gemini-3.5-flash-lite",)  # each model has its own free quota


def _vision_models() -> list[str]:
    first = config.GEMINI_VISION_MODEL or config.GEMINI_MODEL
    return [first] + [m for m in VISION_FALLBACKS if m != first]


DETECT_PROMPTS = {
    "tables": 'Detect each dining table drawn in this restaurant floor plan (the round or rectangular table shapes, not the chairs). '
              'Output a json list where each entry contains the 2D bounding box in "box_2d", the name written inside it in "label" '
              '(like "T3"), and the number of chairs drawn around it in "seats".',
    "rooms": 'Detect each enclosed room in this restaurant floor plan: the whole area inside its walls, not just its name text. '
             'Rooms are things like the kitchen, store, cold room, restroom, dining hall and cashier area. '
             'Output a json list where each entry contains the 2D bounding box in "box_2d" and the room name written on the plan in "label".',
    "fixtures": 'Detect each enclosed room and each fixed counter or big equipment block in this restaurant floor plan. '
                'Rooms: the whole area inside the walls (kitchen, store, cold room, restroom, dining hall, cashier area), not just the name text. '
                'Counters: cooking range, sink, dish counter, fridge, prep island, serving pass, cashier counter, bar, waiting bench, hand wash. '
                'Output a json list where each entry contains the 2D bounding box in "box_2d", the name written on the plan in "label", '
                'and "kind": "room" or "counter".',
    "counters": 'Detect each fixed counter or big equipment block drawn in this restaurant floor plan (cooking range, sink, dish counter, '
                'fridge, prep island, serving pass, cashier counter, bar, waiting bench, hand wash). Output a json list where each entry '
                'contains the 2D bounding box in "box_2d" and the name written on or next to it in "label".',
}


def detect_floor_objects(image: bytes, mime_type: str, kind: str) -> list[dict]:
    """Gemini's native object detection (box_2d on 0-1000) for one kind of thing. Precise positions."""
    body = {
        "contents": [{"role": "user", "parts": [
            {"text": DETECT_PROMPTS[kind]},
            {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(image).decode()}}]}],
        "generationConfig": {"temperature": 0.5, "maxOutputTokens": 4096, "thinkingConfig": {"thinkingBudget": 0}},
    }
    last, quota = None, False
    for model in _vision_models():
        for attempt in (1, 2):
            try:
                return _salvage_boxes(_text_of(_generate(model, body, timeout=90)))
            except GeminiError as e:
                last, msg = e, str(e)
                if "(429)" in msg or "(404)" in msg:   # quota used up or model retired: next model
                    quota = quota or "(429)" in msg
                    break
                transient = "(5" in msg or "reach Gemini" in msg or "no answer" in msg
                if transient and attempt == 1:          # busy or slow: one more try
                    continue
                raise
    if quota:
        raise GeminiError("Gemini's free quota is used up for today. Try again later or add a new GEMINI_API_KEY.") from last
    raise last
