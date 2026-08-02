"""Central config: enums, thresholds, paths, env. Nothing decides here; this is
the single source of truth every other module imports from."""

import os
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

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
_raw_keys = [os.environ.get(f"GEMINI_API_KEY_{i}") for i in range(1, 5)]
_raw_keys.append(os.environ.get("GEMINI_API_KEY"))
GEMINI_API_KEYS = [k.strip() for k in _raw_keys if k and k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GEMINI_MODEL = "gemini-flash-lite-latest"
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
