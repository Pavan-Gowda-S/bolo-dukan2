"""Settings, read once from .env at startup. Change .env and restart to apply."""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env(path: Path) -> None:
    """Tiny .env reader (KEY=value lines, # comments). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].strip()
        os.environ.setdefault(key, value)


_load_env(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
STATIC_DIR = BASE_DIR / "static"
UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "bolo_dukaan.db"


def _flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _secret_key() -> str:
    env = os.getenv("SECRET_KEY", "").strip()
    if env:
        return env
    key_file = DATA_DIR / "secret.key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    return key


SECRET_KEY = _secret_key()

# Public HTTPS address (your ngrok link). Leave empty to auto-detect a running ngrok.
PUBLIC_URL = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
# Relay.app AI agent: the URL of a Relay workflow's Webhook trigger (https://hook.relay.app/...). Optional.
RELAY_WEBHOOK_URL = os.getenv("RELAY_WEBHOOK_URL", "").strip()

# Gemini
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip()
GEMINI_VISION_MODEL = os.getenv("GEMINI_VISION_MODEL", "").strip()  # optional: model for reading floor plans
GEMINI_TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts").strip()
GEMINI_TTS_VOICE = os.getenv("GEMINI_TTS_VOICE", "Kore").strip()

# Sarvam AI (preferred for speech, chat and menu reading when a key is set; Gemini is the backup)
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "").strip()
SARVAM_STT_MODEL = os.getenv("SARVAM_STT_MODEL", "saaras:v4").strip()
SARVAM_TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "bulbul:v3").strip()
SARVAM_TTS_SPEAKER = os.getenv("SARVAM_TTS_SPEAKER", "kavya").strip()
SARVAM_LLM_MODEL = os.getenv("SARVAM_LLM_MODEL", "sarvam-105b").strip()
try:
    SARVAM_TIMEOUT = float(os.getenv("SARVAM_TIMEOUT", "15"))
except ValueError:
    SARVAM_TIMEOUT = 15.0

# Google sign-in (OAuth "Web application" client ID from Google Cloud Console)
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()

# Cashfree
CASHFREE_APP_ID = os.getenv("CASHFREE_APP_ID", "").strip()
CASHFREE_SECRET_KEY = os.getenv("CASHFREE_SECRET_KEY", "").strip()
CASHFREE_ENV = os.getenv("CASHFREE_ENV", "sandbox").strip().lower()
CASHFREE_BASE = (
    "https://api.cashfree.com/pg" if CASHFREE_ENV == "production" else "https://sandbox.cashfree.com/pg"
)
CASHFREE_API_VERSION = "2023-08-01"

# Feature switches: ON by default (matching .env.example) so Paper Menu, 3D Floor, Kitchen TV, Games & Agent Mesh work out of the box; set any flag to false in .env to disable.
FEATURE_KANNADA_ALERTS = _flag("FEATURE_KANNADA_ALERTS", True)   # spoken alerts on the dashboard
FEATURE_GEMINI_TTS = _flag("FEATURE_GEMINI_TTS", True)           # allow Gemini voice if Sarvam is missing
FEATURE_VOICE_ORDER = _flag("FEATURE_VOICE_ORDER", True)         # mic button at the table
FEATURE_MENU_PHOTO = _flag("FEATURE_MENU_PHOTO", True)           # menu photo / PDF during setup
FEATURE_BUDGET_ORDER = _flag("FEATURE_BUDGET_ORDER", True)       # "Rs 800, dinner for 4" (no AI needed)
FEATURE_VOICE_ACTIONS = _flag("FEATURE_VOICE_ACTIONS", True)     # voice "bill" / "waiter"
FEATURE_TABLE_QUIZ = _flag("FEATURE_TABLE_QUIZ", True)           # live quiz between tables (no AI)
FEATURE_SALES_SUMMARY = _flag("FEATURE_SALES_SUMMARY", True)     # A1: today's sales strip + bills list
FEATURE_SPLIT_BILL = _flag("FEATURE_SPLIT_BILL", True)           # A2: split the bill, one Cashfree link per share
FEATURE_OWNER_VOICE = _flag("FEATURE_OWNER_VOICE", True)         # A3: owner asks "today's sales?" by voice
FEATURE_SUPERMARKET = _flag("FEATURE_SUPERMARKET", True)         # B0/B1: supermarket business type
FEATURE_MEAL_PLANNER = _flag("FEATURE_MEAL_PLANNER", True)       # B2: AI meal planner for supermarket customers
FEATURE_NUTRITION = _flag("FEATURE_NUTRITION", True)             # calories/protein on menu dishes (computed)
FEATURE_PHOTOS = _flag("FEATURE_PHOTOS", True)                   # real food/grocery photos (Wikimedia Commons)
FEATURE_MENU_PREVIEW = _flag("FEATURE_MENU_PREVIEW", True)       # 1: browse the menu before the table is approved
FEATURE_SEATS = _flag("FEATURE_SEATS", True)                     # 6: chairs per table
FEATURE_DISH_DETAILS = _flag("FEATURE_DISH_DETAILS", True)       # 4: dish details sheet with nutrition
FEATURE_KITCHEN_TV = _flag("FEATURE_KITCHEN_TV", True)           # 3: big-screen kitchen display
FEATURE_STAFF = _flag("FEATURE_STAFF", True)                     # 2: waiter accounts + waiter portal
FEATURE_GAME_ROOMS = _flag("FEATURE_GAME_ROOMS", True)           # 5: private trivia room for one table
FEATURE_FLOOR_PLAN = _flag("FEATURE_FLOOR_PLAN", True)           # 7: floor plan from a blueprint
FEATURE_FLOOR_AI = _flag("FEATURE_FLOOR_AI", True)               # read an uploaded blueprint with Gemini vision
FEATURE_RELAY = _flag("FEATURE_RELAY", False)                    # send events to a Relay.app AI agent (RELAY_WEBHOOK_URL)
FEATURE_ROULETTE = _flag("FEATURE_ROULETTE", True)               # Bill Roulette: the table finds out who pays
FEATURE_HOUSIE = _flag("FEATURE_HOUSIE", True)                   # live Housie (tambola) for the whole restaurant
FEATURE_LUCKY_SPIN = _flag("FEATURE_LUCKY_SPIN", True)           # spin-the-wheel unlocked by spending
FEATURE_AISLE_FINDER = _flag("FEATURE_AISLE_FINDER", True)       # supermarket: 3D store map showing the product's aisle
FEATURE_STORAGE_FINDER = _flag("FEATURE_STORAGE_FINDER", True)   # restaurant: 3D storage room map (covers, utensils, vegetables…)
try:
    LUCKY_SPIN_MIN_PAISE = max(0, int(float(os.getenv("LUCKY_SPIN_MIN_RUPEES", "300")) * 100))
except ValueError:
    LUCKY_SPIN_MIN_PAISE = 30000
FEATURE_TIPS = _flag("FEATURE_TIPS", True)                       # guests can add a tip to the UPI payment
FEATURE_MERGE_TABLES = _flag("FEATURE_MERGE_TABLES", True)       # merge two tables for a big group
FEATURE_DAILY_REPORT = _flag("FEATURE_DAILY_REPORT", True)       # daily report: CSV download + printable PDF

# Multi-Agent Mesh & Integrations (BAND, AdaL, Finch, Lyzr, Agent37)
FEATURE_AGENT_MESH = _flag("FEATURE_AGENT_MESH", True)           # A2A mesh, Finch skills, Band/Lyzr/AdaL/Agent37 telemetry
FINCH_SKILLS_DIR = Path(os.getenv("FINCH_SKILLS_DIR", str(BASE_DIR / ".finch" / "skills")))

BAND_API_KEY = os.getenv("BAND_API_KEY", "").strip()
BAND_API_URL = os.getenv("BAND_API_URL", "https://app.band.ai/api/v1").strip().rstrip("/")
BAND_ROOM_ID = os.getenv("BAND_ROOM_ID", "").strip()
BAND_BRIDGE_WEBHOOK = os.getenv("BAND_BRIDGE_WEBHOOK", "").strip()

LYZR_API_KEY = os.getenv("LYZR_API_KEY", "").strip()
LYZR_API_URL = os.getenv("LYZR_API_URL", "https://agent-prod.studio.lyzr.ai/v3/inference/chat/").strip()
LYZR_MANAGER_AGENT_ID = os.getenv("LYZR_MANAGER_AGENT_ID", "").strip()
LYZR_RAG_AGENT_ID = os.getenv("LYZR_RAG_AGENT_ID", "").strip()
LYZR_RAG_ID = os.getenv("LYZR_RAG_ID", "").strip()
LYZR_RAG_URL = os.getenv("LYZR_RAG_URL", "https://rag-prod.studio.lyzr.ai/v3").strip().rstrip("/")
LYZR_USER_ID = os.getenv("LYZR_USER_ID", "bolo-dukaan-mesh").strip()

AGENT37_API_KEY = os.getenv("AGENT37_API_KEY", "").strip()
AGENT37_API_URL = os.getenv("AGENT37_API_URL", "https://api.agent37.com/v1").strip().rstrip("/")
AGENT37_HERMES_URL = os.getenv("AGENT37_HERMES_URL", "").strip().rstrip("/")
AGENT37_HERMES_KEY = os.getenv("AGENT37_HERMES_KEY", "").strip()
AGENT37_BASE_INSTANCE_ID = os.getenv("AGENT37_BASE_INSTANCE_ID", "").strip()

ADAL_ENABLED = _flag("ADAL_ENABLED", False)
ADAL_WORKSPACE = os.getenv("ADAL_WORKSPACE", str(BASE_DIR)).strip()


def gemini_ready() -> bool:
    return bool(GEMINI_API_KEY)


def sarvam_ready() -> bool:
    return bool(SARVAM_API_KEY)


def ai_ready() -> bool:
    return sarvam_ready() or gemini_ready()


def ai_provider() -> str:
    return "sarvam" if sarvam_ready() else ("gemini" if gemini_ready() else "none")


def cashfree_ready() -> bool:
    return bool(CASHFREE_APP_ID and CASHFREE_SECRET_KEY)


def finch_ready() -> bool:
    return FINCH_SKILLS_DIR.exists() and any(FINCH_SKILLS_DIR.glob("*/SKILL.md"))


def band_ready() -> bool:
    return bool(BAND_API_KEY and BAND_ROOM_ID) or bool(BAND_BRIDGE_WEBHOOK)


def lyzr_ready() -> bool:
    return bool(LYZR_API_KEY and (LYZR_MANAGER_AGENT_ID or LYZR_RAG_AGENT_ID))


def agent37_ready() -> bool:
    return bool(AGENT37_API_KEY) or bool(AGENT37_HERMES_URL and AGENT37_HERMES_KEY)


def adal_ready() -> bool:
    return bool(ADAL_ENABLED)


def integration_status() -> dict:
    return {
        "finch": {"ready": finch_ready(), "mode": "skills+minitools" if finch_ready() else "off"},
        "band": {"ready": band_ready(), "mode": "cloud" if band_ready() else "local-a2a"},
        "lyzr": {"ready": lyzr_ready(), "mode": "studio-v3" if lyzr_ready() else "local-rag-rai"},
        "adal": {"ready": adal_ready(), "mode": "sdk-policy" if adal_ready() else "confirm-gate"},
        "agent37": {"ready": agent37_ready(), "mode": "sandbox+hermes" if agent37_ready() else "local-sla"},
    }


# Backwards-compatible alias for existing callers
sponsor_status = integration_status


def features() -> dict:
    ai = ai_ready()
    return {
        "kannada_alerts": FEATURE_KANNADA_ALERTS,
        "server_tts": FEATURE_KANNADA_ALERTS and (sarvam_ready() or (FEATURE_GEMINI_TTS and gemini_ready())),
        "gemini_tts": FEATURE_KANNADA_ALERTS and (sarvam_ready() or (FEATURE_GEMINI_TTS and gemini_ready())),
        "voice_order": FEATURE_VOICE_ORDER and ai,
        "menu_photo": FEATURE_MENU_PHOTO and ai,
        "budget_order": FEATURE_BUDGET_ORDER,
        "voice_actions": FEATURE_VOICE_ACTIONS and FEATURE_VOICE_ORDER and ai,
        "table_quiz": FEATURE_TABLE_QUIZ,
        "sales_summary": FEATURE_SALES_SUMMARY,
        "split_bill": FEATURE_SPLIT_BILL and cashfree_ready(),
        "owner_voice": FEATURE_OWNER_VOICE and ai,
        "supermarket": FEATURE_SUPERMARKET,
        "meal_planner": FEATURE_SUPERMARKET and FEATURE_MEAL_PLANNER,
        "nutrition": FEATURE_NUTRITION,
        "photos": FEATURE_PHOTOS,
        "menu_preview": FEATURE_MENU_PREVIEW,
        "seats": FEATURE_SEATS,
        "dish_details": FEATURE_DISH_DETAILS,
        "kitchen_tv": FEATURE_KITCHEN_TV,
        "staff": FEATURE_STAFF,
        "game_rooms": FEATURE_GAME_ROOMS,
        "floor_plan": FEATURE_FLOOR_PLAN,
        "merge_tables": FEATURE_MERGE_TABLES,
        "tips": FEATURE_TIPS and cashfree_ready(),
        "roulette": FEATURE_ROULETTE,
        "housie": FEATURE_HOUSIE,
        "lucky_spin": FEATURE_LUCKY_SPIN,
        "lucky_spin_min_paise": LUCKY_SPIN_MIN_PAISE if FEATURE_LUCKY_SPIN else None,
        "aisle_finder": FEATURE_SUPERMARKET and FEATURE_AISLE_FINDER,
        "storage_finder": FEATURE_STORAGE_FINDER,
        "floor_ai": FEATURE_FLOOR_PLAN and FEATURE_FLOOR_AI and gemini_ready(),
        "relay": FEATURE_RELAY and bool(RELAY_WEBHOOK_URL),
        "daily_report": FEATURE_DAILY_REPORT,
        "agent_mesh": FEATURE_AGENT_MESH,
        "sponsors": sponsor_status() if FEATURE_AGENT_MESH else None,
        "online_payment": cashfree_ready(),
        "ai_provider": ai_provider(),
    }
