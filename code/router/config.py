"""Central config: enums, thresholds, paths, env. Nothing decides here; this is
the single source of truth every other module imports from."""

import os

# --- Closed enums (spec §1). Validated once, centrally, in schema.py. ---
ACTIONS = ("notify", "digest", "mute")
MESSAGE_TYPES = (
    "personal", "urgent", "event", "payment", "business_update",
    "promotion", "greeting", "forward", "spam", "scam", "unknown",
)

# --- Thresholds (tune during calibration; keep rough). ---
CONFIDENCE_FLOOR = 0.75      # below this -> default digest (cap B: floor)
FORWARD_DAMPEN_COUNT = 5     # forwarded_count above this -> never notify (cap B)
SPARSE_HISTORY = 3           # fewer same-sender msgs than this -> similarity fallback

# --- Provider ---
def _load_dotenv(path: str = ".env") -> None:
    """Minimal .env reader: KEY=VALUE lines, never overrides a real env var,
    never prints values. .env is git-ignored."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_dotenv()

GEMINI_API_KEYS = [
    key for i in range(1, 5)
    if (key := os.environ.get(f"GEMINI_API_KEY_{i}"))
]  # key rotation; never hardcode
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
# chosen: listed for this key on 2026-12-08 and passed a schema+audio probe (17.7s);
# gemini-2.0-flash is not listed and gemini-2.5-flash returns 404 "no longer available".
# gemini-3.5-flash: free tier = 20 requests/day/model (measured r01) -> blocked at row ~20.
# chosen (user, 2026-12-08): gemini-3.5-flash-lite; override with GEMINI_MODEL env var.
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_TEMPERATURE = 0

# --- Paths (confirm against the real dataset/ folder before relying on these). ---
DATASET_DIR = os.environ.get("DATASET_DIR", "dataset")
OUTPUT_PATH = os.path.join(DATASET_DIR, "output.csv")

# Sensitive-action keywords for the first-contact gate (gate A1).
# NOTE: keep this list under review; it's the weakest, keyword-based part.
SENSITIVE_ACTION_HINTS = ("otp", "password", "login code", "verify", "pay", "upi", "qr")

# Emergency keywords for gate A3's narrow override (gate A4/A6 only).
EMERGENCY_HINTS = ("emergency", "accident", "hospital", "ambulance", "urgent help", "life threatening")

# Promotional-intent keywords for gate A5 (scopes the opt-out mute to promo-looking
# content only, so transactional/business_update messages aren't muted by mistake).
PROMO_HINTS = ("% off", "percent off", "discount", "sale", "offer", "coupon", "promo",
               "deal", "cashback", "limited time", "hurry", "shop now", "buy now")
